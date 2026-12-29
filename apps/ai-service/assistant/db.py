"""Pooled database connections for the assistant, scoped to one organization.

Opening a new connection to Neon for every question took about 1.8 s, close to 40 % of the
assistant's time in the evaluation baseline (eval_rag/results/BASELINE_DEV.md). A pool keeps a
few connections open and reuses them.

Row-level security (D33): with the restricted role, every query runs with app.current_org_id set
to the asking organization, and that setting must never carry over to the next user of a reused
connection. psycopg2 is not in autocommit mode by default, so a connection would otherwise stay
inside an open transaction, still holding the setting. So pooled connections are in autocommit
mode, and:
  - a read sends its settings and its query as ONE message. PostgreSQL runs a message with
    several statements as one implicit transaction, so set_config(..., true) lasts exactly for
    that query and ends with it (one round trip, instead of BEGIN, query, ROLLBACK);
  - a write runs in an explicit transaction (`transaction()`), committed or rolled back before
    the connection goes back;
  - `_release()` rolls back anything still open before returning a connection, as a second
    guard, and drops a connection it cannot clean.
"""

import threading
from contextlib import contextmanager

import psycopg2
from psycopg2 import extensions
from psycopg2 import pool as pg_pool

POOL_MAX = 5  # per database URL; FastAPI runs the endpoints in a small thread pool
STATEMENT_TIMEOUT_MS = 5000  # retrieval normally takes well under a second

SET_ORG_SQL = "SELECT set_config('app.current_org_id', %(_org)s, true); "
SET_TIMEOUT_SQL = "SELECT set_config('statement_timeout', %(_timeout)s, true); "

# Network limits for every pooled connection. Without them a connection the network dropped could
# leave a question waiting with no limit (one probe statement on main waited 74 s on 2026-12-23,
# docs/PROGRESS.md, R6); statement_timeout only limits work on the database side.
CONNECT_OPTIONS = {
    "connect_timeout": "5",  # seconds to open a connection, then "database unavailable" (503)
    "keepalives": "1",  # notice a dead idle connection, so the next read replaces it
    "keepalives_idle": "30",
    "keepalives_interval": "10",
    "keepalives_count": "3",  # ignored on Windows
    "tcp_user_timeout": "15000",  # ms of unacknowledged sent data; Linux only, ignored elsewhere
}


def connect_options(url: str) -> dict:
    """CONNECT_OPTIONS that the URL does not set itself: a value given in the URL wins."""
    given = extensions.parse_dsn(url) if url else {}
    return {k: v for k, v in CONNECT_OPTIONS.items() if k not in given}


# The running service connects to a cloud database only as the restricted role, so row-level security
# always applies to it (D33). The owner role is for migrations, shared runbooks and training, which
# run as separate scripts with their own settings files, never through the service.
RESTRICTED_ROLES = frozenset({"infrasentinel_app"})
SERVICE_DATABASE_VARIABLES = ("DATABASE_URL", "RAG_DATABASE_URL")
LOCAL_HOSTS = frozenset({"", "localhost", "127.0.0.1", "::1"})  # "" = a local socket


def owner_role_problems(env) -> list[str]:
    """One line per service database variable that uses another role on a non-local host.
    Names the variable, role and host only, never the password."""
    problems = []
    for name in SERVICE_DATABASE_VARIABLES:
        url = (env.get(name) or "").strip()
        if not url:
            continue
        try:
            parts = extensions.parse_dsn(url)
        except psycopg2.ProgrammingError:
            problems.append(f"{name} cannot be read as a connection string")
            continue
        hosts = [h.strip().lower() for h in parts.get("host", "").split(",")]
        if all(h in LOCAL_HOSTS for h in hosts):
            continue
        role = parts.get("user", "")
        if role not in RESTRICTED_ROLES:
            problems.append(f"{name} uses role '{role or '(none)'}' on {', '.join(h for h in hosts if h)}")
    return problems


def refuse_owner_role(env) -> None:
    """Stop the service when a database variable could connect to a cloud database as the owner."""
    problems = owner_role_problems(env)
    if problems:
        raise SystemExit("REFUSED: the AI service connects to a cloud database only as "
                         f"{', '.join(sorted(RESTRICTED_ROLES))}: " + "; ".join(problems))


class DatabaseUnavailable(Exception):
    """The database cannot be reached, or every pooled connection is busy. The service answers 503."""


class _LazyPool(pg_pool.ThreadedConnectionPool):
    """Opens connections only when a question needs one, and keeps up to `maxconn` of them.

    psycopg2's pool opens `minconn` connections when it is created and keeps only `minconn` idle
    ones: a connection handed back beyond that is closed. With minconn 0 nothing would ever be
    reused, so after an empty start the limit for idle connections is raised to maxconn."""

    def __init__(self, maxconn: int, *args, **kwargs):
        super().__init__(0, maxconn, *args, **kwargs)
        self.minconn = maxconn


_pools: dict[str, pg_pool.ThreadedConnectionPool] = {}
_lock = threading.Lock()


def _pool(url: str) -> pg_pool.ThreadedConnectionPool:
    with _lock:
        pool = _pools.get(url)
        if pool is None or pool.closed:
            pool = _pools[url] = _LazyPool(POOL_MAX, url, **connect_options(url))
        return pool


def close_all() -> None:
    """Close every pooled connection (service shutdown, tests)."""
    with _lock:
        for pool in _pools.values():
            if not pool.closed:
                pool.closeall()
        _pools.clear()


def _take(url: str):
    try:
        conn = _pool(url).getconn()
    except pg_pool.PoolError as err:
        raise DatabaseUnavailable("every database connection is busy") from err
    except psycopg2.OperationalError as err:
        raise DatabaseUnavailable("the database could not be reached") from err
    if not conn.autocommit:
        conn.autocommit = True
    return conn


def _release(url: str, conn, discard: bool = False) -> None:
    """Return a connection to the pool with no transaction open, so no organization setting
    survives. A connection that is closed, or cannot be cleaned, is dropped instead."""
    if not conn.closed and not discard:
        try:
            if conn.info.transaction_status != extensions.TRANSACTION_STATUS_IDLE:
                if conn.autocommit:  # psycopg2's rollback() does nothing in autocommit mode
                    with conn.cursor() as cur:
                        cur.execute("ROLLBACK")
                else:
                    conn.rollback()
            conn.autocommit = True
        except psycopg2.Error:
            discard = True
    _pool(url).putconn(conn, close=discard or bool(conn.closed))


def fetch_all(url: str, organization_id: str, sql: str, params: dict, scoped: bool = True,
              timeout_ms: int = STATEMENT_TIMEOUT_MS) -> list[tuple]:
    """Run one read query in one message and return its rows.

    `sql` uses named parameters (%(name)s). With `scoped` (the restricted role), the message first
    sets app.current_org_id for this query only. A pooled connection that the server closed while
    idle (Neon suspends idle computes) is replaced and the query is sent once more.
    """
    prefix = SET_TIMEOUT_SQL + (SET_ORG_SQL if scoped else "")
    values = {**params, "_timeout": str(timeout_ms), "_org": organization_id}
    for attempt in (1, 2):
        conn = _take(url)
        try:
            with conn.cursor() as cur:
                cur.execute(prefix + sql, values)
                rows = cur.fetchall()
        except psycopg2.Error as err:
            dropped = bool(conn.closed)
            _release(url, conn, discard=dropped)
            if dropped and attempt == 1:
                continue
            if dropped:
                raise DatabaseUnavailable("the database connection was lost") from err
            raise
        except BaseException:
            _release(url, conn)
            raise
        _release(url, conn)
        return rows
    raise AssertionError("unreachable")


@contextmanager
def transaction(url: str, organization_id: str, scoped: bool = True):
    """A pooled connection inside one explicit transaction for one organization (writes).

    Commits when the block ends normally and rolls back on any error. Either way the
    transaction, and with it the organization setting, has ended before the connection is
    returned to the pool."""
    conn = _take(url)
    try:
        conn.autocommit = False
        if scoped:
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.current_org_id', %s, true)", (organization_id,))
        yield conn
        conn.commit()
    except BaseException:
        _release(url, conn, discard=bool(conn.closed))
        raise
    _release(url, conn)

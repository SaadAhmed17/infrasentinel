"""
The assistant's pooled database access (assistant/db.py) and its one-statement retrieval (rag.py).

Unit tests use fakes. The database tests use the disposable PGlite (or CI) database of conftest.pg_url:
  - the one statement returns exactly what the three separate queries of the frozen copy
    (eval_rag/baseline_v1.py) return, in the same order;
  - a connection handed back to the pool has no organization set and no open transaction,
    after a read, a write, and a failed query.
Row-level security itself is checked on the rls-test branch (test_rag_tenant_isolation.py).
"""

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
import psycopg2
import pytest
from psycopg2 import extensions

import rag
from assistant import db

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval_rag"))
import baseline_v1 as V1

AS_OF = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc).replace(tzinfo=None)  # naive UTC, as stored


# --- unit tests -------------------------------------------------------------------------

class FakeConn:
    def __init__(self, error=None, closed_on_error=False):
        self.error, self.closed_on_error = error, closed_on_error
        self.closed, self.autocommit, self.sent = 0, False, []
        self.info = mock.Mock(transaction_status=extensions.TRANSACTION_STATUS_IDLE)

    def cursor(self):
        conn = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=None):
                conn.sent.append((sql, params))
                if conn.error:
                    if conn.closed_on_error:
                        conn.closed = 1
                    raise conn.error

            def fetchall(self):
                return [("inc-1",)]

        return Cursor()


class FakePool:
    def __init__(self, *conns):
        self.conns, self.returned = list(conns), []
        self.closed = False

    def getconn(self):
        if not self.conns:
            raise db.pg_pool.PoolError("connection pool exhausted")
        return self.conns.pop(0)

    def putconn(self, conn, close=False):
        self.returned.append((conn, close))


@pytest.fixture
def fake_pool(monkeypatch):
    def install(*conns):
        pool = FakePool(*conns)
        monkeypatch.setattr(db, "_pool", lambda _url: pool)
        return pool
    return install


def test_a_read_is_one_message_that_sets_the_timeout_and_the_organization_first(fake_pool):
    conn = FakeConn()
    pool = fake_pool(conn)
    assert db.fetch_all("url", "org-1", "SELECT 1 WHERE x = %(x)s", {"x": 1}) == [("inc-1",)]
    ((sql, params),) = conn.sent
    assert sql.index("statement_timeout") < sql.index("app.current_org_id") < sql.index("SELECT 1")
    assert params["_org"] == "org-1" and params["x"] == 1
    assert conn.autocommit is True and pool.returned == [(conn, False)]


def test_without_the_restricted_role_no_organization_setting_is_sent(fake_pool):
    conn = FakeConn()
    fake_pool(conn)
    db.fetch_all("url", "org-1", "SELECT 1", {}, scoped=False)
    assert "app.current_org_id" not in conn.sent[0][0]


def test_a_connection_dropped_while_idle_is_replaced_once(fake_pool):
    dropped = FakeConn(error=psycopg2.OperationalError("server closed the connection"), closed_on_error=True)
    good = FakeConn()
    pool = fake_pool(dropped, good)
    assert db.fetch_all("url", "org-1", "SELECT 1", {}) == [("inc-1",)]
    assert pool.returned == [(dropped, True), (good, False)]


def test_two_dropped_connections_mean_the_database_is_unavailable(fake_pool):
    error = psycopg2.OperationalError("server closed the connection")
    fake_pool(FakeConn(error=error, closed_on_error=True), FakeConn(error=error, closed_on_error=True))
    with pytest.raises(db.DatabaseUnavailable):
        db.fetch_all("url", "org-1", "SELECT 1", {})


def test_a_query_error_is_raised_and_the_connection_kept(fake_pool):
    conn = FakeConn(error=psycopg2.errors.QueryCanceled("statement timeout"))
    pool = fake_pool(conn)
    with pytest.raises(psycopg2.errors.QueryCanceled):
        db.fetch_all("url", "org-1", "SELECT 1", {})
    assert pool.returned == [(conn, False)]


def test_an_exhausted_pool_means_the_database_is_unavailable(fake_pool):
    fake_pool()
    with pytest.raises(db.DatabaseUnavailable, match="busy"):
        db.fetch_all("url", "org-1", "SELECT 1", {})


def test_an_open_transaction_is_rolled_back_before_the_connection_goes_back(fake_pool):
    conn = FakeConn()
    conn.info.transaction_status = extensions.TRANSACTION_STATUS_INTRANS
    conn.autocommit = True
    pool = fake_pool()
    db._release("url", conn)
    assert conn.sent == [("ROLLBACK", None)] and pool.returned == [(conn, False)]


def test_the_pool_opens_connections_with_network_limits_and_a_value_in_the_url_wins(monkeypatch):
    made = []
    monkeypatch.setattr(db, "_LazyPool", lambda maxconn, url, **options: made.append((url, options)) or
                        mock.Mock(closed=False))
    db.close_all()
    try:
        db._pool("postgresql://app@127.0.0.1:9/x")
        db._pool("postgresql://app@127.0.0.1:9/y?connect_timeout=20")
    finally:
        db.close_all()
    assert made[0][1] == db.CONNECT_OPTIONS
    assert made[0][1]["connect_timeout"] == "5" and made[0][1]["keepalives"] == "1"
    assert "connect_timeout" not in made[1][1] and made[1][1]["tcp_user_timeout"] == "15000"


def test_a_stalled_connection_fails_within_seconds(monkeypatch):
    """A local socket accepts the connection but never answers: no limit meant waiting forever."""
    import socket
    import time

    monkeypatch.setitem(db.CONNECT_OPTIONS, "connect_timeout", "2")  # libpq's smallest
    silent = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    silent.bind(("127.0.0.1", 0))
    silent.listen(1)  # completes the TCP handshake, then says nothing
    url = f"postgresql://infrasentinel_app@127.0.0.1:{silent.getsockname()[1]}/stalled"
    db.close_all()
    started = time.monotonic()
    try:
        with pytest.raises(db.DatabaseUnavailable, match="could not be reached"):
            db.fetch_all(url, "org-1", "SELECT 1", {})
    finally:
        waited = time.monotonic() - started
        db.close_all()
        silent.close()
    assert waited < 6, f"waited {waited:.1f} s"


def test_the_service_answers_503_when_the_database_is_unavailable(monkeypatch):
    from fastapi.testclient import TestClient

    import main

    monkeypatch.setenv("AI_SERVICE_SHARED_SECRET", "s")

    def unavailable(*_args):
        raise db.DatabaseUnavailable("every database connection is busy")

    monkeypatch.setattr(main, "query_incidents", unavailable)
    response = TestClient(main.app).post("/rag/query", json={"organizationId": "o", "question": "q?"},
                                         headers={"x-internal-secret": "s"})
    assert response.status_code == 503 and "unavailable" in response.json()["detail"]


# --- real database (PGlite locally, a service container in CI) ---------------------------

@pytest.fixture
def pooled(pg_url, monkeypatch):
    """rag.py on the test database through the pool; the pool is closed afterwards."""
    monkeypatch.setattr(rag, "RAG_DATABASE_URL", pg_url)
    yield pg_url
    db.close_all()


def _seed(url, n_incidents, seed):
    """One organization with incidents across statuses and times, and their embeddings."""
    rng = np.random.default_rng(seed)
    org = f"org-{uuid.uuid4().hex[:8]}"
    conn = psycopg2.connect(url)
    with conn, conn.cursor() as cur:
        cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', (org, org))
        for i in range(n_incidents):
            incident = f"{org}-inc-{i}"
            created = AS_OF - timedelta(hours=float(rng.uniform(0, 72)))
            status = ("OPEN", "INVESTIGATING", "RESOLVED", "RESOLVED")[int(rng.integers(0, 4))]
            cur.execute('INSERT INTO "Incident" (id, title, severity, status, "organizationId", "createdAt") '
                        "VALUES (%s, %s, 'HIGH', %s, %s, %s)", (incident, f"incident {i}", status, org, created))
            vector = rng.standard_normal(384)
            cur.execute('INSERT INTO "IncidentEmbedding" (id, "incidentId", "organizationId", content, embedding, '
                        '"createdAt") VALUES (%s, %s, %s, %s, %s::vector, NOW())',
                        (f"emb-{incident}", incident, org, f"Incident: incident {i}\nStatus: {status}",
                         (vector / np.linalg.norm(vector)).tolist()))
    conn.close()
    return org


def _three_queries(url, org, vector):
    """The frozen copy's retrieval (eval_rag/baseline_v1.py): three queries, repeats dropped."""
    conn = psycopg2.connect(url)
    try:
        with conn.cursor() as cur:
            cur.execute(V1.SEMANTIC_SQL, (vector, org, V1.TOP_K))
            rows = cur.fetchall()
            cur.execute(V1.UNRESOLVED_SQL, (org, V1.MAX_UNRESOLVED))
            rows += cur.fetchall()
            cur.execute(V1.RECENT_SQL, (org, AS_OF, V1.RECENT_HOURS, V1.MAX_RECENT))
            rows += cur.fetchall()
    finally:
        conn.close()
    seen, unique = set(), []
    for row in rows:
        if row[0] not in seen:
            seen.add(row[0])
            unique.append(tuple(row))
    return unique


@pytest.mark.parametrize("n_incidents, seed", [(0, 1), (4, 2), (25, 3), (60, 4)])
def test_one_statement_returns_what_the_three_queries_returned(pooled, n_incidents, seed):
    # 60 incidents over 72 hours: the caps of 10 unresolved and 20 recent both bind.
    org = _seed(pooled, n_incidents, seed)
    rng = np.random.default_rng(seed + 100)
    for _ in range(5):
        vector = rng.standard_normal(384)
        vector = (vector / np.linalg.norm(vector)).tolist()
        expected = _three_queries(pooled, org, vector)
        got = rag.retrieve_incidents(org, vector, as_of=AS_OF)
        assert [r[0] for r in got] == [r[0] for r in expected]
        assert [r[:5] for r in got] == [r[:5] for r in expected]
        assert [None if r[5] is None else round(r[5], 9) for r in got] == \
               [None if r[5] is None else round(r[5], 9) for r in expected]


def test_the_short_vector_text_is_exactly_the_stored_float32_vector(pooled):
    rng = np.random.default_rng(11)
    vector = (rng.standard_normal(384) / 19.6).astype(np.float32).astype(float).tolist()  # like the model's
    conn = psycopg2.connect(pooled)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT %s::vector = %s::vector", (rag.vector_literal(vector), vector))
            assert cur.fetchone()[0] is True
    finally:
        conn.close()
    assert len(rag.vector_literal(vector)) < 0.65 * len(str(vector))


def test_the_same_connection_is_reused_for_the_next_question(pooled):
    # Regression: psycopg2's pool closes returned connections beyond minconn; with minconn 0 every
    # question opened a new connection (found by the timing check on the evaluation branch).
    org = _seed(pooled, 2, 7)
    rag.retrieve_incidents(org, [1.0] + [0.0] * 383, as_of=AS_OF)
    first = db._take(pooled)
    db._release(pooled, first)
    rag.retrieve_incidents(org, [1.0] + [0.0] * 383, as_of=AS_OF)
    again = db._take(pooled)
    db._release(pooled, again)
    assert again is first and not first.closed


def test_reindex_embeds_every_incident_with_its_alerts_in_time_order(pooled):
    from psycopg2.extras import Json

    org = f"org-{uuid.uuid4().hex[:8]}"
    conn = psycopg2.connect(pooled)
    with conn, conn.cursor() as cur:
        cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', (org, org))
        cur.execute('INSERT INTO "Server" (id, name, "apiKey", "organizationId") VALUES (%s, %s, %s, %s)',
                    (f"{org}-s", "InfraServer01", f"isk_{uuid.uuid4().hex}", org))
        cur.execute('INSERT INTO "Rule" (id, name, "ruleType", severity, "isActive", "organizationId") '
                    "VALUES (%s, 'High CPU', 'HEARTBEAT_MISSING', 'HIGH', false, %s)", (f"{org}-r", org))
        for n in range(3):
            cur.execute('INSERT INTO "Incident" (id, title, severity, status, "organizationId", "createdAt") '
                        "VALUES (%s, %s, 'HIGH', 'OPEN', %s, %s)",
                        (f"{org}-i{n}", f"incident {n}", org, AS_OF - timedelta(hours=n)))
        # incident 0: two alerts inserted newest first; incident 2: none
        for a, minutes in (("late", 30), ("early", 10)):
            cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", "incidentId", details, "createdAt") '
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (f"{org}-a-{a}", f"{org}-r", f"{org}-s", f"{org}-i0", Json({"which": a}),
                         AS_OF + timedelta(minutes=minutes)))
        cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", "incidentId", details) VALUES (%s, %s, NULL, %s, %s)',
                    (f"{org}-a-x", f"{org}-r", f"{org}-i1", Json({"which": "x"})))
    conn.close()

    assert rag.reindex_organization(org) == {"indexed": 3}
    assert rag.reindex_organization(org) == {"indexed": 3}  # upserts, never duplicates
    conn = psycopg2.connect(pooled)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT "incidentId", content FROM "IncidentEmbedding" WHERE "organizationId" = %s', (org,))
            stored = dict(cur.fetchall())
    finally:
        conn.close()
    assert sorted(stored) == [f"{org}-i0", f"{org}-i1", f"{org}-i2"]
    first = stored[f"{org}-i0"]
    assert first.index('"which": "early"') < first.index('"which": "late"')
    assert "on server InfraServer01" in first
    assert "Alert from rule 'High CPU': " in stored[f"{org}-i1"]  # no server
    assert "Alert" not in stored[f"{org}-i2"] and "Incident: incident 2" in stored[f"{org}-i2"]
    assert _org_setting_on_a_pooled_connection(pooled) in (None, "")


def test_a_read_only_query_in_the_same_message_cannot_write(pooled):
    # eval_rag/regression.py computes ground truth on the live database this way.
    read_only = "SET LOCAL transaction_read_only = on; "
    assert db.fetch_all(pooled, "org-z", read_only + "SELECT %(x)s::int", {"x": 7}) == [(7,)]
    with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
        db.fetch_all(pooled, "org-z", read_only + "INSERT INTO \"Organization\" (id, name) VALUES ('ro', 'ro') "
                     "RETURNING id", {})
    assert _org_setting_on_a_pooled_connection(pooled) in (None, "")


def _org_setting_on_a_pooled_connection(url):
    conn = db._take(url)
    try:
        assert conn.info.transaction_status == extensions.TRANSACTION_STATUS_IDLE
        with conn.cursor() as cur:
            cur.execute("SELECT current_setting('app.current_org_id', true)")
            return cur.fetchone()[0]
    finally:
        db._release(url, conn)


def test_without_rag_database_url_the_restricted_role_still_gets_the_organizations_rows(pg_url, monkeypatch):
    """The fallback to DATABASE_URL sets the organization too (D44). Run as the restricted role (PGlite
    has one user, so the role is set in the same message): before, this path skipped the setting and
    row-level security then showed nothing."""
    monkeypatch.setattr(rag, "RAG_DATABASE_URL", "")
    monkeypatch.setattr(rag, "DATABASE_URL", pg_url)
    monkeypatch.setattr(rag, "RETRIEVAL_SQL", "SET LOCAL ROLE infrasentinel_app; " + rag.RETRIEVAL_SQL)
    try:
        org, other = _seed(pg_url, 3, 7), _seed(pg_url, 2, 8)
        rows = rag.retrieve_incidents(org, [1.0] + [0.0] * 383, as_of=AS_OF)
        assert rows and {r[0] for r in rows} <= {f"{org}-inc-{i}" for i in range(3)}
        assert not any(r[0].startswith(other) for r in rows)
    finally:
        db.close_all()


def test_a_returned_connection_has_no_organization_set_after_a_read(pooled):
    org = _seed(pooled, 3, 5)
    assert rag.retrieve_incidents(org, [1.0] + [0.0] * 383, as_of=AS_OF)
    assert _org_setting_on_a_pooled_connection(pooled) in (None, "")


def test_a_returned_connection_has_no_organization_set_after_a_write(pooled):
    org = _seed(pooled, 1, 6)
    with rag.org_transaction(org) as conn, conn.cursor() as cur:
        cur.execute("SELECT current_setting('app.current_org_id', true)")
        assert cur.fetchone()[0] == org  # set inside the transaction
    assert _org_setting_on_a_pooled_connection(pooled) in (None, "")


def test_a_returned_connection_has_no_organization_set_after_a_failed_query(pooled):
    with pytest.raises(psycopg2.Error):
        db.fetch_all(pooled, "org-x", "SELECT * FROM no_such_table", {})
    with pytest.raises(RuntimeError), rag.org_transaction("org-y"):
        raise RuntimeError("a write that fails half way")
    assert _org_setting_on_a_pooled_connection(pooled) in (None, "")

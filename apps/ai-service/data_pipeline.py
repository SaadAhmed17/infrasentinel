"""
Reads metric rows from Postgres for training and live scoring.

Changes in this version:
- The .env file is loaded by absolute path (the old bare load_dotenv() depended
  on the folder the process was started from).
- load_recent_metrics() fetches only the newest N rows. Scoring used to load a
  server's entire history (35,000+ rows) to use 20 of them on every call.
- Rows are read with a cursor, which removes the pandas "SQLAlchemy" warning.
"""

import os

import pandas as pd
import psycopg2
from dotenv import load_dotenv

from assistant import db
from lstm_config import BASE_DIR, FEATURE_COLUMNS

load_dotenv(dotenv_path=os.path.join(BASE_DIR, ".env"))

_COLUMNS_SQL = ", ".join(f'"{c}"' for c in FEATURE_COLUMNS)

# Live scoring reads one organization's metrics (D33). It runs through the scoped helper as the
# restricted role: app.current_org_id is set for this one query, the statement is read-only, and
# every value is a parameter. The query also checks the server's organization itself, so a wrong
# organization gets no rows even where row-level security does not apply.
RECENT_METRICS_SQL = f"""SET LOCAL transaction_read_only = on;
    SELECT * FROM (
        SELECT {_COLUMNS_SQL}, "timestamp"
        FROM "Metric"
        WHERE "serverId" = %(server_id)s
          AND EXISTS (SELECT 1 FROM "Server" s
                      WHERE s.id = "Metric"."serverId" AND s."organizationId" = %(organization_id)s)
        ORDER BY "timestamp" DESC
        LIMIT %(limit)s
    ) recent
    ORDER BY "timestamp" ASC
"""


def get_connection():
    return psycopg2.connect(os.getenv("DATABASE_URL"))


def _query_dataframe(sql: str, params: tuple) -> pd.DataFrame:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            columns = [d[0] for d in cur.description]
    finally:
        conn.close()
    return _to_frame(rows, columns)


def _to_frame(rows: list, columns: list[str]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=columns)
    # Postgres returns NUMERIC/None mixes as objects; force numeric dtypes.
    for col in FEATURE_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def load_metrics_for_server(server_id: str) -> pd.DataFrame:
    """Full history for one server, oldest first. Used for training only."""
    sql = f"""
        SELECT {_COLUMNS_SQL}, "timestamp"
        FROM "Metric"
        WHERE "serverId" = %s
        ORDER BY "timestamp" ASC
    """
    return _query_dataframe(sql, (server_id,))


def load_recent_metrics(server_id: str, limit: int) -> pd.DataFrame:
    """Only the newest `limit` rows, returned oldest first. Used for live scoring."""
    sql = f"""
        SELECT * FROM (
            SELECT {_COLUMNS_SQL}, "timestamp"
            FROM "Metric"
            WHERE "serverId" = %s
            ORDER BY "timestamp" DESC
            LIMIT %s
        ) recent
        ORDER BY "timestamp" ASC
    """
    return _query_dataframe(sql, (server_id, limit))


def load_recent_metrics_for_org(organization_id: str, server_id: str, limit: int,
                                url: str | None = None) -> pd.DataFrame:
    """The newest `limit` rows of one organization's server, oldest first. Used for live scoring.

    Refuses to run without an organization: there is no unscoped fallback."""
    if not organization_id:
        raise ValueError("an organization is required to read a server's metrics")
    rows = db.fetch_all(url or os.getenv("DATABASE_URL"), organization_id, RECENT_METRICS_SQL,
                        {"server_id": server_id, "organization_id": organization_id, "limit": limit},
                        scoped=True)
    return _to_frame(rows, [*FEATURE_COLUMNS, "timestamp"])


def list_server_ids() -> list[str]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT DISTINCT "serverId" FROM "Metric"')
            return [r[0] for r in cur.fetchall()]
    finally:
        conn.close()


def load_all_servers() -> dict:
    """Kept for backward compatibility with existing scripts."""
    return {sid: load_metrics_for_server(sid) for sid in list_server_ids()}


if __name__ == "__main__":
    for sid in list_server_ids():
        df = load_metrics_for_server(sid)
        print(f"\nServer {sid}: {len(df)} rows")
        print(df[FEATURE_COLUMNS].isnull().sum().to_string())

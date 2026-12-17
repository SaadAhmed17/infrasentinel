"""Live LSTM scoring reads one organization's metrics (D33), on the disposable PGlite (or CI) database.

The API sends the organization from the server record it loaded. data_pipeline reads Metric through
the scoped helper (assistant/db.fetch_all) with that organization set, read-only, values as
parameters only, and checks the server's organization in the query as well.

PGlite accepts only its one user, so these tests put `SET LOCAL ROLE infrasentinel_app` in front of
the same statement: the real helper, the real SQL and the real row-level security policy of the
migrations then run as the restricted role.
"""

import uuid
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import psycopg2
import pytest
from fastapi.testclient import TestClient

import data_pipeline
import inference
import lstm_config as C
import main
import preprocess as P
import train as T
from assistant import db

TOKEN = "test-service-token"
AS_RESTRICTED_ROLE = "SET LOCAL ROLE infrasentinel_app; " + data_pipeline.RECENT_METRICS_SQL


def _readings(n: int, end: datetime, seed: int) -> pd.DataFrame:
    """Normal agent data: one row every 10 s, the last one at `end` (naive UTC, as stored)."""
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "cpuUsage": rng.uniform(0, 30, n),
        "memUsage": rng.uniform(40, 60, n),
        "diskUsage": np.full(n, 52.0),
        "networkIn": rng.exponential(100, n),
        "networkOut": rng.exponential(80, n),
        "diskReadRate": rng.exponential(1000, n),
        "diskWriteRate": rng.exponential(5000, n),
        "processCount": rng.integers(290, 310, n).astype(float),
        "loadAverage": rng.uniform(0, 1, n),
        "timestamp": [end - timedelta(seconds=10 * (n - 1 - i)) for i in range(n)],
    })


@pytest.fixture(scope="module")
def world(pg_url, tmp_path_factory):
    """Organization A with a trained, reporting server; organization B with a server of its own."""
    a, b = f"orgA-{uuid.uuid4().hex[:6]}", f"orgB-{uuid.uuid4().hex[:6]}"
    server_a, server_b = f"{a}-s1", f"{b}-s1"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    conn = psycopg2.connect(pg_url)
    with conn, conn.cursor() as cur:
        for org, sid in ((a, server_a), (b, server_b)):
            cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', (org, org))
            cur.execute('INSERT INTO "Server" (id, name, "apiKey", "organizationId", status) '
                        "VALUES (%s, %s, %s, %s, 'ONLINE')", (sid, "InfraServer01", f"isk_{uuid.uuid4().hex}", org))
        for sid, seed in ((server_a, 7), (server_b, 8)):
            for row in _readings(60, now - timedelta(seconds=5), seed).itertuples(index=False):
                values = row._asdict()
                cols = ", ".join(f'"{k}"' for k in values)
                cur.execute(f'INSERT INTO "Metric" (id, "serverId", {cols}) VALUES (%s, %s{", %s" * len(values)})',
                            (str(uuid.uuid4()), sid, *values.values()))
    conn.close()

    artifacts = str(tmp_path_factory.mktemp("artifacts"))
    P.run_all([server_a], lambda _: _readings(5000, datetime(2026, 12, 1, tzinfo=timezone.utc).replace(tzinfo=None), 0), artifacts_dir=artifacts)
    T.train_one_server(server_a, artifacts_dir=artifacts, epochs=2)
    yield {"url": pg_url, "a": a, "b": b, "server_a": server_a, "server_b": server_b, "artifacts": artifacts}
    db.close_all()


@pytest.fixture
def as_restricted_role(monkeypatch):
    monkeypatch.setattr(data_pipeline, "RECENT_METRICS_SQL", AS_RESTRICTED_ROLE)


@pytest.fixture
def client(world, as_restricted_role, monkeypatch):
    monkeypatch.setattr(C, "ARTIFACTS_DIR", world["artifacts"])  # read by inference at call time
    monkeypatch.setattr(inference, "_model_cache", {})
    monkeypatch.setenv("AI_SERVICE_SHARED_SECRET", TOKEN)
    monkeypatch.setenv("DATABASE_URL", world["url"])  # the local PGlite database
    return TestClient(main.app, headers={"x-internal-secret": TOKEN})


# --- unit: no organization, no read -----------------------------------------------------------

@pytest.mark.parametrize("org", [None, ""])
def test_a_missing_organization_is_refused_before_any_query(monkeypatch, org):
    def no_query(*_args, **_kwargs):
        raise AssertionError("no query may run without an organization")

    monkeypatch.setattr(db, "fetch_all", no_query)
    with pytest.raises(ValueError, match="organization is required"):
        data_pipeline.load_recent_metrics_for_org(org, "s1", 60)


def test_the_read_is_scoped_read_only_and_uses_parameters(monkeypatch):
    seen = {}

    def record(url, organization_id, sql, params, scoped=True):
        seen.update(url=url, org=organization_id, sql=sql, params=params, scoped=scoped)
        return []

    monkeypatch.setattr(db, "fetch_all", record)
    data_pipeline.load_recent_metrics_for_org("org-A", "s1", 60, url="postgresql://local")

    assert seen["scoped"] is True and seen["org"] == "org-A"
    assert seen["sql"].startswith("SET LOCAL transaction_read_only = on;")
    assert seen["params"] == {"server_id": "s1", "organization_id": "org-A", "limit": 60}
    assert "s1" not in seen["sql"] and "org-A" not in seen["sql"]  # values only as parameters


# --- PGlite: the real helper, SQL and row-level security as the restricted role -----------------

def test_the_right_organization_gets_the_score(client, world):
    response = client.get(f"/anomaly-score/{world['server_a']}", params={"organizationId": world["a"]})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and "isAnomaly" in body and "error" not in body


def test_the_wrong_organization_gets_no_data(client, world):
    response = client.get(f"/anomaly-score/{world['server_a']}", params={"organizationId": world["b"]})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "insufficient_data" and "isAnomaly" not in body  # the API raises no alert


@pytest.mark.parametrize("query", ["", "?organizationId="], ids=["absent", "empty"])
def test_a_missing_organization_is_refused_by_the_endpoint(client, world, monkeypatch, query):
    monkeypatch.setattr(main, "load_recent_metrics_for_org",
                        lambda *_a: pytest.fail("no metrics may be read without an organization"))

    response = client.get(f"/anomaly-score/{world['server_a']}{query}")

    assert response.status_code == 400
    assert "organizationId is required" in response.json()["detail"]


def test_the_loader_returns_only_the_organizations_rows(world, as_restricted_role):
    own = data_pipeline.load_recent_metrics_for_org(world["a"], world["server_a"], 60, url=world["url"])
    other = data_pipeline.load_recent_metrics_for_org(world["b"], world["server_a"], 60, url=world["url"])

    assert len(own) == 60 and list(own.columns) == [*C.FEATURE_COLUMNS, "timestamp"]
    assert own["timestamp"].is_monotonic_increasing  # oldest first, as scoring expects
    assert len(other) == 0


def test_row_level_security_alone_hides_another_organizations_metrics(world):
    """The organization setting is B while the query asks for A's server: the policy returns nothing."""
    rows = db.fetch_all(world["url"], world["b"], AS_RESTRICTED_ROLE,
                        {"server_id": world["server_a"], "organization_id": world["a"], "limit": 60})
    assert rows == []
    own = db.fetch_all(world["url"], world["a"], AS_RESTRICTED_ROLE,
                       {"server_id": world["server_a"], "organization_id": world["a"], "limit": 60})
    assert len(own) == 60  # positive control


def test_a_hostile_server_id_is_only_a_value(world, as_restricted_role):
    hostile = f"{world['server_a']}' OR '1'='1"
    assert len(data_pipeline.load_recent_metrics_for_org(world["a"], hostile, 60, url=world["url"])) == 0
    assert len(data_pipeline.load_recent_metrics_for_org(world["a"], world["server_a"], 60, url=world["url"])) == 60

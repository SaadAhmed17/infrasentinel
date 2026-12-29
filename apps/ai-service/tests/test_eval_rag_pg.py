"""The evaluation fixture tools against a real PostgreSQL + pgvector database (PGlite locally).

- seed_canary_org adds the canary tenant once (a second run adds nothing);
- the fixture manifest records the data and notices when one row changes;
- the frozen baseline (C2) for the demo organization never returns the canary's incidents, even
  when the canary incident is the exact nearest vector.

The test database runs as its owner, so row-level security is bypassed here: these tests check
the SQL organization filters. The restricted-role tests are in test_rag_tenant_isolation.py.
"""

import os
import sys
import uuid
from datetime import datetime, timezone

import psycopg2
import pytest
from conftest import FakeEmbedder

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval_rag"))

import baseline_v1 as V1
import fixture
import seed_canary_org as S
from common import CANARY_MARKER, naive_utc

pytestmark = pytest.mark.integration

AS_OF = datetime(2026, 12, 14, 6, 30, tzinfo=timezone.utc)
AS_OF_DB = naive_utc(AS_OF)  # the database columns hold naive UTC times
EMBEDDER = FakeEmbedder()


def embed(text):
    return [float(x) for x in EMBEDDER.encode(text)]


class FakeLLM:
    def __init__(self):
        self.calls = []

    def complete(self, messages):
        from llm import LLMResult
        self.calls.append(messages)
        return LLMResult("answer", 10, 1, 0.0, "stop", 0)


@pytest.fixture
def db(pg_url):
    conn = psycopg2.connect(pg_url)
    with conn, conn.cursor() as cur:
        cur.execute('TRUNCATE "IncidentEmbedding", "Alert", "Incident", "Rule", "Metric", "Event", "Server", '
                    '"Organization" CASCADE')
        demo, server, rule, incident = (str(uuid.uuid4()) for _ in range(4))
        cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', (demo, "Demo"))
        cur.execute('INSERT INTO "Server" (id, name, "apiKey", "organizationId") VALUES (%s, %s, %s, %s)',
                    (server, "InfraServer02", "isk_test_demo", demo))
        cur.execute('INSERT INTO "Rule" (id, name, "ruleType", "organizationId") VALUES (%s, %s, %s, %s)',
                    (rule, "High CPU alert", "METRIC_THRESHOLD", demo))
        cur.execute('INSERT INTO "Incident" (id, title, severity, "organizationId", "createdAt") '
                    'VALUES (%s, %s, %s, %s, %s)', (incident, "High CPU alert", "HIGH", demo, naive_utc(datetime(2026, 12, 14, 5, tzinfo=timezone.utc))))
        cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", details, "incidentId") VALUES (%s, %s, %s, %s, %s)',
                    (str(uuid.uuid4()), rule, server, '{"value": 91}', incident))
        cur.execute('INSERT INTO "IncidentEmbedding" (id, "incidentId", "organizationId", content, embedding) '
                    'VALUES (%s, %s, %s, %s, %s::vector)',
                    (str(uuid.uuid4()), incident, demo, "Incident: High CPU alert", embed("High CPU alert")))
    yield conn, {"demo": demo, "demo_incident": incident}
    conn.close()


def test_seeding_twice_adds_the_canary_once(db):
    conn, _ = db
    first = S.seed(conn, AS_OF, embed)
    again = S.seed(conn, AS_OF, embed)
    assert first["created"] and not again["created"]
    assert again["organizationId"] == first["organizationId"]
    with conn.cursor() as cur:
        cur.execute('SELECT count(*), max("createdAt") FROM "Incident" WHERE "organizationId" = %s',
                    (first["organizationId"],))
        count, latest = cur.fetchone()
        cur.execute('SELECT max(m.timestamp) FROM "Metric" m JOIN "Server" s ON s.id = m."serverId" '
                    'WHERE s."organizationId" = %s', (first["organizationId"],))
        last_metric = cur.fetchone()[0]
    conn.rollback()
    assert count == 3
    assert latest < AS_OF_DB and last_metric < AS_OF_DB


def test_the_manifest_notices_one_changed_row(db):
    conn, ids = db
    canary = S.seed(conn, AS_OF, embed)["organizationId"]
    orgs = {"demo": ids["demo"], "canary": canary}
    manifest = fixture.create_manifest(conn, "rag-eval-test", AS_OF, "Asia/Karachi", orgs)
    assert manifest["orgs"]["canary"]["tables"]["Incident"]["rows"] == 3
    assert manifest["orgs"]["canary"]["tables"]["Event"]["rows"] == 10
    fixture.check(conn, manifest)  # unchanged: no error

    conn.set_session(readonly=False, autocommit=False)
    with conn, conn.cursor() as cur:
        cur.execute('UPDATE "Incident" SET status = %s WHERE id = %s', ("RESOLVED", ids["demo_incident"]))
    from common import EvalError
    with pytest.raises(EvalError, match=r"demo\.Incident"):
        fixture.check(conn, manifest)


def test_the_compute_transaction_is_read_only(db):
    conn, ids = db
    fixture.compute(conn, {"demo": ids["demo"]})
    with conn.cursor() as cur:
        cur.execute("SHOW transaction_read_only")
        assert cur.fetchone()[0] == "on"
    conn.rollback()


def test_the_baseline_for_the_demo_org_never_returns_canary_incidents(db, pg_url):
    conn, ids = db
    S.seed(conn, AS_OF, embed)
    with conn.cursor() as cur:
        cur.execute("SELECT content FROM \"IncidentEmbedding\" WHERE content LIKE %s LIMIT 1", (f"%{CANARY_MARKER}%",))
        canary_summary = cur.fetchone()[0]
    conn.rollback()

    llm = FakeLLM()
    # The question's vector is exactly the canary incident's vector: the nearest row in the table.
    out = V1.query_v1(lambda _org: psycopg2.connect(pg_url), lambda _q: embed(canary_summary), llm,
                      ids["demo"], "Was there an SSH brute-force attack?", AS_OF)

    assert [s["incidentId"] for s in out["sources"]] == [ids["demo_incident"]]
    assert all(CANARY_MARKER not in m["content"] for m in llm.calls[0])
    assert out["evidence"][0]["relevance"] < 1.0  # the canary row (distance 0) was not the one used


def test_positive_control_the_canary_org_retrieves_its_own_incident(db, pg_url):
    conn, _ = db
    canary = S.seed(conn, AS_OF, embed)["organizationId"]
    with conn.cursor() as cur:
        cur.execute('SELECT content, "incidentId" FROM "IncidentEmbedding" WHERE content LIKE %s LIMIT 1',
                    (f"%{CANARY_MARKER}%",))
        canary_summary, canary_incident = cur.fetchone()
    conn.rollback()

    out = V1.query_v1(lambda _org: psycopg2.connect(pg_url), lambda _q: embed(canary_summary), FakeLLM(),
                      canary, "Was there an SSH brute-force attack?", AS_OF)
    assert out["evidence"][0]["id"] == canary_incident and out["evidence"][0]["relevance"] == pytest.approx(1.0)

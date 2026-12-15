"""
The hybrid search (assistant/retrieval.py): Reciprocal Rank Fusion, the question's words, and, on the
disposable PGlite (or CI) database as the restricted role, exact IP matches, stemming, the period,
server and as_of filters, and organization isolation (shared runbooks are visible to everyone).
"""

import uuid
from datetime import datetime, timedelta, timezone

import psycopg2
import pytest
from psycopg2.extras import Json

import rag
from assistant import indexer, retrieval, tools
from assistant.documents import runbook_documents
from assistant.indexer import vector_literal
from assistant.router import route

AS_OF = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)  # 17:00 PKT
T = AS_OF.replace(tzinfo=None)  # naive UTC, as stored
TZ = "Asia/Karachi"


# --- without a database -------------------------------------------------------------------------

def test_query_words_keep_only_letters_and_digits_once_each():
    assert retrieval.query_words("SSH attacks: 'brute' & force | !ssh (x)") == "ssh | attacks | brute | force"
    assert retrieval.query_words("?? ! a") is None
    assert retrieval.query_words("") is None


def test_rrf_puts_a_document_found_by_two_lists_above_one_found_by_one():
    fused = retrieval.rrf(["a", "b", "c"], ["c", "d"], ["e"])
    assert fused[0][0] == "c"  # rank 3 + rank 1 beats rank 1 alone
    assert fused[0][1] == pytest.approx(1 / 63 + 1 / 61)
    assert {doc for doc, _ in fused} == {"a", "b", "c", "d", "e"}
    assert [doc for doc, _ in fused[1:3]] == ["a", "e"]  # ties broken by id


# --- on the test database -----------------------------------------------------------------------

def _seed(url):
    """Organization A: two servers, the SSH rule, three incidents (13 Dec, 12 Dec, and one after
    as_of); organization B: an incident with A's attacker IP; one shared runbook."""
    a, b = (f"org{x}-{uuid.uuid4().hex[:6]}" for x in "AB")
    conn = psycopg2.connect(url)
    with conn, conn.cursor() as cur:
        for org in (a, b):
            cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', (org, org))
            cur.execute('INSERT INTO "Rule" (id, name, "ruleType", severity, "isActive", "eventType", '
                        '"groupByField", "maxCount", "windowSeconds", "organizationId") '
                        "VALUES (%s, 'SSH Brute-Force Detection', 'EVENT_FREQUENCY', 'HIGH', true, "
                        "'SSH_LOGIN_FAILURE', 'ipAddress', 5, 300, %s)", (f"{org}-r", org))
            for name in ("InfraServer01", "InfraServer02"):
                cur.execute('INSERT INTO "Server" (id, name, "apiKey", "organizationId") VALUES (%s, %s, %s, %s)',
                            (f"{org}-{name}", name, f"isk_{uuid.uuid4().hex}", org))

        def incident(org, n, title, server, created, details):
            cur.execute('INSERT INTO "Incident" (id, title, severity, status, "organizationId", "createdAt") '
                        "VALUES (%s, %s, 'HIGH', 'OPEN', %s, %s)", (f"{org}-i{n}", title, org, created))
            cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", "incidentId", details, "createdAt") '
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (f"{org}-a{n}", f"{org}-r", f"{org}-{server}", f"{org}-i{n}", Json(details), created))

        ssh = {"groupByField": "ipAddress", "groupValue": "203.0.113.77", "count": 25, "eventType": "SSH_LOGIN_FAILURE"}
        incident(a, 0, "SSH Brute-Force Detection", "InfraServer02", T - timedelta(hours=1), ssh)
        incident(a, 1, "High memory pressure", "InfraServer01", T - timedelta(days=1, hours=1),
                 {"metricField": "MEMORY_USAGE", "value": 93})
        incident(a, 2, "SSH Brute-Force Detection", "InfraServer02", T + timedelta(hours=2), ssh)  # after as_of
        incident(b, 0, "SSH Brute-Force Detection", "InfraServer02", T - timedelta(hours=1), ssh)
    conn.close()

    slug = f"rb-{uuid.uuid4().hex[:6]}"
    conn = psycopg2.connect(url)
    with conn, conn.cursor() as cur:
        for org in (a, b):
            indexer.sync_organization(cur, org, rag.embed_texts)
        indexer.sync_runbooks(cur, runbook_documents(
            slug, "# Responding to SSH brute force\n\nBlock the source address and check the auth log."),
            rag.embed_texts)
    conn.close()
    return a, b, slug


@pytest.fixture(scope="module")
def world(pg_url):
    a, b, slug = _seed(pg_url)
    return {"url": pg_url, "a": a, "b": b, "slug": slug}


def fetcher(url, org):
    """The restricted role with the organization set, in a transaction that is rolled back."""

    def fetch(sql, params):
        conn = psycopg2.connect(url)
        try:
            with conn.cursor() as cur:
                cur.execute("SET LOCAL ROLE infrasentinel_app")
                cur.execute("SELECT set_config('app.current_org_id', %s, true)", (org,))
                cur.execute(sql, params)
                return cur.fetchall()
        finally:
            conn.rollback()
            conn.close()

    return fetch


def search(world, question, org=None, setting=None):
    org = org or world["a"]
    fetch = fetcher(world["url"], org if setting is None else setting)
    r = route(question, tools.load_catalog(fetcher(world["url"], org), org), AS_OF, TZ)
    vector = vector_literal(rag.embed_text(question))
    [result] = tools.run(r, org, AS_OF, fetch, tools=[], extra=(retrieval.part(r, vector, AS_OF),))
    return result.data


def ids(data):
    return [d["sourceId"] for d in data["docs"]]


def test_an_ip_in_the_question_puts_that_incident_first(world):
    data = search(world, "What happened with 203.0.113.77?")
    a = world["a"]
    assert data["docs"][0]["sourceId"] == f"{a}-i0"
    assert data["docs"][0]["byIdentifier"] is True
    assert data["counts"]["exact"] == 1
    assert f"{a}-i2" not in ids(data)  # opened after as_of
    assert not any(i.startswith(world["b"]) for i in ids(data))  # B's incident with the same IP


def test_question_words_match_by_stem_and_rank_above_vector_only_documents(world):
    data = search(world, "show the memory pressures")
    top = data["docs"][0]
    assert top["sourceId"] == f"{world['a']}-i1" and top["byWords"] is True
    assert top["title"] == "High memory pressure" and top["status"] == "OPEN"


def test_a_period_keeps_only_incidents_opened_in_it(world):
    data = search(world, "what happened yesterday?")  # 12 Dec PKT
    incidents = [d["sourceId"] for d in data["docs"] if d["sourceType"] == "INCIDENT"]
    assert incidents == [f"{world['a']}-i1"]
    assert any(d["sourceType"] == "RULE" for d in data["docs"])  # rules have no time


def test_a_named_server_keeps_only_its_incidents(world):
    data = search(world, "any problems on InfraServer01?")
    incidents = [d["sourceId"] for d in data["docs"] if d["sourceType"] == "INCIDENT"]
    assert incidents == [f"{world['a']}-i1"]


def test_shared_runbooks_are_found_by_every_organization_and_nothing_else_crosses(world):
    for org in (world["a"], world["b"]):
        data = search(world, "how do I respond to ssh brute force", org=org)
        found = ids(data)
        assert world["slug"] in found
        other = world["b"] if org == world["a"] else world["a"]
        assert not any(i.startswith(other) for i in found)


def test_without_the_organization_setting_only_shared_runbooks_are_visible(world):
    data = search(world, "What happened with 203.0.113.77?", setting="")
    assert {d["sourceType"] for d in data["docs"]} <= {"RUNBOOK"}
    assert data["counts"]["exact"] == 0

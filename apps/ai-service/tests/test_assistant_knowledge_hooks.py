"""
The knowledge store next to the live assistant (rag.py, KNOWLEDGE_STORE): off by default; when on,
indexing an incident or reindexing an organization also syncs "KnowledgeDocument", in its own
transaction after "IncidentEmbedding", and a failure there never changes the incident index or the
answers, which still come from "IncidentEmbedding".
"""

import json
import logging
import uuid
from datetime import datetime, timedelta
from unittest import mock

import psycopg2
import pytest
from psycopg2.extras import Json

import rag
from assistant import db, indexer

T0 = datetime.fromisoformat("2026-12-13T11:00:00")  # naive UTC, as stored


@pytest.fixture
def pooled(pg_url, monkeypatch):
    monkeypatch.setattr(rag, "RAG_DATABASE_URL", pg_url)
    yield pg_url
    db.close_all()


def _seed(url):
    org = f"org-{uuid.uuid4().hex[:8]}"
    conn = psycopg2.connect(url)
    with conn, conn.cursor() as cur:
        cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', (org, org))
        cur.execute('INSERT INTO "Server" (id, name, "apiKey", "organizationId") VALUES (%s, %s, %s, %s)',
                    (f"{org}-s", "InfraServer01", f"isk_{uuid.uuid4().hex}", org))
        cur.execute('INSERT INTO "Rule" (id, name, "ruleType", severity, "isActive", "metricField", operator, '
                    'threshold, "organizationId") VALUES (%s, %s, %s, %s, true, %s, %s, 80, %s)',
                    (f"{org}-r", "High CPU", "METRIC_THRESHOLD", "HIGH", "CPU_USAGE", "GREATER_THAN", org))
        for n in range(2):
            cur.execute('INSERT INTO "Incident" (id, title, severity, status, "organizationId", "createdAt") '
                        "VALUES (%s, %s, 'HIGH', 'OPEN', %s, %s)",
                        (f"{org}-i{n}", f"High CPU {n}", org, T0 + timedelta(hours=n)))
            cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", "incidentId", details, "createdAt") '
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (f"{org}-a{n}", f"{org}-r", f"{org}-s", f"{org}-i{n}",
                         Json({"value": 97.5, "metricField": "CPU_USAGE", "threshold": 80}), T0))
    conn.close()
    return org


def _rows(url, sql, org):
    conn = psycopg2.connect(url)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, (org,))
            return cur.fetchall()
    finally:
        conn.close()


def _incident_index(url, org):
    return _rows(url, 'SELECT "incidentId", content, embedding::text FROM "IncidentEmbedding" '
                      'WHERE "organizationId" = %s ORDER BY 1', org)


def _knowledge(url, org):
    return _rows(url, 'SELECT "sourceType", "sourceId" FROM "KnowledgeDocument" WHERE "organizationId" = %s '
                      "ORDER BY 1, 2", org)


def test_when_switched_off_the_knowledge_store_is_not_touched(monkeypatch):
    monkeypatch.setattr(rag, "KNOWLEDGE_STORE", False)
    with mock.patch.object(indexer, "sync_organization") as sync:
        assert rag.sync_knowledge("org-1", "organization", sync) is None
    sync.assert_not_called()


def test_off_the_incident_index_and_its_responses_are_unchanged(pooled, monkeypatch):
    monkeypatch.setattr(rag, "KNOWLEDGE_STORE", False)
    org = _seed(pooled)
    assert rag.reindex_organization(org) == {"indexed": 2}
    assert rag.index_single_incident(f"{org}-i0", org) == {"indexed": True, "incidentId": f"{org}-i0"}
    assert _knowledge(pooled, org) == []


def test_on_both_stores_are_written_and_the_incident_index_is_identical(pooled, monkeypatch):
    org_off, org_on = _seed(pooled), _seed(pooled)
    monkeypatch.setattr(rag, "KNOWLEDGE_STORE", False)
    rag.reindex_organization(org_off)
    monkeypatch.setattr(rag, "KNOWLEDGE_STORE", True)
    assert rag.reindex_organization(org_on) == {
        "indexed": 2, "knowledge": {"embedded": 3, "unchanged": 0, "deleted": 0}}
    assert rag.reindex_organization(org_on)["knowledge"] == {"embedded": 0, "unchanged": 3, "deleted": 0}

    # The same incidents give the same "IncidentEmbedding" rows with the store on or off.
    strip = lambda rows, org: [(i.replace(org, ""), c, e) for i, c, e in rows]
    assert strip(_incident_index(pooled, org_on), org_on) == strip(_incident_index(pooled, org_off), org_off)
    assert _knowledge(pooled, org_on) == [("INCIDENT", f"{org_on}-i0"), ("INCIDENT", f"{org_on}-i1"),
                                          ("RULE", f"{org_on}-r")]

    result = rag.index_single_incident(f"{org_on}-i0", org_on)
    assert result == {"indexed": True, "incidentId": f"{org_on}-i0",
                      "knowledge": {"embedded": 0, "unchanged": 1, "deleted": 0}}


def test_answers_still_come_only_from_the_incident_index(pooled, monkeypatch, fake_llm):
    org = _seed(pooled)
    monkeypatch.setattr(rag, "KNOWLEDGE_STORE", False)
    rag.reindex_organization(org)
    vector = rag.embed_text("high cpu on InfraServer01")
    before = rag.retrieve_incidents(org, vector, as_of=T0 + timedelta(hours=3))
    monkeypatch.setattr(rag, "KNOWLEDGE_STORE", True)
    rag.reindex_organization(org)
    assert rag.retrieve_incidents(org, vector, as_of=T0 + timedelta(hours=3)) == before
    assert [s["incidentId"] for s in rag.query_incidents(org, "high cpu?")["sources"]] == \
        [r[0] for r in rag.retrieve_incidents(org, rag.embed_text("high cpu?"))]


def test_a_failed_knowledge_sync_is_logged_without_data_and_the_incident_index_still_works(
        pooled, monkeypatch, caplog):
    monkeypatch.setattr(rag, "KNOWLEDGE_STORE", True)
    org = _seed(pooled)
    secret_row = psycopg2.errors.CheckViolation("Failing row contains (S3cretPass, saad@example.com)")
    with mock.patch.object(indexer, "sync_organization", side_effect=secret_row), \
            caplog.at_level(logging.WARNING, logger="infrasentinel.assistant"):
        assert rag.reindex_organization(org) == {"indexed": 2, "knowledge": {"error": "CheckViolation"}}
    assert [r[0] for r in _incident_index(pooled, org)] == [f"{org}-i0", f"{org}-i1"]
    assert _knowledge(pooled, org) == []  # its own transaction was rolled back
    logged = [json.loads(r.getMessage()) for r in caplog.records if "knowledge_sync" in r.getMessage()]
    assert logged and logged[0]["ok"] is False and logged[0]["error"] == "CheckViolation"
    assert "S3cretPass" not in caplog.text and "saad@" not in caplog.text and org not in caplog.text

"""
The knowledge indexer (assistant/indexer.py) on the disposable PGlite (or CI) database: a second
sync embeds nothing, a change re-embeds exactly that document, orphans are deleted, each sync
touches only its own scope, and what is stored is redacted and searchable. It also runs as the
restricted role inside an organization's transaction, as the service will.
"""

import os
import random
import re
import uuid
from datetime import datetime, timedelta

import psycopg2
import pytest
from psycopg2.extras import Json

import rag
from assistant import indexer
from assistant.documents import runbook_documents

T0 = datetime.fromisoformat("2026-12-13T11:00:00")  # naive UTC, as stored


class CountingEmbed:
    """rag.embed_texts (the fake model in tests), counting how many texts were embedded."""

    def __init__(self):
        self.texts = []

    def __call__(self, texts):
        self.texts += texts
        return rag.embed_texts(texts)


def _seed(url):
    """One organization: a server, two live rules and a deleted one, three incidents with alerts."""
    org = f"org-{uuid.uuid4().hex[:8]}"
    conn = psycopg2.connect(url)
    with conn, conn.cursor() as cur:
        cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', (org, org))
        cur.execute('INSERT INTO "Server" (id, name, "apiKey", "organizationId") VALUES (%s, %s, %s, %s)',
                    (f"{org}-s", "InfraServer02", f"isk_{uuid.uuid4().hex}", org))
        cur.execute('INSERT INTO "Rule" (id, name, "ruleType", severity, "isActive", "eventType", "groupByField", '
                    '"maxCount", "windowSeconds", "organizationId") VALUES (%s, %s, %s, %s, true, %s, %s, 5, 300, %s)',
                    (f"{org}-r-ssh", "SSH Brute-Force Detection", "EVENT_FREQUENCY", "HIGH",
                     "SSH_LOGIN_FAILURE", "ipAddress", org))
        cur.execute('INSERT INTO "Rule" (id, name, "ruleType", severity, "isActive", "approvedUsernames", '
                    '"organizationId") VALUES (%s, %s, %s, %s, true, %s, %s)',
                    (f"{org}-r-sudo", "Unusual Sudo", "UNUSUAL_ACCESS", "MEDIUM", "saad", org))
        cur.execute('INSERT INTO "Rule" (id, name, "ruleType", severity, "isActive", "deletedAt", "organizationId") '
                    "VALUES (%s, 'Old rule', 'HEARTBEAT_MISSING', 'LOW', false, NOW(), %s)", (f"{org}-r-old", org))
        for n in range(3):
            cur.execute('INSERT INTO "Incident" (id, title, severity, status, "organizationId", "createdAt") '
                        "VALUES (%s, %s, 'HIGH', 'OPEN', %s, %s)",
                        (f"{org}-i{n}", f"SSH Brute-Force Detection {n}", org, T0 + timedelta(hours=n)))
            cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", "incidentId", details, "createdAt") '
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (f"{org}-a{n}", f"{org}-r-ssh", f"{org}-s", f"{org}-i{n}",
                         Json({"groupByField": "ipAddress", "groupValue": f"203.0.113.{n + 1}", "count": 25,
                               "eventType": "SSH_LOGIN_FAILURE"}), T0 + timedelta(hours=n)))
        # a secret typed on a server, and an email, in incident 0
        cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", "incidentId", details, "createdAt") '
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (f"{org}-a-sudo", f"{org}-r-sudo", f"{org}-s", f"{org}-i0",
                     Json({"username": "hashim", "command": "mysql -uroot -pS3cretPass",
                           "email": "saad@example.com"}), T0 + timedelta(minutes=5)))
    conn.close()
    return org


def _stored(url, where="", params=()):
    conn = psycopg2.connect(url)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT "organizationId", "sourceType", "sourceId", "chunkIndex", title, content, '
                        'identifiers, "serverIds", "ruleTypes", status, tsv::text, "embeddingModel", "docVersion" '
                        f'FROM "KnowledgeDocument" {where} ORDER BY "sourceType", "sourceId", "chunkIndex"', params)
            return cur.fetchall()
    finally:
        conn.close()


def _owner_sync(url, run):
    conn = psycopg2.connect(url)
    try:
        with conn, conn.cursor() as cur:
            return run(cur)
    finally:
        conn.close()


def test_a_second_sync_embeds_nothing_and_a_change_re_embeds_only_that_document(pg_url):
    org = _seed(pg_url)
    embed = CountingEmbed()
    sync = lambda: _owner_sync(pg_url, lambda cur: indexer.sync_organization(cur, org, embed))
    assert sync() == {"embedded": 5, "unchanged": 0, "deleted": 0}  # 3 incidents + 2 live rules
    assert sync() == {"embedded": 0, "unchanged": 5, "deleted": 0}
    assert len(embed.texts) == 5

    _owner_sync(pg_url, lambda cur: cur.execute(
        "UPDATE \"Incident\" SET status = 'RESOLVED', \"resolvedAt\" = %s WHERE id = %s", (T0, f"{org}-i1")))
    assert sync() == {"embedded": 1, "unchanged": 4, "deleted": 0}
    assert "status RESOLVED" in embed.texts[-1]


def test_deleted_sources_are_removed_and_only_the_synced_scope_is_touched(pg_url):
    org, other = _seed(pg_url), _seed(pg_url)
    embed = CountingEmbed()
    for o in (org, other):
        _owner_sync(pg_url, lambda cur, o=o: indexer.sync_organization(cur, o, embed))
    _owner_sync(pg_url, lambda cur: indexer.sync_runbooks(cur, runbook_documents(
        f"rb-{org}", "# Runbook\n\nIntro.\n\n## Step\n\nDo it."), embed))

    def remove_sources(cur):
        cur.execute('UPDATE "Rule" SET "deletedAt" = NOW() WHERE id = %s', (f"{org}-r-sudo",))
        cur.execute('DELETE FROM "Alert" WHERE "incidentId" = %s', (f"{org}-i2",))
        cur.execute('DELETE FROM "Incident" WHERE id = %s', (f"{org}-i2",))
    _owner_sync(pg_url, remove_sources)

    assert _owner_sync(pg_url, lambda cur: indexer.sync_organization(cur, org, embed)) == \
        {"embedded": 0, "unchanged": 3, "deleted": 2}
    kept = [(r[1], r[2]) for r in _stored(pg_url, 'WHERE "organizationId" = %s', (org,))]
    assert kept == [("INCIDENT", f"{org}-i0"), ("INCIDENT", f"{org}-i1"), ("RULE", f"{org}-r-ssh")]
    assert len(_stored(pg_url, 'WHERE "organizationId" = %s', (other,))) == 5  # the other organization
    assert len(_stored(pg_url, 'WHERE "sourceId" = %s', (f"rb-{org}",))) == 2  # the shared runbook


def test_one_incident_is_synced_alone_and_a_missing_one_loses_its_document(pg_url):
    org = _seed(pg_url)
    embed = CountingEmbed()
    sync_one = lambda incident: _owner_sync(
        pg_url, lambda cur: indexer.sync_incident(cur, org, incident, embed))
    assert sync_one(f"{org}-i0") == {"embedded": 1, "unchanged": 0, "deleted": 0}
    assert sync_one(f"{org}-i0") == {"embedded": 0, "unchanged": 1, "deleted": 0}
    assert sync_one("no-such-incident") == {"embedded": 0, "unchanged": 0, "deleted": 0}
    _owner_sync(pg_url, lambda cur: cur.execute(
        'UPDATE "Incident" SET "organizationId" = %s WHERE id = %s', (_seed(pg_url), f"{org}-i0")))
    assert sync_one(f"{org}-i0") == {"embedded": 0, "unchanged": 0, "deleted": 1}
    assert _stored(pg_url, 'WHERE "sourceId" = %s', (f"{org}-i0",)) == []


def test_what_is_stored_is_redacted_searchable_and_labelled(pg_url):
    org = _seed(pg_url)
    _owner_sync(pg_url, lambda cur: indexer.sync_organization(cur, org, CountingEmbed()))
    rows = _stored(pg_url, 'WHERE "organizationId" = %s', (org,))
    everything = repr(rows)
    assert "S3cretPass" not in everything and "saad@example.com" not in everything
    first = next(r for r in rows if r[2] == f"{org}-i0")
    _, kind, _, chunk, title, content, identifiers, server_ids, rule_types, status, tsv, model, version = first
    assert (kind, chunk, title, status, model, version) == (
        "INCIDENT", 0, "SSH Brute-Force Detection 0", "OPEN", "all-MiniLM-L6-v2", 1)
    assert "-p[REDACTED]" in content and "s***@example.com" in content
    assert identifiers == ["203.0.113.1", "hashim"] and server_ids == [f"{org}-s"]
    assert rule_types == ["EVENT_FREQUENCY", "UNUSUAL_ACCESS"]
    assert "'brute'" in tsv and "'attack'" not in tsv

    conn = psycopg2.connect(pg_url)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT "sourceId" FROM "KnowledgeDocument" WHERE "organizationId" = %s '
                        "AND tsv @@ plainto_tsquery('english', 'Brute force detections') ORDER BY 1", (org,))
            assert [r[0] for r in cur.fetchall()] == [f"{org}-i0", f"{org}-i1", f"{org}-i2", f"{org}-r-ssh"]
            cur.execute('SELECT "sourceId" FROM "KnowledgeDocument" WHERE "organizationId" = %s '
                        "AND identifiers && %s::text[]", (org, ["203.0.113.2"]))
            assert [r[0] for r in cur.fetchall()] == [f"{org}-i1"]
    finally:
        conn.close()


def test_the_indexer_runs_as_the_restricted_role_in_an_organization_transaction(pg_url):
    org = _seed(pg_url)

    def as_restricted(run, organization_id):
        conn = psycopg2.connect(pg_url)
        try:
            with conn, conn.cursor() as cur:
                cur.execute("SET LOCAL ROLE infrasentinel_app")
                cur.execute("SELECT set_config('app.current_org_id', %s, true)", (organization_id,))
                return run(cur)
        finally:
            conn.close()

    embed = CountingEmbed()
    assert as_restricted(lambda cur: indexer.sync_organization(cur, org, embed), org) == \
        {"embedded": 5, "unchanged": 0, "deleted": 0}
    # Another organization's transaction sees none of these incidents, so nothing is written.
    other = _seed(pg_url)
    assert as_restricted(lambda cur: indexer.sync_incident(cur, other, f"{org}-i0", embed), other) == \
        {"embedded": 0, "unchanged": 0, "deleted": 0}
    assert len(_stored(pg_url, 'WHERE "organizationId" = %s', (org,))) == 5
    # Shared runbooks cannot be written by the restricted role (last: the local server closes the
    # connection after a failed query).
    with pytest.raises(psycopg2.Error, match="row-level security"):
        as_restricted(lambda cur: indexer.sync_runbooks(cur, runbook_documents(
            f"rb-r-{org}", "# R\n\nIntro."), embed), org)


def test_vectors_are_sent_in_short_form_and_stored_exactly_as_before(pg_url, monkeypatch):
    """Both indexes send each vector as its shortest float32 text (about half the bytes of the
    float64 list psycopg2 would send), and the stored vector is identical to what the full
    float64 text gives: the column keeps float32 either way."""
    org = _seed(pg_url)
    rng = random.Random(7)
    sent = {}

    def embed(texts):
        vectors = [[rng.uniform(-0.2, 0.2) for _ in range(384)] for _ in texts]
        sent.update(zip(texts, vectors))
        return vectors

    def run_and_capture(run):
        conn = psycopg2.connect(pg_url)
        try:
            with conn, conn.cursor() as cur:
                run(cur)
                return cur.query.decode()
        finally:
            conn.close()

    knowledge_sql = run_and_capture(lambda cur: indexer.sync_organization(cur, org, embed))
    monkeypatch.setattr(rag, "embed_texts", embed)
    incident_sql = run_and_capture(lambda cur: rag._reindex_all(cur, org))
    for sql in (knowledge_sql, incident_sql):
        assert not re.search(r"ARRAY\[-?[0-9]", sql) and "::vector" in sql  # no float64 number list

    full = lambda v: "[" + ",".join(repr(x) for x in v) + "]"  # what was sent before
    conn = psycopg2.connect(pg_url)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT title, content, embedding::text FROM "KnowledgeDocument" WHERE "organizationId" = %s',
                        (org,))
            stored = cur.fetchall()
            assert len(stored) == 5
            for title, content, embedding in stored:
                cur.execute("SELECT %s::vector = %s::vector", (embedding, full(sent[f"{title}\n{content}"])))
                assert cur.fetchone()[0]
            cur.execute('SELECT content, embedding::text FROM "IncidentEmbedding" WHERE "organizationId" = %s', (org,))
            stored = cur.fetchall()
            assert len(stored) == 3
            for content, embedding in stored:
                cur.execute("SELECT %s::vector = %s::vector", (embedding, full(sent[content])))
                assert cur.fetchone()[0]
    finally:
        conn.close()
    one = next(iter(sent.values()))
    assert len(indexer.vector_literal(one)) < 0.65 * len(full(one))


def test_the_incident_index_skips_unchanged_incidents_and_keeps_their_rows_identical(pg_url, monkeypatch):
    """The old index ("IncidentEmbedding") re-embeds only incidents whose summary changed. The
    rows of the others stay byte-for-byte the same, so the evaluation fixture's fingerprint
    (eval_rag/fixture.py) does not change when a reindex finds nothing new."""
    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval_rag"))
    import fixture

    org = _seed(pg_url)
    original = rag.embed_texts
    embed = CountingEmbed()
    monkeypatch.setattr(rag, "embed_texts", lambda texts: embed.texts.extend(texts) or original(texts))
    reindex = lambda: _owner_sync(pg_url, lambda cur: rag._reindex_all(cur, org))

    def snapshot():
        def read(cur):
            cur.execute('SELECT id, "incidentId", "organizationId", content, embedding::text, "createdAt" '
                        'FROM "IncidentEmbedding" WHERE "organizationId" = %s ORDER BY "incidentId"', (org,))
            rows = cur.fetchall()
            return rows, fixture.digest_org(cur, org)
        return _owner_sync(pg_url, read)

    assert reindex() == 3 and len(embed.texts) == 3
    rows, digest = snapshot()
    assert len(rows) == 3

    assert reindex() == 3 and len(embed.texts) == 3  # nothing embedded the second time
    assert snapshot() == (rows, digest)

    _owner_sync(pg_url, lambda cur: cur.execute(
        "UPDATE \"Incident\" SET status = 'RESOLVED' WHERE id = %s", (f"{org}-i1",)))
    assert reindex() == 3 and len(embed.texts) == 4  # only the changed incident
    after, _ = snapshot()
    assert [r for r in after if r[1] != f"{org}-i1"] == [r for r in rows if r[1] != f"{org}-i1"]
    changed = next(r for r in after if r[1] == f"{org}-i1")
    assert "Status: RESOLVED" in changed[3] and changed[0] == next(r for r in rows if r[1] == f"{org}-i1")[0]


def test_only_shared_runbook_documents_can_be_synced_as_runbooks():
    from assistant.documents import Document
    with pytest.raises(ValueError):
        indexer.sync_runbooks(None, [Document("org-1", "INCIDENT", "i", "t", "c")], CountingEmbed())

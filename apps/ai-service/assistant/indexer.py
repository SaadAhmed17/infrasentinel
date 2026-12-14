"""Keeps "KnowledgeDocument" in step with the incidents, rules and runbooks (D37).

Each sync compares the documents built now (assistant/documents.py) with the stored hashes:
  - a new or changed document is embedded and upserted (one embedding batch, inserts in pages);
  - an unchanged one is left alone, so a second sync embeds nothing;
  - a stored document whose source is gone is deleted (orphans).
Only the scope being synced is compared and cleaned: one organization's incidents and rules, one
incident, or the shared runbooks. The caller opens the transaction: an organization's transaction
on the restricted role (row-level security applies), or the owner connection for shared runbooks.
`embed` turns a list of texts into vectors (rag.embed_texts in the service).
"""

from collections.abc import Callable

import numpy as np
from psycopg2.extras import execute_values

from assistant.documents import (
    DOC_VERSION,
    EMBEDDING_MODEL,
    INCIDENT,
    RULE,
    RUNBOOK,
    Document,
    incident_document,
    rule_document,
)

Embed = Callable[[list[str]], list[list[float]]]
UPSERT_PAGE = 100

# Incidents with their alerts (time order, then id, so a document is the same on every sync).
INCIDENTS_SQL = """
SELECT i.id, i."organizationId", i.title, i.severity, i.status, i."createdAt", i."resolvedAt",
       r.name, r."ruleType", a."serverId", s.name, a.details, a."createdAt"
FROM "Incident" i
LEFT JOIN ("Alert" a JOIN "Rule" r ON a."ruleId" = r.id) ON a."incidentId" = i.id
LEFT JOIN "Server" s ON a."serverId" = s.id
WHERE i."organizationId" = %(org)s AND (%(incident)s::text IS NULL OR i.id = %(incident)s)
ORDER BY i."createdAt", i.id, a."createdAt", a.id
"""

RULES_SQL = """
SELECT id, "organizationId", name, "ruleType"::text, "isActive", severity::text, "metricField"::text,
       operator::text, threshold, "durationSeconds", "eventType", "groupByField", "maxCount",
       "windowSeconds", "approvedUsernames", "businessHourStartUTC", "businessHourEndUTC"
FROM "Rule" WHERE "organizationId" = %(org)s AND "deletedAt" IS NULL ORDER BY id
"""
_RULE_COLUMNS = ("id", "organizationId", "name", "ruleType", "isActive", "severity", "metricField",
                 "operator", "threshold", "durationSeconds", "eventType", "groupByField", "maxCount",
                 "windowSeconds", "approvedUsernames", "businessHourStartUTC", "businessHourEndUTC")

STORED_SQL = """
SELECT id, "sourceType", "sourceId", "chunkIndex", "contentHash" FROM "KnowledgeDocument"
WHERE "organizationId" IS NOT DISTINCT FROM %(org)s AND "sourceType" = ANY(%(types)s)
  AND (%(source)s::text IS NULL OR "sourceId" = %(source)s)
"""

UPSERT_SQL = """
INSERT INTO "KnowledgeDocument" ("organizationId", "sourceType", "sourceId", "chunkIndex", title, content,
  "contentHash", "docVersion", "embeddingModel", embedding, tsv, "serverIds", "ruleTypes", identifiers,
  severity, status, "occurredAt", "indexedAt")
VALUES %s
ON CONFLICT ("sourceType", "sourceId", "chunkIndex") DO UPDATE SET
  "organizationId" = EXCLUDED."organizationId", title = EXCLUDED.title, content = EXCLUDED.content,
  "contentHash" = EXCLUDED."contentHash", "docVersion" = EXCLUDED."docVersion",
  "embeddingModel" = EXCLUDED."embeddingModel", embedding = EXCLUDED.embedding, tsv = EXCLUDED.tsv,
  "serverIds" = EXCLUDED."serverIds", "ruleTypes" = EXCLUDED."ruleTypes", identifiers = EXCLUDED.identifiers,
  severity = EXCLUDED.severity, status = EXCLUDED.status, "occurredAt" = EXCLUDED."occurredAt",
  "indexedAt" = EXCLUDED."indexedAt"
"""
UPSERT_TEMPLATE = ("(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector, to_tsvector('english', %s), "
                   "%s::text[], %s::text[], %s::text[], %s, %s, %s, NOW())")


def vector_literal(vector: list[float]) -> str:
    """A vector in pgvector's text form, each value as its shortest float32 text.

    The embedding columns store float32, so the cast gives exactly the same vector as the full
    float64 text, with about half the characters. From Pakistan to Neon, retrieval is mostly
    transfer time and writes are limited by upload speed (about 34 KB/s measured), and vectors
    are most of what is sent."""
    return "[" + ",".join(np.format_float_positional(np.float32(v), unique=True, trim="-")
                          for v in vector) + "]"


def load_incident_documents(cur, organization_id: str, incident_id: str | None = None) -> list[Document]:
    cur.execute(INCIDENTS_SQL, {"org": organization_id, "incident": incident_id})
    incidents: dict[str, tuple[dict, list[dict]]] = {}
    for (iid, org, title, severity, status, created, resolved,
         rule_name, rule_type, server_id, server_name, details, alert_created) in cur.fetchall():
        _incident, alerts = incidents.setdefault(iid, ({
            "id": iid, "organizationId": org, "title": title, "severity": severity, "status": status,
            "createdAt": created, "resolvedAt": resolved}, []))
        if rule_name is not None:
            alerts.append({"ruleName": rule_name, "ruleType": rule_type, "serverId": server_id,
                           "serverName": server_name, "details": details, "createdAt": alert_created})
    return [incident_document(incident, alerts) for incident, alerts in incidents.values()]


def load_rule_documents(cur, organization_id: str) -> list[Document]:
    cur.execute(RULES_SQL, {"org": organization_id})
    return [rule_document(dict(zip(_RULE_COLUMNS, row))) for row in cur.fetchall()]


def sync(cur, documents: list[Document], embed: Embed, organization_id: str | None,
         source_types: tuple[str, ...], source_id: str | None = None) -> dict:
    """Make the stored documents of this scope equal `documents`. Returns the counts."""
    cur.execute(STORED_SQL, {"org": organization_id, "types": list(source_types), "source": source_id})
    stored = {(t, s, c): (row_id, h) for row_id, t, s, c, h in cur.fetchall()}
    wanted = {d.key: d for d in documents}
    changed = [d for key, d in wanted.items() if key not in stored or stored[key][1] != d.content_hash]
    orphans = [row_id for key, (row_id, _h) in stored.items() if key not in wanted]

    if changed:
        vectors = embed([f"{d.title}\n{d.content}" for d in changed])
        rows = [(d.organization_id, d.source_type, d.source_id, d.chunk_index, d.title, d.content,
                 d.content_hash, DOC_VERSION, EMBEDDING_MODEL, vector_literal(v), f"{d.title} {d.content}",
                 d.server_ids, d.rule_types, d.identifiers, d.severity, d.status, d.occurred_at)
                for d, v in zip(changed, vectors)]
        execute_values(cur, UPSERT_SQL, rows, template=UPSERT_TEMPLATE, page_size=UPSERT_PAGE)
    if orphans:
        cur.execute('DELETE FROM "KnowledgeDocument" WHERE id = ANY(%s)', (orphans,))
    return {"embedded": len(changed), "unchanged": len(wanted) - len(changed), "deleted": len(orphans)}


def sync_organization(cur, organization_id: str, embed: Embed) -> dict:
    """Every incident and rule of the organization (manual reindex and backfill)."""
    documents = load_incident_documents(cur, organization_id) + load_rule_documents(cur, organization_id)
    return sync(cur, documents, embed, organization_id, (INCIDENT, RULE))


def sync_incident(cur, organization_id: str, incident_id: str, embed: Embed) -> dict:
    """One incident (when it is created, gets alerts, or changes status). An incident that is not
    found in this organization has no document afterwards."""
    documents = load_incident_documents(cur, organization_id, incident_id)
    return sync(cur, documents, embed, organization_id, (INCIDENT,), source_id=incident_id)


def sync_runbooks(cur, documents: list[Document], embed: Embed) -> dict:
    """The shared runbooks (owner connection only: the restricted role cannot write shared rows)."""
    if any(d.source_type != RUNBOOK or d.organization_id is not None for d in documents):
        raise ValueError("only shared runbook documents can be synced as runbooks")
    return sync(cur, documents, embed, None, (RUNBOOK,))

import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone

import numpy as np
import psycopg2.extras
from dotenv import load_dotenv
from groq import Groq
from sentence_transformers import SentenceTransformer

from assistant import db, indexer, llm
from assistant.indexer import vector_literal
from assistant.prompt import build_system_prompt, build_user_prompt
from assistant.redact import redact

logger = logging.getLogger("infrasentinel.assistant")

load_dotenv(dotenv_path=os.path.join(
    os.path.dirname(os.path.abspath(__file__)), ".env"))

DATABASE_URL = os.getenv("DATABASE_URL")
# The assistant's own connection: the restricted role infrasentinel_app, so the database itself
# only shows the asking organization's rows (row-level security, D33). Without it the assistant
# uses DATABASE_URL, which on a cloud host is the restricted role too (D44), and still sets the
# organization.
RAG_DATABASE_URL = os.getenv("RAG_DATABASE_URL")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
# The knowledge store ("KnowledgeDocument", D37) is written next to "IncidentEmbedding" only when
# KNOWLEDGE_STORE=1, so this code never fails against a database that does not have the table yet.
# Answers still come from "IncidentEmbedding" until the new pipeline is switched on.
KNOWLEDGE_STORE = os.getenv("KNOWLEDGE_STORE") == "1"

# Besides the most similar incidents, the assistant always reads the unresolved ones and
# those from the last RECENT_HOURS. The caps keep the prompt small (a summary is ~300 chars).
RECENT_HOURS = 24
MAX_RECENT = 20
MAX_UNRESOLVED = 10

# Loaded once at import time — reused across every request rather than reloading per-call
_embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
_groq_client = None


def get_groq_client():
    """Create the Groq client on first real use, not at import time — so importing
    this module never requires a live API key (e.g. for CI syntax checks)."""
    global _groq_client
    if _groq_client is None:
        # No hidden retries inside the SDK: assistant/llm.py decides (one quick retry at most),
        # so a slow model can never hold the question past the API's 30 s limit.
        _groq_client = Groq(api_key=GROQ_API_KEY, max_retries=0)
    return _groq_client


def _database():
    """(url, scoped): RAG_DATABASE_URL, or DATABASE_URL when it is not set; scoped is always True.

    The organization is set on both paths, so a missing RAG_DATABASE_URL never turns into reads
    and writes without it (the owner fallback ended with D44: the service runs only as the
    restricted role on a cloud host). With the restricted role every query sees only the asking
    organization's rows, even one that forgot its WHERE "organizationId" filter. The setting lasts
    for one query or one transaction and never carries over on a pooled connection
    (assistant/db.py). With neither variable set, the assistant answers 503."""
    url = RAG_DATABASE_URL or DATABASE_URL
    if not url:
        raise db.DatabaseUnavailable("neither RAG_DATABASE_URL nor DATABASE_URL is set")
    return url, True


def org_transaction(organization_id: str):
    """A pooled connection inside one transaction scoped to the organization (for writes)."""
    url, scoped = _database()
    return db.transaction(url, organization_id, scoped=scoped)


# The similar, the unresolved and the recent incidents, in one statement and so one round trip.
# Each part keeps the order and the cap of the three separate queries it replaces; `part` and
# `pos` give that order back, and the caller drops repeats, keeping the first.
# as_of is NULL in the live service (the database's NOW()); the evaluation can pass a fixed time.
RETRIEVAL_SQL = """
WITH q AS (SELECT %(vector)s::vector AS v)
SELECT "incidentId", content, title, severity, status, distance FROM (
  (SELECT 1 AS part, row_number() OVER (ORDER BY ie.embedding <=> q.v) AS pos,
          ie."incidentId", ie.content, i.title, i.severity, i.status,
          (ie.embedding <=> q.v) AS distance
   FROM "IncidentEmbedding" ie
   JOIN "Incident" i ON ie."incidentId" = i.id
   CROSS JOIN q
   WHERE ie."organizationId" = %(org)s
   ORDER BY distance ASC
   LIMIT %(top_k)s)
  UNION ALL
  (SELECT 2, row_number() OVER (ORDER BY i."createdAt" DESC),
          ie."incidentId", ie.content, i.title, i.severity, i.status, NULL::double precision
   FROM "IncidentEmbedding" ie
   JOIN "Incident" i ON ie."incidentId" = i.id
   WHERE ie."organizationId" = %(org)s AND i.status <> 'RESOLVED'
   ORDER BY i."createdAt" DESC
   LIMIT %(max_unresolved)s)
  UNION ALL
  (SELECT 3, row_number() OVER (ORDER BY i."createdAt" DESC),
          ie."incidentId", ie.content, i.title, i.severity, i.status, NULL::double precision
   FROM "IncidentEmbedding" ie
   JOIN "Incident" i ON ie."incidentId" = i.id
   WHERE ie."organizationId" = %(org)s
     AND i."createdAt" >= COALESCE(%(as_of)s::timestamp, NOW() AT TIME ZONE 'UTC')
                          - make_interval(hours => %(recent_hours)s)
   ORDER BY i."createdAt" DESC
   LIMIT %(max_recent)s)
) parts
ORDER BY part, pos
"""


def retrieve_incidents(organization_id: str, question_vector: list[float], top_k: int = 5,
                       as_of=None) -> list[tuple]:
    """The incidents the LLM reads: the top_k most similar, every unresolved one and every one
    from the last RECENT_HOURS (each capped), each once, in that order.
    Rows are (incidentId, content, title, severity, status, distance)."""
    url, scoped = _database()
    rows = db.fetch_all(url, organization_id, RETRIEVAL_SQL, {
        "vector": vector_literal(question_vector), "org": organization_id, "top_k": top_k,
        "max_unresolved": MAX_UNRESOLVED, "max_recent": MAX_RECENT, "recent_hours": RECENT_HOURS,
        "as_of": as_of}, scoped=scoped)
    seen_ids, unique = set(), []
    for row in rows:
        if row[0] not in seen_ids:
            seen_ids.add(row[0])
            unique.append(tuple(row))
    return unique


def embed_text(text: str) -> list[float]:
    """Turn a piece of text into a 384-dimensional vector."""
    return _embedding_model.encode(text).tolist()


def build_incident_summary(incident: dict, alerts: list[dict]) -> str:
    """
    Turn a raw Incident + its Alerts into a plain-text summary — this is
    literally what gets embedded and later shown to the LLM as context.
    """
    lines = [
        f"Incident: {incident['title']}",
        f"Severity: {incident['severity']}",
        f"Status: {incident['status']}",
        f"Created: {incident['createdAt']}",
    ]
    for alert in alerts:
        server_part = f" on server {alert['server_name']}" if alert.get(
            'server_name') else ""
        lines.append(
            f"- Alert from rule '{alert['rule_name']}'{server_part}: {json.dumps(alert['details'])}")
    return "\n".join(lines)


_STATUS_LINE = re.compile(r"^Status: .*$", flags=re.MULTILINE)


def with_live_status(content: str, status: str) -> str:
    """The stored summary keeps the status the incident had when it was indexed, but
    incidents change status later (a person resolves them, or auto-resolve does).
    Put the current status from the Incident table in its place."""
    return _STATUS_LINE.sub(lambda _m: f"Status: {status}", content, count=1)


def reindex_organization(organization_id: str) -> dict:
    """
    Pull every incident for this org, build a summary, embed it, and store/update
    it in IncidentEmbedding. Safe to re-run — it upserts, never duplicates, and an incident
    whose summary has not changed is left as it is (not re-embedded). "indexed" counts every
    incident that is now up to date.
    """
    with org_transaction(organization_id) as conn, conn.cursor() as cur:
        indexed_count = _reindex_all(cur, organization_id)
    result = {"indexed": indexed_count}
    knowledge = sync_knowledge(organization_id, "organization",
                               lambda cur: indexer.sync_organization(cur, organization_id, embed_texts))
    if knowledge is not None:
        result["knowledge"] = knowledge
    return result


# Every incident of the organization with its alerts, in one query: reindexing used to send two
# queries and one upsert per incident (about 3 round trips each, roughly 0.2 s apiece to Neon).
# Alerts are in a fixed order (time, then id) so a summary is the same on every reindex.
REINDEX_SQL = """
SELECT i.id, i.title, i.severity, i.status, i."createdAt", r.name, s.name, a.details
FROM "Incident" i
LEFT JOIN ("Alert" a JOIN "Rule" r ON a."ruleId" = r.id) ON a."incidentId" = i.id
LEFT JOIN "Server" s ON a."serverId" = s.id
WHERE i."organizationId" = %s
ORDER BY i."createdAt", i.id, a."createdAt", a.id
"""

UPSERT_SQL = """
INSERT INTO "IncidentEmbedding" (id, "incidentId", "organizationId", content, embedding, "createdAt")
VALUES %s
ON CONFLICT ("incidentId")
DO UPDATE SET content = EXCLUDED.content, embedding = EXCLUDED.embedding
"""
UPSERT_TEMPLATE = "(gen_random_uuid(), %s, %s, %s, %s::vector, NOW())"
STORED_SUMMARIES_SQL = 'SELECT "incidentId", content FROM "IncidentEmbedding" WHERE "organizationId" = %s'
UPSERT_PAGE = 100


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed many texts in one batch (much faster than one call per text)."""
    if not texts:
        return []
    return np.asarray(_embedding_model.encode(texts)).tolist()


def _reindex_all(cur, organization_id: str) -> int:
    cur.execute(REINDEX_SQL, (organization_id,))
    incidents: dict[str, dict] = {}
    for incident_id, title, severity, status, created_at, rule, server, details in cur.fetchall():
        incident = incidents.setdefault(incident_id, {
            "fields": {"title": title, "severity": severity, "status": status, "createdAt": str(created_at)},
            "alerts": []})
        if rule is not None:
            incident["alerts"].append({"rule_name": rule, "server_name": server, "details": details})

    summaries = {i: build_incident_summary(incidents[i]["fields"], incidents[i]["alerts"]) for i in incidents}
    # An incident whose stored summary is the same text is skipped: the same text gives the same
    # vector, so its row stays exactly as it is, and nothing is embedded or uploaded for it.
    cur.execute(STORED_SUMMARIES_SQL, (organization_id,))
    stored = dict(cur.fetchall())
    changed = [i for i, summary in summaries.items() if stored.get(i) != summary]
    if changed:
        vectors = embed_texts([summaries[i] for i in changed])
        psycopg2.extras.execute_values(
            cur, UPSERT_SQL,
            [(i, organization_id, summaries[i], vector_literal(vector)) for i, vector in zip(changed, vectors)],
            template=UPSERT_TEMPLATE, page_size=UPSERT_PAGE)
    return len(summaries)


def query_incidents(organization_id: str, question: str, top_k: int = 5) -> dict:
    t_start = time.perf_counter()
    question_vector = embed_text(question)
    t_embedded = time.perf_counter()

    # Questions such as "what happened today?" or "what is still open?" need every incident
    # of that kind, which similarity alone does not find. So the LLM also gets all
    # unresolved incidents and every incident from the last RECENT_HOURS (each capped).
    rows = retrieve_incidents(organization_id, question_vector, top_k)
    timings = {"embed_ms": _ms(t_embedded - t_start), "retrieval_ms": _ms(time.perf_counter() - t_embedded)}

    if not rows:
        timings["total_ms"] = _ms(time.perf_counter() - t_start)
        log_question(organization_id, timings, 0, {"provider": None, "fallback": False})
        return {
            "answer": "No incidents have been indexed yet for this organization, so I don't have any data to answer from.",
            "sources": [],
        }

    # Emails and secrets in alert details are masked before the text leaves for the LLM.
    context_blocks = [redact(with_live_status(row[1], row[4])) for row in rows]

    current_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    system_prompt = build_system_prompt(current_time)
    user_prompt = build_user_prompt(context_blocks, question)

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    stats: dict = {}
    t_llm = time.perf_counter()
    answer, notice = generate_answer(messages, rows, stats)
    timings["llm_ms"] = _ms(time.perf_counter() - t_llm)
    timings["total_ms"] = _ms(time.perf_counter() - t_start)
    log_question(organization_id, timings, len(rows), stats)

    # relevance is None for incidents added only because they are recent or unresolved (not
    # found by similarity): the UI labels them that way instead of showing a made-up percentage.
    sources = [
        {"incidentId": row[0], "title": row[2], "severity": row[3],
            "status": row[4], "relevance": None if row[5] is None else round(1 - row[5], 4)}
        for row in rows
    ]

    result = {"answer": answer, "sources": sources}
    if notice:
        result["notice"] = notice
    return result


def generate_answer(messages: list[dict], rows: list[tuple], stats: dict | None = None) -> tuple[str, str | None]:
    """(answer, notice). The model's answer, or, if the model fails, times out, returns nothing
    or is cut off, the retrieved incidents listed without it, with a notice (DEF-27, K20).
    `stats`, if given, receives the provider used and the token counts (for the log line)."""
    stats = {} if stats is None else stats
    try:
        completion = llm.GroqProvider(get_groq_client, GROQ_MODEL).complete(messages)
        stats.update(provider=llm.GroqProvider.name, fallback=False, prompt_tokens=completion.prompt_tokens,
                     completion_tokens=completion.completion_tokens, finish_reason=completion.finish_reason)
        return completion.text, None
    except Exception as err:  # noqa: BLE001 - whatever failed, the user still gets the evidence
        reason = str(err) if isinstance(err, llm.LLMUnavailable) else "the language model could not be reached"
        logger.warning("assistant answered without the language model: %s (%s)", reason, type(err).__name__)
        stats.update(provider=llm.NoneProvider.name, fallback=True, fallback_reason=reason,
                     error=type(err).__name__)
        return llm.NoneProvider().answer(rows, reason), llm.notice(reason)


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def log_question(organization_id: str, timings: dict, evidence_count: int, stats: dict) -> None:
    """One structured line per question, for measuring the assistant in use: stage times, how
    much evidence was sent, tokens, the provider and whether the fallback answered. It never
    holds the question, the answer or any evidence, and the organization only as a short hash."""
    record = {"event": "assistant_question",
              "org": hashlib.sha256(organization_id.encode()).hexdigest()[:12],
              "evidence": evidence_count, **timings, **stats}
    logger.info(json.dumps(record, sort_keys=True, default=str))  # a log line never breaks a question


def sync_knowledge(organization_id: str, scope: str, run) -> dict | None:
    """Brings the knowledge store up to date in its own transaction, after the incident index
    ("IncidentEmbedding") is committed. A failure here is logged and never changes what the
    incident index did or returns. None when KNOWLEDGE_STORE is off."""
    if not KNOWLEDGE_STORE:
        return None
    started = time.perf_counter()
    record = {"event": "knowledge_sync", "scope": scope,
              "org": hashlib.sha256(organization_id.encode()).hexdigest()[:12]}
    try:
        with org_transaction(organization_id) as conn, conn.cursor() as cur:
            counts = run(cur)
    except Exception as err:  # noqa: BLE001 - the incident index must never fail because of this
        # Only the error type and SQLSTATE: a database message can quote a row's data.
        record.update(ok=False, error=type(err).__name__, sqlstate=getattr(err, "pgcode", None),
                      ms=_ms(time.perf_counter() - started))
        logger.warning(json.dumps(record, sort_keys=True))
        return {"error": type(err).__name__}
    record.update(ok=True, ms=_ms(time.perf_counter() - started), **counts)
    logger.info(json.dumps(record, sort_keys=True))
    return counts


def index_single_incident(incident_id: str, organization_id: str) -> dict:
    """
    Embed (or re-embed) exactly one incident. Used for auto-indexing right
    after an incident is created or changes, instead of a full org reindex every time.
    """
    with org_transaction(organization_id) as conn, conn.cursor() as cur:
        result = _index_one(cur, incident_id, organization_id)
    knowledge = sync_knowledge(organization_id, "incident",
                               lambda cur: indexer.sync_incident(cur, organization_id, incident_id, embed_texts))
    if knowledge is not None:
        result["knowledge"] = knowledge
    return result


def _index_one(cur, incident_id: str, organization_id: str) -> dict:
    cur.execute(
        """
        SELECT i.id, i.title, i.severity, i.status, i."createdAt"
        FROM "Incident" i
        WHERE i.id = %s AND i."organizationId" = %s
        """,
        (incident_id, organization_id),
    )
    incident_row = cur.fetchone()
    if not incident_row:
        return {"indexed": False, "reason": "incident not found for this organization"}

    _, title, severity, status, created_at = incident_row

    cur.execute(
        """
        SELECT r.name, s.name, a.details
        FROM "Alert" a
        JOIN "Rule" r ON a."ruleId" = r.id
        LEFT JOIN "Server" s ON a."serverId" = s.id
        WHERE a."incidentId" = %s
        """,
        (incident_id,),
    )
    alert_rows = cur.fetchall()
    alerts = [{"rule_name": r[0], "server_name": r[1], "details": r[2]}
              for r in alert_rows]

    summary = build_incident_summary(
        {"title": title, "severity": severity,
            "status": status, "createdAt": str(created_at)},
        alerts,
    )
    vector = embed_text(summary)

    cur.execute(
        """
        INSERT INTO "IncidentEmbedding" (id, "incidentId", "organizationId", content, embedding, "createdAt")
        VALUES (gen_random_uuid(), %s, %s, %s, %s::vector, NOW())
        ON CONFLICT ("incidentId")
        DO UPDATE SET content = EXCLUDED.content, embedding = EXCLUDED.embedding
        """,
        (incident_id, organization_id, summary, vector_literal(vector)),
    )
    return {"indexed": True, "incidentId": incident_id}

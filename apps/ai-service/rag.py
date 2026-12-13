import json
import logging
import os
import re
from datetime import datetime, timezone

import numpy as np
from dotenv import load_dotenv
from groq import Groq
from sentence_transformers import SentenceTransformer

from assistant import db, llm

logger = logging.getLogger("infrasentinel.assistant")

load_dotenv(dotenv_path=os.path.join(
    os.path.dirname(os.path.abspath(__file__)), ".env"))

DATABASE_URL = os.getenv("DATABASE_URL")
# The assistant's own connection: the restricted role infrasentinel_app, so the database itself
# only shows the asking organization's rows (row-level security, D33). Without it the assistant
# uses DATABASE_URL as before; deleting this line from .env switches it back.
RAG_DATABASE_URL = os.getenv("RAG_DATABASE_URL")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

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
    """(url, scoped): the restricted role (RAG_DATABASE_URL) with the organization setting, or,
    without it, the owner role as before row-level security (the setting is then skipped).

    With the restricted role every query sees only the asking organization's rows, even one that
    forgot its WHERE "organizationId" filter. The setting lasts for one query or one transaction
    and never carries over on a pooled connection (assistant/db.py)."""
    if RAG_DATABASE_URL:
        return RAG_DATABASE_URL, True
    return DATABASE_URL, False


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


def vector_literal(vector: list[float]) -> str:
    """The question vector in pgvector's text form, each value as its shortest float32 text.

    The embedding column stores float32, so the cast gives exactly the same vector as the full
    float64 text, with about half the characters. Most of the retrieval time from Pakistan to
    Neon is transfer, and this vector is most of what is sent."""
    return "[" + ",".join(np.format_float_positional(np.float32(v), unique=True, trim="-")
                          for v in vector) + "]"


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


def build_system_prompt(current_time: str) -> str:
    """Grounding rules (answer only from the incidents) plus answer style. The chat page
    shows plain text, so the model is asked not to use markdown tables or bold text."""
    return (
        "You are an incident analysis assistant for InfraSentinel, a server monitoring platform. "
        f"The current date and time is {current_time}. All times in the incident data are UTC. "
        "Answer the user's question using ONLY the incident data provided below. "
        "If the provided incidents don't contain enough information to answer, say so honestly "
        "rather than guessing or using outside knowledge. "
        "Answer style: plain text only, no markdown (no tables, no bold, no headings). "
        "Start with a one-sentence summary that says how many incidents match, then at most 10 short "
        "bullet lines that start with '- ', newest first. "
        "For each event name the server, the date and time as YYYY-MM-DD HH:MM UTC, the rule and the "
        "incident's status. "
        "Keep the whole answer under 200 words unless the user asks for more detail."
    )


def reindex_organization(organization_id: str) -> dict:
    """
    Pull every incident for this org, build a summary, embed it, and store/update
    it in IncidentEmbedding. Safe to re-run — it upserts, never duplicates.
    """
    with org_transaction(organization_id) as conn, conn.cursor() as cur:
        indexed_count = _reindex_all(cur, organization_id)
    return {"indexed": indexed_count}


def _reindex_all(cur, organization_id: str) -> int:
    cur.execute(
        """
        SELECT i.id, i.title, i.severity, i.status, i."createdAt"
        FROM "Incident" i
        WHERE i."organizationId" = %s
        """,
        (organization_id,),
    )
    incidents = cur.fetchall()

    indexed_count = 0
    for incident_row in incidents:
        incident_id, title, severity, status, created_at = incident_row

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
        alerts = [
            {"rule_name": r[0], "server_name": r[1], "details": r[2]}
            for r in alert_rows
        ]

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
            (incident_id, organization_id, summary, vector),
        )
        indexed_count += 1
    return indexed_count


def query_incidents(organization_id: str, question: str, top_k: int = 5) -> dict:
    question_vector = embed_text(question)

    # Questions such as "what happened today?" or "what is still open?" need every incident
    # of that kind, which similarity alone does not find. So the LLM also gets all
    # unresolved incidents and every incident from the last RECENT_HOURS (each capped).
    rows = retrieve_incidents(organization_id, question_vector, top_k)

    if not rows:
        return {
            "answer": "No incidents have been indexed yet for this organization, so I don't have any data to answer from.",
            "sources": [],
        }

    context_blocks = [with_live_status(row[1], row[4]) for row in rows]
    context_text = "\n\n---\n\n".join(context_blocks)

    current_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    system_prompt = build_system_prompt(current_time)
    user_prompt = f"Incident data:\n\n{context_text}\n\nQuestion: {question}"

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    answer, notice = generate_answer(messages, rows)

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


def generate_answer(messages: list[dict], rows: list[tuple]) -> tuple[str, str | None]:
    """(answer, notice). The model's answer, or, if the model fails, times out, returns nothing
    or is cut off, the retrieved incidents listed without it, with a notice (DEF-27, K20)."""
    try:
        return llm.GroqProvider(get_groq_client, GROQ_MODEL).complete(messages).text, None
    except Exception as err:  # noqa: BLE001 - whatever failed, the user still gets the evidence
        reason = str(err) if isinstance(err, llm.LLMUnavailable) else "the language model could not be reached"
        logger.warning("assistant answered without the language model: %s (%s)", reason, type(err).__name__)
        return llm.NoneProvider().answer(rows, reason), llm.notice(reason)


def index_single_incident(incident_id: str, organization_id: str) -> dict:
    """
    Embed (or re-embed) exactly one incident. Used for auto-indexing right
    after an incident is created, instead of a full org reindex every time.
    """
    with org_transaction(organization_id) as conn, conn.cursor() as cur:
        return _index_one(cur, incident_id, organization_id)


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
        (incident_id, organization_id, summary, vector),
    )
    return {"indexed": True, "incidentId": incident_id}

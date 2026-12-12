import json
import os
import re
from datetime import datetime, timezone

import psycopg2
from dotenv import load_dotenv
from groq import Groq
from sentence_transformers import SentenceTransformer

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
        _groq_client = Groq(api_key=GROQ_API_KEY)
    return _groq_client


def get_connection(organization_id: str):
    """A connection whose open transaction is scoped to one organization.

    set_config(..., true) is local to the transaction: it ends at commit, so each function below
    does all its work in one transaction and commits (or closes) once at the end. With the
    restricted role (RAG_DATABASE_URL), every query then sees only this organization's rows, even
    one that forgot its WHERE "organizationId" filter. Without RAG_DATABASE_URL (the owner role,
    which row-level security never applies to) the setting is skipped, so the assistant runs
    exactly as it did before row-level security.
    """
    if not RAG_DATABASE_URL:
        return psycopg2.connect(DATABASE_URL)
    conn = psycopg2.connect(RAG_DATABASE_URL)
    with conn.cursor() as cur:
        cur.execute("SELECT set_config('app.current_org_id', %s, true)", (organization_id,))
    return conn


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
    conn = get_connection(organization_id)
    cur = conn.cursor()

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

    conn.commit()
    cur.close()
    conn.close()

    return {"indexed": indexed_count}


def query_incidents(organization_id: str, question: str, top_k: int = 5) -> dict:
    question_vector = embed_text(question)

    conn = get_connection(organization_id)
    cur = conn.cursor()

    cur.execute(
        """
        SELECT ie."incidentId", ie.content, i.title, i.severity, i.status,
               (ie.embedding <=> %s::vector) AS distance
        FROM "IncidentEmbedding" ie
        JOIN "Incident" i ON ie."incidentId" = i.id
        WHERE ie."organizationId" = %s
        ORDER BY distance ASC
        LIMIT %s
        """,
        (question_vector, organization_id, top_k),
    )
    semantic_rows = cur.fetchall()

    # Questions such as "what happened today?" or "what is still open?" need every incident
    # of that kind, which similarity alone does not find. So the LLM also gets all
    # unresolved incidents and every incident from the last RECENT_HOURS (each capped).
    cur.execute(
        """
        SELECT ie."incidentId", ie.content, i.title, i.severity, i.status, NULL AS distance
        FROM "IncidentEmbedding" ie
        JOIN "Incident" i ON ie."incidentId" = i.id
        WHERE ie."organizationId" = %s AND i.status <> 'RESOLVED'
        ORDER BY i."createdAt" DESC
        LIMIT %s
        """,
        (organization_id, MAX_UNRESOLVED),
    )
    unresolved_rows = cur.fetchall()

    cur.execute(
        """
        SELECT ie."incidentId", ie.content, i.title, i.severity, i.status, NULL AS distance
        FROM "IncidentEmbedding" ie
        JOIN "Incident" i ON ie."incidentId" = i.id
        WHERE ie."organizationId" = %s
          AND i."createdAt" >= (NOW() AT TIME ZONE 'UTC') - make_interval(hours => %s)
        ORDER BY i."createdAt" DESC
        LIMIT %s
        """,
        (organization_id, RECENT_HOURS, MAX_RECENT),
    )
    recent_rows = cur.fetchall()

    cur.close()
    conn.close()

    seen_ids = set()
    rows = []
    for row in semantic_rows + unresolved_rows + recent_rows:
        if row[0] not in seen_ids:
            seen_ids.add(row[0])
            rows.append(row)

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

    completion = get_groq_client().chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.2,
    )

    answer = completion.choices[0].message.content

    # relevance is None for incidents added only because they are recent or unresolved (not
    # found by similarity): the UI labels them that way instead of showing a made-up percentage.
    sources = [
        {"incidentId": row[0], "title": row[2], "severity": row[3],
            "status": row[4], "relevance": None if row[5] is None else round(1 - row[5], 4)}
        for row in rows
    ]

    return {"answer": answer, "sources": sources}


def index_single_incident(incident_id: str, organization_id: str) -> dict:
    """
    Embed (or re-embed) exactly one incident. Used for auto-indexing right
    after an incident is created, instead of a full org reindex every time.
    """
    conn = get_connection(organization_id)
    cur = conn.cursor()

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
        cur.close()
        conn.close()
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
    conn.commit()
    cur.close()
    conn.close()

    return {"indexed": True, "incidentId": incident_id}

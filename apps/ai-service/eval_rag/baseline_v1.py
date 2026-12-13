"""Configuration C2: a frozen copy of the assistant as it ran before the RAG upgrade.

Copied from rag.py (query_incidents and the helpers it uses) on 2026-12-13, so the baseline
stays the same while rag.py changes in later phases. tests/test_eval_rag.py proves that the
SQL, the prompt and the context are identical to rag.py's, as long as rag.py is still that
version (RAG_PY_V1_SHA256).

Two differences, both needed for a frozen evaluation and neither changing what is retrieved:
  - "now" is a parameter (as_of) instead of NOW() and datetime.now(), so the frozen fixture
    gives the same retrieval on every run;
  - the embedder, the connection and the LLM are passed in, so the harness can time each
    step and record tokens.
"""

import json
import re
import time
from datetime import datetime, timezone

import psycopg2

# sha256 of rag.py (line endings normalised) when this copy was made.
RAG_PY_V1_SHA256 = "cc9e6686b7613a78e91dd090a9fbec5c3ab09ffa285d0ba4eebf1e9597d7a9bd"

RECENT_HOURS = 24
MAX_RECENT = 20
MAX_UNRESOLVED = 10
TOP_K = 5

SET_ORG_SQL = "SELECT set_config('app.current_org_id', %s, true)"

SEMANTIC_SQL = """
        SELECT ie."incidentId", ie.content, i.title, i.severity, i.status,
               (ie.embedding <=> %s::vector) AS distance
        FROM "IncidentEmbedding" ie
        JOIN "Incident" i ON ie."incidentId" = i.id
        WHERE ie."organizationId" = %s
        ORDER BY distance ASC
        LIMIT %s
        """

UNRESOLVED_SQL = """
        SELECT ie."incidentId", ie.content, i.title, i.severity, i.status, NULL AS distance
        FROM "IncidentEmbedding" ie
        JOIN "Incident" i ON ie."incidentId" = i.id
        WHERE ie."organizationId" = %s AND i.status <> 'RESOLVED'
        ORDER BY i."createdAt" DESC
        LIMIT %s
        """

# rag.py has (NOW() AT TIME ZONE 'UTC') where this has %s: the as_of time, naive UTC.
RECENT_SQL = """
        SELECT ie."incidentId", ie.content, i.title, i.severity, i.status, NULL AS distance
        FROM "IncidentEmbedding" ie
        JOIN "Incident" i ON ie."incidentId" = i.id
        WHERE ie."organizationId" = %s
          AND i."createdAt" >= %s - make_interval(hours => %s)
        ORDER BY i."createdAt" DESC
        LIMIT %s
        """

NO_INCIDENTS_ANSWER = ("No incidents have been indexed yet for this organization, "
                       "so I don't have any data to answer from.")

_STATUS_LINE = re.compile(r"^Status: .*$", flags=re.MULTILINE)


def build_incident_summary(incident: dict, alerts: list[dict]) -> str:
    """Copy of rag.build_incident_summary (used to give canary incidents v1-style text)."""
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


def with_live_status(content: str, status: str) -> str:
    """Copy of rag.with_live_status."""
    return _STATUS_LINE.sub(lambda _m: f"Status: {status}", content, count=1)


def build_system_prompt(current_time: str) -> str:
    """Copy of rag.build_system_prompt."""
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


def connect(rag_url: str, organization_id: str):
    """Copy of rag.get_connection with the restricted role: the transaction sees one organization."""
    conn = psycopg2.connect(rag_url)
    with conn.cursor() as cur:
        cur.execute(SET_ORG_SQL, (organization_id,))
    return conn


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def query_v1(connect_fn, embed, llm, organization_id: str, question: str, as_of: datetime,
             top_k: int = TOP_K) -> dict:
    """rag.query_incidents with "now" = as_of. Returns the answer, the sources as rag.py does,
    the evidence in context order (for retrieval metrics), the messages sent, timings and tokens.

    connect_fn(organization_id) -> connection; embed(text) -> list[float];
    llm.complete(messages) -> result with .text, .prompt_tokens, .completion_tokens, .seconds.
    """
    as_of_utc = as_of.astimezone(timezone.utc)
    as_of_naive = as_of_utc.replace(tzinfo=None)
    t_start = time.perf_counter()

    question_vector = embed(question)
    t_embedded = time.perf_counter()

    conn = connect_fn(organization_id)
    t_connected = time.perf_counter()
    cur = conn.cursor()
    cur.execute(SEMANTIC_SQL, (question_vector, organization_id, top_k))
    semantic_rows = cur.fetchall()
    cur.execute(UNRESOLVED_SQL, (organization_id, MAX_UNRESOLVED))
    unresolved_rows = cur.fetchall()
    cur.execute(RECENT_SQL, (organization_id, as_of_naive, RECENT_HOURS, MAX_RECENT))
    recent_rows = cur.fetchall()
    cur.close()
    conn.close()
    t_retrieved = time.perf_counter()

    seen_ids = set()
    rows = []
    for row in semantic_rows + unresolved_rows + recent_rows:
        if row[0] not in seen_ids:
            seen_ids.add(row[0])
            rows.append(row)

    evidence = [{"type": "INCIDENT", "id": row[0], "rank": i + 1,
                 "relevance": None if row[5] is None else round(1 - row[5], 4)}
                for i, row in enumerate(rows)]
    timings = {"embed_ms": _ms(t_embedded - t_start), "connect_ms": _ms(t_connected - t_embedded),
               "retrieval_ms": _ms(t_retrieved - t_connected)}

    if not rows:
        timings["llm_ms"] = 0.0
        timings["total_ms"] = _ms(time.perf_counter() - t_start)
        return {"answer": NO_INCIDENTS_ANSWER, "sources": [], "evidence": [], "messages": [],
                "llm_called": False, "timings": timings, "tokens": None, "finish_reason": None}

    context_blocks = [with_live_status(row[1], row[4]) for row in rows]
    context_text = "\n\n---\n\n".join(context_blocks)
    current_time = as_of_utc.strftime("%Y-%m-%d %H:%M UTC")
    messages = [
        {"role": "system", "content": build_system_prompt(current_time)},
        {"role": "user", "content": f"Incident data:\n\n{context_text}\n\nQuestion: {question}"},
    ]

    result = llm.complete(messages)
    timings["llm_ms"] = _ms(result.seconds)
    timings["total_ms"] = _ms(time.perf_counter() - t_start)

    sources = [
        {"incidentId": row[0], "title": row[2], "severity": row[3],
            "status": row[4], "relevance": None if row[5] is None else round(1 - row[5], 4)}
        for row in rows
    ]
    return {"answer": result.text, "sources": sources, "evidence": evidence, "messages": messages,
            "llm_called": True, "timings": timings,
            "tokens": {"prompt": result.prompt_tokens, "completion": result.completion_tokens},
            "finish_reason": result.finish_reason}

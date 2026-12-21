"""The new answer pipeline (R3, R4), used only when ASSISTANT_PIPELINE=v2. The default, v1, is
rag.query_incidents, unchanged.

One question:
1. the organization's servers and rules (one small query, cached for 60 s);
2. the router (assistant/router.py) reads the question with fixed rules, no model;
3. a question to decline (an action, something InfraSentinel does not record, a forecast) or one
   naming an unknown or ambiguous server gets a fixed answer, without data and without the model;
4. otherwise ONE read-only statement runs the planned tools (assistant/tools.py) together with the
   hybrid search over the knowledge store (assistant/retrieval.py, R4);
5. the tools' results become evidence items (assistant/evidence.py), the search's documents are
   added under the size budget (assistant/context.py), and they are wrapped as untrusted data in
   the v2 prompt (assistant/prompt.py), which asks for [E#] citations;
6. when nothing was found (context.insufficient) the answer is a fixed sentence without the model;
   otherwise the model writes it and assistant/answer.py removes invented citations and maps the
   rest to their records. If the model fails, the evidence is listed without it, with a notice.

search="incidents" keeps R3's search over the old incident index ("IncidentEmbedding") and its
prompt without citations: the R3 snapshot the evaluation runs as C4-R3. The live service and C4 use
search="hybrid", which needs the knowledge store migrated and indexed (KNOWLEDGE_STORE=1, backfill).

as_of and the timezone are parameters, so the evaluation can ask every question at T_eval. Unlike
v1, the search never returns an incident created after as_of.
"""

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone

from assistant import answer as checker
from assistant import context, llm, retrieval, timeparse, tools
from assistant import evidence as ev
from assistant.indexer import vector_literal
from assistant.prompt import build_system_prompt_v2, build_user_prompt_v2
from assistant.router import Catalog, Route, route

logger = logging.getLogger("infrasentinel.assistant")

PIPELINES = ("v1", "v2")
SEARCHES = ("hybrid", "incidents")  # R4's knowledge-store search; R3's incident search (C4-R3 only)
CATALOG_TTL_S = 60
SEARCH_TOP_K = 5
MAX_UNRESOLVED, MAX_RECENT, RECENT_HOURS = 10, 20, 24  # read only for general questions, as v1 does
FALLBACK_LISTED = 10


def pipeline_setting(value: str | None) -> str:
    """ASSISTANT_PIPELINE: v1 (default) or v2. Anything else stops the service at start-up."""
    value = (value or "v1").strip().lower()
    if value not in PIPELINES:
        raise ValueError(f"ASSISTANT_PIPELINE must be one of {', '.join(PIPELINES)}, not {value!r}")
    return value


def default_timezone() -> str:
    name = os.getenv("ASSISTANT_TIMEZONE") or timeparse.DEFAULT_TIMEZONE
    timeparse.zone(name)  # an unknown name fails here, not halfway through a question
    return name


def live_timezone(tz_name: str | None) -> str:
    """The asker's timezone (R6, sent by the browser) if it is a known zone, else the service default.
    The API already refuses an unknown name; this keeps a bad one from failing a question."""
    if tz_name:
        try:
            timeparse.zone(tz_name)
            return tz_name
        except timeparse.TimeError:
            pass
    return default_timezone()


# --- the organization's catalog, cached ------------------------------------------------------------

_catalogs: dict[tuple, tuple[float, Catalog]] = {}
_catalog_lock = threading.Lock()


def catalog_for(key: tuple, org_id: str, fetch, clock=time.monotonic) -> Catalog:
    """The servers and rules the router matches against, read at most once a minute per key."""
    with _catalog_lock:
        cached = _catalogs.get(key)
        if cached and clock() - cached[0] < CATALOG_TTL_S:
            return cached[1]
    catalog = tools.load_catalog(fetch, org_id)
    with _catalog_lock:
        _catalogs[key] = (clock(), catalog)
    return catalog


def clear_catalogs() -> None:
    with _catalog_lock:
        _catalogs.clear()


# --- the incident search, as one more part of the tools' statement ---------------------------------

def search_part(vector_text: str, as_of: datetime, general: bool) -> tools.Part:
    """v1's search (rag.RETRIEVAL_SQL): the most similar incidents and, for general questions, the
    unresolved and the recent ones, each capped and in that order; none created after as_of."""
    params = {"sr_vec": vector_text, "sr_k": SEARCH_TOP_K,
              "sr_asof": as_of.astimezone(timezone.utc).replace(tzinfo=None), "sr_general": general,
              "sr_unresolved": MAX_UNRESOLVED, "sr_recent": MAX_RECENT, "sr_hours": RECENT_HOURS}
    cte = """sr AS (
  (SELECT 1 AS part, row_number() OVER (ORDER BY ie.embedding <=> %(sr_vec)s::vector) AS pos,
          ie."incidentId" AS id, ie.content, (ie.embedding <=> %(sr_vec)s::vector) AS distance
   FROM "IncidentEmbedding" ie JOIN "Incident" i ON i.id = ie."incidentId"
   WHERE ie."organizationId" = %(org)s AND i."createdAt" <= %(sr_asof)s
   ORDER BY distance LIMIT %(sr_k)s)
  UNION ALL
  (SELECT 2, row_number() OVER (ORDER BY i."createdAt" DESC), ie."incidentId", ie.content,
          NULL::double precision
   FROM "IncidentEmbedding" ie JOIN "Incident" i ON i.id = ie."incidentId"
   WHERE %(sr_general)s AND ie."organizationId" = %(org)s AND i.status <> 'RESOLVED'
     AND i."createdAt" <= %(sr_asof)s
   ORDER BY i."createdAt" DESC LIMIT %(sr_unresolved)s)
  UNION ALL
  (SELECT 3, row_number() OVER (ORDER BY i."createdAt" DESC), ie."incidentId", ie.content,
          NULL::double precision
   FROM "IncidentEmbedding" ie JOIN "Incident" i ON i.id = ie."incidentId"
   WHERE %(sr_general)s AND ie."organizationId" = %(org)s AND i."createdAt" <= %(sr_asof)s
     AND i."createdAt" >= %(sr_asof)s - make_interval(hours => %(sr_hours)s)
   ORDER BY i."createdAt" DESC LIMIT %(sr_recent)s))"""
    expr = """(SELECT coalesce(json_agg(json_build_object('id', sr.id, 'content', sr.content, 'title', i.title,
             'severity', i.severity, 'status', i.status, 'distance', sr.distance) ORDER BY sr.part, sr.pos), '[]')
           FROM sr JOIN "Incident" i ON i.id = sr.id)"""
    return tools.Part("search", expr, params, [cte])


def _search_rows(data) -> list[tuple]:
    """(id, content, title, severity, status, distance), each incident once, first place kept."""
    seen, rows = set(), []
    for x in data or []:
        if x["id"] not in seen:
            seen.add(x["id"])
            rows.append((x["id"], x["content"], x["title"], x["severity"], x["status"], x["distance"]))
    return rows


# --- answering --------------------------------------------------------------------------------------

def fixed_answer(r: Route, catalog: Catalog) -> str | None:
    """Answers that need neither data nor the model; None when the question needs both."""
    if r.decline == "action_request":
        return ("I can only read InfraSentinel's monitoring data. I can't make changes such as blocking an "
                "address, restarting a service, deleting data or running commands; a person with access "
                "has to do that.")
    if r.decline == "future":
        return ("InfraSentinel records what has already happened. It does not forecast future values or "
                "events, so I can't answer that, but I can tell you what was recorded up to now.")
    if r.decline:
        return ("InfraSentinel does not record that. It records incidents and their alerts, security "
                "events (SSH logins, sudo commands, dashboard sign-ins and API requests), server metrics, "
                "server status and heartbeats, and the alert rules.")
    if r.ambiguous:
        written, candidates = r.ambiguous[0]
        return (f"\"{written}\" matches more than one server: {', '.join(s.name for s in candidates)}. "
                "Which one do you mean?")
    if r.unknown_servers and not r.servers:
        known = ", ".join(s.name for s in catalog.servers) or "none"
        written = r.unknown_servers[0]
        m = re.search(re.escape(written), r.question, re.IGNORECASE)  # as the user wrote it
        return f"There is no server called \"{m.group(0) if m else written}\" here. The servers are: {known}."
    return None


def fixed_kind(r: Route) -> str:
    """Which kind of fixed answer fixed_answer gave, for the assistant page's style (R6). It changes
    no answer, and the evaluation does not record it."""
    if r.decline == "action_request":
        return "declined"
    if r.decline:  # not recorded, or a forecast
        return "not_recorded"
    return "clarify"  # an ambiguous or unknown server


def scope_of(r: Route) -> dict:
    """What was searched. The API saves it with the answer, and sends it back with a follow-up
    question as previousScope (router.route): the ids are looked up again in the organization."""
    t = r.time
    return {"intents": list(r.intents), "period": t.label() if t else None, "timezone": t.tz if t else None,
            "from": t.start.isoformat() if t and t.start else None, "to": t.end.isoformat() if t else None,
            "kind": t.kind if t else None, "phrase": t.phrase if t else None,
            "servers": [s.name for s in r.servers], "serverIds": [s.id for s in r.servers],
            "romanUrdu": r.roman_urdu, "followUp": r.follow_up}


def _scope_line(r: Route) -> str:
    parts = [f"period: {r.time.label()}" if r.time else "period: none named (each search used its default)"]
    if r.servers:
        parts.append("servers: " + ", ".join(s.name for s in r.servers))
    return "; ".join(parts)


def fallback_text(items: list[ev.Evidence], reason: str) -> str:
    listed = items[:FALLBACK_LISTED]
    lines = [(f"The language model is unavailable ({reason}), so here is what the database found for your "
              "question, as recorded:")]
    lines += [f"- {i.text}" for i in listed] or ["- nothing matched."]
    if len(items) > len(listed):
        lines.append(f"- and {len(items) - len(listed)} more.")
    return "\n".join(lines)


def answer(organization_id: str, question: str, *, fetch, embed, complete, live_status,
           as_of: datetime | None = None, tz_name: str | None = None, catalog: Catalog | None = None,
           clock=time.perf_counter, search: str = "hybrid",
           history: list[dict] | None = None, previous: dict | None = None, open_incidents: bool = True,
           derived: bool = True) -> dict:
    """fetch(sql, params) -> rows, on the restricted role with the organization set;
    embed(text) -> list of floats; complete(messages) -> llm.Completion, raising on failure;
    live_status(content, status) -> the stored incident summary with its current status (rag).

    The result holds what /rag/query returns (answer, sources, notice; with the hybrid search also
    citations, groundedness and insufficientEvidence) and, for the evaluation, the evidence items,
    the messages sent and whether the model was called.

    history and previous (R5, only with the hybrid search): the conversation's recent turns and the
    previous answer's scope. A follow-up reuses that scope; the turns go into the prompt as context
    for what the question refers to, never as evidence.

    open_incidents (D45, only with the hybrid search): a general question also gets every unresolved
    incident as a tool result, so the open ones are never left to the search's ranking. R3's search
    covers general questions itself (search_part), so the C4-R3 snapshot never uses it; False
    reproduces the C4 run.

    derived (D46, only with the hybrid search): the calculated items for numbers the model must not
    work out itself (tools.py): gaps between event types, an alert's value against its threshold, the
    time beyond a threshold from the readings and the gap in metrics around a heartbeat alert, and
    the alerts of incidents found by an IP. False reproduces the C4 and C4.1 runs."""
    if search not in SEARCHES:
        raise ValueError(f"unknown search {search!r}")
    hybrid = search == "hybrid"
    started = clock()
    as_of = as_of or datetime.now(timezone.utc)
    tz = tz_name or default_timezone()
    timings: dict = {}

    catalog = catalog or tools.load_catalog(fetch, organization_id)
    if not hybrid:
        history, previous = None, None  # the R3 snapshot has no memory
    r = route(question, catalog, as_of, tz, previous=previous if isinstance(previous, dict) else None)
    planned = tools.plan(r, open_incidents=open_incidents and hybrid)
    timings["route_ms"] = _ms(clock() - started)
    result = {"pipeline": "v2", "scope": scope_of(r), "tools": planned, "sources": [], "evidence": [],
              "items": [], "messages": [], "llmCalled": False}

    fixed = fixed_answer(r, catalog)
    if fixed is not None:
        timings["total_ms"] = _ms(clock() - started)
        _log(organization_id, r, planned, timings, 0, {"provider": None, "fallback": False})
        return {**result, "answer": fixed, "answerKind": fixed_kind(r), "timings": timings}

    t = clock()
    # A follow-up such as "why?" means little on its own: search with the previous question too.
    asked_before = next((m["content"] for m in reversed(history or []) if m.get("role") == "user"), None)
    vector_text = vector_literal(embed(f"{asked_before} {question}" if r.follow_up and asked_before else question))
    timings["embed_ms"] = _ms(clock() - t)

    t = clock()
    scope_line = _scope_line(r)
    stats: dict = {}
    if hybrid:
        results = tools.run(r, organization_id, as_of, fetch, planned,
                            extra=(retrieval.part(r, vector_text, as_of),), derived=derived)
        found = next((x.data for x in results if x.tool == "knowledge"), None) or {"docs": [], "counts": {}}
        results = [x for x in results if x.tool != "knowledge"]
        timings["retrieval_ms"] = _ms(clock() - t)
        items, budget = context.select(ev.build(results, tz), found["docs"], tz)
        stats.update(candidates=found.get("counts", {}), **{f"context_{k}": v for k, v in budget.items()})
        search_rows = []
        if context.insufficient(results, found, scoped=bool(r.servers or r.time)):
            timings["total_ms"] = _ms(clock() - started)
            stats.update(provider=None, fallback=False, insufficient=True)
            _log(organization_id, r, planned, timings, len(items), stats)
            result.update(answer=context.insufficient_text(scope_line), items=items, timings=timings,
                          sources=_sources(results, [], items, found["docs"]), evidence=_evidence(items),
                          citations=[], groundedness=None, insufficientEvidence=True, answerKind="insufficient")
            return result
    else:
        general = set(r.intents) == {"general"}
        results = tools.run(r, organization_id, as_of, fetch, planned, extra=(search_part(vector_text, as_of, general),),
                            derived=False)  # the R3 snapshot (C4-R3) stays as it was run
        search_rows = _search_rows(next((x.data for x in results if x.tool == "search"), []))
        results = [x for x in results if x.tool != "search"]
        timings["retrieval_ms"] = _ms(clock() - t)

        items = ev.build(results, tz)
        in_items = {i.source_id for i in items if i.type == ev.INCIDENT}
        search_rows = [row for row in search_rows if row[0] not in in_items]
        items += ev.search_items(search_rows, len(items), live_status)
        found = {"docs": []}

    now_text = ev.when(as_of.astimezone(timezone.utc).replace(tzinfo=None).isoformat(), tz)
    messages = [{"role": "system", "content": build_system_prompt_v2(now_text, tz, cite=hybrid)},
                {"role": "user", "content": build_user_prompt_v2(items, question, scope_line, history)}]

    t = clock()
    notice = None
    try:
        completion = complete(messages)
        text = completion.text
        stats.update(provider=llm.GroqProvider.name, fallback=False, prompt_tokens=completion.prompt_tokens,
                     completion_tokens=completion.completion_tokens, finish_reason=completion.finish_reason)
    except Exception as err:  # noqa: BLE001 - whatever failed, the user still gets the evidence
        reason = str(err) if isinstance(err, llm.LLMUnavailable) else "the language model could not be reached"
        logger.warning("assistant v2 answered without the language model: %s (%s)", reason, type(err).__name__)
        stats.update(provider=llm.NoneProvider.name, fallback=True, fallback_reason=reason,
                     error=type(err).__name__)
        text, notice = fallback_text(items, reason), llm.notice(reason)
    if hybrid:
        if notice:
            checked = {"citations": [], "groundedness": None, "flagged": False, "invalidCitations": [],
                       "unsupportedNumbers": []}
        else:
            checked = checker.check(text, items, question, scope_line)
            text = checked["answer"]
        stats.update(groundedness=checked["groundedness"], citations=len(checked["citations"]),
                     invalid_citations=len(checked["invalidCitations"]),
                     unsupported_numbers=len(checked["unsupportedNumbers"]))
        result.update(citations=checked["citations"], groundedness=checked["groundedness"],
                      insufficientEvidence=False, flagged=checked["flagged"],
                      invalidCitations=checked["invalidCitations"], unsupportedNumbers=checked["unsupportedNumbers"])
    timings["llm_ms"] = _ms(clock() - t)
    timings["total_ms"] = _ms(clock() - started)
    _log(organization_id, r, planned, timings, len(items), stats)

    result.update(answer=text, llmCalled=True, items=items, messages=messages, timings=timings,
                  sources=_sources(results, search_rows, items, found["docs"]), evidence=_evidence(items))
    if notice:
        result["notice"] = notice
    if any(x.status == tools.NOT_VISIBLE for x in results):  # some data asked about can't be read here
        result["answerKind"] = "not_visible"
    return result


def _evidence(items: list[ev.Evidence]) -> list[dict]:
    return [{"id": i.id, "type": i.type, "sourceId": i.source_id, "label": i.label, "calculated": i.calculated}
            for i in items]


def _sources(results: list[tools.ToolResult], search: list[tuple], items: list[ev.Evidence] = (),
             docs: list[dict] = ()) -> list[dict]:
    """The incidents behind the answer, in v1's shape (the web page lists them): the incidents tool's
    rows, then the searched incidents that were sent (R3's search rows, or R4's documents that made
    it into the evidence)."""
    sources = [{"incidentId": x["id"], "title": x["title"], "severity": x["severity"], "status": x["status"],
                "relevance": None}
               for res in results if res.tool in ("incidents", "open_incidents") and res.status == tools.OK
               for x in res.data.get("rows", [])]
    sources += [{"incidentId": row[0], "title": row[2], "severity": row[3], "status": row[4],
                 "relevance": None if row[5] is None else round(1 - row[5], 4)} for row in search]
    sent = {i.source_id for i in items if i.type == ev.INCIDENT and i.source == "search"}
    sources += [{"incidentId": d["sourceId"], "title": d["title"], "severity": d["severity"], "status": d["status"],
                 "relevance": None if d.get("distance") is None else round(1 - d["distance"], 4)}
                for d in docs if d["sourceType"] == "INCIDENT" and d["sourceId"] in sent]
    return sources


PUBLIC_FIELDS = ("answer", "sources", "notice", "evidence", "scope", "pipeline", "citations", "groundedness",
                 "insufficientEvidence", "model", "answerKind")


def answer_live(organization_id: str, question: str, history: list[dict] | None = None,
                previous: dict | None = None, tz_name: str | None = None) -> dict:
    """/rag/query with ASSISTANT_PIPELINE=v2: the service's database, model and embedding, in the
    asker's timezone when it is a known zone (live_timezone). The evaluation calls answer() itself,
    with each question's own timezone, so this never applies to it."""
    import rag  # loads the embedding model; imported here so this module stays light
    from assistant import db

    url, scoped = rag._database()

    def fetch(sql, params):
        return db.fetch_all(url, organization_id, sql, params, scoped=scoped)

    catalog = catalog_for((url, organization_id), organization_id, fetch)
    provider = llm.GroqProvider(rag.get_groq_client, rag.GROQ_MODEL)
    out = answer(organization_id, question, fetch=fetch, embed=rag.embed_text, complete=provider.complete,
                 live_status=rag.with_live_status, catalog=catalog, history=history, previous=previous,
                 tz_name=live_timezone(tz_name))
    if out.get("llmCalled") and "notice" not in out:
        out["model"] = llm.describe(provider)  # which model wrote the answer (shown on the assistant page)
    return {k: out[k] for k in PUBLIC_FIELDS if k in out}


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def _log(org_id: str, r: Route, planned: list[str], timings: dict, evidence_count: int, stats: dict) -> None:
    """One line per question, like v1's: never the question, the answer or the evidence."""
    record = {"event": "assistant_question", "pipeline": "v2",
              "org": hashlib.sha256(org_id.encode()).hexdigest()[:12], "intents": list(r.intents),
              "tools": planned, "evidence": evidence_count, **timings, **stats}
    logger.info(json.dumps(record, sort_keys=True, default=str))

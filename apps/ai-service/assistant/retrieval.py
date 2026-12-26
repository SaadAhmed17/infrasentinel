"""Hybrid search over the knowledge store (R4, design section 5.7).

One part of the pipeline's single read statement (assistant/tools.py runs it on the restricted role
with the organization set, so row-level security applies). Three ranked lists are built from
"KnowledgeDocument" (the organization's incidents and rules, and the shared runbooks):
  - meaning: the VECTOR_K documents closest to the question's embedding;
  - words: up to LEXICAL_K documents whose full-text vector matches any of the question's words
    (English stemming and stop words, so "attacks" matches "attack");
  - exact identifiers: every document that names an IP address or username from the question
    (the router extracts them), counted as rank 1.
The lists are merged with Reciprocal Rank Fusion: score = sum of 1 / (RRF_K + rank) over the lists a
document is in (Cormack et al., 2009). It needs no calibration between cosine distance and ts_rank,
which have different scales. The best MAX_CANDIDATES documents are returned.

Filters are SQL WHERE clauses, never Python post-filtering. They apply to incident documents only
(rules and runbooks have no time or server): opened no later than as_of; inside the question's period
when it names one; on one of the question's servers when it names some; with the question's
statuses or severities (the incident's current values) when it names some.
"""

import re
from datetime import datetime, timezone

from assistant import tools
from assistant.router import Route

VECTOR_K = 30
LEXICAL_K = 30
EXACT_K = 30
RRF_K = 60
MAX_CANDIDATES = 20
MAX_QUERY_WORDS = 32

_WORD = re.compile(r"[a-z0-9]+")


def query_words(question: str) -> str | None:
    """The question's words joined with OR (|) for to_tsquery, or None when it has none.

    Only letters and digits survive, so the text can never carry tsquery operators. PostgreSQL
    removes stop words and stems the rest with the 'english' configuration."""
    words: list[str] = []
    for word in _WORD.findall((question or "").lower()):
        if len(word) > 1 and word not in words:
            words.append(word)
    return " | ".join(words[:MAX_QUERY_WORDS]) or None


def _naive_utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(timezone.utc).replace(tzinfo=None)


def params_for(route: Route, vector_text: str, as_of: datetime) -> dict:
    t = route.time
    period = t is not None and t.kind == "period"
    return {
        "ks_vec": vector_text, "ks_q": query_words(route.question),
        "ks_ids": list(dict.fromkeys([*route.ips, *route.usernames])),
        "ks_asof": _naive_utc(as_of),
        "ks_from": _naive_utc(t.start) if period else None, "ks_to": _naive_utc(t.end) if period else None,
        "ks_servers": [s.id for s in route.servers],
        "ks_statuses": [s for s in route.statuses if s in tools.STATUSES],
        "ks_severities": [s for s in route.severities if s in tools.SEVERITIES],
        "ks_vk": VECTOR_K, "ks_lk": LEXICAL_K, "ks_ek": EXACT_K, "ks_rrf": RRF_K, "ks_n": MAX_CANDIDATES,
    }


# The documents a search may return. Rules and runbooks pass; incident documents pass the filters.
_ELIGIBLE = """FROM "KnowledgeDocument" kd
  LEFT JOIN "Incident" ki ON kd."sourceType" = 'INCIDENT' AND ki.id = kd."sourceId"
  WHERE (kd."organizationId" = %(org)s OR kd."organizationId" IS NULL)
    AND (kd."sourceType" <> 'INCIDENT' OR (
      ki.id IS NOT NULL AND ki."createdAt" <= %(ks_asof)s
      AND (%(ks_from)s::timestamp IS NULL OR ki."createdAt" >= %(ks_from)s::timestamp)
      AND (%(ks_to)s::timestamp IS NULL OR ki."createdAt" < %(ks_to)s::timestamp)
      AND (cardinality(%(ks_servers)s::text[]) = 0 OR kd."serverIds" && %(ks_servers)s::text[])
      AND (cardinality(%(ks_statuses)s::text[]) = 0 OR ki.status::text = ANY(%(ks_statuses)s::text[]))
      AND (cardinality(%(ks_severities)s::text[]) = 0 OR ki.severity::text = ANY(%(ks_severities)s::text[]))))"""

CTE = f"""ks_vec AS (
  SELECT kd.id, row_number() OVER (ORDER BY kd.embedding <=> %(ks_vec)s::vector, kd.id) AS rank,
         (kd.embedding <=> %(ks_vec)s::vector)::double precision AS distance
  {_ELIGIBLE}
  ORDER BY rank LIMIT %(ks_vk)s),
ks_lex AS (
  SELECT kd.id, row_number() OVER (
           ORDER BY ts_rank_cd(kd.tsv, to_tsquery('english', coalesce(%(ks_q)s::text, ''))) DESC, kd.id) AS rank
  {_ELIGIBLE}
    AND %(ks_q)s::text IS NOT NULL AND kd.tsv @@ to_tsquery('english', coalesce(%(ks_q)s::text, ''))
  ORDER BY rank LIMIT %(ks_lk)s),
ks_id AS (
  SELECT kd.id, 1::bigint AS rank
  {_ELIGIBLE}
    AND cardinality(%(ks_ids)s::text[]) > 0 AND kd.identifiers && %(ks_ids)s::text[]
  ORDER BY kd.id LIMIT %(ks_ek)s),
ks AS (
  SELECT u.id, sum(1.0 / (%(ks_rrf)s + u.rank))::double precision AS score, min(u.distance) AS distance,
         bool_or(u.src = 'vector') AS by_vector, bool_or(u.src = 'lexical') AS by_words,
         bool_or(u.src = 'exact') AS by_identifier
  FROM (SELECT id, rank, distance, 'vector' AS src FROM ks_vec
        UNION ALL SELECT id, rank, NULL::double precision, 'lexical' FROM ks_lex
        UNION ALL SELECT id, rank, NULL::double precision, 'exact' FROM ks_id) u
  GROUP BY u.id
  ORDER BY score DESC, u.id
  LIMIT %(ks_n)s)"""

EXPR = """json_build_object(
  'docs', (SELECT coalesce(json_agg(json_build_object(
             'docId', kd.id, 'sourceType', kd."sourceType", 'sourceId', kd."sourceId", 'chunk', kd."chunkIndex",
             'title', coalesce(ki.title, kd.title), 'content', kd.content,
             'severity', coalesce(ki.severity::text, kd.severity), 'status', coalesce(ki.status::text, kd.status),
             'occurredAt', kd."occurredAt", 'score', ks.score, 'distance', ks.distance,
             'byVector', ks.by_vector, 'byWords', ks.by_words, 'byIdentifier', ks.by_identifier)
           ORDER BY ks.score DESC, kd.id), '[]')
           FROM ks JOIN "KnowledgeDocument" kd ON kd.id = ks.id
           LEFT JOIN "Incident" ki ON kd."sourceType" = 'INCIDENT' AND ki.id = kd."sourceId"),
  'counts', json_build_object('vector', (SELECT count(*) FROM ks_vec), 'lexical', (SELECT count(*) FROM ks_lex),
                              'exact', (SELECT count(*) FROM ks_id)))"""


def part(route: Route, vector_text: str, as_of: datetime) -> tools.Part:
    """The search as one part of the tools' statement; its result is {"docs": [...], "counts": {...}}."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    return tools.Part("knowledge", EXPR, params_for(route, vector_text, as_of), [CTE])


def rrf(*ranked_lists: list[str], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion in Python, the same rule as the SQL (for tests and documentation):
    each list holds ids best first; an id's score is the sum of 1 / (k + rank)."""
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, doc_id in enumerate(ranked, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))

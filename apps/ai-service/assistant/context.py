"""The evidence sent to the model, under a size budget (R4, design section 5.9).

Order and budget:
  1. The tools' items (assistant/evidence.py): exact lists, counts and statuses. They are always
     kept whole; each tool already caps its rows (assistant/tools.py ROW_LIMIT, GROUP_LIMIT), and
     dropping one would make an exact answer incomplete.
  2. The hybrid search's documents (assistant/retrieval.py), best first, while they fit in what is
     left of TOTAL_CHARS. A document whose record the tools already returned is left out (the tool's
     item has the same record with exact fields). At most MAX_RUNBOOK_CHUNKS runbook part is kept.
Every item is at most evidence.ITEM_CHARS characters, cut text ending in "[truncated]".

The stored documents write times in UTC ("2026-12-13 11:41 UTC") and keep the status the incident
had when it was indexed; both are rewritten here: the time as the tools write it (local time with
UTC in brackets) and the status as the incident's current one.
"""

import re

from assistant import evidence as ev
from assistant import tools

TOTAL_CHARS = 6000  # about 1,500 tokens for Groq; a local model gets LOCAL_TOTAL_CHARS (R6)
LOCAL_TOTAL_CHARS = 4000
MAX_RUNBOOK_CHUNKS = 1
# A search document closer than this cosine distance counts as evidence for the no-evidence check.
# PROVISIONAL: set before any dev result; it is calibrated on dev questions only, from the C4 run's
# distances of relevant and other documents, and recorded with that run (design section 5.9).
MAX_DISTANCE = 0.65

_UTC_MINUTE = re.compile(r"\b(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC\b")
_STORED_STATUS = re.compile(r"\bstatus (OPEN|INVESTIGATING|RESOLVED)\b")


def _local_times(text: str, tz: str) -> str:
    return _UTC_MINUTE.sub(lambda m: ev.when(m.group(1), tz), text)


def _document_item(doc: dict, tz: str) -> ev.Evidence | None:
    kind, title = doc["sourceType"], doc.get("title") or ""
    text = doc.get("content") or ""
    if kind == "INCIDENT":
        if doc.get("status"):
            text = _STORED_STATUS.sub(f"status {doc['status']}", text, count=1)
        type_, source_id, label = ev.INCIDENT, doc["sourceId"], f"Incident {title}"
    elif kind == "RULE":
        type_, source_id, label = ev.RULE, doc["sourceId"], f"Rule {title}"
    elif kind == "RUNBOOK":
        type_, source_id, label = ev.RUNBOOK, f"{doc['sourceId']}#{doc.get('chunk', 0)}", f"Runbook {title}"
    else:
        return None
    return ev.Evidence("", type_, source_id, "search", ev.clean(label), ev.clean(_local_times(text, tz)))


def _size(item: ev.Evidence) -> int:
    return len(item.label) + len(item.text)


def select(tool_items: list[ev.Evidence], docs: list[dict], tz: str,
           total_chars: int = TOTAL_CHARS) -> tuple[list[ev.Evidence], dict]:
    """The tools' items, then the search's documents that fit; numbered E1..En in that order.
    Returns the items and what was left out (for the log and the evaluation)."""
    items = list(tool_items)
    seen = {item.key() for item in items if item.key() is not None}
    used = sum(_size(item) for item in items)
    stats = {"toolItems": len(items), "searchItems": 0, "duplicates": 0, "overBudget": 0, "runbooksSkipped": 0}
    runbooks = 0
    for doc in docs or []:
        item = _document_item(doc, tz)
        if item is None:
            continue
        if item.key() in seen:
            stats["duplicates"] += 1
            continue
        if item.type == ev.RUNBOOK and runbooks >= MAX_RUNBOOK_CHUNKS:
            stats["runbooksSkipped"] += 1
            continue
        if used + _size(item) > total_chars:
            stats["overBudget"] += 1
            continue
        items.append(item)
        seen.add(item.key())
        used += _size(item)
        runbooks += item.type == ev.RUNBOOK
        stats["searchItems"] += 1
    for n, item in enumerate(items, start=1):
        item.id = f"E{n}"
    stats["chars"] = used
    return items, stats


def insufficient(tool_results: list[tools.ToolResult], search: dict | None,
                 max_distance: float = MAX_DISTANCE, scoped: bool = False) -> bool:
    """True when nothing was found: every tool ran and found nothing (none found, no readings), and
    no search document matched a word or identifier of the question or came closer than
    max_distance. Then the answer is written without the model (design section 5.9). A tool that
    could not see its data is not "nothing found": the model then says that it cannot see it.

    scoped: the question is limited to servers or a period. Runbooks and rules then don't count: a
    runbook says how to handle a kind of problem and a rule says what is checked, not what happened
    on that server or in that period, and one matching a common word would otherwise hide that
    nothing was found."""
    if any(res.status not in (tools.NONE_FOUND, tools.NO_READINGS) for res in tool_results):
        return False
    for doc in (search or {}).get("docs", []):
        if scoped and doc.get("sourceType") in ("RUNBOOK", "RULE"):
            continue
        if doc.get("byWords") or doc.get("byIdentifier"):
            return False
        if doc.get("distance") is not None and doc["distance"] <= max_distance:
            return False
    return True


def insufficient_text(scope_line: str) -> str:
    return (f"I found no incidents, security events, metrics or rules matching your question ({scope_line}). "
            "Try a longer period, another server, or different words.")

"""Checks the model's answer against the evidence that was sent (R4, design section 5.13).

The model is asked to end each fact with the id of the evidence item it comes from, e.g. "[E2]".
This module:
  - keeps citations of items that were sent and removes any other (an invented "[E9]"), flagging
    the answer when it had to;
  - maps the kept ids to the records behind them, with a link to the page that shows the record;
  - lists the numbers in the answer that appear nowhere in the evidence, the question or the scope
    (the evaluation reads this list; nothing is removed, because a number can be a fair rewording);
  - rates the answer: "cited" when every fact line cites an item, "uncited" when none does, and
    "partly cited" otherwise. Section headings and the declining lines that need no evidence ("not
    available", "cannot see", "does not record") are not fact lines.
"""

import re

from assistant import evidence as ev

# A citation group: [E2] or [E2, E3]. The model sometimes writes full-width brackets (【E2】, ［E2］), a
# full-width comma, or puts a zero-width space inside; they count the same and are rewritten as [E2].
_SPACE = r"[\s\u200b\u200c\u200d\u2060\ufeff]*"
_GROUP = re.compile(rf"{_SPACE}[\[【［]{_SPACE}(E\d+(?:{_SPACE}[,;，]{_SPACE}E\d+)*){_SPACE}[\]】］]")
_ID = re.compile(r"E\d+")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?![\w])")
_HEADING = re.compile(r"^[A-Z][^.!?]{0,60}:\s*$")
_DECLINE = re.compile(r"\b(not available|cannot see|can't see|does not record|doesn't record|not recorded|"
                      r"no (?:data|evidence|record)|could not find|couldn't find|i found no|found no)\b", re.IGNORECASE)

# Pages that exist in the web app: /incidents?incident=<id> opens that incident expanded,
# /servers/<id> is the server's page.
LINKS = {
    ev.INCIDENT: "/incidents?incident={id}",
    ev.SERVER: "/servers/{id}",
    ev.RULE: "/rules",  # the Rules page has no link to one rule yet
}


def link(item: ev.Evidence) -> str | None:
    template = LINKS.get(item.type)
    return template.format(id=item.source_id) if template and item.source_id else None


def _clean_citations(text: str, sent: dict[str, ev.Evidence]) -> tuple[str, list[str], list[str]]:
    """The text with only valid citations, the valid ids in order of first use, and the removed ids."""
    used, removed = [], []

    def keep(match: re.Match) -> str:
        ids = _ID.findall(match.group(1))
        good = [i for i in ids if i in sent]
        removed.extend(i for i in ids if i not in sent)
        for i in good:
            if i not in used:
                used.append(i)
        return f" [{', '.join(good)}]" if good else ""

    return _GROUP.sub(keep, text), used, removed


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text)}


def _fact_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or _HEADING.match(line):
            continue
        if _DECLINE.search(line) and not _GROUP.search(line):
            continue
        lines.append(line)
    return lines


def check(answer: str, items: list[ev.Evidence], question: str = "", scope_line: str = "") -> dict:
    """{answer, citations, invalidCitations, flagged, unsupportedNumbers, groundedness}."""
    sent = {item.id: item for item in items}
    text, used, removed = _clean_citations(answer or "", sent)
    text = re.sub(r"[ \t]+\n", "\n", text).strip()

    known = _numbers(" ".join(f"{i.label} {i.text}" for i in items) + " " + question + " " + scope_line)
    without_ids = _GROUP.sub("", text)
    unsupported = sorted(_numbers(without_ids) - known, key=lambda n: (len(n), n))

    facts = _fact_lines(text)
    cited = [line for line in facts if _GROUP.search(line)]
    if not facts or len(cited) == len(facts):
        groundedness = "cited" if facts else "uncited"
    else:
        groundedness = "uncited" if not cited else "partly cited"

    citations = [{"id": i, "sourceType": sent[i].type, "sourceId": sent[i].source_id, "label": sent[i].label,
                  "link": link(sent[i])} for i in used]
    return {"answer": text, "citations": citations, "invalidCitations": sorted(set(removed)),
            "flagged": bool(removed), "unsupportedNumbers": unsupported, "groundedness": groundedness}

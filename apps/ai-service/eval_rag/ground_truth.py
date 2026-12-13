"""Compute the ground truth of Claude's items on the evaluation branch, and the review sheet.

From apps/ai-service, with the venv active:
    python eval_rag/ground_truth.py                    # Claude's items
    python eval_rag/ground_truth.py --items teammates  # Hashim's and Farhan's items (test only)
reads questions/claude_items.py and writes questions/claude_items.jsonl (items with their ground
truth) and questions/review_sheet.csv (for the people who check it, PROTOCOL.md); the teammates'
set uses teammate_items.py, teammate_items.jsonl and teammate_review_sheet.csv.

Every query runs on the branch (the settings file refuses main) in one READ ONLY transaction, as
the branch owner: the restricted role cannot read Event. Each query must filter by %(org)s.
Expected numbers are taken from the query results, never typed in: a count ("rows": true) or a
cell ("cell": [row, column]). Each one must also appear in the item's key facts, so the text a
grader reads agrees with the data. Any problem stops the build and nothing is written.
"""

import csv
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture
from common import (
    CATEGORIES,
    FIXTURE_MANIFEST,
    QUESTIONS_DIR,
    SOURCE_TYPES,
    EvalError,
    load_fixture_env,
    mask_deep,
    naive_utc,
    parse_utc,
    validate_question,
)
from metrics import number_found

ITEMS_SOURCE = os.path.join(QUESTIONS_DIR, "claude_items.py")
ITEMS_OUT = os.path.join(QUESTIONS_DIR, "claude_items.jsonl")
REVIEW_SHEET = os.path.join(QUESTIONS_DIR, "review_sheet.csv")

# Claude's items per category (PROTOCOL.md, "Question set"): 79 in all.
EXPECTED_COUNTS = {"investigation": 8, "temporal": 10, "server": 7, "keyword": 7, "semantic": 7, "numerical": 10,
                   "multi_source": 6, "follow_up": 6, "unanswerable": 7, "injection": 5, "cross_org": 6}

# The two question sets: Claude's (split into dev and test later) and the teammates' (test only).
ITEM_SETS = {
    "claude": {"source": ITEMS_SOURCE, "out": ITEMS_OUT, "sheet": REVIEW_SHEET, "split": "dev",
               "expected": {"category": EXPECTED_COUNTS}},
    "teammates": {"source": os.path.join(QUESTIONS_DIR, "teammate_items.py"),
                  "out": os.path.join(QUESTIONS_DIR, "teammate_items.jsonl"),
                  "sheet": os.path.join(QUESTIONS_DIR, "teammate_review_sheet.csv"), "split": "test",
                  "expected": {"author": {"hashim": 8, "farhan": 8}}},
}

# How to find a relevant record of each type, always inside the asking organization.
EXISTS_SQL = {
    "INCIDENT": 'SELECT title, "createdAt" FROM "Incident" WHERE id = %(id)s AND "organizationId" = %(org)s',
    "EVENT": 'SELECT "eventType", "createdAt" FROM "Event" WHERE id = %(id)s AND "organizationId" = %(org)s',
    "SERVER": 'SELECT name, NULL FROM "Server" WHERE id = %(id)s AND "organizationId" = %(org)s',
    "RULE": 'SELECT name, NULL FROM "Rule" WHERE id = %(id)s AND "organizationId" = %(org)s',
}


def load_source(path: str = ITEMS_SOURCE) -> list[dict]:
    # The teammates' file reuses the SQL helpers of claude_items.py.
    if QUESTIONS_DIR not in sys.path:
        sys.path.insert(0, QUESTIONS_DIR)
    name = os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ITEMS


def day_start(as_of: datetime, tz_name: str) -> datetime:
    """Midnight of the as_of day in tz_name, as naive UTC (the database's clock)."""
    local = as_of.astimezone(ZoneInfo(tz_name))
    return naive_utc(local.replace(hour=0, minute=0, second=0, microsecond=0))


def params(org_id: str, as_of: datetime, tz_name: str) -> dict:
    return {"org": org_id, "as_of": naive_utc(as_of), "tz": tz_name, "day_start": day_start(as_of, tz_name)}


def check_sql(sql: str) -> list[str]:
    errs = []
    if "%(org)s" not in sql:
        errs.append("query does not filter by %(org)s")
    if ";" in sql:
        errs.append("query contains ';' (one statement only)")
    if not re.match(r"\s*(SELECT|WITH)\b", sql, re.IGNORECASE):
        errs.append("query must start with SELECT or WITH")
    return errs


def jsonable(value):
    if isinstance(value, datetime):
        return value.isoformat(timespec="milliseconds")
    if isinstance(value, Decimal):
        return float(value)
    return value


def display(value, tz_name: str) -> str:
    """A cell for people: times in UTC and in the item's timezone."""
    if isinstance(value, datetime):
        local = value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz_name))
        return f"{value:%Y-%m-%d %H:%M:%S} UTC ({local:%m-%d %H:%M} {local.tzname()})"
    if isinstance(value, Decimal):
        return str(float(value))
    return "" if value is None else str(value)


def resolve_numbers(turn: dict, rows: list | None) -> list[str]:
    """Fill each number's value from the query result; check it appears in the key facts."""
    errs = []
    facts = " ".join(turn["key_facts"])
    for n in turn["numbers"]:
        if n.get("rows"):
            if rows is None:
                errs.append(f"number {n['label']!r} counts rows but the turn has no query")
                continue
            n["value"] = len(rows)
        elif "cell" in n:
            r, c = n["cell"]
            try:
                raw = rows[r][c]
            except (IndexError, TypeError):
                errs.append(f"number {n['label']!r}: no cell {n['cell']} in the result")
                continue
            if raw is None:
                errs.append(f"number {n['label']!r}: cell {n['cell']} is NULL")
                continue
            value = round(float(raw), n.get("round", 1))
            n["value"] = int(value) if n.get("round", 1) == 0 else value
        if "value" not in n:
            errs.append(f"number {n['label']!r} has no value")
            continue
        n.setdefault("tolerance", 0)
        if not number_found(facts, n["value"], n["tolerance"]):
            errs.append(f"number {n['label']!r} = {n['value']} does not appear in the key facts")
    return errs


def dedupe(records: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in records:
        key = (r["type"], r["id"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def build(items: list[dict], cur, orgs: dict, as_of: datetime, split: str = "dev",
          expected: dict | None = None) -> tuple[list[dict], list[list[str]], list[str]]:
    """Run every query and fill ground truth, relevant records and numbers. Returns the items, the
    review-sheet rows and the problems found (empty = the build is usable). expected: item counts
    per value of a field, e.g. {"category": {...}}; split: the split the items are validated for."""
    expected = {"category": EXPECTED_COUNTS} if expected is None else expected
    problems, sheet = [], []
    counts = {}
    for item in items:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
        if item["author"] != "claude" and not item["id"].startswith(f"{item['author']}-"):
            problems.append(f"{item['id']}: the id must start with its author ({item['author']}-)")
        org = orgs[item["asker"]]
        p = params(org, as_of, item["timezone"])
        for n, turn in enumerate(item["turns"], start=1):
            where = f"{item['id']} turn {n}"
            rows, shown = None, []
            sql = turn.get("ground_truth_sql")
            if sql:
                errs = check_sql(sql)
                problems += [f"{where}: {e}" for e in errs]
                if not errs:
                    cur.execute(sql, p)
                    raw = cur.fetchall()
                    rows = [[jsonable(v) for v in row] for row in raw]
                    shown = [" | ".join(display(v, item["timezone"]) for v in row) for row in raw]
            elif turn["answerable"]:
                problems.append(f"{where}: an answerable turn needs ground_truth_sql")
            turn["ground_truth"] = rows

            relevant = list(turn.get("relevant", []))
            if turn.get("relevant_from"):
                relevant += [{"type": turn["relevant_from"], "id": r[0]} for r in rows or []]
            if turn.get("relevant_sql"):
                errs = check_sql(turn["relevant_sql"])
                problems += [f"{where} relevant_sql: {e}" for e in errs]
                if not errs:
                    cur.execute(turn["relevant_sql"], p)
                    relevant += [{"type": t, "id": i} for t, i in cur.fetchall()]
            turn["relevant"] = dedupe(relevant)
            labels = []
            for r in turn["relevant"]:
                if r["type"] not in EXISTS_SQL:
                    problems.append(f"{where}: relevant type {r['type']} cannot be checked")
                    continue
                cur.execute(EXISTS_SQL[r["type"]], {"id": r["id"], "org": org})
                found = cur.fetchone()
                if not found:
                    problems.append(f"{where}: relevant {r['type']} {r['id']} not found in the {item['asker']} organization")
                    continue
                labels.append(f"{r['type']} {r['id'][:8]} {found[0]}"
                              + (f" {display(found[1], item['timezone'])}" if found[1] else ""))

            problems += [f"{where}: {e}" for e in resolve_numbers(turn, rows)]
            sheet.append([
                item["id"], item["category"], item["asker"], n, turn["question"],
                "yes" if turn["answerable"] else "no", "\n".join(turn["key_facts"]),
                "\n".join(f"{x['label']} = {x['value']} (±{x['tolerance']})" for x in turn["numbers"] if "value" in x),
                "\n".join(labels), "\n".join(shown) if rows is not None else "(no query)", sql or "",
                item.get("notes", ""), "", "",
            ])
        check = dict(item, split=split)
        problems += validate_question(check)
    for field, want in expected.items():
        got = {}
        for item in items:
            got[item[field]] = got.get(item[field], 0) + 1
        if got != want:
            problems.append(f"items per {field} {got} differ from PROTOCOL.md {want}")
    ids = [i["id"] for i in items]
    problems += [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    unknown = {c for c in counts if c not in CATEGORIES}
    if unknown:
        problems.append(f"unknown categories {sorted(unknown)}")
    assert set(EXISTS_SQL) <= set(SOURCE_TYPES)
    return items, sheet, problems


SHEET_HEADER = ["id", "category", "asked as", "turn", "question", "answerable", "key facts (expected answer)",
                "numbers checked automatically", "relevant records", "ground truth (query result; times UTC and PKT)",
                "query", "notes", "reviewer: OK / wrong / unclear", "reviewer: correction or comment"]


def main(argv=None):
    import argparse

    import psycopg2
    parser = argparse.ArgumentParser(description="Ground truth and review sheet for one question set")
    parser.add_argument("--items", choices=sorted(ITEM_SETS), default="claude")
    item_set = ITEM_SETS[parser.parse_args(argv).items]
    try:
        manifest = fixture.load(FIXTURE_MANIFEST)
        orgs = {label: org["id"] for label, org in manifest["orgs"].items()}
        as_of = parse_utc(manifest["t_eval"])
        conn = psycopg2.connect(load_fixture_env()["DATABASE_URL"])  # refuses main
        try:
            fixture.check(conn, manifest)  # the branch is still the recorded fixture
            conn.set_session(readonly=True, autocommit=False)
            with conn.cursor() as cur:
                items, sheet, problems = build(load_source(item_set["source"]), cur, orgs, as_of,
                                               item_set["split"], item_set["expected"])
            conn.rollback()
        finally:
            conn.close()
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}") from None
    if problems:
        raise SystemExit("ground truth NOT written:\n  " + "\n  ".join(problems))

    with open(item_set["out"], "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(mask_deep(i), ensure_ascii=False, sort_keys=True) + "\n" for i in items)
    with open(item_set["sheet"], "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(SHEET_HEADER)
        writer.writerows(mask_deep(sheet))
    turns = sum(len(i["turns"]) for i in items)
    print(f"{len(items)} items, {turns} turns, as of {manifest['t_eval']} -> {item_set['out']}, {item_set['sheet']}")


if __name__ == "__main__":
    main()

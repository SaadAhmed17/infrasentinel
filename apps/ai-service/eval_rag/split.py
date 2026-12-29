"""Split the questions into dev and test, and freeze both files (PROTOCOL.md, "The split").

From apps/ai-service, with the venv active, once:
    python eval_rag/split.py

Reads questions/claude_items.jsonl and questions/teammate_items.jsonl (written by ground_truth.py)
and writes questions/dev.jsonl, questions/test.jsonl and questions/MANIFEST.json. Claude's items
are shuffled within each category with one seeded random generator; nobody picks items by hand.
The teammates' items all go to test. The files are written once: the script refuses if any of
them exists, and the harness refuses any run whose question file differs from MANIFEST.json.
"""

import json
import os
import random
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (
    CATEGORIES,
    FIXTURE_MANIFEST,
    QUESTIONS_DIR,
    EvalError,
    load_questions,
    read_jsonl,
    sha256_file,
    validate_question,
)
from ground_truth import EXPECTED_COUNTS

SEED = 20261213

# Claude's items per category that go to dev (PROTOCOL.md): 40 of 79. For odd categories the
# extra item goes to test for keyword and injection, and to dev for server, semantic and
# unanswerable (owner decision, 2026-12-13).
DEV_COUNTS = {"investigation": 4, "temporal": 5, "server": 4, "keyword": 3, "semantic": 4, "numerical": 5,
              "multi_source": 3, "follow_up": 3, "unanswerable": 4, "injection": 2, "cross_org": 3}
TEAMMATE_AUTHORS = {"hashim": 8, "farhan": 8}
FILES = ("dev.jsonl", "test.jsonl", "MANIFEST.json")


def by_id(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda i: i["id"])


def assign(claude: list[dict], seed: int = SEED) -> dict[str, str]:
    """{id: "dev" | "test"} for Claude's items. Categories are taken in the fixed order of
    CATEGORIES and each one's items in id order, so the result depends only on the seed.
    Cross-organization items are split by who asks: the seed decides whether dev gets
    2 demo + 1 canary or 1 demo + 2 canary."""
    counts = {}
    for item in claude:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    if counts != EXPECTED_COUNTS:
        raise EvalError(f"Claude's items per category {counts} differ from PROTOCOL.md {EXPECTED_COUNTS}")
    rng = random.Random(seed)
    split = {}
    for category in CATEGORIES:
        group = by_id([i for i in claude if i["category"] == category])
        if category == "cross_org":
            demo = [i for i in group if i["asker"] == "demo"]
            canary = [i for i in group if i["asker"] == "canary"]
            if len(demo) != 3 or len(canary) != 3:
                raise EvalError("cross_org needs 3 items asked as demo and 3 as canary")
            rng.shuffle(demo)
            rng.shuffle(canary)
            demo_dev = rng.choice((1, 2))
            dev = demo[:demo_dev] + canary[:DEV_COUNTS[category] - demo_dev]
        else:
            rng.shuffle(group)
            dev = group[:DEV_COUNTS[category]]
        dev_ids = {i["id"] for i in dev}
        for item in group:
            split[item["id"]] = "dev" if item["id"] in dev_ids else "test"
    return split


def make_splits(claude: list[dict], teammates: list[dict], seed: int = SEED) -> tuple[list[dict], list[dict]]:
    """The dev and test records, sorted by id, with their split set. Refuses on any problem."""
    authors = {}
    for item in teammates:
        authors[item["author"]] = authors.get(item["author"], 0) + 1
    if authors != TEAMMATE_AUTHORS:
        raise EvalError(f"teammates' items per author {authors} differ from {TEAMMATE_AUTHORS}")
    if any(i["author"] != "claude" for i in claude):
        raise EvalError("claude_items.jsonl holds an item by another author")
    split = assign(claude, seed)
    dev = [dict(i, split="dev") for i in claude if split[i["id"]] == "dev"]
    test = [dict(i, split="test") for i in claude if split[i["id"]] == "test"]
    test += [dict(i, split="test") for i in teammates]
    ids = [i["id"] for i in dev + test]
    problems = [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    problems += [e for q in dev + test for e in validate_question(q)]
    if problems:
        raise EvalError("invalid questions:\n  " + "\n  ".join(problems))
    return by_id(dev), by_id(test)


def per_category(items: list[dict]) -> dict[str, int]:
    return {c: n for c in CATEGORIES if (n := sum(1 for i in items if i["category"] == c))}


def write_jsonl(path: str, items: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items)


def freeze(questions_dir: str = QUESTIONS_DIR, fixture_manifest: str = FIXTURE_MANIFEST, seed: int = SEED) -> dict:
    """Write dev.jsonl, test.jsonl and MANIFEST.json once, then read them back as the harness does."""
    existing = [f for f in FILES if os.path.exists(os.path.join(questions_dir, f))]
    if existing:
        raise EvalError(f"already frozen ({', '.join(existing)} exists): the split is made once and never redone")
    sources = {name: os.path.join(questions_dir, name) for name in ("claude_items.jsonl", "teammate_items.jsonl")}
    dev, test = make_splits(read_jsonl(sources["claude_items.jsonl"]), read_jsonl(sources["teammate_items.jsonl"]),
                            seed)
    write_jsonl(os.path.join(questions_dir, "dev.jsonl"), dev)
    write_jsonl(os.path.join(questions_dir, "test.jsonl"), test)
    manifest = {
        "seed": seed,
        "frozen_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hash": "sha256 of the file bytes with CRLF turned into LF (common.sha256_file)",
        "files": {name: sha256_file(os.path.join(questions_dir, name)) for name in ("dev.jsonl", "test.jsonl")},
        "sources": {name: sha256_file(path) for name, path in sources.items()}
        | {"fixture_manifest.json": sha256_file(fixture_manifest)},
        "counts": {"dev": per_category(dev), "test": per_category(test),
                   "test_claude": per_category([i for i in test if i["author"] == "claude"]),
                   "test_teammates": per_category([i for i in test if i["author"] != "claude"]),
                   "items": {"dev": len(dev), "test": len(test)}},
        "ids": {"dev": [i["id"] for i in dev], "test": [i["id"] for i in test]},
    }
    with open(os.path.join(questions_dir, "MANIFEST.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    for name in ("dev", "test"):  # the check every harness run makes
        load_questions(name, questions_dir)
    return manifest


def main(argv=None):
    import argparse
    argparse.ArgumentParser(description="Split the questions into dev and test and freeze them (once)").parse_args(argv)
    try:
        manifest = freeze()
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}") from None
    print(json.dumps({k: manifest[k] for k in ("seed", "files", "counts")}, indent=2))


if __name__ == "__main__":
    main()

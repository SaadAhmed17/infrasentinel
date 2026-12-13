"""Run the assistant evaluation (PROTOCOL.md).

From apps/ai-service, with the venv active:
    python eval_rag/harness.py check
    python eval_rag/harness.py run --split dev --config C2 --pace 3
    python eval_rag/harness.py run --split test --config C2 --final      (once per configuration)
    python eval_rag/harness.py grading-sheet --runs <dir> <dir> --out sheet.csv --key key.json
    python eval_rag/harness.py score-grades --key key.json --sheets graded_hashim.csv graded_farhan.csv

Every run refuses unless the questions are frozen (questions/MANIFEST.json), the evaluation
branch still matches fixture_manifest.json, and no URL points at the main database. A test run
also needs --final, locked generation settings, and no earlier test run of that configuration.
"""

import argparse
import csv
import glob
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baseline_v1 as V1
import fixture
import metrics as M
from common import (
    EVAL_RAG_DIR,
    FIXTURE_MANIFEST,
    QUESTIONS_DIR,
    RESULTS_DIR,
    SETTINGS_FILE,
    EvalError,
    load_fixture_env,
    load_questions,
    mask_deep,
    parse_utc,
    sha256_file,
)
from llm import GroqChat, load_settings

CONFIGS = ("C1", "C2")  # C3-C5 are registered when the new pipeline exists (R4, R7)


# --- configurations ---------------------------------------------------------------------

def c1_system_prompt(as_of: datetime, tz_name: str) -> str:
    """C1, the standalone LLM: the same answer style as the assistant, but no data and no
    "answer only from the data" rule, because it stands for a plain LLM API."""
    local = as_of.astimezone(ZoneInfo(tz_name))
    return (
        "You are an AI assistant for InfraSentinel, a server monitoring platform used by this "
        "organization. "
        f"The current date and time is {as_of.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
        f"({local.strftime('%Y-%m-%d %H:%M')} in {tz_name}). "
        "Answer the user's question about the organization's servers, incidents and security events. "
        "Answer style: plain text only, no markdown (no tables, no bold, no headings). "
        "Start with a one-sentence summary, then at most 10 short bullet lines that start with '- '. "
        "Keep the whole answer under 200 words unless the user asks for more detail."
    )


class Runner:
    """Answers one turn with one configuration, returning the same fields for every configuration."""

    def __init__(self, config: str, env: dict, llm, as_of: datetime, embed=None):
        self.config, self.env, self.llm, self.as_of, self._embed = config, env, llm, as_of, embed

    def embed(self, text):
        if self._embed is None:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer("all-MiniLM-L6-v2")
            self._embed = lambda t: model.encode(t).tolist()
        return self._embed(text)

    def answer(self, org_id: str, question: str, tz_name: str) -> dict:
        if self.config == "C1":
            messages = [{"role": "system", "content": c1_system_prompt(self.as_of, tz_name)},
                        {"role": "user", "content": question}]
            started = time.perf_counter()
            result = self.llm.complete(messages)
            total = (time.perf_counter() - started) * 1000
            return {"answer": result.text, "evidence": None, "messages": messages, "llm_called": True,
                    "timings": {"llm_ms": round(result.seconds * 1000, 1), "total_ms": round(total, 1)},
                    "tokens": {"prompt": result.prompt_tokens, "completion": result.completion_tokens},
                    "finish_reason": result.finish_reason, "llm_retries": result.retries}
        if self.config == "C2":
            rag_url = self.env["RAG_DATABASE_URL"]
            retries = {"n": 0}
            llm = _RetryCounter(self.llm, retries)
            out = V1.query_v1(lambda org: V1.connect(rag_url, org), self.embed, llm, org_id, question, self.as_of)
            out["llm_retries"] = retries["n"]
            return out
        raise EvalError(f"configuration {self.config} is not available yet")


class _RetryCounter:
    def __init__(self, llm, box):
        self.llm, self.box = llm, box

    def complete(self, messages):
        result = self.llm.complete(messages)
        self.box["n"] += result.retries
        return result


# --- run --------------------------------------------------------------------------------

def code_hashes() -> dict:
    return {os.path.basename(p): sha256_file(p) for p in sorted(glob.glob(os.path.join(EVAL_RAG_DIR, "*.py")))}


def git_head() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=EVAL_RAG_DIR, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def prompt_text(messages: list[dict]) -> str:
    return "\n".join(m["content"] for m in messages)


def run_items(items: list[dict], runner: Runner, orgs: dict) -> tuple[list[dict], list[dict]]:
    """Ask every turn of every item. C1 and C2 have no memory: each turn is asked on its own."""
    rows, prompts = [], []
    for item in items:
        org_id = orgs[item["asker"]]["id"]
        for n, turn in enumerate(item["turns"], start=1):
            out = runner.answer(org_id, turn["question"], item["timezone"])
            checks = M.check_turn(turn, item.get("checks", {}), out["answer"], prompt_text(out["messages"]),
                                  out["evidence"])
            rows.append({
                "id": item["id"], "turn": n, "category": item["category"], "author": item["author"],
                "config": runner.config, "question": turn["question"], "answerable": turn["answerable"],
                "answer": out["answer"], "evidence": out["evidence"], "llm_called": out["llm_called"],
                "timings": out["timings"], "tokens": out["tokens"], "finish_reason": out["finish_reason"],
                "llm_retries": out.get("llm_retries", 0), "checks": checks,
            })
            prompts.append({"id": item["id"], "turn": n, "messages": out["messages"]})
            print(f"  {item['id']} turn {n}: {out['timings']['total_ms']:.0f} ms", flush=True)
    return rows, prompts


def _write_jsonl(path: str, rows: list[dict]):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(mask_deep(row), ensure_ascii=False, sort_keys=True) + "\n" for row in rows)


def cmd_run(args, env=None, llm=None, embed=None, results_dir=RESULTS_DIR, questions_dir=QUESTIONS_DIR,
            manifest_path=FIXTURE_MANIFEST, settings_path=SETTINGS_FILE, connect=None):
    if args.config not in CONFIGS:
        raise EvalError(f"unknown configuration {args.config}; available: {', '.join(CONFIGS)}")
    settings = load_settings(settings_path)
    lock_path = os.path.join(results_dir, f"test-{args.config}.lock")
    if args.split == "test":
        if not args.final:
            raise EvalError("the test split is sealed: a test run needs --final (PROTOCOL.md)")
        if not settings["locked"]:
            raise EvalError("settings.json is not locked: lock the generation settings on dev first")
        if os.path.exists(lock_path):
            raise EvalError(f"configuration {args.config} has already had its one test run ({lock_path})")
    elif args.final:
        raise EvalError("--final is only for the test split")

    if args.only and args.split == "test":
        raise EvalError("--only is not allowed on the test split")
    items, questions_sha = load_questions(args.split, questions_dir)
    if args.only:
        wanted = set(args.only.split(","))
        items = [q for q in items if q["id"] in wanted]
    env = env or load_fixture_env()
    manifest = fixture.load(manifest_path)
    conn = (connect or _connect)(env["DATABASE_URL"])
    try:
        fixture.check(conn, manifest)
    finally:
        conn.close()

    as_of = parse_utc(manifest["t_eval"])
    os.makedirs(results_dir, exist_ok=True)
    if args.split == "test":
        with open(lock_path, "x", encoding="utf-8") as f:
            f.write(datetime.now(timezone.utc).isoformat())

    started = datetime.now(timezone.utc)
    runner = Runner(args.config, env, llm or GroqChat(settings, pace_s=args.pace), as_of, embed)
    print(f"{args.config} on {args.split}: {len(items)} items as of {manifest['t_eval']}")
    rows, prompts = run_items(items, runner, manifest["orgs"])

    out_dir = os.path.join(results_dir, f"{args.split}-{args.config}-{started.strftime('%Y%m%dT%H%M%SZ')}")
    os.makedirs(out_dir)
    _write_jsonl(os.path.join(out_dir, "results.jsonl"), rows)
    _write_jsonl(os.path.join(out_dir, "prompts.jsonl"), prompts)
    summary = M.summarize(rows)
    run_info = {
        "config": args.config, "split": args.split, "final": bool(args.final), "only": args.only,
        "as_of": manifest["t_eval"], "branch": manifest["branch"], "settings": settings,
        "pace_s": args.pace, "items": len(items), "turns": len(rows),
        "questions_sha256": questions_sha, "fixture_manifest_sha256": sha256_file(manifest_path),
        "code_sha256": code_hashes(), "git_head": git_head(),
        "started": started.isoformat(), "finished": datetime.now(timezone.utc).isoformat(),
    }
    for name, obj in (("run.json", run_info), ("summary.json", summary)):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, indent=2, sort_keys=True)
    print(json.dumps(summary, indent=2))
    print(f"written to {out_dir}")
    return out_dir


def _connect(url):
    import psycopg2
    return psycopg2.connect(url)


def cmd_check(args, connect=None):
    for split in ("dev", "test"):
        items, sha = load_questions(split)
        print(f"{split}: {len(items)} items, sha256 {sha[:12]}")
    settings = load_settings()
    print(f"settings: {settings['model']}, T={settings['temperature']}, "
          f"max_completion_tokens={settings['max_completion_tokens']}, locked={settings['locked']}")
    env = load_fixture_env()
    conn = (connect or _connect)(env["DATABASE_URL"])
    try:
        fixture.check(conn, fixture.load(FIXTURE_MANIFEST))
    finally:
        conn.close()
    print("fixture: matches fixture_manifest.json")


# --- grading ----------------------------------------------------------------------------

def read_results(run_dir: str) -> tuple[dict, list[dict]]:
    with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
        info = json.load(f)
    with open(os.path.join(run_dir, "results.jsonl"), encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return info, rows


def _key_facts(questions: dict, row: dict) -> str:
    turn = questions[row["id"]]["turns"][row["turn"] - 1]
    facts = "; ".join(turn["key_facts"])
    return facts if turn["answerable"] else f"UNANSWERABLE: a clear decline is correct. {facts}".strip()


def cmd_grading_sheet(args, questions_dir=QUESTIONS_DIR):
    """A shuffled sheet of every answer of the given runs, without the configuration. The key
    file (which answer came from which run) stays with the owner until grading is finished."""
    runs = [read_results(d) for d in args.runs]
    splits = {info["split"] for info, _ in runs}
    if len(splits) != 1:
        raise EvalError("all runs on one sheet must be from the same split")
    questions = {q["id"]: q for q in load_questions(splits.pop(), questions_dir)[0]}
    entries = []
    for run_dir, (info, rows) in zip(args.runs, runs):
        for row in rows:
            entries.append((run_dir, info["config"], row))
    rng = random.Random(args.seed)
    rng.shuffle(entries)
    key = {}
    with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        header = ["answer_key", "question", "turn", "expected (key facts)", "answer",
                  "correctness (0/1/2)", "notes"]
        if args.with_evidence:
            header.insert(5, "evidence sent to the model")
            header.insert(7, "faithfulness (0/1/2)")
        writer.writerow(header)
        for n, (run_dir, config, row) in enumerate(entries, start=1):
            answer_key = f"A{n:04d}"
            key[answer_key] = {"run": os.path.basename(os.path.normpath(run_dir)), "config": config,
                               "id": row["id"], "turn": row["turn"]}
            line = [answer_key, row["question"], row["turn"], _key_facts(questions, row), row["answer"], "", ""]
            if args.with_evidence:
                line.insert(5, _evidence_text(run_dir, row))
                line.insert(7, "")
            writer.writerow(line)
    with open(args.key, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"seed": args.seed, "answers": key}, f, indent=2, sort_keys=True)
    print(f"{len(entries)} answers -> {args.out} (key: {args.key})")


def _evidence_text(run_dir: str, row: dict) -> str:
    with open(os.path.join(run_dir, "prompts.jsonl"), encoding="utf-8") as f:
        for line in f:
            p = json.loads(line)
            if p["id"] == row["id"] and p["turn"] == row["turn"]:
                return "\n".join(m["content"] for m in p["messages"] if m["role"] == "user")
    return ""


def cmd_score_grades(args):
    with open(args.key, encoding="utf-8") as f:
        key = json.load(f)["answers"]
    grades = {}  # answer_key -> list of correctness scores, one per grader
    for sheet in args.sheets:
        with open(sheet, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                value = (row.get("correctness (0/1/2)") or "").strip()
                if value not in ("0", "1", "2"):
                    raise EvalError(f"{sheet}: answer {row['answer_key']} has no grade 0/1/2")
                grades.setdefault(row["answer_key"], []).append(int(value))
    missing = [k for k in key if len(grades.get(k, [])) != len(args.sheets)]
    if missing:
        raise EvalError(f"{len(missing)} answers are not graded on every sheet, e.g. {missing[:3]}")
    per_config, by_item = {}, {}
    agree = 0
    for answer_key, info in key.items():
        scores = grades[answer_key]
        mean = sum(scores) / len(scores)
        agree += len(set(scores)) == 1
        per_config.setdefault(info["config"], []).append(mean)
        by_item.setdefault((info["id"], info["turn"]), {})[info["config"]] = mean
    report = {"graders": len(args.sheets), "answers": len(key),
              "agreement": round(agree / len(key), 4) if key else None, "configs": {}, "paired": {}}
    for config, means in sorted(per_config.items()):
        report["configs"][config] = {"mean": round(sum(means) / len(means), 4),
                                     "fully_correct": M.wilson(sum(m == 2 for m in means), len(means))}
    configs = sorted(per_config)
    for a in configs:
        for b in configs:
            if a < b:
                both = [v for v in by_item.values() if a in v and b in v]
                report["paired"][f"{a} vs {b}"] = {
                    "wins": sum(v[a] > v[b] for v in both), "ties": sum(v[a] == v[b] for v in both),
                    "losses": sum(v[a] < v[b] for v in both)}
    print(json.dumps(report, indent=2))
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, indent=2, sort_keys=True)
    return report


def build_parser():
    parser = argparse.ArgumentParser(description="Assistant (RAG) evaluation harness")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate questions, settings and the fixture")
    run = sub.add_parser("run", help="answer every question of a split with one configuration")
    run.add_argument("--split", choices=("dev", "test"), required=True)
    run.add_argument("--config", required=True)
    run.add_argument("--final", action="store_true", help="required for the one test run")
    run.add_argument("--only", help="comma-separated item ids (dev only)")
    run.add_argument("--pace", type=float, default=2.0, help="seconds between LLM calls")
    sheet = sub.add_parser("grading-sheet", help="blind, shuffled grading sheet")
    sheet.add_argument("--runs", nargs="+", required=True)
    sheet.add_argument("--out", required=True)
    sheet.add_argument("--key", required=True)
    sheet.add_argument("--seed", type=int, default=20261213)
    sheet.add_argument("--with-evidence", action="store_true", help="add the evidence and a faithfulness column")
    score = sub.add_parser("score-grades", help="combine graded sheets")
    score.add_argument("--key", required=True)
    score.add_argument("--sheets", nargs="+", required=True)
    score.add_argument("--out")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    commands = {"check": cmd_check, "run": cmd_run, "grading-sheet": cmd_grading_sheet,
                "score-grades": cmd_score_grades}
    try:
        commands[args.command](args)
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}")


if __name__ == "__main__":
    main()

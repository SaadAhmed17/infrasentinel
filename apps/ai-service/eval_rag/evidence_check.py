"""Check that today's code builds exactly what a recorded dev run built, without calling the model.

From apps/ai-service, with the venv active:
    python eval_rag/evidence_check.py --run eval_rag/results/dev-C4.2-20261219T143652Z

R8 plan (approved 2026-12-25): before the sealed test runs, the frozen code must still build C4.2's dev
evidence exactly as in the gate run. Every turn of the recorded run is asked again on the run's own
evaluation branch (read-only, the restricted role, as of T_eval), in the same order and with the same
conversation memory. A stand-in model gives back the answer recorded for that turn, so no model is
called and no tokens are used. For every turn, the evidence, the route, the messages that would go to
the model and the answer are compared with the recorded ones, as the harness writes them (emails
masked, keys sorted).

It prints counts and the ids of turns that differ, never their content. It refuses anything but a
complete, full dev run: the test split stays sealed. Exit status 1 if any turn differs.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # apps/ai-service
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture
import harness as H
from common import (
    FIXTURE_MANIFEST,
    QUESTIONS_DIR,
    EvalError,
    host_of,
    load_branch_env,
    load_questions,
    mask_deep,
    parse_utc,
)
from llm import LLMResult

FIELDS = ("evidence", "route", "messages", "answer")


class ReplayLLM:
    """Stands in for the model: gives back the answer recorded for the current turn."""

    def __init__(self):
        self.row, self.calls = None, 0

    def complete(self, messages):
        self.calls += 1
        row = self.row
        text = row["answer"]
        if (row.get("route") or {}).get("fallback") and row.get("finish_reason") != "length":
            text = ""  # the model's answer was empty: the pipeline listed the evidence instead
        tokens = row.get("tokens") or {}
        return LLMResult(text, tokens.get("prompt"), tokens.get("completion"), 0.0, row.get("finish_reason"))


def _canonical(value) -> str:
    return json.dumps(mask_deep(value), ensure_ascii=False, sort_keys=True)


def _read_run_info(run_dir: str) -> dict:
    """run.json first, and nothing else unless it is a complete, full dev run."""
    with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as f:
        info = json.load(f)
    if info.get("split") != "dev":
        raise EvalError("only a dev run is checked: the test split stays sealed")
    if not info.get("complete") or info.get("only"):
        raise EvalError("needs a complete, full dev run (not a stopped run or a subset)")
    return info


def check_run(run_dir: str, env: dict, embed=None, questions_dir: str = QUESTIONS_DIR,
              manifest_path: str = FIXTURE_MANIFEST) -> dict:
    info = _read_run_info(run_dir)
    items, questions_sha = load_questions("dev", questions_dir)
    if questions_sha != info.get("questions_sha256"):
        raise EvalError("dev.jsonl differs from the one the run used")
    manifest = fixture.load(manifest_path)
    if manifest["t_eval"] != info.get("as_of"):
        raise EvalError("the fixture's T_eval differs from the run's")
    recorded = {(r["id"], r["turn"]): r for r in H._read_jsonl(os.path.join(run_dir, "results.jsonl"))}
    prompts = {(p["id"], p["turn"]): p["messages"] for p in H._read_jsonl(os.path.join(run_dir, "prompts.jsonl"))}
    order = [(item["id"], n) for item in items for n in range(1, len(item["turns"]) + 1)]
    if set(order) != set(recorded) or set(order) != set(prompts):
        raise EvalError("the run's turns are not the turns of dev.jsonl")

    replay = ReplayLLM()
    runner = H.Runner(info["config"], env, replay, parse_utc(manifest["t_eval"]), embed)
    runner.warm_up()
    sequence = iter(order)

    def before_turn():
        replay.row = recorded[next(sequence)]

    sent = {}

    def keep(row, prompt):  # what the harness would write to prompts.jsonl
        sent[(prompt["id"], prompt["turn"])] = prompt["messages"]

    rebuilt = H.run_items(items, runner, manifest["orgs"], write=keep, before_turn=before_turn)
    differ = {field: [] for field in FIELDS}
    for (item_id, n), row in zip(order, rebuilt):
        was = recorded[(item_id, n)]
        pairs = {"evidence": (row["evidence"], was.get("evidence")), "route": (row.get("route"), was.get("route")),
                 "messages": (sent[(item_id, n)], prompts[(item_id, n)]), "answer": (row["answer"], was.get("answer"))}
        for field, (now_value, then_value) in pairs.items():
            if _canonical(now_value) != _canonical(then_value):
                differ[field].append(f"{item_id}/{n}")
    return {"run": os.path.basename(os.path.normpath(run_dir)), "config": info["config"], "turns": len(order),
            "model_calls": replay.calls, "differ": differ,
            "eval_code_changed": sorted(name for name, digest in H.code_hashes().items()
                                        if (info.get("code_sha256") or {}).get(name) != digest)}


def print_report(report: dict) -> None:
    print(f"{report['config']} against {report['run']}: {report['turns']} turns rebuilt, no model called")
    for field in FIELDS:
        ids = report["differ"][field]
        print(f"  {field}: {report['turns'] - len(ids)}/{report['turns']} identical"
              + (f" (differ: {', '.join(ids)})" if ids else ""))
    changed = report["eval_code_changed"]
    print("  eval_rag scripts changed since the run: " + (", ".join(changed) if changed else "none"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="rebuild a recorded dev run's evidence without the model")
    parser.add_argument("--run", required=True, help="results folder of a complete, full dev run")
    args = parser.parse_args(argv)
    try:
        info = _read_run_info(args.run)
        branch = H.branch_for(info["config"])
        if info.get("evaluation_branch") not in (None, branch):
            raise EvalError(f"the run read the {info['evaluation_branch']} branch, but {info['config']} reads {branch}")
        env = load_branch_env(branch)
        print(f"reading the {branch} evaluation branch (read-only): DATABASE_URL {host_of(env['DATABASE_URL'])}, "
              f"RAG_DATABASE_URL {host_of(env['RAG_DATABASE_URL'])}")
        conn = H._connect(env["DATABASE_URL"])
        try:
            fixture.check(conn, fixture.load(FIXTURE_MANIFEST))
        finally:
            conn.close()
        report = check_run(args.run, env)
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}")
    print_report(report)
    if any(report["differ"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

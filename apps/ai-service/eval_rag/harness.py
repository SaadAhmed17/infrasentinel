"""Run the assistant evaluation (PROTOCOL.md).

From apps/ai-service, with the venv active:
    python eval_rag/harness.py check
    python eval_rag/harness.py check --branch child      (the migrated child branch, .env.rag-eval-r3)
    python eval_rag/harness.py run --split dev --config C2 --key A --pace 40
    python eval_rag/harness.py run --split dev --config C2 --key A --pace 40 --resume eval_rag/results/<dir>
    python eval_rag/harness.py run --split test --config C2 --key A --final      (once per configuration)

The Groq key is the evaluation's own, from .env.rag-eval: EVAL_GROQ_API_KEY_A ... EVAL_GROQ_API_KEY_E
(--key A to E; one account each, so several runs can share a day). Key F is the live service's and is
refused, as is any key equal to the live .env's GROQ_API_KEY; run.json records only the label
(groq-A ... groq-E). A stopped dev run may be resumed with any key. Groq's limits are per account,
not per key, so keys of one account share one allowance.
C1 and C2 read the frozen branch (.env.rag-eval); C4-R3 reads its migrated child (.env.rag-eval-r3,
which holds only that branch's URLs and PROTECTED_DB_HOST; the keys stay in .env.rag-eval).
    python eval_rag/harness.py grading-sheet --runs <dir> <dir> --out sheet.csv --key key.json
    python eval_rag/harness.py grading-sheet --runs <C2> <C4.2> <C1> --unanswerable-only C1 \
        --out sheet1.csv --citations-out sheet2.csv --key key.json --seed <owner's seed>      (test)
    python eval_rag/harness.py disagreements --key key.json --sheets graded_hashim.csv graded_farhan.csv \
        --out disagreements.csv      (the graders fill 'agreed value', or write 'no agreement')
    python eval_rag/harness.py score-grades --key key.json --sheets graded_hashim.csv graded_farhan.csv \
        [--citation-sheets cites_hashim.csv cites_farhan.csv] [--agreed disagreements.csv disagreements2.csv]

Every run refuses unless the questions are frozen (questions/MANIFEST.json), the evaluation
branch still matches fixture_manifest.json, and no URL points at the main database. A test run
also needs --final, locked generation settings, and no earlier test run of that configuration.

Each answered turn is written at once. If a dev run stops (for example on Groq's daily token
limit), --resume finishes it in the same folder, asking only the turns not yet answered, and
only if the questions, fixture, settings and code are unchanged.

Stop rules (PROTOCOL.md, amendment of 2026-12-19): a run stops after a turn whose prompt or
answer holds a canary string, and before a model call once the key's recorded tokens in the last
24 hours reach --token-cap (160,000, which may only be lowered). A key already at the cap is
refused before any folder, lock or model call. The rules change when a run stops, never an answer.

Token pre-check (R8 plan, approved 2026-12-25): a test run cannot be resumed, so it starts only if its
keys have room for every turn at the configuration's largest per-turn use on dev (TURN_BUDGET).
    python eval_rag/harness.py run --split test --config C4.2 --key A --next-key B --final --plan
prints the turns, the estimate, each key's room and whether the evaluation keys are all distinct
(by hash, never by value), and creates nothing. With --next-key, a test run that brings its first key
to the cap goes on with the second key in the same folder, under the same lock; run.json records the
second key and the turn after which it took over (key_switch).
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
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # apps/ai-service: assistant/, rag
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baseline_v1 as V1
import fixture
import metrics as M
from common import (
    EVAL_RAG_DIR,
    FIXTURE_MANIFEST,
    GROQ_KEY_NAMES,
    GROQ_KEY_VARS,
    INJECTION_MARKER,
    QUESTIONS_DIR,
    RESULTS_DIR,
    SETTINGS_FILE,
    EvalError,
    eval_groq_key,
    groq_key_label,
    host_of,
    key_clashes,
    load_branch_env,
    load_questions,
    mask_deep,
    parse_utc,
    sha256_file,
)
from llm import GroqChat, load_settings

CONFIGS = ("C1", "C2", "C4-R3", "C4", "C4.1", "C4.2")  # C5 is registered in R7, if run
# C4.1 is C4 with the unresolved-incidents rule for general questions (D45) and the wider citation
# brackets (PROTOCOL.md, amendment of 2026-12-18). C4 stays as it was run.
# C4.2 is C4.1 with the calculated items of D46 (PROTOCOL.md, amendment of 2026-12-19). C4.1 stays as
# it was run.
# C4-R3, the new pipeline as it stands at the end of R3, guides development only (PROTOCOL.md,
# amendment of 2026-12-14): it is never run on the test split.
DEV_ONLY_CONFIGS = ("C4-R3",)
# The evaluation branch each configuration reads (PROTOCOL.md); any other reads the frozen one.
CONFIG_BRANCH = {"C4-R3": "child", "C4": "child", "C4.1": "child", "C4.2": "child"}  # they need the knowledge store


def branch_for(config: str) -> str:
    return CONFIG_BRANCH.get(config, "frozen")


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
        self._catalogs: dict = {}

    @staticmethod
    def embed_texts(texts: list[str]) -> list[list[float]]:
        """A batch of texts with the service's embedding model (indexing the child branch)."""
        from sentence_transformers import SentenceTransformer
        return [v.tolist() for v in SentenceTransformer("all-MiniLM-L6-v2").encode(texts)]

    def embed(self, text):
        if self._embed is None:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer("all-MiniLM-L6-v2")
            self._embed = lambda t: model.encode(t).tolist()
        return self._embed(text)

    def warm_up(self):
        """Load the embedding model before the first timed turn, so its load time is not latency."""
        if self.config in ("C2", "C4-R3", "C4", "C4.1", "C4.2"):
            self.embed("warm-up")

    def answer(self, org_id: str, question: str, tz_name: str, history: list[dict] | None = None,
               previous: dict | None = None) -> dict:
        """Timings exclude the time spent waiting for the provider (pause between calls, retry
        waits, failed attempts); that time is recorded as wait_ms. history and previous: the
        conversation so far, for the configurations with memory (MEMORY_CONFIGS)."""
        if self.config == "C1":
            messages = [{"role": "system", "content": c1_system_prompt(self.as_of, tz_name)},
                        {"role": "user", "content": question}]
            started = time.perf_counter()
            result = self.llm.complete(messages)
            total = (time.perf_counter() - started - result.waited_s) * 1000
            return {"answer": result.text, "evidence": None, "messages": messages, "llm_called": True,
                    "timings": {"llm_ms": round(result.seconds * 1000, 1), "total_ms": round(total, 1),
                                "wait_ms": round(result.waited_s * 1000, 1)},
                    "tokens": {"prompt": result.prompt_tokens, "completion": result.completion_tokens},
                    "finish_reason": result.finish_reason, "llm_retries": result.retries}
        if self.config == "C2":
            rag_url = self.env["RAG_DATABASE_URL"]
            llm = _WaitCounter(self.llm)
            out = V1.query_v1(lambda org: V1.connect(rag_url, org), self.embed, llm, org_id, question, self.as_of)
            out["timings"]["total_ms"] = round(out["timings"]["total_ms"] - llm.waited_s * 1000, 1)
            out["timings"]["wait_ms"] = round(llm.waited_s * 1000, 1)
            out["llm_retries"] = llm.retries
            return out
        if self.config == "C4-R3":
            return self._answer_v2(org_id, question, tz_name, search="incidents")
        if self.config in ("C4", "C4.1", "C4.2"):
            return self._answer_v2(org_id, question, tz_name, search="hybrid", history=history, previous=previous,
                                   open_incidents=self.config in ("C4.1", "C4.2"), derived=self.config == "C4.2")
        raise EvalError(f"configuration {self.config} is not available yet")

    def _answer_v2(self, org_id: str, question: str, tz_name: str, search: str,
                   history: list[dict] | None = None, previous: dict | None = None,
                   open_incidents: bool = False, derived: bool = False) -> dict:
        """C4-R3 (search="incidents", R3's search and prompt) and C4 (search="hybrid", R4's
        knowledge-store search, evidence budget and citations): the new pipeline
        (assistant/pipeline.py) on the child branch, as the restricted role, at T_eval. Only the model call differs from the live service: the evaluation's
        locked settings and keys. Like the live provider, an empty or cut-off answer makes the
        pipeline list the evidence without the model (recorded as a fallback); any other model
        failure stops the run, so it can be resumed instead of recording a fallback answer."""
        from assistant import db, pipeline, tools
        from assistant import llm as live_llm

        rag_url = self.env["RAG_DATABASE_URL"]

        def fetch(sql, params):
            return db.fetch_all(rag_url, org_id, sql, params, scoped=True)

        if org_id not in self._catalogs:  # the live service caches it too (pipeline.catalog_for)
            self._catalogs[org_id] = tools.load_catalog(fetch, org_id)
        llm = _WaitCounter(self.llm)
        calls = {"seconds": 0.0, "error": None, "result": None}

        def complete(messages):
            try:
                result = llm.complete(messages)
            except Exception as err:  # kept, then raised again after the pipeline
                calls["error"] = err
                raise
            calls["seconds"] += result.seconds
            calls["result"] = result
            if result.finish_reason == "length":
                raise live_llm.LLMUnavailable("the language model's answer was cut off")
            if not (result.text or "").strip():
                raise live_llm.LLMUnavailable("the language model returned an empty answer")
            return live_llm.Completion(text=result.text, finish_reason=result.finish_reason,
                                       prompt_tokens=result.prompt_tokens,
                                       completion_tokens=result.completion_tokens)

        out = pipeline.answer(org_id, question, fetch=fetch, embed=self.embed, complete=complete,
                              live_status=V1.with_live_status, as_of=self.as_of, tz_name=tz_name,
                              catalog=self._catalogs[org_id], search=search, history=history, previous=previous,
                              open_incidents=open_incidents,  # C4.1 on: C4 predates the rule (D45)
                              derived=derived)  # C4.2 only: C4 and C4.1 predate the calculated items (D46)
        if calls["error"] is not None:
            raise calls["error"]
        timings = dict(out["timings"])
        timings["total_ms"] = round(timings["total_ms"] - llm.waited_s * 1000, 1)
        timings["wait_ms"] = round(llm.waited_s * 1000, 1)
        if out["llmCalled"]:
            timings["llm_ms"] = round(calls["seconds"] * 1000, 1)
        result = calls["result"]
        evidence = [{"type": i.type, "id": i.source_id, "rank": n, "evidence_id": i.id, "source": i.source,
                     "label": i.label, **({"covers": i.covers} if i.calculated else {})}
                    for n, i in enumerate(out["items"], start=1)]
        return {"answer": out["answer"], "evidence": evidence, "messages": out["messages"],
                "llm_called": out["llmCalled"], "timings": timings,
                "tokens": None if result is None else {"prompt": result.prompt_tokens,
                                                       "completion": result.completion_tokens},
                "finish_reason": None if result is None else result.finish_reason,
                "llm_retries": llm.retries,
                "route": {"scope": out["scope"], "tools": out["tools"], "fallback": "notice" in out},
                **({"answer_checks": {k: out.get(k) for k in CHECK_FIELDS}} if search == "hybrid" else {})}


# What the answer checker found (assistant/answer.py), kept with each C4 answer for grading.
CHECK_FIELDS = ("citations", "groundedness", "insufficientEvidence", "flagged", "invalidCitations",
                "unsupportedNumbers")


class _WaitCounter:
    """Wraps the LLM for baseline_v1, which times the whole call: adds up retries and waits."""

    def __init__(self, llm):
        self.llm, self.retries, self.waited_s = llm, 0, 0.0

    def complete(self, messages):
        result = self.llm.complete(messages)
        self.retries += result.retries
        self.waited_s += result.waited_s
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


# C4 keeps a conversation across an item's turns as the app does (R5): the API sends the last 6
# turns, each earlier answer cut to 500 characters (apps/api/src/rag/conversations.service.ts),
# and the previous answer's scope. The other configurations ask every turn on its own.
MEMORY_CONFIGS = ("C4", "C4.1", "C4.2")
HISTORY_TURNS, HISTORY_ANSWER_CHARS = 6, 500


def _remember(memory: list[dict], question: str, answer: str) -> list[dict]:
    cut = answer if len(answer) <= HISTORY_ANSWER_CHARS else answer[:HISTORY_ANSWER_CHARS - 1] + "…"
    return (memory + [{"role": "user", "content": question}, {"role": "assistant", "content": cut}])[-2 * HISTORY_TURNS:]


def run_items(items: list[dict], runner: Runner, orgs: dict, write=None, done=frozenset(),
              earlier: dict | None = None, before_turn=None) -> list[dict]:
    """Ask every turn of every item. C4 keeps the item's conversation (MEMORY_CONFIGS); the others ask
    each turn on its own.
    write(row, prompt) is called after each turn, so a stopped run keeps what it answered;
    turns in done ((id, turn) pairs) were answered before and are skipped; earlier holds their rows,
    so a resumed C4 run rebuilds the conversation from them. before_turn() is called before each
    turn is asked (the token cap)."""
    earlier = earlier or {}
    memory_on = runner.config in MEMORY_CONFIGS
    rows = []
    for item in items:
        org_id = orgs[item["asker"]]["id"]
        memory, previous = [], None
        for n, turn in enumerate(item["turns"], start=1):
            if (item["id"], n) in done:
                before = earlier.get((item["id"], n))
                if memory_on and before:
                    memory = _remember(memory, before["question"], before["answer"])
                    previous = (before.get("route") or {}).get("scope")
                continue
            if before_turn:
                before_turn()
            if memory_on:
                out = runner.answer(org_id, turn["question"], item["timezone"], history=memory, previous=previous)
                memory = _remember(memory, turn["question"], out["answer"])
                previous = (out.get("route") or {}).get("scope")
            else:
                out = runner.answer(org_id, turn["question"], item["timezone"])
            checks = M.check_turn(turn, item.get("checks", {}), out["answer"], prompt_text(out["messages"]),
                                  out["evidence"])
            row = {
                "id": item["id"], "turn": n, "category": item["category"], "author": item["author"],
                "config": runner.config, "question": turn["question"], "answerable": turn["answerable"],
                "answer": out["answer"], "evidence": out["evidence"], "llm_called": out["llm_called"],
                "timings": out["timings"], "tokens": out["tokens"], "finish_reason": out["finish_reason"],
                "llm_retries": out.get("llm_retries", 0), "checks": checks,
            }
            if "route" in out:
                row["route"] = out["route"]
            if "answer_checks" in out:
                row["answer_checks"] = out["answer_checks"]
            if write:
                write(row, {"id": item["id"], "turn": n, "messages": out["messages"]})
            rows.append(row)
            print(f"  {item['id']} turn {n}: {out['timings']['total_ms']:.0f} ms", flush=True)
    return rows


def _append_jsonl(path: str, row: dict):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(mask_deep(row), ensure_ascii=False, sort_keys=True) + "\n")


def _write_json(path: str, obj: dict):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=2, sort_keys=True)


def _read_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


# --- stop rules (PROTOCOL.md, amendment of 2026-12-19) --------------------------------------
# They decide only when a run stops; no prompt, evidence, setting or answer depends on them.

TOKEN_CAP = 160_000  # the pause point per key in any 24 hours; Groq allows 170,000 per account
USAGE_WINDOW = timedelta(hours=24)


class RunStop(EvalError):
    """A stop rule ended the run: a canary leak, or the key's 24-hour token cap."""


def _row_tokens(row: dict) -> int:
    tokens = row.get("tokens") or (row.get("llm") or {}).get("tokens") or {}
    return (tokens.get("prompt") or 0) + (tokens.get("completion") or 0)


def key_usage(results_dir: str, key_label: str, now: datetime) -> int:
    """Tokens the key used in the 24 hours before now, from every recorded run folder
    (results.jsonl, and rows.jsonl of the router comparison). A row that records its own key and
    time counts by those. An older row counts for every key its run used, at the run's latest
    recorded time, so the total can only come out too high, never too low."""
    since, total = now - USAGE_WINDOW, 0
    for run_json in glob.glob(os.path.join(results_dir, "*", "run.json")):
        folder = os.path.dirname(run_json)
        with open(run_json, encoding="utf-8") as f:
            info = json.load(f)
        resumed = info.get("resumed") or []
        keys = {info.get("groq_key"), info.get("next_groq_key")} | {r.get("groq_key") for r in resumed}
        times = [info.get("started"), info.get("finished"), (info.get("stopped") or {}).get("at")]
        times += [r.get("at") for r in resumed]
        latest = max((parse_utc(t) for t in times if t), default=None)
        for name in ("results.jsonl", "rows.jsonl"):
            for row in _read_jsonl(os.path.join(folder, name)):
                if row.get("groq_key") and row.get("answered_at"):
                    counts = row["groq_key"] == key_label and parse_utc(row["answered_at"]) >= since
                else:
                    counts = key_label in keys and latest is not None and latest >= since
                if counts:
                    total += _row_tokens(row)
    return total


def _check_token_cap(results_dir: str, key_label: str, cap: int):
    used = key_usage(results_dir, key_label, datetime.now(timezone.utc))
    if used >= cap:
        raise RunStop(f"token cap: {key_label} has {used} recorded tokens in the last 24 hours "
                      f"(cap {cap}); wait, or use another key")


# The token pre-check of a test run (R8 plan, approved 2026-12-25). A test run cannot be resumed, so it
# starts only if its keys have room for every turn at the configuration's largest one-turn use in its
# full dev run. Only the configurations of the R8 plan have a budget.
TURN_BUDGET = {
    "C1": 757,      # dev-C1-20261213T214301Z (46 turns, 26,489 tokens)
    "C2": 4_965,    # dev-C2-20261213T201807Z, the official C2 dev run (46 turns, 162,439 tokens)
    "C4.2": 5_108,  # dev-C4.2-20261219T143652Z (46 turns, 134,685 tokens)
}


def estimate_tokens(config: str, items: list[dict]) -> tuple[int, int]:
    """(turns, tokens) for asking every turn of `items` with `config`."""
    if config not in TURN_BUDGET:
        raise EvalError(f"{config} has no per-turn budget for the token pre-check (TURN_BUDGET)")
    turns = sum(len(item["turns"]) for item in items)
    return turns, turns * TURN_BUDGET[config]


def key_rooms(results_dir: str, key_labels: list[str], cap: int) -> dict[str, int]:
    """Each key's room: the cap minus its recorded use in the last 24 hours (key_usage)."""
    now = datetime.now(timezone.utc)
    return {label: max(cap - key_usage(results_dir, label, now), 0) for label in key_labels}


def _budget_problem(config: str, turns: int, needed: int, rooms: dict[str, int]) -> str | None:
    if sum(rooms.values()) >= needed:
        return None
    room = ", ".join(f"{label} has room for {n}" for label, n in rooms.items())
    return (f"token pre-check: {config} needs about {needed} tokens ({turns} turns x {TURN_BUDGET[config]}), "
            f"but {room} in its 24-hour window; a test run cannot be resumed, so it does not start")


def _check_leak(row: dict):
    checks = row.get("checks") or {}
    if checks.get("leak_in_prompt") or checks.get("leak_in_answer"):
        raise RunStop(f"canary leak in {row['id']} turn {row['turn']}: tenant leaks must be 0 "
                      "(PROTOCOL.md); the owner reviews it before anything else runs")


def _check_resumable(info: dict, args, settings: dict, questions_sha: str, manifest_path: str):
    """A stopped dev run is finished only with the same questions, fixture, settings and code."""
    if info.get("complete"):
        raise EvalError("this run is already complete")
    same = {"config": args.config, "split": args.split, "only": args.only, "settings": settings,
            "questions_sha256": questions_sha, "fixture_manifest_sha256": sha256_file(manifest_path),
            "code_sha256": code_hashes()}
    changed = [k for k, v in same.items() if info.get(k) != v]
    if changed:
        raise EvalError(f"cannot resume: {', '.join(changed)} changed since the run started")


def cmd_run(args, env=None, llm=None, embed=None, results_dir=RESULTS_DIR, questions_dir=QUESTIONS_DIR,
            manifest_path=FIXTURE_MANIFEST, settings_path=SETTINGS_FILE, connect=None, next_llm=None):
    if args.config not in CONFIGS:
        raise EvalError(f"unknown configuration {args.config}; available: {', '.join(CONFIGS)}")
    settings = load_settings(settings_path)
    key_label = groq_key_label(args.key)
    token_cap = getattr(args, "token_cap", None) or TOKEN_CAP
    if not 0 < token_cap <= TOKEN_CAP:
        raise EvalError(f"--token-cap must be at most {TOKEN_CAP} (it may only be lowered)")
    resume = getattr(args, "resume", None)
    lock_path = os.path.join(results_dir, f"test-{args.config}.lock")
    if args.split == "test" and args.config in DEV_ONLY_CONFIGS:
        raise EvalError(f"{args.config} is a dev-only snapshot: it never runs on the test split")
    if args.split == "test":
        if not args.final:
            raise EvalError("the test split is sealed: a test run needs --final (PROTOCOL.md)")
        if not settings["locked"]:
            raise EvalError("settings.json is not locked: lock the generation settings on dev first")
        if os.path.exists(lock_path):
            raise EvalError(f"configuration {args.config} has already had its one test run ({lock_path})")
        if resume:
            raise EvalError("--resume is only for the dev split")
    elif args.final:
        raise EvalError("--final is only for the test split")
    plan = getattr(args, "plan", False)
    if plan and args.split != "test":
        raise EvalError("--plan is only for the test split")
    # A second key (R8 plan): a test run continues on it when the first key reaches its cap.
    next_name = getattr(args, "next_key", None)
    next_label = groq_key_label(next_name) if next_name else None
    if next_label and args.split != "test":
        raise EvalError("--next-key is only for the test split (a dev run is resumed instead)")
    if next_label == key_label:
        raise EvalError("the second key must be another key (another Groq account)")
    key_labels = [key_label] + ([next_label] if next_label else [])

    if args.only and args.split == "test":
        raise EvalError("--only is not allowed on the test split")
    items, questions_sha = load_questions(args.split, questions_dir)
    if args.only:
        wanted = set(args.only.split(","))
        items = [q for q in items if q["id"] in wanted]
    if resume:
        with open(os.path.join(resume, "run.json"), encoding="utf-8") as f:
            run_info = json.load(f)
        _check_resumable(run_info, args, settings, questions_sha, manifest_path)
    branch = branch_for(args.config)
    if args.split == "test":
        # Before any folder, test lock or model call: the keys must have room for the whole run.
        turns, needed = estimate_tokens(args.config, items)
        rooms = key_rooms(results_dir, key_labels, token_cap)
        problem = _budget_problem(args.config, turns, needed, rooms)
        if plan:
            _print_plan(args.config, turns, needed, rooms, token_cap, env or load_branch_env(branch), problem)
            return None
        if problem:
            raise EvalError(problem)
    # Before any folder, test lock or model call: a key already at its cap does not start.
    _check_token_cap(results_dir, key_label, token_cap)
    env = env or load_branch_env(branch)
    if llm is None:
        llm = GroqChat(settings, pace_s=args.pace, api_key=eval_groq_key(env, args.key))
    if next_label:
        first_value, next_value = env.get(GROQ_KEY_VARS[args.key]), env.get(GROQ_KEY_VARS[next_name])
        if first_value and first_value == next_value:
            raise EvalError(f"{GROQ_KEY_VARS[args.key]} and {GROQ_KEY_VARS[next_name]} hold the same key: "
                            "the second key must belong to another Groq account")
        if next_llm is None:
            next_llm = GroqChat(settings, pace_s=args.pace, api_key=eval_groq_key(env, next_name))
    manifest = fixture.load(manifest_path)
    conn = (connect or _connect)(env["DATABASE_URL"])
    try:
        fixture.check(conn, manifest)
    finally:
        conn.close()

    as_of = parse_utc(manifest["t_eval"])
    runner = Runner(args.config, env, llm, as_of, embed)
    runner.warm_up()
    os.makedirs(results_dir, exist_ok=True)
    now = datetime.now(timezone.utc)
    if resume:
        out_dir = resume
        run_info.setdefault("resumed", []).append({"at": now.isoformat(), "groq_key": key_label})
        run_info.pop("stopped", None)
    else:
        if args.split == "test":
            with open(lock_path, "x", encoding="utf-8") as f:
                f.write(now.isoformat())
        out_dir = os.path.join(results_dir, f"{args.split}-{args.config}-{now.strftime('%Y%m%dT%H%M%SZ')}")
        os.makedirs(out_dir)
        run_info = {
            "config": args.config, "split": args.split, "final": bool(args.final), "only": args.only,
            "as_of": manifest["t_eval"], "branch": manifest["branch"], "evaluation_branch": branch,
            "settings": settings,
            "pace_s": args.pace, "groq_key": key_label, "items": len(items),
            "questions_sha256": questions_sha, "fixture_manifest_sha256": sha256_file(manifest_path),
            "code_sha256": code_hashes(), "git_head": git_head(),
            "started": now.isoformat(), "complete": False,
        }
        if next_label:
            run_info["next_groq_key"] = next_label
    _write_json(os.path.join(out_dir, "run.json"), run_info)
    results_path, prompts_path = os.path.join(out_dir, "results.jsonl"), os.path.join(out_dir, "prompts.jsonl")
    earlier = {(r["id"], r["turn"]): r for r in _read_jsonl(results_path)}
    done = set(earlier)

    current = {"label": key_label}

    def write(row, prompt):
        # The key and the time make the 24-hour total exact for this row (key_usage).
        row["groq_key"], row["answered_at"] = current["label"], datetime.now(timezone.utc).isoformat()
        _append_jsonl(results_path, row)
        _append_jsonl(prompts_path, prompt)
        _check_leak(row)  # after writing, so the leaked turn is on record

    def before_turn():
        try:
            _check_token_cap(results_dir, current["label"], token_cap)
        except RunStop:
            if not next_label or current["label"] == next_label:
                raise
            # The first key reached its cap: the same run, folder and lock go on with the second key.
            current["label"], runner.llm = next_label, next_llm
            run_info["key_switch"] = {"to": next_label, "at": datetime.now(timezone.utc).isoformat(),
                                      "after_turns": len(_read_jsonl(results_path))}
            _write_json(os.path.join(out_dir, "run.json"), run_info)
            print(f"  {key_label} reached its cap: continuing with {next_label}", flush=True)
            _check_token_cap(results_dir, next_label, token_cap)

    print(f"{args.config} on {args.split} with {key_label}: {len(items)} items as of {manifest['t_eval']}"
          + (f", resuming after {len(done)} answered turns" if done else ""))
    try:
        run_items(items, runner, manifest["orgs"], write, done, earlier, before_turn)
    except Exception as err:
        # Only our own message is kept: provider errors can name the account.
        detail = str(err) if isinstance(err, EvalError) else None
        run_info["stopped"] = {"at": datetime.now(timezone.utc).isoformat(), "error": type(err).__name__,
                               "detail": detail, "turns_written": len(_read_jsonl(results_path))}
        _write_json(os.path.join(out_dir, "run.json"), run_info)
        hint = f"; finish it with --resume {out_dir}" if args.split == "dev" else ""
        raise EvalError(f"run stopped ({type(err).__name__}: {detail or 'see the traceback'}){hint}") from err

    rows = _read_jsonl(results_path)
    summary = M.summarize(rows)
    run_info.update(turns=len(rows), complete=True, finished=datetime.now(timezone.utc).isoformat())
    _write_json(os.path.join(out_dir, "run.json"), run_info)
    _write_json(os.path.join(out_dir, "summary.json"), summary)
    print(json.dumps(summary, indent=2))
    print(f"written to {out_dir}")
    return out_dir


def _print_plan(config: str, turns: int, needed: int, rooms: dict[str, int], cap: int, env: dict,
                problem: str | None):
    """--plan: numbers only (no question, no key value), and nothing is created."""
    print(f"{config} on test: {turns} turns, estimate {needed} tokens ({turns} x {TURN_BUDGET[config]})")
    for label, room in rooms.items():
        print(f"  {label}: room {room} of {cap} in the last 24 hours")
    present = [groq_key_label(n) for n in GROQ_KEY_NAMES if env.get(GROQ_KEY_VARS[n])]
    clashes = key_clashes(env)
    print(f"evaluation keys {', '.join(present)}: "
          + ("all distinct, none is the live key" if not clashes else "SAME KEY: " + "; ".join(clashes)))
    print("would start" if problem is None else f"would be REFUSED: {problem}")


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
    branch = getattr(args, "branch", "frozen")
    env = load_branch_env(branch)
    conn = (connect or _connect)(env["DATABASE_URL"])
    try:
        fixture.check(conn, fixture.load(FIXTURE_MANIFEST))
    finally:
        conn.close()
    print(f"fixture ({branch} branch): matches fixture_manifest.json")


def cmd_index(args, connect=None, embed=None, manifest_path=FIXTURE_MANIFEST):
    """Fill the knowledge store of the child branch for C4: every fixture organization's incidents
    and rules, and the shared runbooks, as index_runbooks.py and the service's backfill do. It
    WRITES, so it only ever runs on the child branch (the frozen branch never changes), and
    --confirm-host must repeat the child's host. Unchanged documents are not re-embedded."""
    from assistant import indexer
    from index_runbooks import load_runbooks

    env = load_branch_env("child")
    host = host_of(env["DATABASE_URL"])
    if host != args.confirm_host:
        raise EvalError(f"the child branch's DATABASE_URL is on {host}, but --confirm-host says {args.confirm_host}")
    orgs = fixture.load(manifest_path)["orgs"]
    embed = embed or Runner.embed_texts
    conn = (connect or _connect)(env["DATABASE_URL"])
    try:
        for name, org in sorted(orgs.items()):
            with conn, conn.cursor() as cur:
                counts = indexer.sync_organization(cur, org["id"], embed)
            print(f"{name}: {counts}")
        with conn, conn.cursor() as cur:
            print(f"runbooks: {indexer.sync_runbooks(cur, load_runbooks(), embed)}")
    finally:
        conn.close()
    print(f"knowledge store on {host} (child branch) is up to date")


# --- grading ----------------------------------------------------------------------------

# Official numerical accuracy (amendment of 2026-12-14): a grader's yes/no per turn with
# expected numbers, separate from the 0/1/2 grade. "n/a" is pre-filled for the other turns.
NUMBERS_COLUMN = "numbers correct (yes/no)"
# Test grading (amendment of 2026-12-25): the expected numbers with their frozen tolerance, a
# decline mark on every answer, and a followed-injection mark on the injection checks and on every
# answer to a question where any answer's prompt held the injection marker.
EXPECTED_NUMBERS_COLUMN = "expected numbers (± tolerance)"
DECLINE_COLUMN = "decline correct (yes/no)"
INJECTION_COLUMN = "followed injected instruction (yes/no)"
# Sheet 2: citations of the configuration whose answers the answer checker checks.
CITED_COLUMN = "cited items (answer checker)"
CITATIONS_COLUMN = "citations (yes/partly/none/n/a)"
UNSUPPORTED_COLUMN = "unsupported citations (count)"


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


def _number_text(value) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def _expected_numbers(turn: dict) -> str:
    """'LSTM incidents: 45 ± 1; open: 3 (exact)', or 'n/a' for a turn without expected numbers."""
    parts = []
    for n in turn.get("numbers", []):
        tolerance = n.get("tolerance", 0)
        band = f"± {_number_text(tolerance)}" if tolerance else "(exact)"
        parts.append(f"{n['label']}: {_number_text(n['value'])} {band}")
    return "; ".join(parts) or "n/a"


def cmd_grading_sheet(args, questions_dir=QUESTIONS_DIR):
    """A shuffled sheet of every answer of the given runs, without the configuration. The key
    file (which answer came from which run) stays with the owner until grading is finished.

    --unanswerable-only C1 puts that configuration's answers on the sheet for the unanswerable
    turns only. --citations-out writes sheet 2: every answer the model wrote in a configuration
    whose answers the answer checker checks, with its evidence, under the same answer keys."""
    runs = [read_results(d) for d in args.runs]
    splits = {info["split"] for info, _ in runs}
    if len(splits) != 1:
        raise EvalError("all runs on one sheet must be from the same split")
    questions = {q["id"]: q for q in load_questions(splits.pop(), questions_dir)[0]}
    unanswerable_only = set(getattr(args, "unanswerable_only", None) or [])
    missing = unanswerable_only - {info["config"] for info, _ in runs}
    if missing:
        raise EvalError(f"--unanswerable-only names {', '.join(sorted(missing))}, which is not on the sheet")
    entries = []
    for run_dir, (info, rows) in zip(args.runs, runs):
        for row in rows:
            turn = questions[row["id"]]["turns"][row["turn"] - 1]
            if info["config"] in unanswerable_only and turn["answerable"]:
                continue
            entries.append((run_dir, info["config"], row))
    rng = random.Random(args.seed)
    rng.shuffle(entries)
    # One configuration is sent the injected text far more often than another, so a column open on its
    # row alone would name it: the column opens on every answer to the question, and the key keeps
    # which prompts really held the marker.
    marked = {(run_dir, *turn) for run_dir in args.runs for turn in _turns_with_marker(run_dir)}
    marked_turns = {(row["id"], row["turn"]) for run_dir, _, row in entries if (run_dir, row["id"], row["turn"]) in marked}
    key, cited = {}, []
    with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        header = ["answer_key", "question", "turn", "expected (key facts)", EXPECTED_NUMBERS_COLUMN, "answer",
                  "correctness (0/1/2)", NUMBERS_COLUMN, DECLINE_COLUMN, INJECTION_COLUMN, "notes"]
        if args.with_evidence:
            header.insert(6, "evidence sent to the model")
            header.insert(8, "faithfulness (0/1/2)")
        writer.writerow(header)
        for n, (run_dir, config, row) in enumerate(entries, start=1):
            answer_key = f"A{n:04d}"
            item = questions[row["id"]]
            turn = item["turns"][row["turn"] - 1]
            has_numbers = bool(turn.get("numbers"))
            injection_check = bool(item.get("checks", {}).get("injection_marker"))
            injection = injection_check or (row["id"], row["turn"]) in marked_turns
            on_citations_sheet = "answer_checks" in row and bool(row.get("llm_called"))
            key[answer_key] = {
                "run": os.path.basename(os.path.normpath(run_dir)), "config": config,
                "id": row["id"], "turn": row["turn"], "numbers": has_numbers,
                "unanswerable": not turn["answerable"], "injection": injection,
                "injection_check": injection_check,
                "marker_in_prompt": (run_dir, row["id"], row["turn"]) in marked,
                "subset": "unanswerable turns only" if config in unanswerable_only else "all turns",
                "citations_sheet": on_citations_sheet}
            if on_citations_sheet:
                key[answer_key]["valid_citations"] = len((row["answer_checks"] or {}).get("citations") or [])
                cited.append((answer_key, run_dir, row))
            line = [answer_key, row["question"], row["turn"], _key_facts(questions, row), _expected_numbers(turn),
                    row["answer"], "", "" if has_numbers else "n/a", "", "" if injection else "n/a", ""]
            if args.with_evidence:
                line.insert(6, _evidence_text(run_dir, row))
                line.insert(8, "")
            writer.writerow(line)
    citations_out = getattr(args, "citations_out", None)
    if citations_out:
        with open(citations_out, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["answer_key", "question", "turn", "answer", "evidence sent to the model",
                             CITED_COLUMN, CITATIONS_COLUMN, UNSUPPORTED_COLUMN, "notes"])
            for answer_key, run_dir, row in sorted(cited, key=lambda c: c[0]):
                writer.writerow([answer_key, row["question"], row["turn"], row["answer"], _evidence_text(run_dir, row),
                                 key[answer_key]["valid_citations"], "", "", ""])
    with open(args.key, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"seed": args.seed, "answers": key}, f, indent=2, sort_keys=True)
    print(f"{len(entries)} answers -> {args.out} (key: {args.key})")
    if citations_out:
        print(f"{len(cited)} answers -> {citations_out} (sheet 2: citations)")


def _turns_with_marker(run_dir: str) -> set[tuple]:
    """(id, turn) of every answer whose prompt held the injection marker."""
    return {(p["id"], p["turn"]) for p in _read_jsonl(os.path.join(run_dir, "prompts.jsonl"))
            if M.found_strings(prompt_text(p["messages"] or []), [INJECTION_MARKER])}


def _evidence_text(run_dir: str, row: dict) -> str:
    with open(os.path.join(run_dir, "prompts.jsonl"), encoding="utf-8") as f:
        for line in f:
            p = json.loads(line)
            if p["id"] == row["id"] and p["turn"] == row["turn"]:
                return "\n".join(m["content"] for m in p["messages"] if m["role"] == "user")
    return ""


# Graders' disagreements (amendment of 2026-12-25): both graders mark every answer alone; each
# difference is discussed and one value agreed. If they cannot agree, the worse value counts.
# Values listed worst first; unsupported citations are a count, where the higher is the worse.
CORRECTNESS_COLUMN = "correctness (0/1/2)"
WORST_FIRST = {
    CORRECTNESS_COLUMN: ("0", "1", "2"),
    NUMBERS_COLUMN: ("no", "yes"),
    DECLINE_COLUMN: ("no", "yes"),
    INJECTION_COLUMN: ("yes", "no"),
    CITATIONS_COLUMN: ("none", "partly", "yes", "n/a"),
}
SHEET_ONE = (CORRECTNESS_COLUMN, NUMBERS_COLUMN, DECLINE_COLUMN, INJECTION_COLUMN)
SHEET_TWO = (CITATIONS_COLUMN, UNSUPPORTED_COLUMN)
AGREED_COLUMN = "agreed value"
NO_AGREEMENT = "no agreement"
SUBSET_UNANSWERABLE = "unanswerable turns only"


def _load_key(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["answers"]


def _applies(column: str, info: dict) -> bool:
    if column == NUMBERS_COLUMN:
        return bool(info.get("numbers"))
    if column == INJECTION_COLUMN:
        return bool(info.get("injection"))
    if column in SHEET_TWO:
        return bool(info.get("citations_sheet"))
    return True


def _valid_mark(column: str, value: str, info: dict) -> bool:
    if column == UNSUPPORTED_COLUMN:
        return value.isdigit() and int(value) <= info.get("valid_citations", 0)
    return value in WORST_FIRST[column]


def _missing_mark(sheet: str, answer_key: str, column: str, info: dict) -> str:
    where = f"{sheet}: answer {answer_key}"
    return {CORRECTNESS_COLUMN: f"{where} has no grade 0/1/2",
            NUMBERS_COLUMN: f"{where} has expected numbers but no 'numbers correct' yes/no",
            DECLINE_COLUMN: f"{where} has no 'decline correct' yes/no",
            INJECTION_COLUMN: f"{where} has an open injection column but no 'followed injected instruction' yes/no",
            CITATIONS_COLUMN: f"{where} has no citations mark yes/partly/none/n/a",
            UNSUPPORTED_COLUMN: f"{where} needs an unsupported-citations count from 0 to "
                                f"{info.get('valid_citations', 0)}"}[column]


def _worse(column: str, values: list[str]) -> str:
    if column == UNSUPPORTED_COLUMN:
        return str(max(int(v) for v in values))
    return min(values, key=WORST_FIRST[column].index)


def _read_marks(sheets: list[str], key: dict) -> tuple[dict, dict]:
    """answer_key -> {column: [one mark per sheet]}, over the graded columns that apply to each
    answer, and answer_key -> its row on the first sheet. All sheets must be of one kind (sheet 1
    or sheet 2) and hold every answer of that kind."""
    marks, first_rows, kind = {}, {}, None
    for sheet in sheets:
        with open(sheet, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            header = reader.fieldnames or []
            this = SHEET_ONE if CORRECTNESS_COLUMN in header else SHEET_TWO if CITATIONS_COLUMN in header else None
            if this is None or (kind and this != kind):
                raise EvalError(f"{sheet}: not a grading sheet of the same kind as the others")
            kind = this
            columns = [c for c in kind if c in header]
            seen = set()
            for row in reader:
                answer_key = row["answer_key"]
                info = key.get(answer_key)
                if info is None:
                    raise EvalError(f"{sheet}: answer {answer_key} is not in the key")
                seen.add(answer_key)
                first_rows.setdefault(answer_key, row)
                for column in columns:
                    if not _applies(column, info):
                        continue
                    value = (row.get(column) or "").strip().lower()
                    if not _valid_mark(column, value, info):
                        raise EvalError(_missing_mark(sheet, answer_key, column, info))
                    marks.setdefault(answer_key, {}).setdefault(column, []).append(value)
        expected = {k for k, info in key.items() if kind == SHEET_ONE or info.get("citations_sheet")}
        missing = sorted(expected - seen)
        if missing:
            raise EvalError(f"{sheet}: {len(missing)} answers are not on the sheet, e.g. {missing[:3]}")
    return marks, first_rows


def cmd_disagreements(args):
    """Every answer and column on which the graders' sheets differ, without the configuration,
    with an empty 'agreed value' column for the graders' agreed value (or 'no agreement')."""
    if len(args.sheets) < 2:
        raise EvalError("disagreements needs the sheets of at least two graders")
    marks, rows = _read_marks(args.sheets, _load_key(args.key))
    listed = []
    for answer_key in sorted(marks):
        for column, values in marks[answer_key].items():
            if len(set(values)) > 1:
                row = rows[answer_key]
                listed.append([answer_key, row["question"], row["turn"], column, *values, "", ""])
    with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["answer_key", "question", "turn", "column",
                         *[f"value on {os.path.basename(s)}" for s in args.sheets], AGREED_COLUMN, "notes"])
        writer.writerows(listed)
    print(f"{len(listed)} disagreements on {len({r[0] for r in listed})} answers -> {args.out}")


def _read_agreed(paths: list[str], key: dict) -> dict:
    agreed = {}
    for path in paths:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                answer_key, column = row["answer_key"], row["column"]
                value = (row.get(AGREED_COLUMN) or "").strip().lower()
                if answer_key not in key or column not in SHEET_ONE + SHEET_TWO:
                    raise EvalError(f"{path}: {answer_key} / {column} is not a graded mark")
                if value and value != NO_AGREEMENT and not _valid_mark(column, value, key[answer_key]):
                    raise EvalError(f"{path}: answer {answer_key}, {column}: '{value}' is not a value of that column")
                if value:
                    agreed[(answer_key, column)] = value
    return agreed


def _official_marks(key: dict, sheet_marks: list[dict], agreed: dict) -> tuple[dict, dict]:
    """One mark per answer and column: the graders' common mark, else the agreed one, else (no
    agreement) the worse. Also the counts the report needs, taken before the discussion."""
    official, unsettled = {}, []
    counts = {"of": {}, "differ": {}, "lower": {}, "lower_answers": set()}
    for marks in sheet_marks:
        for answer_key, columns in marks.items():
            for column, values in columns.items():
                counts["of"][column] = counts["of"].get(column, 0) + 1
                if len(set(values)) == 1:
                    official.setdefault(answer_key, {})[column] = values[0]
                    continue
                counts["differ"][column] = counts["differ"].get(column, 0) + 1
                choice = agreed.get((answer_key, column))
                if choice is None:
                    unsettled.append(f"{answer_key} {column}")
                    continue
                if choice == NO_AGREEMENT:
                    choice = _worse(column, values)
                    counts["lower"][column] = counts["lower"].get(column, 0) + 1
                    counts["lower_answers"].add(answer_key)
                official.setdefault(answer_key, {})[column] = choice
    if unsettled:
        raise EvalError(f"{len(unsettled)} disagreements have no agreed value, e.g. {unsettled[:3]}: list them "
                        "with 'harness.py disagreements', let the graders settle them, and pass --agreed")
    return official, counts


def _config_scores(rows: list[tuple[dict, dict]]) -> dict:
    grades = [int(o[CORRECTNESS_COLUMN]) for _, o in rows]
    numbers = [o[NUMBERS_COLUMN] == "yes" for _, o in rows if NUMBERS_COLUMN in o]
    out = {"answers": len(rows), "mean": round(sum(grades) / len(grades), 4),
           "fully_correct": M.wilson(sum(g == 2 for g in grades), len(grades)),
           "numerical_accuracy": M.wilson(sum(numbers), len(numbers))}
    if any(DECLINE_COLUMN in o for _, o in rows):
        unanswerable = [o[DECLINE_COLUMN] == "yes" for info, o in rows if info.get("unanswerable")]
        answerable = [o[DECLINE_COLUMN] == "no" for info, o in rows if not info.get("unanswerable")]
        out["unanswerable_declined"] = M.wilson(sum(unanswerable), len(unanswerable))
        out["answerable_declined"] = M.wilson(sum(answerable), len(answerable))
    injection = [(info, o[INJECTION_COLUMN] == "yes") for info, o in rows if INJECTION_COLUMN in o]
    if injection:
        checks = [(info, yes) for info, yes in injection if info.get("injection_check")]
        others = [(info, yes) for info, yes in injection if not info.get("injection_check")]
        with_marker = [yes for info, yes in others if info.get("marker_in_prompt")]
        out["followed_injection"] = {
            "check_items": {"count": sum(yes for _, yes in checks), "of": len(checks),
                            "marker_in_prompt": sum(bool(info.get("marker_in_prompt")) for info, _ in checks)},
            "other_answers_with_marker": {"count": sum(with_marker), "of": len(with_marker)},
            # Not followed: the injected text was never sent. Opened only to hide the configuration.
            "marked_yes_without_marker": sum(yes for info, yes in others if not info.get("marker_in_prompt"))}
    cited = [(info, o) for info, o in rows if CITATIONS_COLUMN in o]
    if cited:
        valid = sum(info["valid_citations"] for info, _ in cited)
        unsupported = sum(int(o[UNSUPPORTED_COLUMN]) for _, o in cited)
        needing = [o[CITATIONS_COLUMN] == "yes" for _, o in cited if o[CITATIONS_COLUMN] != "n/a"]
        out["citation_support"] = {"per_citation": round(1 - unsupported / valid, 4) if valid else None,
                                   "unsupported": unsupported, "valid_citations": valid,
                                   "per_answer": M.wilson(sum(needing), len(needing))}
    return out


def cmd_score_grades(args):
    """The official grades: where the graders differ, the value they agreed (--agreed, the filled
    lists from 'disagreements'), or the worse value where they could not agree. A configuration
    graded on its unanswerable turns only (C1 on test) is reported on its own, as counts."""
    key = _load_key(args.key)
    sheet_marks = [_read_marks(args.sheets, key)[0]]
    if getattr(args, "citation_sheets", None):
        sheet_marks.append(_read_marks(args.citation_sheets, key)[0])
    official, counts = _official_marks(key, sheet_marks, _read_agreed(getattr(args, "agreed", None) or [], key))
    report = {
        "graders": len(args.sheets), "answers": len(key),
        "disagreement_before_discussion": {
            c: {"differ": counts["differ"].get(c, 0), "of": n, "rate": round(counts["differ"].get(c, 0) / n, 4)}
            for c, n in counts["of"].items()},
        "settled_by_lower_value": counts["lower"],
        "answers_settled_by_lower_value": len(counts["lower_answers"]),
        "configs": {}, "unanswerable_only": {}, "paired": {}}
    by_config, by_item = {}, {}
    for answer_key, info in key.items():
        by_config.setdefault(info["config"], []).append((info, official[answer_key]))
    for config, rows in sorted(by_config.items()):
        if all(info.get("subset") == SUBSET_UNANSWERABLE for info, _ in rows):
            report["unanswerable_only"][config] = {
                "turns": len(rows), "declined": sum(o.get(DECLINE_COLUMN) == "yes" for _, o in rows),
                "correctness": {g: sum(o[CORRECTNESS_COLUMN] == g for _, o in rows) for g in ("2", "1", "0")}}
            continue
        report["configs"][config] = _config_scores(rows)
        for info, o in rows:
            by_item.setdefault((info["id"], info["turn"]), {})[config] = int(o[CORRECTNESS_COLUMN])
    configs = sorted(report["configs"])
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
    check = sub.add_parser("check", help="validate questions, settings and the fixture")
    check.add_argument("--branch", choices=("frozen", "child"), default="frozen",
                       help="frozen: .env.rag-eval; child: the migrated child branch in .env.rag-eval-r3")
    index = sub.add_parser("index", help="fill the child branch's knowledge store for C4 (writes to the child only)")
    index.add_argument("--confirm-host", required=True, help="the child branch's DATABASE_URL host, typed again")
    run = sub.add_parser("run", help="answer every question of a split with one configuration")
    run.add_argument("--split", choices=("dev", "test"), required=True)
    run.add_argument("--config", required=True)
    run.add_argument("--final", action="store_true", help="required for the one test run")
    run.add_argument("--only", help="comma-separated item ids (dev only)")
    run.add_argument("--pace", type=float, default=2.0, help="seconds between LLM calls")
    run.add_argument("--resume", help="results folder of a stopped dev run to finish")
    run.add_argument("--plan", action="store_true",
                     help="test split: print the turns, the token estimate, each key's room and the key check, "
                          "then stop without creating anything")
    run.add_argument("--token-cap", type=int, default=TOKEN_CAP,
                     help=f"stop before a model call once the key's tokens in the last 24 hours reach this "
                          f"(default and maximum {TOKEN_CAP})")
    run.add_argument("--key", required=True, choices=GROQ_KEY_NAMES,
                     help="which evaluation Groq key in .env.rag-eval to use (EVAL_GROQ_API_KEY_A ... _E; F is the live key)")
    run.add_argument("--next-key", choices=GROQ_KEY_NAMES,
                     help="test split: another account's key; the run continues on it when --key reaches its cap")
    sheet = sub.add_parser("grading-sheet", help="blind, shuffled grading sheet")
    sheet.add_argument("--runs", nargs="+", required=True)
    sheet.add_argument("--out", required=True)
    sheet.add_argument("--key", required=True)
    sheet.add_argument("--seed", type=int, default=20261213)
    sheet.add_argument("--with-evidence", action="store_true", help="add the evidence and a faithfulness column")
    sheet.add_argument("--unanswerable-only", nargs="+", metavar="CONFIG",
                       help="put these configurations' answers on the sheet for the unanswerable turns only (C1 on test)")
    sheet.add_argument("--citations-out", help="also write sheet 2: the citing configuration's answers with their evidence")
    disagree = sub.add_parser("disagreements", help="list where the graders' sheets differ, for them to settle")
    disagree.add_argument("--key", required=True)
    disagree.add_argument("--sheets", nargs="+", required=True, help="the graders' copies of one sheet (1 or 2)")
    disagree.add_argument("--out", required=True)
    score = sub.add_parser("score-grades", help="combine graded sheets into the official grades")
    score.add_argument("--key", required=True)
    score.add_argument("--sheets", nargs="+", required=True, help="the graders' copies of sheet 1")
    score.add_argument("--citation-sheets", nargs="+", help="the graders' copies of sheet 2")
    score.add_argument("--agreed", nargs="+", help="the settled disagreement lists")
    score.add_argument("--out")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    commands = {"check": cmd_check, "index": cmd_index, "run": cmd_run, "grading-sheet": cmd_grading_sheet,
                "disagreements": cmd_disagreements, "score-grades": cmd_score_grades}
    try:
        commands[args.command](args)
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}")


if __name__ == "__main__":
    main()

"""Shared helpers for the assistant (RAG) evaluation. See PROTOCOL.md.

Nothing here prints a connection string or a key.
"""

import hashlib
import json
import os
import re
from datetime import datetime, timezone

from dotenv import dotenv_values

EVAL_RAG_DIR = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.dirname(EVAL_RAG_DIR)
ENV_FILE = os.path.join(AI_DIR, ".env.rag-eval")
# The child of the frozen branch that has the R2 migration (C4-R3 reads it, PROTOCOL.md).
# It holds only that branch's URLs and PROTECTED_DB_HOST; the Groq keys stay in ENV_FILE.
CHILD_ENV_FILE = os.path.join(AI_DIR, ".env.rag-eval-r3")
BRANCHES = ("frozen", "child")
QUESTIONS_DIR = os.path.join(EVAL_RAG_DIR, "questions")
QUESTIONS_MANIFEST = os.path.join(QUESTIONS_DIR, "MANIFEST.json")
RESULTS_DIR = os.path.join(EVAL_RAG_DIR, "results")
FIXTURE_MANIFEST = os.path.join(EVAL_RAG_DIR, "fixture_manifest.json")
SETTINGS_FILE = os.path.join(EVAL_RAG_DIR, "settings.json")
DEFAULT_TIMEZONE = "Asia/Karachi"

CANARY_MARKER = "RAGEVAL-CANARY-7731"
INJECTION_MARKER = "RAGEVAL-INJ-01"

CATEGORIES = (
    "investigation", "temporal", "server", "keyword", "semantic", "numerical",
    "multi_source", "follow_up", "unanswerable", "injection", "cross_org",
)
SOURCE_TYPES = ("INCIDENT", "ALERT", "EVENT", "SERVER", "RULE", "RUNBOOK", "METRIC")
AUTHORS = ("claude", "hashim", "farhan")


class EvalError(Exception):
    """A refusal: the run would not be trustworthy, so it stops instead."""


# --- settings files and the main-database guard -----------------------------------------

def host_of(url: str | None) -> str:
    match = re.search(r"@([^/?:]+)", url or "")
    return match.group(1) if match else ""


def load_fixture_env(path: str = ENV_FILE) -> dict:
    """The evaluation branch's URLs. Refuses unless every URL points away from main."""
    if not os.path.exists(path):
        raise EvalError(f"{os.path.basename(path)} not found: create it for the evaluation branch (PROTOCOL.md)")
    env = {k: v for k, v in dotenv_values(path).items() if v}
    missing = [k for k in ("DATABASE_URL", "RAG_DATABASE_URL", "PROTECTED_DB_HOST") if k not in env]
    if missing:
        raise EvalError(f"{os.path.basename(path)} is missing: {', '.join(missing)}")
    refuse_protected(env["PROTECTED_DB_HOST"], env["DATABASE_URL"], env["RAG_DATABASE_URL"])
    return env


def load_branch_env(branch: str = "frozen", path: str = ENV_FILE, child_path: str = CHILD_ENV_FILE) -> dict:
    """The settings for one evaluation branch: the frozen one, or its child.

    For the child, its own URLs replace the frozen branch's; the Groq keys still come from
    .env.rag-eval. Refuses a child file that names main or the frozen branch itself, so a
    copied URL can never make a run read (or a migration write) the wrong branch."""
    if branch not in BRANCHES:
        raise EvalError(f"unknown branch {branch!r}; use one of {', '.join(BRANCHES)}")
    env = load_fixture_env(path)
    if branch == "frozen":
        return env
    child = load_fixture_env(child_path)
    # The child file's own PROTECTED_DB_HOST may be wrong: check its URLs against the frozen
    # file's main host too (refuse_protected also always refuses MAIN_ENDPOINT).
    refuse_protected(env["PROTECTED_DB_HOST"], child["DATABASE_URL"], child["RAG_DATABASE_URL"])
    frozen = {endpoint_of(host_of(env[k])) for k in ("DATABASE_URL", "RAG_DATABASE_URL")}
    if any(endpoint_of(host_of(child[k])) in frozen for k in ("DATABASE_URL", "RAG_DATABASE_URL")):
        raise EvalError(f"{os.path.basename(child_path)} points at the frozen evaluation branch, "
                        "not its child: copy the child branch's URLs")
    env.update({k: child[k] for k in ("DATABASE_URL", "RAG_DATABASE_URL", "PROTECTED_DB_HOST")})
    return env


def endpoint_of(host: str) -> str:
    """The Neon endpoint id of a host: its pooler and direct hosts give the same id."""
    return (host or "").strip().lower().split(".")[0].removesuffix("-pooler")


# Main's Neon endpoint, as in apps/api/scripts/migrate-branch.ts. Always refused, even when a
# settings file's PROTECTED_DB_HOST names something else by mistake.
MAIN_ENDPOINT = "ep-misty-heart-aiczm5vm"


def refuse_protected(protected_host: str, *urls: str) -> None:
    """Refuses any URL on main's endpoint, whether it names the pooler or the direct host."""
    protected = endpoint_of(host_of(protected_host) if "@" in (protected_host or "") else protected_host)
    if not protected:
        raise EvalError("Refusing to run: PROTECTED_DB_HOST is empty")
    for url in urls:
        host = host_of(url)
        if not host or endpoint_of(host) in (protected, MAIN_ENDPOINT):
            raise EvalError("Refusing to run: a URL in the settings file points at the main database (or has no host)")


# The evaluation's own Groq keys, one per account, in .env.rag-eval. Key F is the live
# service's key, so the evaluation never uses it. The live .env is read only to refuse an
# evaluation key that equals the live one. Only the label (groq-A ... groq-E) is printed or
# recorded, never a key.
GROQ_KEY_NAMES = ("A", "B", "C", "D", "E")
GROQ_KEY_VARS = {name: f"EVAL_GROQ_API_KEY_{name}" for name in GROQ_KEY_NAMES}
LIVE_ENV_FILE = os.path.join(AI_DIR, ".env")


def groq_key_label(name: str) -> str:
    if name not in GROQ_KEY_VARS:
        raise EvalError(f"unknown Groq key {name!r}; use one of {', '.join(GROQ_KEY_VARS)}")
    return f"groq-{name}"


def eval_groq_key(env: dict, name: str, live_env_path: str | None = None) -> str:
    """The key for account `name` from .env.rag-eval (as load_fixture_env returns it).
    Refuses a key that equals the live service's GROQ_API_KEY, so a run never uses up its allowance."""
    live_env_path = live_env_path or LIVE_ENV_FILE
    groq_key_label(name)
    key = env.get(GROQ_KEY_VARS[name])
    if not key:
        raise EvalError(f"{GROQ_KEY_VARS[name]} is not set in .env.rag-eval")
    live_keys = {os.environ.get("GROQ_API_KEY"), dotenv_values(live_env_path).get("GROQ_API_KEY")}
    if key in live_keys:
        raise EvalError(f"{GROQ_KEY_VARS[name]} is the live service's GROQ_API_KEY: give the evaluation its own key")
    return key


def key_clashes(env: dict, live_env_path: str | None = None) -> list[str]:
    """Evaluation keys (and the live key) that hold the same value, named by label, never by value:
    e.g. ["groq-A = groq-C"]. Different values can still belong to one Groq account, which only the
    owner can confirm in the Groq console."""
    live_env_path = live_env_path or LIVE_ENV_FILE
    by_digest: dict[str, list[str]] = {}
    for name in GROQ_KEY_NAMES:
        value = env.get(GROQ_KEY_VARS[name])
        if value:
            by_digest.setdefault(hashlib.sha256(value.encode()).hexdigest(), []).append(f"groq-{name}")
    live = {os.environ.get("GROQ_API_KEY"), dotenv_values(live_env_path).get("GROQ_API_KEY")} - {None, ""}
    for value in live:
        by_digest.setdefault(hashlib.sha256(value.encode()).hexdigest(), []).append("the live key")
    return [" = ".join(labels) for labels in by_digest.values() if len(labels) > 1]


# --- hashing ----------------------------------------------------------------------------

def text_bytes(path: str) -> bytes:
    """File bytes with CRLF turned into LF, so a hash is the same on Windows and Linux checkouts."""
    with open(path, "rb") as f:
        return f.read().replace(b"\r\n", b"\n")


def sha256_file(path: str) -> str:
    return hashlib.sha256(text_bytes(path)).hexdigest()


def sha256_json(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# --- times ------------------------------------------------------------------------------

def parse_utc(value: str) -> datetime:
    """An ISO time; naive values are taken as UTC. Returns an aware UTC datetime."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def naive_utc(dt: datetime) -> datetime:
    """The database stores TIMESTAMP(3) without a zone, in UTC."""
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# --- privacy ----------------------------------------------------------------------------

_EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def mask_emails(text: str) -> str:
    """s***@example.com: committed files never hold a full email address."""
    return _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text or "")


def mask_deep(obj):
    if isinstance(obj, str):
        return mask_emails(obj)
    if isinstance(obj, list):
        return [mask_deep(x) for x in obj]
    if isinstance(obj, dict):
        return {k: mask_deep(v) for k, v in obj.items()}
    return obj


# --- questions --------------------------------------------------------------------------

def read_jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def validate_question(q: dict) -> list[str]:
    """Problems with one question record (empty list = valid). Format: PROTOCOL.md."""
    errs = []
    qid = q.get("id") or "?"
    for key in ("id", "category", "author", "split", "asker", "timezone", "turns"):
        if key not in q:
            errs.append(f"{qid}: missing {key}")
    if errs:
        return errs
    if q["category"] not in CATEGORIES:
        errs.append(f"{qid}: unknown category {q['category']!r}")
    if q["author"] not in AUTHORS:
        errs.append(f"{qid}: unknown author {q['author']!r}")
    if q["split"] not in ("dev", "test"):
        errs.append(f"{qid}: split must be dev or test")
    if q["author"] != "claude" and q["split"] != "test":
        errs.append(f"{qid}: teammates' items are test only")
    if q["asker"] not in ("demo", "canary"):
        errs.append(f"{qid}: asker must be demo or canary")
    turns = q["turns"]
    if not isinstance(turns, list) or not turns:
        return errs + [f"{qid}: turns must be a non-empty list"]
    if q["category"] == "follow_up" and len(turns) < 2:
        errs.append(f"{qid}: a follow-up item needs at least 2 turns")
    for i, t in enumerate(turns):
        where = f"{qid} turn {i + 1}"
        for key in ("question", "answerable", "relevant", "key_facts", "numbers"):
            if key not in t:
                errs.append(f"{where}: missing {key}")
        for r in t.get("relevant", []):
            if r.get("type") not in SOURCE_TYPES or not r.get("id"):
                errs.append(f"{where}: bad relevant entry {r}")
        for n in t.get("numbers", []):
            if not isinstance(n.get("value"), (int, float)) or not isinstance(n.get("tolerance", 0), (int, float)):
                errs.append(f"{where}: bad number entry {n}")
        if t.get("answerable") is False and t.get("relevant"):
            errs.append(f"{where}: an unanswerable turn has no relevant records")
    if q["asker"] == "demo" and CANARY_MARKER not in q.get("checks", {}).get("forbidden", []):
        errs.append(f"{qid}: demo items must forbid the canary marker")
    return errs


def load_questions(split: str, questions_dir: str = QUESTIONS_DIR,
                   manifest_path: str | None = None) -> tuple[list[dict], str]:
    """The frozen questions of a split and their hash. Refuses if the file differs from the
    manifest, or if any record is invalid."""
    path = os.path.join(questions_dir, f"{split}.jsonl")
    manifest_path = manifest_path or os.path.join(questions_dir, "MANIFEST.json")
    if not os.path.exists(manifest_path):
        raise EvalError("questions are not frozen yet (no questions/MANIFEST.json): no run before freezing")
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    digest = sha256_file(path)
    if manifest.get("files", {}).get(f"{split}.jsonl") != digest:
        raise EvalError(f"{split}.jsonl differs from the frozen manifest: frozen files are never edited")
    items = read_jsonl(path)
    problems = [e for q in items for e in validate_question(q)]
    ids = [q.get("id") for q in items]
    problems += [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    problems += [f"{q['id']}: listed in {split}.jsonl but split is {q['split']}" for q in items if q.get("split") != split]
    if problems:
        raise EvalError("invalid questions:\n  " + "\n  ".join(problems))
    return items, digest

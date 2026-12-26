import hashlib
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import dotenv
import numpy as np
import psycopg2
import pytest

SERVICE_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = SERVICE_DIR.parents[1]
sys.path.insert(0, str(SERVICE_DIR))


# Settings files whose databases tests must never reach: the service's own (main) and the
# assistant evaluation's branches (the frozen one and its migrated child).
PROTECTED_ENV_FILES = (".env", ".env.rag-eval", ".env.rag-eval-r3")
# Every database variable those files, the service or training can hold. A new one is added here
# in the same commit (CLAUDE.md, database safety).
DATABASE_VARIABLES = ("DATABASE_URL", "RAG_DATABASE_URL", "TRAIN_DATABASE_URL")


def _service_db_endpoints(service_dir: Path = SERVICE_DIR, environ=os.environ) -> set[str]:
    """Neon endpoint ids (pooler or direct host) of the databases named in PROTECTED_ENV_FILES, in the
    training settings file that TRAIN_ENV_FILE names (outside the repository), and in the environment."""
    from dotenv import dotenv_values

    endpoints = set()
    files = [service_dir / name for name in PROTECTED_ENV_FILES]
    if environ.get("TRAIN_ENV_FILE"):
        files.append(Path(environ["TRAIN_ENV_FILE"]).expanduser())
    sources = [dotenv_values(f) for f in files if f.is_file()] + [dict(environ)]
    for values in sources:
        hosts = [values.get("PROTECTED_DB_HOST") or ""]
        for key in DATABASE_VARIABLES:
            match = re.search(r"@([^/?:]+)", values.get(key) or "")
            hosts.append(match.group(1) if match else "")
        for host in hosts:
            host = host.strip().lower()
            if host and host not in ("localhost", "127.0.0.1"):
                endpoints.add(host.split(".")[0].removesuffix("-pooler"))
    return endpoints


# Tests must never reach a developer's real database or LLM. They never load
# apps/ai-service/.env (it names the main database, DEF-55): rag.py, main.py and
# data_pipeline.py call load_dotenv when imported, so it is made a no-op here,
# before any of them is imported. Tests then see only these placeholders, as in
# CI. An empty RAG_DATABASE_URL makes rag.py use DATABASE_URL, which the
# database tests point at their own disposable database. The .env file is still
# read (never loaded) to learn which endpoints to refuse below.
dotenv.load_dotenv = lambda *args, **kwargs: False

# Like the service at start-up (main.py), the tests refuse to run when the environment gives the
# service an owner-role URL on a cloud host: that run was not meant to be a test run.
from assistant.db import owner_role_problems

_owner_urls = owner_role_problems(os.environ)
if _owner_urls:
    pytest.exit("REFUSED: tests do not run with an owner-role cloud database in the environment: "
                + "; ".join(_owner_urls), returncode=2)

PROTECTED_DB_ENDPOINTS = _service_db_endpoints()
os.environ["DATABASE_URL"] = "postgresql://tests-must-not-use-this@127.0.0.1:9/none"
os.environ["RAG_DATABASE_URL"] = ""
# Training reads only the file TRAIN_ENV_FILE names; without it, training refuses in tests.
os.environ.pop("TRAIN_ENV_FILE", None)
os.environ.pop("TRAIN_DATABASE_URL", None)
os.environ["GROQ_API_KEY"] = ""

_real_connect = psycopg2.connect


def _guarded_connect(*args, **kwargs):
    """psycopg2.connect, except that the databases named in the service's .env are refused."""
    target = " ".join(str(value) for value in (*args, *kwargs.values()))
    for endpoint in PROTECTED_DB_ENDPOINTS:
        if endpoint in target:
            raise RuntimeError("Refusing to connect: tests must not use the databases in apps/ai-service/.env "
                               "or the evaluation settings files")
    return _real_connect(*args, **kwargs)


psycopg2.connect = _guarded_connect

from evaluation.synthetic_telemetry import (
    normal_telemetry as _normal_telemetry,
)


class FakeEmbedder:
    """Deterministic stand-in for the all-MiniLM-L6-v2 sentence embedder.

    Unit tests must not download a 90 MB model or depend on its exact output:
    what they verify is the retrieval, filtering and prompting logic around it.
    Same text -> same 384-d unit vector, different text -> near-orthogonal.
    """

    def __init__(self, *args, **kwargs):
        pass

    def encode(self, text, **_kwargs):
        if isinstance(text, list):  # a batch, as reindexing sends
            return np.array([self.encode(t) for t in text])
        seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
        vec = np.random.default_rng(seed).standard_normal(384)
        return vec / np.linalg.norm(vec)


# Must be installed before rag.py is imported (it loads the model at import time).
_fake_st = types.ModuleType("sentence_transformers")
_fake_st.SentenceTransformer = FakeEmbedder
sys.modules["sentence_transformers"] = _fake_st


class FakeLLM:
    """Records every prompt; answers with a canned reply or raises `error`."""

    def __init__(self, answer="stub answer", error=None):
        self.answer, self.error, self.calls = answer, error, []
        self.chat = SimpleNamespace(completions=self)

    def create(self, model, messages, temperature, **kwargs):
        self.calls.append(messages)
        self.kwargs = {"model": model, "temperature": temperature, **kwargs}
        if self.error:
            raise self.error
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.answer),
                                                        finish_reason="stop")])


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Any real LLM call fails loudly; tests that need answers use fake_llm."""
    import rag

    def refuse():
        raise RuntimeError("real LLM calls are disabled in tests; use the fake_llm fixture")

    monkeypatch.setattr(rag, "get_groq_client", refuse)


@pytest.fixture
def fake_llm(monkeypatch):
    import rag

    llm = FakeLLM()
    monkeypatch.setattr(rag, "get_groq_client", lambda: llm)
    return llm


# Shared with the evaluation harness; re-exported for the tests.
normal_telemetry = _normal_telemetry


# --- real PostgreSQL + pgvector for RAG isolation tests -----------------------

MIGRATED_TEST_DATABASE = "INFRASENTINEL_MIGRATED_TEST_DATABASE"  # the test database this run migrated


def _apply_migrations(url):
    import psycopg2

    conn = psycopg2.connect(url)
    conn.autocommit = True
    with conn.cursor() as cur:
        for migration in sorted((REPO_DIR / "apps/api/prisma/migrations").glob("*/migration.sql")):
            cur.execute(migration.read_text(encoding="utf-8"))
    conn.close()


@pytest.fixture(scope="session")
def pg_url():
    """A migrated, disposable Postgres+pgvector database.

    CI provides one via RAG_TEST_DATABASE_URL (service container). Locally we start
    PGlite through Node. The schema is the project's real Prisma migration SQL.
    """
    url = os.getenv("RAG_TEST_DATABASE_URL")
    process = None
    if not url:
        node = shutil.which("node")
        script = REPO_DIR / "apps/api/test/support/pglite-server.mjs"
        if not node or not (REPO_DIR / "apps/api/node_modules/@electric-sql/pglite").exists():
            pytest.skip("no test database: set RAG_TEST_DATABASE_URL or install apps/api dependencies")
        # PORT=0: a free port, even when the service's .env (loaded into the
        # environment on import) sets PORT for the service itself.
        process = subprocess.Popen(
            [node, str(script)], stdout=subprocess.PIPE, text=True, env={**os.environ, "PORT": "0"}
        )
        ready = process.stdout.readline()
        port = re.search(r"READY (\d+)", ready).group(1)
        url = f"postgresql://postgres:postgres@127.0.0.1:{port}/postgres?sslmode=disable"

    if re.search(r"neon\.tech|amazonaws|supabase", url):
        pytest.exit("Refusing to run destructive tests against a cloud database")
    # A pytest started by a test (tests/test_import_order.py) inherits this marker. In CI it gets the
    # same service-container database, which this run has already migrated: applying the migrations
    # again would fail on tables that exist. Locally each child starts its own PGlite (another URL).
    if os.environ.get(MIGRATED_TEST_DATABASE) != url:
        _apply_migrations(url)
        os.environ[MIGRATED_TEST_DATABASE] = url
    yield url

    if process:
        process.terminate()
        process.wait(timeout=10)

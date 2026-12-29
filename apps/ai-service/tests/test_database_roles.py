"""Which role connects where (D33, owner's rule of 2026-12-17).

- The running service and its tests refuse an owner-role URL on a cloud host in DATABASE_URL or
  RAG_DATABASE_URL: on a cloud database the service is only ever the restricted role.
- Training and the evaluation scripts read TRAIN_DATABASE_URL from the file TRAIN_ENV_FILE names,
  outside the repository, never from the service's .env; their sessions are read-only.
- The test guard refuses the training database's host too, and removes the training variables.
"""

import importlib
import os
import subprocess
import sys

import psycopg2
import pytest

import data_pipeline
import main
from assistant import db

OWNER = "postgresql://neondb_owner:s3cret-pw@ep-main-db-pooler.c-4.us-east-1.aws.neon.tech/neondb?sslmode=require"
RESTRICTED = "postgresql://infrasentinel_app:s3cret-pw@ep-main-db-pooler.c-4.us-east-1.aws.neon.tech/neondb"


# --- the service: restricted role only on a cloud host ----------------------------------------

@pytest.mark.parametrize("env", [
    {},
    {"DATABASE_URL": RESTRICTED, "RAG_DATABASE_URL": RESTRICTED},
    {"DATABASE_URL": "postgresql://postgres:pw@127.0.0.1:5432/db", "RAG_DATABASE_URL": ""},
    {"DATABASE_URL": "postgresql://postgres@localhost/db"},
    {"DATABASE_URL": "postgresql:///db"},  # local socket
], ids=["unset", "restricted-on-cloud", "owner-on-127.0.0.1", "owner-on-localhost", "socket"])
def test_allowed_settings(env):
    assert db.owner_role_problems(env) == []


@pytest.mark.parametrize("env,variable", [
    ({"DATABASE_URL": OWNER, "RAG_DATABASE_URL": RESTRICTED}, "DATABASE_URL"),
    ({"DATABASE_URL": RESTRICTED, "RAG_DATABASE_URL": OWNER}, "RAG_DATABASE_URL"),
    ({"DATABASE_URL": "host=ep-x.neon.tech user=neondb_owner password=s3cret-pw dbname=neondb"}, "DATABASE_URL"),
    ({"DATABASE_URL": "postgresql://ep-x.neon.tech/neondb"}, "DATABASE_URL"),  # no role named
    ({"DATABASE_URL": "postgresql://neondb_owner@127.0.0.1,ep-x.neon.tech/db"}, "DATABASE_URL"),  # one cloud host
], ids=["owner-database-url", "owner-rag-url", "keyword-form", "no-role", "mixed-hosts"])
def test_an_owner_or_unknown_role_on_a_cloud_host_is_refused(env, variable):
    problems = db.owner_role_problems(env)
    assert len(problems) == 1 and problems[0].startswith(variable + " ")
    with pytest.raises(SystemExit, match="REFUSED") as refused:
        db.refuse_owner_role(env)
    assert "s3cret-pw" not in str(refused.value)  # names role and host, never the password


def test_the_service_does_not_start_with_an_owner_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", OWNER)
    with pytest.raises(SystemExit, match="DATABASE_URL uses role 'neondb_owner' on ep-main-db-pooler"):
        importlib.reload(main)  # what `uvicorn main:app` runs; stops before the app is built


def test_the_tests_refuse_an_owner_url_in_the_environment():
    """conftest.py stops the run. Checked in a child pytest on a file that never connects (the
    owner URL here is made up), so this run is not stopped."""
    service_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                          "tests/test_no_env_file.py"], cwd=service_dir, env={**os.environ, "DATABASE_URL": OWNER},
                         capture_output=True, text=True, timeout=180, check=False)
    output = run.stdout + run.stderr
    assert run.returncode != 0 and "passed" not in output  # stopped before any test ran
    assert "REFUSED: tests do not run with an owner-role cloud database" in output
    assert "s3cret-pw" not in output


# --- the test guard knows the training database ------------------------------------------------

def test_the_training_database_is_refused_in_tests_and_its_variables_are_removed(tmp_path):
    train_file = tmp_path / "train.env"
    train_file.write_text('TRAIN_DATABASE_URL="postgresql://neondb_owner:pw@ep-train-db-pooler.neon.tech/neondb"\n')
    endpoints = psycopg2.connect.__globals__["_service_db_endpoints"](tmp_path, {"TRAIN_ENV_FILE": str(train_file)})
    assert "ep-train-db" in endpoints
    assert "TRAIN_ENV_FILE" not in os.environ and "TRAIN_DATABASE_URL" not in os.environ


# --- training: its own read-only connection, from a file outside the repository ---------------

def _train_file(path, url="postgresql://neondb_owner:pw@ep-x.neon.tech/neondb"):
    path.write_text(f'TRAIN_DATABASE_URL="{url}"\n')
    return str(path)


def test_training_reads_its_url_only_from_the_file_outside_the_repository(tmp_path):
    assert data_pipeline.training_database_url({"TRAIN_ENV_FILE": _train_file(tmp_path / "t.env")}) \
        == "postgresql://neondb_owner:pw@ep-x.neon.tech/neondb"


@pytest.mark.parametrize("case", ["unset", "inside-repo", "service-env", "missing-file", "no-variable"])
def test_training_refuses_without_a_proper_settings_file(tmp_path, case):
    env = {
        "unset": {"DATABASE_URL": "postgresql://neondb_owner:pw@ep-x.neon.tech/db"},  # never used for training
        "inside-repo": {"TRAIN_ENV_FILE": str(data_pipeline.REPO_DIR / "apps" / "ai-service" / "train.env")},
        "service-env": {"TRAIN_ENV_FILE": str(data_pipeline.REPO_DIR / "apps" / "ai-service" / ".env")},
        "missing-file": {"TRAIN_ENV_FILE": str(tmp_path / "absent.env")},
        "no-variable": {"TRAIN_ENV_FILE": str(tmp_path / "empty.env")},
    }[case]
    (tmp_path / "empty.env").write_text("DATABASE_URL=postgresql://u:p@ep-x.neon.tech/db\n")
    with pytest.raises(data_pipeline.TrainingDatabaseError, match="REFUSED"):
        data_pipeline.training_database_url(env)


def test_data_pipeline_never_loads_the_service_env_file():
    assert not hasattr(data_pipeline, "load_dotenv")


def test_the_training_connection_is_read_only(pg_url, tmp_path, monkeypatch):
    monkeypatch.setenv("TRAIN_ENV_FILE", _train_file(tmp_path / "t.env", pg_url))  # local PGlite
    conn = data_pipeline.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT count(*) FROM "Metric"')
            assert cur.fetchone()[0] >= 0
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute('INSERT INTO "Organization" (id, name) VALUES (%s, %s)', ("ro-check", "ro-check"))
    finally:
        conn.rollback()
        conn.close()

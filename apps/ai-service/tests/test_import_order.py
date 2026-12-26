"""test_rag.py and test_assistant_db.py pass together in either order.

test_rag.py once imported rag.py with a Mock embedder. When it was the first file to import rag,
that Mock stayed, and the reindex test of test_assistant_db.py failed ('Mock' object is not
iterable); the full suite passed only because another file imported rag first. Each order runs in
a child pytest with its own local PGlite database (conftest.pg_url).
"""

import os
import subprocess
import sys

import pytest

SERVICE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["tests/test_rag.py", "tests/test_assistant_db.py"]


@pytest.mark.parametrize("files", [FILES, FILES[::-1]], ids=["rag-first", "assistant-db-first"])
def test_the_two_files_pass_together_in_either_order(files):
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings",
                          *files], cwd=SERVICE_DIR, capture_output=True, text=True, timeout=300, check=False)
    summary = run.stdout.strip().splitlines()[-1] if run.stdout.strip() else run.stderr[-500:]
    assert run.returncode == 0, summary
    assert "passed" in summary and "skipped" not in summary, summary  # the database tests really ran

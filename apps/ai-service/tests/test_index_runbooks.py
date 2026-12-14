"""
The shared runbooks and the command that indexes them (index_runbooks.py): what the folder holds,
the refusals before any connection, and a sync on the disposable PGlite (or CI) database.
"""

from unittest import mock
from urllib.parse import urlparse

import psycopg2
import pytest

import index_runbooks as R
import rag
from assistant.redact import redact


def test_the_runbook_folder_holds_six_shared_runbooks_and_no_secrets():
    docs = R.load_runbooks()
    assert sorted({d.source_id for d in docs}) == [
        "api-abuse-and-credential-stuffing", "high-resource-usage", "lstm-anomaly", "server-not-reporting",
        "ssh-brute-force", "unauthorized-privileged-access"]
    assert all(d.organization_id is None and d.source_type == "RUNBOOK" and d.content for d in docs)
    assert all(redact(d.content) == d.content for d in docs)  # nothing to mask: no emails or secrets
    for source in {d.source_id for d in docs}:
        chunks = [d.chunk_index for d in docs if d.source_id == source]
        assert chunks == list(range(len(chunks)))


@pytest.mark.parametrize("contents, confirm, refusal", [
    ("", "127.0.0.1", "has no DATABASE_URL"),
    ("DATABASE_URL=postgresql://owner:pw@127.0.0.1:5/db\n", "ep-other.neon.tech", "is on 127.0.0.1"),
    ("DATABASE_URL=postgresql://infrasentinel_app:pw@127.0.0.1:5/db\n", "127.0.0.1", "not the restricted role"),
])
def test_the_command_refuses_before_connecting(tmp_path, contents, confirm, refusal, capsys):
    env_file = tmp_path / "target.env"
    env_file.write_text(contents, encoding="utf-8")
    connect = mock.Mock()
    with pytest.raises(SystemExit, match=refusal) as refused:
        R.main(["--env-file", str(env_file), "--confirm-host", confirm], embed=rag.embed_texts, connect=connect)
    connect.assert_not_called()
    assert "pw" not in str(refused.value) and "pw" not in capsys.readouterr().out


def test_a_missing_settings_file_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="not found"):
        R.main(["--env-file", str(tmp_path / "none.env"), "--confirm-host", "127.0.0.1"])


def test_the_runbooks_are_synced_once_and_then_left_alone(pg_url, tmp_path, capsys):
    env_file = tmp_path / "target.env"
    env_file.write_text(f"DATABASE_URL={pg_url}\n", encoding="utf-8")
    # The host the test database really has: 127.0.0.1 for local PGlite, localhost for CI's container.
    args = ["--env-file", str(env_file), "--confirm-host", urlparse(pg_url).hostname]
    sections = len(R.load_runbooks())
    first = R.main(args, embed=rag.embed_texts)
    assert first["embedded"] + first["unchanged"] == sections
    assert R.main(args, embed=rag.embed_texts) == {"embedded": 0, "unchanged": sections, "deleted": 0}
    conn = psycopg2.connect(pg_url)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT count(*) FROM "KnowledgeDocument" WHERE "sourceType" = \'RUNBOOK\' '
                        'AND "organizationId" IS NULL AND "sourceId" = \'ssh-brute-force\'')
            assert cur.fetchone()[0] == 4  # overview, check, contain, resolve and record
    finally:
        conn.close()
    assert pg_url not in capsys.readouterr().out


def test_dry_run_lists_the_sections_without_a_database(capsys):
    assert R.main(["--dry-run"]) is None
    out = capsys.readouterr().out
    assert "ssh-brute-force #0: SSH brute force: Overview" in out and "sections from 6 runbooks" in out

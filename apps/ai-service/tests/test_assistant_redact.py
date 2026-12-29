"""
Masking before the prompt (assistant/redact.py): emails and secrets are masked, IP addresses and
ordinary command lines are kept.
"""

import pytest

from assistant.redact import redact


@pytest.mark.parametrize("text, secret", [
    ("COMMAND=/usr/bin/mysql -u root -pS3cr3t! -e 'show databases'", "S3cr3t!"),
    ("mysqldump --user=app --password=hunter2 shop", "hunter2"),
    ("export DB_PASSWORD=hunter2", "hunter2"),
    ('{"password": "hunter2", "user": "app"}', "hunter2"),
    ('{\\"api_key\\": \\"abc123def456\\"}', "abc123def456"),
    ("token: 9f8e7d6c5b4a", "9f8e7d6c5b4a"),
    ("psql postgresql://app:hunter2@db.internal:5432/shop", "hunter2"),
    ("curl -H 'Authorization: Bearer abc.def.ghi123'", "abc.def.ghi123"),
    ("aws key AKIAIOSFODNN7EXAMPLE used", "AKIAIOSFODNN7EXAMPLE"),
    ("GROQ key gsk_abcdefghijklmnopqrstuvwxyz123456", "gsk_abcdefghijklmnopqrstuvwxyz123456"),
    ("cookie eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlX19f", "eyJhbGciOiJIUzI1NiJ9"),
])
def test_secrets_are_masked(text, secret):
    out = redact(text)
    assert secret not in out and "[REDACTED]" in out


def test_emails_keep_their_first_letter_and_domain():
    assert redact("login by saad.ahmed@example.com failed") == "login by s***@example.com failed"


@pytest.mark.parametrize("text", [
    "SSH failed password for oracle from 198.51.100.77 port 52144",
    "COMMAND=/usr/bin/mkdir -p /var/log/app",
    "mysql -p",  # asks for the password; nothing to mask
    "ps -p 1234 -o pid,cmd",
    "High CPU on InfraServer01: {\"value\": 97.5, \"threshold\": 80}",
    "Alert from rule 'SSH Brute-Force Detection' on server InfraServer02: {\"groupValue\": \"203.0.113.7\"}",
    "sudo: evaltester : TTY=pts/0 ; PWD=/home/evaltester ; USER=root ; COMMAND=/usr/bin/echo hi",
])
def test_ordinary_text_and_ip_addresses_are_kept(text):
    assert redact(text) == text


def test_the_assistant_masks_the_evidence_it_sends(monkeypatch):
    import rag

    calls = []

    class Client:
        def __init__(self):
            from types import SimpleNamespace
            self.chat = SimpleNamespace(completions=self)

        def create(self, **kwargs):
            from types import SimpleNamespace
            calls.append(kwargs["messages"])
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")])

    content = ("Incident: Unauthorized Root Access\nStatus: OPEN\n- Alert from rule 'x' on server S: "
               "{\"command\": \"mysql -uroot -pS3cr3t!\", \"by\": \"saad.ahmed@example.com\", \"ip\": \"198.51.100.77\"}")
    monkeypatch.setattr(rag, "retrieve_incidents", lambda *_a, **_k: [("i1", content, "t", "HIGH", "OPEN", 0.1)])
    monkeypatch.setattr(rag, "embed_text", lambda _t: [0.0] * 384)
    monkeypatch.setattr(rag, "get_groq_client", Client)
    rag.query_incidents("org-1", "who ran sudo?")
    user = calls[0][1]["content"]
    assert "S3cr3t!" not in user and "saad.ahmed@" not in user
    assert "s***@example.com" in user and "198.51.100.77" in user

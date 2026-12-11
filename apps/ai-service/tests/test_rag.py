"""
Tests for the RAG assistant's answer step (rag.py), with no database, no embedding
model and no Groq call: those three are replaced by small fakes.

Run from apps/ai-service with the venv active:
    python -m unittest tests.test_rag -v
"""

import os
import sys
import types
import unittest
from unittest import mock

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AI_DIR)


def _import_rag():
    """Import rag.py without loading the real SentenceTransformer model."""
    fake = types.ModuleType("sentence_transformers")
    fake.SentenceTransformer = lambda _name: mock.Mock(encode=lambda _t: mock.Mock(tolist=lambda: [0.0] * 384))
    saved = sys.modules.get("sentence_transformers")
    sys.modules["sentence_transformers"] = fake
    try:
        import rag
    finally:
        if saved is None:
            del sys.modules["sentence_transformers"]
        else:
            sys.modules["sentence_transformers"] = saved
    return rag


rag = _import_rag()

STORED = ("Incident: LSTM Anomaly Detection\nSeverity: HIGH\nStatus: OPEN\nCreated: 2026-12-11 05:25:16\n"
          "- Alert from rule 'LSTM Anomaly Detection' on server InfraServer01: {\"isAnomaly\": true}")


class FakeCursor:
    """Returns the semantic rows for the first SELECT and the recent rows for the second."""

    def __init__(self, semantic, recent):
        self._results = [semantic, recent]

    def execute(self, _sql, _params=None):
        pass

    def fetchall(self):
        return self._results.pop(0)

    def close(self):
        pass


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def close(self):
        pass


def run_query(semantic, recent, question="What happened on InfraServer01?"):
    """Run query_incidents with fakes; return (result, the messages sent to the LLM)."""
    sent = {}

    def create(**kwargs):
        sent["messages"] = kwargs["messages"]
        return mock.Mock(choices=[mock.Mock(message=mock.Mock(content="an answer"))])

    groq = mock.Mock()
    groq.chat.completions.create.side_effect = create
    with mock.patch.object(rag, "get_connection", return_value=FakeConnection(FakeCursor(semantic, recent))), \
            mock.patch.object(rag, "get_groq_client", return_value=groq), \
            mock.patch.object(rag, "embed_text", return_value=[0.0] * 384):
        result = rag.query_incidents("org-1", question)
    return result, sent["messages"]


class TestLiveStatus(unittest.TestCase):
    def test_replaces_the_stored_status_with_the_current_one(self):
        out = rag.with_live_status(STORED, "RESOLVED")
        self.assertIn("Status: RESOLVED", out)
        self.assertNotIn("Status: OPEN", out)
        self.assertEqual(out.replace("Status: RESOLVED", "Status: OPEN"), STORED)

    def test_only_the_status_line_changes_even_if_alert_details_mention_status(self):
        content = STORED + "\n- Alert from rule 'x': {\"note\": \"Status: OPEN\"}"
        out = rag.with_live_status(content, "RESOLVED")
        self.assertEqual(out.count("Status: OPEN"), 1)  # the one inside the alert details
        self.assertEqual(out.splitlines()[2], "Status: RESOLVED")

    def test_the_llm_sees_the_live_status_not_the_stored_one(self):
        semantic = [("inc-1", STORED, "LSTM Anomaly Detection", "HIGH", "RESOLVED", 0.3)]
        _, messages = run_query(semantic, [])
        user_prompt = messages[1]["content"]
        self.assertIn("Status: RESOLVED", user_prompt)
        self.assertNotIn("Status: OPEN", user_prompt)


class TestSources(unittest.TestCase):
    def test_recent_incidents_have_no_made_up_relevance(self):
        semantic = [("inc-1", STORED, "LSTM Anomaly Detection", "HIGH", "OPEN", 0.25)]
        recent = [("inc-1", STORED, "LSTM Anomaly Detection", "HIGH", "OPEN", None),
                  ("inc-2", STORED, "High CPU alert", "HIGH", "RESOLVED", None)]
        result, _ = run_query(semantic, recent)
        self.assertEqual([(s["incidentId"], s["relevance"]) for s in result["sources"]],
                         [("inc-1", 0.75), ("inc-2", None)])  # found by similarity first, kept once


class TestPrompt(unittest.TestCase):
    def test_keeps_the_grounding_rules_and_asks_for_plain_text(self):
        prompt = rag.build_system_prompt("2026-12-11 07:00 UTC")
        self.assertIn("2026-12-11 07:00 UTC", prompt)
        self.assertIn("ONLY the incident data", prompt)
        self.assertIn("say so honestly", prompt)
        self.assertIn("no markdown", prompt)

    def test_query_sends_that_prompt_and_the_question(self):
        semantic = [("inc-1", STORED, "LSTM Anomaly Detection", "HIGH", "OPEN", 0.3)]
        _, messages = run_query(semantic, [], question="Was VM1 busy?")
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("no markdown", messages[0]["content"])
        self.assertTrue(messages[1]["content"].endswith("Question: Was VM1 busy?"))


if __name__ == "__main__":
    unittest.main()

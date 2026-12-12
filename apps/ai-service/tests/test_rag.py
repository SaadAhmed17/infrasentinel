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
    """Returns the semantic, then the unresolved, then the recent rows, one list per SELECT,
    and records each SELECT with its parameters."""

    def __init__(self, semantic, unresolved, recent):
        self._results = [semantic, unresolved, recent]
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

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


def row(incident_id, title="LSTM Anomaly Detection", status="OPEN", distance=None):
    """One retrieval row: (incidentId, content, title, severity, status, distance)."""
    return (incident_id, STORED, title, "HIGH", status, distance)


def run_query(semantic, recent, question="What happened on InfraServer01?", unresolved=(), cursor=None):
    """Run query_incidents with fakes; return (result, the messages sent to the LLM)."""
    sent = {}

    def create(**kwargs):
        sent["messages"] = kwargs["messages"]
        return mock.Mock(choices=[mock.Mock(message=mock.Mock(content="an answer"))])

    groq = mock.Mock()
    groq.chat.completions.create.side_effect = create
    cursor = cursor or FakeCursor(semantic, list(unresolved), recent)
    with mock.patch.object(rag, "get_connection", return_value=FakeConnection(cursor)), \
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


class TestRetrieval(unittest.TestCase):
    """Besides the most similar incidents, the LLM reads every unresolved incident and
    every incident from the last 24 hours, so 'today' and 'still open' questions see them all."""

    def test_the_llm_reads_similar_unresolved_and_recent_incidents_each_once(self):
        semantic = [row("sim-1", distance=0.2), row("open-1", distance=0.4)]
        unresolved = [row("open-1"), row("open-2", title="Critical Service Crash")]
        recent = [row("today-1", status="RESOLVED"), row("open-2"), row("today-2", status="RESOLVED")]
        result, messages = run_query(semantic, recent, unresolved=unresolved)
        self.assertEqual([(s["incidentId"], s["relevance"]) for s in result["sources"]],
                         [("sim-1", 0.8), ("open-1", 0.6), ("open-2", None),
                          ("today-1", None), ("today-2", None)])
        self.assertEqual(messages[1]["content"].count("Incident: "), 5)

    def test_unresolved_and_recent_queries_use_the_caps_and_the_24_hour_window(self):
        cursor = FakeCursor([row("sim-1", distance=0.2)], [], [])
        run_query(None, None, cursor=cursor)
        (_, semantic_params), (unresolved_sql, unresolved_params), (recent_sql, recent_params) = cursor.executed
        self.assertEqual(semantic_params[-1], 5)
        self.assertIn("<> 'RESOLVED'", unresolved_sql)
        self.assertEqual(unresolved_params, ("org-1", rag.MAX_UNRESOLVED))
        self.assertIn("make_interval(hours => %s)", recent_sql)
        self.assertEqual(recent_params, ("org-1", rag.RECENT_HOURS, rag.MAX_RECENT))
        self.assertEqual((rag.RECENT_HOURS, rag.MAX_RECENT, rag.MAX_UNRESOLVED), (24, 20, 10))

    def test_no_incidents_at_all_gives_the_not_indexed_answer_without_calling_the_llm(self):
        with mock.patch.object(rag, "get_groq_client") as groq, \
                mock.patch.object(rag, "get_connection", return_value=FakeConnection(FakeCursor([], [], []))), \
                mock.patch.object(rag, "embed_text", return_value=[0.0] * 384):
            result = rag.query_incidents("org-1", "anything?")
        groq.assert_not_called()
        self.assertEqual(result["sources"], [])
        self.assertIn("No incidents have been indexed", result["answer"])


class TestPrompt(unittest.TestCase):
    def test_keeps_the_grounding_rules_and_asks_for_plain_text(self):
        prompt = rag.build_system_prompt("2026-12-11 07:00 UTC")
        self.assertIn("2026-12-11 07:00 UTC", prompt)
        self.assertIn("ONLY the incident data", prompt)
        self.assertIn("say so honestly", prompt)
        self.assertIn("no markdown", prompt)
        self.assertIn("says how many incidents match", prompt)  # lists longer than the bullets stay countable

    def test_query_sends_that_prompt_and_the_question(self):
        semantic = [("inc-1", STORED, "LSTM Anomaly Detection", "HIGH", "OPEN", 0.3)]
        _, messages = run_query(semantic, [], question="Was VM1 busy?")
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("no markdown", messages[0]["content"])
        self.assertTrue(messages[1]["content"].endswith("Question: Was VM1 busy?"))


class TestConnection(unittest.TestCase):
    """The organization setting is sent only with the restricted role (RAG_DATABASE_URL)."""

    def connect(self, rag_url):
        conn = mock.MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        with mock.patch.object(rag, "DATABASE_URL", "postgresql://owner@db/neondb"), \
                mock.patch.object(rag, "RAG_DATABASE_URL", rag_url), \
                mock.patch.object(rag.psycopg2, "connect", return_value=conn) as connect:
            self.assertIs(rag.get_connection("org-1"), conn)
        return connect, cursor

    def test_with_the_restricted_role_the_transaction_is_scoped_to_the_organization(self):
        connect, cursor = self.connect("postgresql://infrasentinel_app@db/neondb")
        connect.assert_called_once_with("postgresql://infrasentinel_app@db/neondb")
        cursor.execute.assert_called_once_with(
            "SELECT set_config('app.current_org_id', %s, true)", ("org-1",))

    def test_rolled_back_to_the_owner_no_extra_query_is_sent(self):
        for rag_url in (None, ""):
            connect, cursor = self.connect(rag_url)
            connect.assert_called_once_with("postgresql://owner@db/neondb")
            cursor.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()

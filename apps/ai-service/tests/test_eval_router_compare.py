"""The LLM-router comparison (eval_rag/router_compare.py): scoring, parsing and the run's totals.
No model and no database: the LLM is a fake."""

import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(AI_DIR, "eval_rag"))

import common
import llm as L
import router_compare as RC

LABELS = RC.load_labels()
AS_OF = datetime.fromisoformat(LABELS["t_eval"].replace("Z", "+00:00"))
ZONE = ZoneInfo(LABELS["timezone"])


class LabelEcho:
    """A fake LLM router that answers each question with its label (to check the plumbing)."""

    def __init__(self, waited_s=0.0, text_for=None):
        self.by_question = {x["question"]: x for x in LABELS["labels"]}
        self.waited_s, self.text_for, self.calls = waited_s, text_for, 0

    def complete(self, messages):
        self.calls += 1
        question = messages[-1]["content"]
        label = self.by_question[question]
        text = self.text_for(label) if self.text_for else json.dumps(
            {"intents": [label["intent"]], "time": label["time"], "servers": label["servers"]})
        return L.LLMResult(text, 900, 40, 0.25, "stop", 0, self.waited_s)


def test_a_router_that_matches_every_label_scores_full_marks_and_waits_are_not_latency():
    rows = RC.compare(LABELS, LabelEcho(waited_s=3.0))
    summary = RC.summarize(rows, LABELS["targets"])
    n = len(LABELS["labels"])
    assert summary["turns"] == n == 46
    assert {k: summary["llm"][k] for k in ("intent", "intent_top1", "time", "servers", "all_three")} == dict.fromkeys(
        ("intent", "intent_top1", "time", "servers", "all_three"), n)
    assert summary["llm"]["latency_ms"]["median"] == 250.0
    assert summary["llm"]["tokens"] == {"prompt": 900 * n, "completion": 40 * n}
    assert all(r["llm"]["wait_ms"] == 3000.0 for r in rows)


def test_the_rule_router_scores_as_the_router_test_does():
    summary = RC.summarize(RC.compare(LABELS, LabelEcho()), LABELS["targets"])
    n = summary["turns"]
    for key, target in LABELS["targets"].items():
        assert summary["rule"][key] / n >= target, (key, summary["rule"])


def test_malformed_or_padded_llm_answers_score_as_wrong_not_as_errors():
    bad = RC.parse_llm_route("I think it's about incidents.", AS_OF, ZONE)
    assert bad == {"intents": [], "time": "unparsed", "servers": [], "parsed": False}
    padded = RC.parse_llm_route(
        'Sure: {"intents": ["incident_list", "general", "rule_info", "made_up"], '
        '"time": {"start": "2026-12-13 00:00:00", "end": "as_of"}, "servers": ["InfraServer02", "Nope"]}',
        AS_OF, ZONE)
    assert padded["intents"] == ["incident_list", "general"]  # at most 2, known names only
    assert padded["servers"] == ["InfraServer02"]
    assert padded["time"] == ("period", datetime(2026, 12, 13, tzinfo=ZONE), AS_OF)
    assert RC.parse_llm_route('{"intents": [], "time": {"start": "yesterday"}, "servers": []}',
                              AS_OF, ZONE)["time"] == "unparsed"


def test_an_unparsed_answer_is_counted_and_scored_wrong():
    rows = RC.compare(LABELS, LabelEcho(text_for=lambda label: "no json here"), limit=3)
    summary = RC.summarize(rows, LABELS["targets"])
    assert summary["llm"]["unparsed"] == 3 and summary["llm"]["intent"] == 0


def test_times_are_compared_exactly():
    label_range = {"start": "2026-12-13 00:00:00", "end": "as_of"}
    expected = RC.expected_time(label_range, AS_OF, ZONE)
    assert RC.time_matches(expected, ("period", datetime(2026, 12, 13, tzinfo=ZONE), AS_OF))
    assert not RC.time_matches(expected, ("period", datetime(2026, 12, 13, 1, tzinfo=ZONE), AS_OF))
    assert RC.time_matches(None, None) and not RC.time_matches(None, "now")
    assert RC.time_matches("now", "now") and not RC.time_matches("now", expected)


def test_only_the_dev_labels_are_read(tmp_path):
    other = tmp_path / "router_labels_test.json"
    other.write_text("{}")
    with pytest.raises(common.EvalError, match="dev labels only"):
        RC.load_labels(str(other))
    assert os.path.basename(RC.LABELS_FILE) == "router_labels_dev.json"


def test_the_llm_router_is_told_the_time_servers_and_intents_but_not_the_labels():
    messages = RC.llm_messages("How many incidents are open?", AS_OF, "Asia/Karachi")
    system = messages[0]["content"]
    assert "2026-12-13 17:59:36" in system and "InfraServer04" in system
    assert all(name in system for name in RC.INTENT_HELP)
    assert messages[1] == {"role": "user", "content": "How many incidents are open?"}
    assert "incident_list" not in messages[1]["content"]

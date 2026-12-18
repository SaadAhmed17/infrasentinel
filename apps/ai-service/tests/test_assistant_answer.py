"""The answer checker (assistant/answer.py): invented citations are removed and flagged, valid ones
map to their records, unsupported numbers are listed, and the answer's groundedness is rated."""

from assistant import answer
from assistant import evidence as ev


def items():
    out = [ev.Evidence("E1", ev.CALCULATED, None, "incidents", "Incidents: 2 found", "Total 2 incidents, HIGH 2"),
           ev.Evidence("E2", ev.INCIDENT, "inc-1", "incidents", "Incident SSH Brute-Force",
                       "opened 2026-12-13 16:41 PKT (11:41 UTC), 25 failed logins"),
           ev.Evidence("E3", ev.SERVER, "srv-1", "server_status", "Server InfraServer02", "ONLINE")]
    return out


def test_a_fabricated_citation_is_removed_and_the_answer_flagged():
    out = answer.check("I found 2 incidents [E1].\n- SSH Brute-Force at 2026-12-13 16:41 PKT [E2] [E9]", items())
    assert "[E9]" not in out["answer"] and "[E2]" in out["answer"]
    assert out["invalidCitations"] == ["E9"] and out["flagged"] is True
    assert [c["id"] for c in out["citations"]] == ["E1", "E2"]


def test_a_group_keeps_its_valid_ids_and_citations_map_to_records_with_links():
    out = answer.check("Two incidents, one server [E2, E7, E3].", items())
    assert out["answer"] == "Two incidents, one server [E2, E3]."
    assert out["citations"] == [
        {"id": "E2", "sourceType": "INCIDENT", "sourceId": "inc-1", "label": "Incident SSH Brute-Force",
         "link": "/incidents?incident=inc-1"},
        {"id": "E3", "sourceType": "SERVER", "sourceId": "srv-1", "label": "Server InfraServer02",
         "link": "/servers/srv-1"}]


def test_full_width_and_zero_width_space_brackets_count_as_citations():
    # The model sometimes writes 【E2】, ［E3］ or [\u200bE1] (a zero-width space); seen in the C4 dev run.
    text = ("I found 2 incidents [\u200bE1].\n- SSH Brute-Force at 2026-12-13 16:41 PKT 【E2】\n"
            "- InfraServer02 ONLINE ［E3］\n- Both 【E1，\u200bE3】 and an invented one 【E9】")
    out = answer.check(text, items())
    assert [c["id"] for c in out["citations"]] == ["E1", "E2", "E3"]
    assert out["groundedness"] == "cited"
    assert out["invalidCitations"] == ["E9"] and out["flagged"] is True
    assert "【" not in out["answer"] and "\u200b" not in out["answer"]  # rewritten as plain [E2]
    assert "16:41 PKT [E2]" in out["answer"] and "Both [E1, E3]" in out["answer"]


def test_numbers_not_in_the_evidence_question_or_scope_are_listed():
    out = answer.check("There were 2 incidents with 25 failed logins and 40 blocked [E1] [E2].", items(),
                       question="in the last 3 days")
    assert out["unsupportedNumbers"] == ["40"]
    out = answer.check("Last 3 days: 2 incidents [E1].", items(), question="in the last 3 days")
    assert out["unsupportedNumbers"] == []


def test_groundedness_counts_fact_lines_and_ignores_headings_and_declines():
    assert answer.check("I found 2 incidents [E1].\n- SSH Brute-Force [E2]", items())["groundedness"] == "cited"
    partly = "I found 2 incidents [E1].\n- SSH Brute-Force at 16:41"
    assert answer.check(partly, items())["groundedness"] == "partly cited"
    assert answer.check("There were two incidents.", items())["groundedness"] == "uncited"
    declined = "Not determined:\nThe CPU temperature is not recorded by InfraSentinel.\n- SSH [E2]"
    assert answer.check(declined, items())["groundedness"] == "cited"


def test_an_answer_without_any_citation_is_left_as_it_is():
    out = answer.check("Nothing to cite here", items())
    assert out["answer"] == "Nothing to cite here" and out["citations"] == [] and out["flagged"] is False


def test_the_citation_rules_are_in_the_r4_prompt_only():
    from assistant.prompt import build_system_prompt_v2

    r4 = build_system_prompt_v2("2026-12-13 17:00 PKT (12:00 UTC)", "Asia/Karachi", cite=True)
    r3 = build_system_prompt_v2("2026-12-13 17:00 PKT (12:00 UTC)", "Asia/Karachi")
    assert "[E2]" in r4 and "never invent one" in r4 and "Possible explanation (not confirmed):" in r4
    assert "Citations:" not in r3 and r4.replace(answer_rules(r4), "") == r3


def answer_rules(prompt):
    start = prompt.index("Citations:")
    return prompt[start:prompt.index("Keep the whole answer")]


def test_a_rule_citation_links_to_the_rules_page():
    rule = ev.Evidence("E1", ev.RULE, "rule-1", "rules", "Rule SSH", "Raises an alert")
    assert answer.check("SSH rule [E1].", [rule])["citations"][0]["link"] == "/rules"

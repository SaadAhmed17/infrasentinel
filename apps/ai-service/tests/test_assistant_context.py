"""The evidence budget (assistant/context.py): tools' items first and whole, search documents while
they fit, duplicates and extra runbook parts left out, times shown locally, current status."""

from assistant import context, tools
from assistant import evidence as ev

TZ = "Asia/Karachi"


def tool_item(type_, source_id, text="exact row", label="Item"):
    return ev.Evidence("", type_, source_id, "incidents", label, text)


def doc(kind, source_id, content="text", title="T", status=None, chunk=0):
    return {"sourceType": kind, "sourceId": source_id, "chunk": chunk, "title": title, "content": content,
            "status": status}


def test_tool_items_come_first_and_the_documents_are_numbered_after_them():
    tools_ = [tool_item(ev.CALCULATED, None), tool_item(ev.INCIDENT, "i1")]
    items, stats = context.select(tools_, [doc("INCIDENT", "i2"), doc("RULE", "r1")], TZ)
    assert [(i.id, i.type, i.source_id) for i in items] == [
        ("E1", ev.CALCULATED, None), ("E2", ev.INCIDENT, "i1"), ("E3", ev.INCIDENT, "i2"), ("E4", ev.RULE, "r1")]
    assert stats["toolItems"] == 2 and stats["searchItems"] == 2


def test_a_record_the_tools_returned_is_not_repeated_from_the_search():
    items, stats = context.select([tool_item(ev.INCIDENT, "i1")], [doc("INCIDENT", "i1"), doc("INCIDENT", "i2")], TZ)
    assert [i.source_id for i in items] == ["i1", "i2"] and items[0].source == "incidents"
    assert stats["duplicates"] == 1


def test_only_one_runbook_part_is_kept():
    docs = [doc("RUNBOOK", "ssh", chunk=0), doc("RUNBOOK", "ssh", chunk=1), doc("RUNBOOK", "disk")]
    items, stats = context.select([], docs, TZ)
    assert [(i.type, i.source_id) for i in items] == [(ev.RUNBOOK, "ssh#0")]
    assert stats["runbooksSkipped"] == 2


def test_documents_stop_at_the_budget_but_tool_items_are_never_dropped():
    big_tools = [tool_item(ev.INCIDENT, f"t{n}", "x" * 500) for n in range(14)]  # over 6,000 on their own
    items, stats = context.select(big_tools, [doc("INCIDENT", "i9", "short")], TZ)
    assert len(items) == 14 and stats["overBudget"] == 1

    items, stats = context.select([], [doc("INCIDENT", f"i{n}", "y" * 590) for n in range(20)], TZ)
    assert stats["searchItems"] == len(items) and stats["chars"] <= context.TOTAL_CHARS
    assert stats["overBudget"] == 20 - len(items) > 0
    items, _ = context.select([], [doc("INCIDENT", f"i{n}", "y" * 590) for n in range(20)], TZ, total_chars=1300)
    assert len(items) == 2  # a smaller budget (a local model) keeps fewer


def test_a_long_document_is_cut_and_marked():
    [item], _ = context.select([], [doc("INCIDENT", "i1", "z" * 2000)], TZ)
    assert len(item.text) <= ev.ITEM_CHARS and item.text.endswith("[truncated]")


def test_stored_times_become_local_and_the_stored_status_becomes_the_current_one():
    content = ('Incident "SSH", severity HIGH, status OPEN, opened 2026-12-13 11:41 UTC.\n'
               "- 2026-12-13 11:41 UTC: rule \"SSH\" (EVENT_FREQUENCY)")
    [item], _ = context.select([], [doc("INCIDENT", "i1", content, status="RESOLVED")], TZ)
    assert "status RESOLVED" in item.text and "status OPEN" not in item.text
    assert "2026-12-13 16:41 PKT (11:41 UTC)" in item.text and " 11:41 UTC." not in item.text


def test_secrets_in_a_document_are_redacted_again():
    [item], _ = context.select([], [doc("RULE", "r1", "password=S3cretPass and saad@example.com")], TZ)
    assert "S3cretPass" not in item.text and "saad@example.com" not in item.text


# --- nothing found ------------------------------------------------------------------------------

def result(status):
    return tools.ToolResult("incidents", status, {}, {})


def test_nothing_found_only_when_every_tool_found_nothing_and_no_document_matched():
    far = {"docs": [{"distance": 0.9, "byWords": False, "byIdentifier": False}]}
    assert context.insufficient([result(tools.NONE_FOUND), result(tools.NO_READINGS)], far) is True
    assert context.insufficient([], {"docs": []}) is True
    assert context.insufficient([result(tools.OK)], far) is False
    assert context.insufficient([result(tools.NOT_VISIBLE)], far) is False  # "cannot see" is not "none"
    assert context.insufficient([], {"docs": [{"distance": 0.9, "byWords": True}]}) is False
    assert context.insufficient([], {"docs": [{"distance": 0.9, "byIdentifier": True}]}) is False
    assert context.insufficient([], {"docs": [{"distance": 0.3}]}) is False
    assert context.insufficient([], {"docs": [{"distance": 0.3}]}, max_distance=0.2) is True


def test_the_nothing_found_answer_names_what_was_searched():
    text = context.insufficient_text("period: yesterday; servers: InfraServer01")
    assert text.startswith("I found no incidents") and "period: yesterday; servers: InfraServer01" in text


def test_a_runbook_does_not_hide_that_nothing_happened_on_the_server_or_in_the_period_asked():
    runbook = {"sourceType": "RUNBOOK", "byWords": True, "byIdentifier": False, "distance": 0.3}
    nothing = [tools.ToolResult("incidents", tools.NONE_FOUND, {}, {})]
    assert context.insufficient(nothing, {"docs": [runbook]}, scoped=True) is True
    assert context.insufficient(nothing, {"docs": [runbook]}) is False  # "how do I stop brute force?"
    incident = {**runbook, "sourceType": "INCIDENT"}
    assert context.insufficient(nothing, {"docs": [runbook, incident]}, scoped=True) is False
    # a rule says what is checked, not what happened: the same holds for it
    rule = {**runbook, "sourceType": "RULE"}
    assert context.insufficient(nothing, {"docs": [rule]}, scoped=True) is True
    assert context.insufficient(nothing, {"docs": [rule]}) is False  # "what does the brute-force rule check?"

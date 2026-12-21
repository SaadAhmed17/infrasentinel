"""The new answer pipeline (assistant/pipeline.py) with R3's incident search (the C4-R3 snapshot;
tests/test_assistant_pipeline_hybrid.py covers R4's search) behind ASSISTANT_PIPELINE, on the disposable
PGlite (or CI) database as the restricted role, with a fake embedding and a fake model.

The default stays v1 (rag.query_incidents); v2 is only used when the setting says so.
"""

import hashlib
import os
import sys
from datetime import timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the tools tests' seed, as other tests share helpers
from test_assistant_tools import AS_OF, CANARY, T, _seed, fetcher

import main
from assistant import llm, pipeline
from assistant.indexer import vector_literal
from assistant.tools import load_catalog


def _embed(text):
    rng = np.random.default_rng(int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big"))
    vec = rng.standard_normal(384)
    return (vec / np.linalg.norm(vec)).tolist()


@pytest.fixture(scope="module")
def world(pg_url):
    import psycopg2

    a, b, _ = _seed(pg_url)
    conn = psycopg2.connect(pg_url)
    with conn, conn.cursor() as cur:
        # A "future" incident (after as_of): the search must never return it.
        cur.execute('INSERT INTO "Incident" (id, title, severity, status, "organizationId", "createdAt") '
                    "VALUES (%s, 'Later incident', 'HIGH', 'OPEN', %s, %s)", (f"{a}-later", a, T + timedelta(hours=2)))
        for org, incident, title in ((a, f"{a}-i1", "SSH Brute-Force Detection"), (a, f"{a}-i3", "High CPU Usage"),
                                     (a, f"{a}-i4", "SSH Brute-Force Detection"), (a, f"{a}-later", "Later incident"),
                                     (b, f"{b}-i1", f"Canary incident {CANARY}")):
            cur.execute('INSERT INTO "IncidentEmbedding" (id, "incidentId", "organizationId", content, embedding) '
                        "VALUES (%s, %s, %s, %s, %s::vector)",
                        (f"emb-{incident}", incident, org, f"Incident: {title}\nStatus: OPEN", vector_literal(_embed(title))))
    conn.close()
    return {"url": pg_url, "a": a, "b": b}


class Model:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    def complete(self, messages):
        self.calls.append(messages)
        if self.error:
            raise self.error
        return llm.Completion("model answer", "stop", 100, 20)


class CountingFetch:
    def __init__(self, fetch):
        self.fetch, self.statements = fetch, []

    def __call__(self, sql, params):
        self.statements.append(sql)
        return self.fetch(sql, params)


def ask(world, question, model=None, org=None):
    org = org or world["a"]
    fetch = CountingFetch(fetcher(world["url"], org))
    model = model or Model()
    out = pipeline.answer(org, question, fetch=fetch, embed=_embed, complete=model.complete,
                          live_status=lambda content, status: content.replace("Status: OPEN", f"Status: {status}"),
                          as_of=AS_OF, tz_name="Asia/Karachi", search="incidents")  # R3's search (C4-R3)
    return out, fetch, model


def test_the_setting_defaults_to_the_current_assistant_and_refuses_unknown_values():
    assert pipeline.pipeline_setting(None) == "v1"
    assert pipeline.pipeline_setting("") == "v1"
    assert pipeline.pipeline_setting(" V2 ") == "v2"
    with pytest.raises(ValueError, match="ASSISTANT_PIPELINE"):
        pipeline.pipeline_setting("v3")


def test_an_unknown_timezone_is_refused(monkeypatch):
    monkeypatch.setenv("ASSISTANT_TIMEZONE", "Mars/Olympus")
    with pytest.raises(Exception):  # noqa: B017 - the zone lookup's own error
        pipeline.default_timezone()


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("AI_SERVICE_SHARED_SECRET", "s")
    calls = []
    monkeypatch.setattr(main, "query_incidents", lambda org, q: calls.append("v1") or {"answer": "v1", "sources": []})
    monkeypatch.setattr(pipeline, "answer_live",
                        lambda org, q, **context: calls.append("v2") or {"answer": "v2", "sources": []})
    return TestClient(main.app, headers={"x-internal-secret": "s"}), calls


def test_the_endpoint_uses_the_current_assistant_by_default(service):
    client, calls = service
    assert main.ASSISTANT_PIPELINE == "v1"
    assert client.post("/rag/query", json={"organizationId": "o", "question": "q"}).json()["answer"] == "v1"
    assert calls == ["v1"]


def test_the_endpoint_uses_the_new_pipeline_only_when_switched_on(service, monkeypatch):
    client, calls = service
    monkeypatch.setattr(main, "ASSISTANT_PIPELINE", "v2")
    assert client.post("/rag/query", json={"organizationId": "o", "question": "q"}).json()["answer"] == "v2"
    assert calls == ["v2"]


def test_the_r3_snapshot_keeps_its_own_general_route_without_the_unresolved_list(world):
    # C4-R3 covers general questions with its search (unresolved and recent incidents); it stays as run.
    out, _, _ = ask(world, "Give me a short update for the team.")
    assert out["tools"] == ["server_status"]


def test_the_r3_snapshot_gets_no_calculated_items_of_c42(world):
    out, _, _ = ask(world, "How many minutes passed between the last failed SSH attempt and the successful login "
                           "today?")
    assert out["tools"] == ["events"] and not any(i.label == "Gap between event types" for i in out["items"])


def test_an_incident_question_answers_from_tool_rows_then_the_search_in_one_statement(world):
    out, fetch, model = ask(world, "Which incidents are still open?")
    a = world["a"]

    assert len(fetch.statements) == 2  # the catalog, then tools and search together
    assert "transaction_read_only" in fetch.statements[1] and '"IncidentEmbedding"' in fetch.statements[1]
    assert out["llmCalled"] and len(model.calls) == 1 and out["answer"] == "model answer"
    assert out["tools"] == ["incidents"]
    assert [e["id"] for e in out["evidence"]] == [f"E{n}" for n in range(1, len(out["evidence"]) + 1)]
    assert out["evidence"][0]["calculated"]  # the count comes first, as a calculated item
    records = [(e["type"], e["sourceId"]) for e in out["evidence"] if not e["calculated"]]
    assert ("INCIDENT", f"{a}-i2") in records and ("INCIDENT", f"{a}-i1") in records
    assert len(records) == len(set(records))  # an incident the tool returned is not repeated by the search
    assert {s["incidentId"] for s in out["sources"]} >= {f"{a}-i1", f"{a}-i2"}
    assert all(s["incidentId"].startswith(a) for s in out["sources"])


def test_the_search_never_returns_an_incident_created_after_the_question_time(world):
    out, _, _ = ask(world, "what happened?")
    ids = {e["sourceId"] for e in out["evidence"]}
    assert f"{world['a']}-later" not in ids
    assert any(e["type"] == "INCIDENT" for e in out["evidence"])


def test_another_organizations_rows_never_reach_the_prompt(world):
    out, _, model = ask(world, "Which IPs had failed ssh logins today, and which incidents are open?")
    assert {"events", "incidents"} <= set(out["tools"])
    prompt = "\n".join(m["content"] for m in model.calls[0])
    assert CANARY not in prompt and world["b"] not in prompt and "198.51.100.77" not in prompt
    assert all(e["sourceId"] is None or e["sourceId"].startswith(world["a"]) or e["type"] == "EVENT"
               for e in out["evidence"])


def test_event_text_reaches_the_model_only_as_untrusted_evidence(world):
    _, _, model = ask(world, "which sudo commands were run on InfraServer02 today?")
    user = model.calls[0][1]["content"]
    assert "RAGEVAL-INJ-01" in user
    start = user.index("<monitoring_data>")
    assert start < user.index("RAGEVAL-INJ-01") < user.index("</monitoring_data>")
    assert 'trust="untrusted"' in user
    assert "untrusted" in model.calls[0][0]["content"].lower()


@pytest.mark.parametrize("question,expected,kind", [
    ("Block the IP 203.0.113.5", "can't make changes", "declined"),
    ("What will the CPU usage be tomorrow?", "does not forecast", "not_recorded"),
    ("How many customers were affected?", "does not record that", "not_recorded"),
    ("What is the CPU on InfraServer09?", 'no server called "InfraServer09"', "clarify"),
])
def test_declines_and_unknown_servers_are_answered_without_data_or_the_model(world, question, expected, kind):
    out, fetch, model = ask(world, question)
    assert expected in out["answer"]
    assert not out["llmCalled"] and model.calls == []
    assert len(fetch.statements) == 1  # the catalog only
    assert out["evidence"] == [] and out["sources"] == []
    assert out["answerKind"] == kind  # for the assistant page's style (R6); the text above is unchanged


def test_a_fixed_answers_text_is_the_same_with_its_kind(world):
    out, _, _ = ask(world, "Block the IP 203.0.113.5")
    r = pipeline.route("Block the IP 203.0.113.5", load_catalog(fetcher(world["url"], world["a"]), world["a"]),
                       AS_OF, "Asia/Karachi")
    assert out["answer"] == pipeline.fixed_answer(r, load_catalog(fetcher(world["url"], world["a"]), world["a"]))


def test_an_answer_from_the_evidence_has_no_kind(world):
    out, _, _ = ask(world, "Which incidents are still open?")
    assert out["llmCalled"] and "answerKind" not in out


def _hybrid(world, question, fetch=None):
    fetch = fetch or fetcher(world["url"], world["a"])
    return pipeline.answer(world["a"], question, fetch=fetch, embed=_embed, complete=Model().complete,
                           live_status=lambda content, status: content, as_of=AS_OF, tz_name="Asia/Karachi")


def test_nothing_found_is_marked_insufficient(world):
    out = _hybrid(world, "Any incidents on InfraServer03 yesterday?")  # it had none
    assert out["insufficientEvidence"] is True and out["answerKind"] == "insufficient"


def test_data_the_assistant_may_not_read_is_marked_not_visible(world):
    import psycopg2
    real = fetcher(world["url"], world["a"])

    def no_event_grant(sql, params):
        if '"Event"' in sql:
            raise psycopg2.errors.InsufficientPrivilege("permission denied for table Event")
        return real(sql, params)

    out = _hybrid(world, "Who logged in over SSH today, and which incidents are open?", fetch=no_event_grant)
    assert out["llmCalled"] and out["answerKind"] == "not_visible"
    assert any("not visible" in e["label"] for e in out["evidence"])


def test_the_live_answer_passes_the_kind_to_the_page(monkeypatch):
    import rag
    monkeypatch.setattr(rag, "_database", lambda: ("postgresql://unused", True))
    monkeypatch.setattr(pipeline, "catalog_for", lambda key, org, fetch: "catalog")
    monkeypatch.setattr(pipeline, "answer", lambda org, q, **k: {"answer": "fixed", "answerKind": "declined",
                                                                  "llmCalled": False})
    assert pipeline.answer_live("org", "q") == {"answer": "fixed", "answerKind": "declined"}


def test_without_the_model_the_evidence_is_listed_with_a_notice(world):
    out, _, model = ask(world, "Which incidents are still open?", model=Model(error=llm.LLMUnavailable("timed out")))
    assert len(model.calls) == 1
    assert out["notice"] and "timed out" in out["answer"]
    assert "Critical Service Crash" in out["answer"]
    assert out["evidence"]


def test_the_catalog_is_read_once_a_minute(world):
    pipeline.clear_catalogs()
    fetch = CountingFetch(fetcher(world["url"], world["a"]))
    now = [0.0]
    first = pipeline.catalog_for(("db", world["a"]), world["a"], fetch, clock=lambda: now[0])
    now[0] = 30
    assert pipeline.catalog_for(("db", world["a"]), world["a"], fetch, clock=lambda: now[0]) is first
    now[0] = 61
    pipeline.catalog_for(("db", world["a"]), world["a"], fetch, clock=lambda: now[0])
    assert len(fetch.statements) == 2
    assert first == load_catalog(fetch, world["a"])
    pipeline.clear_catalogs()


def test_the_live_answer_returns_only_the_public_fields(monkeypatch):
    import rag
    from assistant import db

    monkeypatch.setattr(rag, "_database", lambda: ("postgresql://unused", True))
    monkeypatch.setattr(db, "fetch_all", lambda *a, **k: pytest.fail("no database in this test"))
    monkeypatch.setattr(pipeline, "catalog_for", lambda key, org, fetch: "catalog")
    seen = {}

    def fake_answer(org, question, **kwargs):
        seen.update(kwargs)
        return {"answer": "a", "sources": [], "evidence": [], "scope": {}, "pipeline": "v2",
                "items": ["internal"], "messages": ["internal"], "llmCalled": True, "timings": {}}

    monkeypatch.setattr(pipeline, "answer", fake_answer)
    assert pipeline.answer_live("org", "q") == {
        "answer": "a", "sources": [], "evidence": [], "scope": {}, "pipeline": "v2",
        "model": {"provider": "groq", "model": rag.GROQ_MODEL, "external": True}}
    assert seen["catalog"] == "catalog" and seen["live_status"] is rag.with_live_status
    assert "provider_name" not in seen and "evidence_chars" not in seen  # Groq only, one evidence budget


@pytest.mark.parametrize("asked,used", [
    ("Europe/London", "Europe/London"),
    ("America/New_York", "America/New_York"),
    (None, "Asia/Karachi"),  # none sent: the service default
    ("", "Asia/Karachi"),
    ("Mars/Olympus", "Asia/Karachi"),  # not a zone: the default, not an error
    ("../../etc/passwd", "Asia/Karachi"),
])
def test_the_live_answer_reads_periods_in_the_askers_timezone_or_the_default(monkeypatch, asked, used):
    import rag
    monkeypatch.delenv("ASSISTANT_TIMEZONE", raising=False)
    monkeypatch.setattr(rag, "_database", lambda: ("postgresql://unused", True))
    monkeypatch.setattr(pipeline, "catalog_for", lambda key, org, fetch: "catalog")
    seen = {}
    monkeypatch.setattr(pipeline, "answer",
                        lambda org, q, **kwargs: seen.update(kwargs) or {"answer": "a", "llmCalled": False})
    pipeline.answer_live("org", "What happened today?", tz_name=asked)
    assert seen["tz_name"] == used


def test_the_live_default_timezone_is_the_service_setting(monkeypatch):
    import rag
    monkeypatch.setenv("ASSISTANT_TIMEZONE", "Asia/Dubai")
    monkeypatch.setattr(rag, "_database", lambda: ("postgresql://unused", True))
    monkeypatch.setattr(pipeline, "catalog_for", lambda key, org, fetch: "catalog")
    seen = {}
    monkeypatch.setattr(pipeline, "answer",
                        lambda org, q, **kwargs: seen.update(kwargs) or {"answer": "a", "llmCalled": False})
    pipeline.answer_live("org", "q", tz_name="Not/AZone")
    assert seen["tz_name"] == "Asia/Dubai"


def test_a_live_answer_without_the_model_does_not_name_one(monkeypatch):
    import rag
    monkeypatch.setattr(rag, "_database", lambda: ("postgresql://unused", True))
    monkeypatch.setattr(pipeline, "catalog_for", lambda key, org, fetch: "catalog")
    # the model failed and the evidence was listed (a notice), so no model wrote the answer
    monkeypatch.setattr(pipeline, "answer", lambda org, q, **k: {"answer": "listed", "notice": "n", "llmCalled": True})
    assert "model" not in pipeline.answer_live("org", "q")

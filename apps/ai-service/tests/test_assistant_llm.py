"""
The assistant's language model step (assistant/llm.py and rag.generate_answer): a timeout, a
token cap, one quick retry, and the retrieval-only answer when the model gives nothing usable.
No real Groq call: the client is a fake.
"""

from types import SimpleNamespace
from unittest import mock

import groq
import httpx
import pytest

import rag
from assistant import llm

REQUEST = httpx.Request("POST", "https://api.groq.test/v1/chat/completions")
ROWS = [("inc-1", ("Incident: High CPU\nSeverity: HIGH\nStatus: OPEN\nCreated: 2026-12-13 09:41:00\n"
                  "- Alert from rule 'High CPU' on server InfraServer01: {\"value\": 97}"),
         "High CPU", "HIGH", "OPEN", 0.2),
        ("inc-2", ("Incident: SSH Brute-Force Detection\nCreated: 2026-12-13 10:02:00\n"
                  "- Alert from rule 'SSH Brute-Force Detection' on server InfraServer02: {}"),
         "SSH Brute-Force Detection", "CRITICAL", "INVESTIGATING", None)]
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


def status_error(cls, code):
    return cls("error", response=httpx.Response(code, request=REQUEST), body=None)


class Client:
    """Replies in turn with each item of `replies`: an exception to raise, or (text, finish_reason)."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        text, finish = reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish)],
                               usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))


def provider(client):
    return llm.GroqProvider(lambda: client, "openai/gpt-oss-120b")


def test_the_call_has_a_timeout_a_token_cap_and_the_original_temperature():
    client = Client(("An answer.", "stop"))
    out = provider(client).complete(MESSAGES)
    assert (out.text, out.prompt_tokens, out.completion_tokens) == ("An answer.", 10, 5)
    (call,) = client.calls
    assert call["timeout"] == 20.0 and call["max_completion_tokens"] == 4096 and call["temperature"] == 0.2


def test_a_failed_connection_or_server_error_is_retried_once():
    client = Client(groq.APIConnectionError(request=REQUEST), ("An answer.", "stop"))
    assert provider(client).complete(MESSAGES).text == "An answer."
    client = Client(status_error(groq.InternalServerError, 503), ("An answer.", "stop"))
    assert provider(client).complete(MESSAGES).text == "An answer."
    assert len(client.calls) == 2


@pytest.mark.parametrize("replies, reason", [
    ((groq.APIConnectionError(request=REQUEST), groq.APIConnectionError(request=REQUEST)), "could not be reached"),
    ((groq.APITimeoutError(request=REQUEST),), "did not answer in time"),  # not retried: 2 x 20 s > 30 s
    ((status_error(groq.RateLimitError, 429),), "rate limit"),
    ((("", "stop"),), "empty answer"),  # K20: seen in the evaluation at a 2048 cap
    ((("   ", "stop"),), "empty answer"),
    ((("Half an ans", "length"),), "cut off"),
])
def test_no_usable_answer_raises_with_a_short_reason(replies, reason):
    client = Client(*replies)
    with pytest.raises(llm.LLMUnavailable, match=reason):
        provider(client).complete(MESSAGES)
    assert len(client.calls) == len(replies)


def rate_limited(retry_after: str):
    response = httpx.Response(429, request=REQUEST, headers={"retry-after": retry_after})
    return groq.RateLimitError("error", response=response, body=None)


def test_a_rate_limit_is_retried_once_when_the_wait_fits_in_the_time_limit():
    # K21: Groq says how long to wait; the retried call gets the time that is left of the 20 s.
    slept, client = [], Client(rate_limited("3"), ("An answer.", "stop"))
    out = llm.GroqProvider(lambda: client, "m", sleep=slept.append, clock=lambda: 100.0).complete(MESSAGES)
    assert out.text == "An answer." and slept == [3.0]
    assert [c["timeout"] for c in client.calls] == [20.0, 17.0]


@pytest.mark.parametrize("replies, sleeps", [
    ((rate_limited("16"),), []),  # 20 - 16 leaves less than 5 s for the answer
    ((rate_limited("2"), rate_limited("2")), [2.0]),  # retried once only
])
def test_a_rate_limit_falls_back_when_the_wait_does_not_fit_or_repeats(replies, sleeps):
    slept, client = [], Client(*replies)
    with pytest.raises(llm.LLMUnavailable, match="rate limit"):
        llm.GroqProvider(lambda: client, "m", sleep=slept.append, clock=lambda: 100.0).complete(MESSAGES)
    assert slept == sleeps and len(client.calls) == len(replies)


def test_the_retrieval_only_answer_lists_what_was_found():
    text = llm.NoneProvider().answer(ROWS, "the language model returned an empty answer")
    assert "returned an empty answer" in text and "2 incidents" in text
    assert "- High CPU, severity HIGH, status OPEN, created 2026-12-13 09:41:00 UTC, server InfraServer01" in text
    assert "SSH Brute-Force Detection, severity CRITICAL, status INVESTIGATING" in text


def test_the_retrieval_only_answer_lists_at_most_ten():
    text = llm.NoneProvider().answer(ROWS * 6, "x")
    assert text.count("\n- ") == 11 and text.endswith("- and 2 more.")


@pytest.mark.parametrize("reply", [("", "stop"), ("cut", "length"), ConnectionError("down")])
def test_the_assistant_answers_with_the_evidence_and_a_notice(monkeypatch, reply):
    monkeypatch.setattr(rag, "get_groq_client", lambda: Client(reply))
    answer, notice = rag.generate_answer(MESSAGES, ROWS)
    assert answer.startswith("The language model is unavailable") and "High CPU" in answer
    assert notice.startswith("Answered without the language model")


def test_a_normal_answer_has_no_notice(monkeypatch):
    monkeypatch.setattr(rag, "get_groq_client", lambda: Client(("All good.", "stop")))
    assert rag.generate_answer(MESSAGES, ROWS) == ("All good.", None)


@pytest.mark.parametrize("reply, provider, fallback", [(("All good.", "stop"), "groq", False),
                                                       (("", "stop"), "none", True)])
def test_each_question_logs_one_line_of_measurements_and_never_its_content(monkeypatch, caplog, reply,
                                                                          provider, fallback):
    import json
    import logging

    monkeypatch.setattr(rag, "retrieve_incidents", lambda *_a, **_k: ROWS)
    monkeypatch.setattr(rag, "embed_text", lambda _t: [0.0] * 384)
    monkeypatch.setattr(rag, "get_groq_client", lambda: Client(reply))
    with caplog.at_level(logging.INFO, logger="infrasentinel.assistant"):
        rag.query_incidents("org-secret-id", "which server leaked the password?")
    lines = [r.getMessage() for r in caplog.records if "assistant_question" in r.getMessage()]
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["provider"] == provider and record["fallback"] is fallback and record["evidence"] == 2
    assert {"embed_ms", "retrieval_ms", "llm_ms", "total_ms"} <= set(record)
    if not fallback:
        assert (record["prompt_tokens"], record["completion_tokens"]) == (10, 5)
    for private in ("org-secret-id", "leaked the password", "All good.", "High CPU", "InfraServer01"):
        assert private not in lines[0]


def test_the_response_carries_the_notice_only_when_the_model_was_not_used(monkeypatch):
    monkeypatch.setattr(rag, "retrieve_incidents", lambda *_a, **_k: ROWS)
    monkeypatch.setattr(rag, "embed_text", lambda _t: [0.0] * 384)
    monkeypatch.setattr(rag, "get_groq_client", lambda: Client(("", "stop")))
    result = rag.query_incidents("org-1", "what happened?")
    assert "notice" in result and [s["incidentId"] for s in result["sources"]] == ["inc-1", "inc-2"]
    monkeypatch.setattr(rag, "get_groq_client", lambda: Client(("All good.", "stop")))
    assert set(rag.query_incidents("org-1", "what happened?")) == {"answer", "sources"}


# --- the local model (R6) -----------------------------------------------------------------------

class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("bad", request=httpx.Request("POST", "http://x"), response=None)

    def json(self):
        return self._data


def ollama(reply=None, error=None):
    calls = []

    def post(url, json, timeout):
        calls.append((url, json, timeout))
        if error:
            raise error
        return FakeResponse(reply)
    return llm.OllamaProvider("http://127.0.0.1:11434/", "qwen2.5:3b-instruct", post=post), calls


def test_ollama_sends_one_bounded_non_streaming_chat_and_reads_the_answer():
    provider, calls = ollama({"message": {"content": "2 incidents [E1]."}, "done_reason": "stop",
                              "prompt_eval_count": 900, "eval_count": 40})
    out = provider.complete([{"role": "user", "content": "q"}])
    assert (out.text, out.prompt_tokens, out.completion_tokens) == ("2 incidents [E1].", 900, 40)
    url, body, timeout = calls[0]
    assert url == "http://127.0.0.1:11434/api/chat" and body["stream"] is False
    assert body["options"]["num_ctx"] == llm.OLLAMA_NUM_CTX and body["options"]["temperature"] == llm.TEMPERATURE
    assert timeout == llm.OLLAMA_TIMEOUT_S and provider.external is False


@pytest.mark.parametrize("reply, error, reason", [
    (None, httpx.ReadTimeout("slow"), "did not answer in time"),
    (None, httpx.ConnectError("refused"), "could not be reached"),
    ({"message": {"content": "   "}, "done_reason": "stop"}, None, "empty answer"),
    ({"message": {"content": "half"}, "done_reason": "length"}, None, "cut off"),
])
def test_a_failed_local_model_raises_so_the_evidence_is_listed(reply, error, reason):
    provider, _ = ollama(reply, error)
    with pytest.raises(llm.LLMUnavailable, match=reason):
        provider.complete([{"role": "user", "content": "q"}])


@pytest.mark.parametrize("url, private", [
    ("http://localhost:11434", True), ("http://127.0.0.1:11434", True), ("http://[::1]:11434", True),
    ("http://192.168.1.20:11434", True), ("http://10.0.0.5:11434", True),
    ("https://api.example.com", False), ("http://8.8.8.8:11434", False), ("http://ollama.internal:11434", False),
])
def test_the_local_model_must_be_on_this_machine_or_a_private_network(url, private):
    assert llm.is_private_url(url) is private
    if not private:
        with pytest.raises(ValueError, match="OLLAMA_URL"):
            llm.OllamaProvider(url, "m")
        assert llm.OllamaProvider(url, "m", allow_remote=True).url == url.rstrip("/")


def test_the_provider_is_chosen_by_the_environment_and_never_falls_back_to_groq():
    get_client = mock.Mock()
    assert isinstance(llm.provider_from_env(get_client, "g", env={}), llm.GroqProvider)
    local = llm.provider_from_env(get_client, "g", env={"LLM_PROVIDER": "ollama", "LLM_MODEL": "llama3.2:3b"})
    assert isinstance(local, llm.OllamaProvider) and local.model == "llama3.2:3b"
    assert llm.describe(local) == {"provider": "ollama", "model": "llama3.2:3b", "external": False}
    off = llm.provider_from_env(get_client, "g", env={"LLM_PROVIDER": "none"})
    with pytest.raises(llm.LLMUnavailable, match="switched off"):
        off.complete([])
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        llm.provider_from_env(get_client, "g", env={"LLM_PROVIDER": "openai"})
    with pytest.raises(ValueError, match="OLLAMA_URL"):
        llm.provider_from_env(get_client, "g", env={"LLM_PROVIDER": "ollama", "OLLAMA_URL": "https://x.example.com"})
    get_client.assert_not_called()

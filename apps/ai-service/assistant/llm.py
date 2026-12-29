"""The assistant's language model, and what it answers when the model cannot.

GroqProvider calls Groq with a timeout, a completion-token cap and one quick retry. If the model
fails, returns an empty answer or is cut off by the cap, it raises LLMUnavailable, and the
assistant answers with NoneProvider instead: the incidents it found, listed without a written
answer, with a notice. The user always gets the evidence, never an error or a blank reply
(K20, DEF-27).
"""

import re
import time
from dataclasses import dataclass

import groq

TEMPERATURE = 0.2  # unchanged from the original assistant
# gpt-oss counts its reasoning inside the completion tokens: the evaluation saw answers that
# needed 2,116 (eval_rag/results/BASELINE_DEV.md), and 2048 left two answers empty. So the cap is
# the evaluation's locked 4096, not a typical "answer length" such as 500.
MAX_COMPLETION_TOKENS = 4096
# The API waits 30 s for the whole question; this leaves time for retrieval. A timeout is not
# retried (a second one would pass 30 s); a failed connection or a server error is retried once.
TIMEOUT_S = 20.0
# A rate limit is retried once, after Groq's retry-after wait, only if the wait still leaves this
# much of the 20 s for the answer; the retried call gets the time that is left (K21).
MIN_ANSWER_S = 5.0


@dataclass
class Completion:
    text: str
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None


class LLMUnavailable(Exception):
    """The language model gave no usable answer; the message is a short reason for the notice."""


class GroqProvider:
    name = "groq"
    external = True  # the evidence is sent to Groq

    def __init__(self, get_client, model: str, sleep=time.sleep, clock=time.monotonic):
        self._get_client, self.model = get_client, model
        self._sleep, self._clock = sleep, clock

    def complete(self, messages: list[dict]) -> Completion:
        start, timeout = self._clock(), TIMEOUT_S
        for attempt in (1, 2):
            try:
                response = self._get_client().chat.completions.create(
                    model=self.model, messages=messages, temperature=TEMPERATURE,
                    max_completion_tokens=MAX_COMPLETION_TOKENS, timeout=timeout)
                break
            except groq.APITimeoutError as err:
                raise LLMUnavailable("the language model did not answer in time") from err
            except (groq.APIConnectionError, groq.InternalServerError) as err:
                if attempt == 2:
                    raise LLMUnavailable("the language model could not be reached") from err
            except groq.RateLimitError as err:
                wait = _retry_after(err)
                left = TIMEOUT_S - (self._clock() - start) - (wait or 0.0)
                if attempt == 2 or wait is None or left < MIN_ANSWER_S:
                    raise LLMUnavailable("the language model's rate limit was reached") from err
                self._sleep(wait)
                timeout = left
        choice = response.choices[0]
        text = choice.message.content or ""
        finish_reason = _as(getattr(choice, "finish_reason", None), str)
        usage = getattr(response, "usage", None)
        if finish_reason == "length":
            raise LLMUnavailable("the language model's answer was cut off")
        if not text.strip():
            raise LLMUnavailable("the language model returned an empty answer")
        return Completion(text=text, finish_reason=finish_reason,
                          prompt_tokens=_as(getattr(usage, "prompt_tokens", None), int),
                          completion_tokens=_as(getattr(usage, "completion_tokens", None), int))


def describe(provider) -> dict:
    """What each answer reports about its model (shown on the assistant page)."""
    return {"provider": provider.name, "model": provider.model, "external": provider.external}


def _retry_after(err) -> float | None:
    """Seconds Groq asks us to wait (its retry-after header), or None if it does not say."""
    response = getattr(err, "response", None)
    try:
        return max(0.0, float(response.headers.get("retry-after")))
    except (AttributeError, TypeError, ValueError):
        return None


def _as(value, kind):
    """The value if it has the expected type, else None (a provider may leave usage fields out)."""
    return value if isinstance(value, kind) else None


_CREATED = re.compile(r"^Created: (.+)$", re.MULTILINE)
_SERVER = re.compile(r" on server (\S+?):")


class NoneProvider:
    """Answers without a language model: lists the incidents retrieval found, in the order it
    found them, with the facts stored in each summary."""

    name = "none"
    MAX_LISTED = 10

    def answer(self, rows: list[tuple], reason: str) -> str:
        lines = [(f"The language model is unavailable ({reason}), so I can't write an answer. "
                  f"Here are the {len(rows)} incidents I found for your question, as recorded:")]
        for _id, content, title, severity, status, _distance in rows[: self.MAX_LISTED]:
            created = _CREATED.search(content or "")
            servers = sorted(set(_SERVER.findall(content or "")))
            parts = [f"- {title}", f"severity {severity}", f"status {status}"]
            if created:
                parts.append(f"created {created.group(1)} UTC")
            if servers:
                parts.append("server " + ", ".join(servers))
            lines.append(", ".join(parts))
        if len(rows) > self.MAX_LISTED:
            lines.append(f"- and {len(rows) - self.MAX_LISTED} more.")
        return "\n".join(lines)


def notice(reason: str) -> str:
    return f"Answered without the language model ({reason}): the incidents are listed as retrieved."

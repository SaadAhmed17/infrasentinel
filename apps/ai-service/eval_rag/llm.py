"""The evaluation's generator: Groq with the settings fixed in settings.json (PROTOCOL.md).

Every configuration uses the same client, so differences between configurations come from
retrieval. Each call records its time, tokens and finish reason; rate-limited calls are
retried after a wait, and the retries are recorded too.

Time spent waiting (the pause between calls, the waits before retries and the failed attempts)
is returned separately as waited_s, so it is not counted as the assistant's latency. A wait
longer than max_wait_s (usually the daily token limit) stops the run instead of sleeping.
"""

import json
import time
from dataclasses import dataclass

from common import SETTINGS_FILE, EvalError

RETRYABLE = ("RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError")
MAX_WAIT_S = 600.0


class LLMStopped(EvalError):
    """The provider asked for a wait longer than the run accepts; the run stops and can be resumed."""


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int | None
    completion_tokens: int | None
    seconds: float
    finish_reason: str | None
    retries: int = 0
    waited_s: float = 0.0


def load_settings(path: str = SETTINGS_FILE) -> dict:
    with open(path, encoding="utf-8") as f:
        settings = json.load(f)
    for key in ("provider", "model", "temperature", "max_completion_tokens", "timeout_s", "locked"):
        if key not in settings:
            raise EvalError(f"settings.json is missing {key}")
    if settings["provider"] != "groq":
        raise EvalError("only the groq provider is used in this evaluation")
    return settings


class GroqChat:
    def __init__(self, settings: dict, pace_s: float = 0.0, max_retries: int = 5, client=None,
                 max_wait_s: float = MAX_WAIT_S, api_key: str | None = None):
        self.settings = settings
        self._api_key = api_key
        self.pace_s = pace_s
        self.max_retries = max_retries
        self.max_wait_s = max_wait_s
        self._client = client
        self._last_call = None

    @property
    def client(self):
        if self._client is None:
            from groq import Groq
            if not self._api_key:
                raise EvalError("no Groq key given (EVAL_GROQ_API_KEY_A ... _E in .env.rag-eval)")
            self._client = Groq(api_key=self._api_key, max_retries=0,
                                timeout=self.settings["timeout_s"])
        return self._client

    def _wait_for_pace(self) -> float:
        if self._last_call is None:
            return 0.0
        wait = self.pace_s - (time.monotonic() - self._last_call)
        if wait <= 0:
            return 0.0
        time.sleep(wait)
        return wait

    def complete(self, messages: list[dict]) -> LLMResult:
        retries, waited = 0, 0.0
        while True:
            waited += self._wait_for_pace()
            self._last_call = time.monotonic()
            started = time.perf_counter()
            try:
                completion = self.client.chat.completions.create(
                    model=self.settings["model"],
                    messages=messages,
                    temperature=self.settings["temperature"],
                    max_completion_tokens=self.settings["max_completion_tokens"],
                )
            except Exception as err:
                if type(err).__name__ not in RETRYABLE or retries >= self.max_retries:
                    raise
                retries += 1
                retry_after = _retry_after(err)
                delay = retry_after if retry_after is not None else min(60, 5 * 2 ** (retries - 1))
                if delay > self.max_wait_s:
                    raise LLMStopped(f"the provider asked to wait {delay:.0f} s, more than {self.max_wait_s:.0f} s "
                                     "(usually the daily token limit)") from err
                waited += (time.perf_counter() - started) + delay
                time.sleep(delay)
                continue
            seconds = time.perf_counter() - started
            choice = completion.choices[0]
            usage = getattr(completion, "usage", None)
            return LLMResult(
                text=choice.message.content or "",
                prompt_tokens=getattr(usage, "prompt_tokens", None),
                completion_tokens=getattr(usage, "completion_tokens", None),
                seconds=seconds,
                finish_reason=getattr(choice, "finish_reason", None),
                retries=retries,
                waited_s=waited,
            )


def _retry_after(err) -> float | None:
    response = getattr(err, "response", None)
    value = getattr(response, "headers", {}).get("retry-after") if response is not None else None
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None

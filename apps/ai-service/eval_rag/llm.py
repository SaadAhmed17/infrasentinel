"""The evaluation's generator: Groq with the settings fixed in settings.json (PROTOCOL.md).

Every configuration uses the same client, so differences between configurations come from
retrieval. Each call records its time, tokens and finish reason; rate-limited calls are
retried after a wait, and the retries are recorded too.
"""

import json
import time
from dataclasses import dataclass

from common import SETTINGS_FILE, EvalError, groq_api_key

RETRYABLE = ("RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError")


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int | None
    completion_tokens: int | None
    seconds: float
    finish_reason: str | None
    retries: int = 0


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
    def __init__(self, settings: dict, pace_s: float = 0.0, max_retries: int = 5, client=None):
        self.settings = settings
        self.pace_s = pace_s
        self.max_retries = max_retries
        self._client = client
        self._last_call = 0.0

    @property
    def client(self):
        if self._client is None:
            from groq import Groq
            self._client = Groq(api_key=groq_api_key(), max_retries=0,
                                timeout=self.settings["timeout_s"])
        return self._client

    def _wait_for_pace(self):
        wait = self.pace_s - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)

    def complete(self, messages: list[dict]) -> LLMResult:
        retries = 0
        while True:
            self._wait_for_pace()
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
                time.sleep(retry_after if retry_after is not None else min(60, 5 * 2 ** (retries - 1)))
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
            )


def _retry_after(err) -> float | None:
    response = getattr(err, "response", None)
    value = getattr(response, "headers", {}).get("retry-after") if response is not None else None
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None

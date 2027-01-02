"""A thin wrapper around the LLM provider. The rest of the code uses only this file.

It keeps to the limits, waits when the provider says so, and retries when the provider fails.
"""

import json
import time
from dataclasses import dataclass

from openai import APIConnectionError, APIStatusError, BadRequestError, OpenAI, RateLimitError

from invoice_agent.config import ROOT, get_secret, load_llm_settings
from invoice_agent.quota import DailyLimitReached, Quota

USAGE_FILE = ROOT / "usage.jsonl"
RETRY_WAITS = [5, 20, 60]  # seconds before each new try when the provider fails
LONGEST_WAIT = 300  # a longer retry-after means that a daily limit ran out
REPLY_TOKENS = 1500  # room to leave for the reply when pacing


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text written by the model. Validate it before use.


@dataclass(frozen=True)
class Reply:
    text: str | None
    tool_calls: list[ToolCall]
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    seconds: float
    rate_limits: dict[str, str]
    rejected: bool = False  # the provider refused the model's JSON and reported no token counts
    reasoning: str | None = None  # what the model wrote while thinking, for the run log


class LLM:
    def __init__(self, client: OpenAI | None = None, quota: Quota | None = None) -> None:
        self.settings = load_llm_settings()
        self.quota = quota or Quota(USAGE_FILE, self.settings.limits)
        # No hidden retries: every request must show up in our own counts and timings.
        self.client = client or OpenAI(
            base_url=self.settings.base_url,
            api_key=get_secret(self.settings.api_key_env),
            max_retries=0,
            timeout=60,
        )

    def chat(
        self,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        schema: dict | None = None,
    ) -> Reply:
        """Ask the model once. Pass tools or a JSON schema, not both."""
        if tools and schema:
            raise ValueError("The provider cannot combine tools with structured output.")

        request = {
            "model": model,
            "messages": messages,
            "reasoning_effort": self.settings.reasoning_effort,
        }
        if tools:
            request["tools"] = tools
        if schema:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "strict": True, "schema": schema},
            }

        # About 4 characters per token. An estimate is enough, because it only sets the pace.
        tokens_needed = len(json.dumps(request)) // 4 + REPLY_TOKENS
        start = time.perf_counter()
        try:
            raw, seconds = self._send(request, tokens_needed)
        except BadRequestError as error:
            # The model wrote bad JSON or called a tool that does not exist. Even strict mode
            # sometimes fails. This is a bad reply for the caller to handle, not a broken request.
            if "failed_generation" not in (error.body or {}):
                raise
            self.quota.record(model, tokens_needed, error.response.headers, "rejected JSON")
            text = error.body["failed_generation"]
            return Reply(text, [], 0, 0, 0, time.perf_counter() - start, {}, rejected=True)
        response = raw.parse()
        message = response.choices[0].message
        details = response.usage.prompt_tokens_details
        cached_tokens = (details.cached_tokens or 0) if details else 0
        # Cached tokens do not count towards the limits.
        counted = response.usage.prompt_tokens - cached_tokens + response.usage.completion_tokens
        self.quota.record(model, counted, raw.headers)
        return Reply(
            text=message.content,
            tool_calls=[
                ToolCall(call.id, call.function.name, call.function.arguments)
                for call in message.tool_calls or []
            ],
            input_tokens=response.usage.prompt_tokens,
            cached_tokens=cached_tokens,
            output_tokens=response.usage.completion_tokens,
            seconds=seconds,
            reasoning=getattr(message, "reasoning", None),
            rate_limits={k: v for k, v in raw.headers.items() if k.startswith("x-ratelimit-")},
        )

    def _send(self, request: dict, tokens_needed: int):
        """Send a request, with waits and retries. The time covers only the try that worked."""
        model = request["model"]
        waits = iter(RETRY_WAITS)
        while True:
            self.quota.wait_for_room(model, tokens_needed)
            start = time.perf_counter()
            try:
                raw = self.client.chat.completions.with_raw_response.create(**request)
                return raw, time.perf_counter() - start
            except BadRequestError:
                raise  # our request or the model's JSON is wrong, so the caller must handle it
            except (APIConnectionError, APIStatusError) as error:
                status = getattr(error, "status_code", "no connection")
                self.quota.record(model, 0, {}, str(status))
                wait = next(waits, None)
                if isinstance(error, RateLimitError):
                    retry_after = float(error.response.headers.get("retry-after", 60))
                    if retry_after > LONGEST_WAIT:
                        raise DailyLimitReached(
                            f"The provider says to wait {retry_after:.0f} seconds for {model}. "
                            "Run this again later to continue."
                        ) from error
                    if wait is not None:
                        wait = retry_after + 1
                elif isinstance(error, APIStatusError) and error.status_code < 500:
                    raise  # our request is wrong, so sending it again cannot help
                if wait is None:
                    raise  # out of tries
                self.quota.sleep(wait)

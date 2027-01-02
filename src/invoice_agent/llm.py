"""A thin wrapper around the LLM provider. The rest of the code uses only this file.

It keeps to the limits and the budget, records the cost of every request, and retries when the
provider is busy or fails.
"""

import json
import time
from dataclasses import dataclass

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI, RateLimitError

from invoice_agent.config import ROOT, get_secret, load_llm_settings
from invoice_agent.quota import Quota, StopRun

USAGE_FILE = ROOT / "usage.jsonl"
RETRY_WAITS = [5, 20, 60]  # seconds before each new try when the provider is busy or fails
LONGEST_WAIT = 300  # do not sit and wait longer than this. Stop, and continue later.
REPLY_TOKENS = 1500  # room to leave for the reply when pacing
MAX_REPLY_TOKENS = 16_000  # reasoning included. It also caps what one request can cost.
TIMEOUT = 240  # seconds. Long enough for a full reply at about 70 tokens a second.


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text written by the model. Validate it before use.


@dataclass(frozen=True)
class Reply:
    text: str | None
    tool_calls: list[ToolCall]
    input_tokens: int  # cached ones included
    cached_tokens: int
    output_tokens: int  # reasoning included
    seconds: float
    dollars: float
    reasoning: str | None = None  # what the model wrote while thinking
    cut_off: bool = False  # it reached MAX_REPLY_TOKENS, so it may be incomplete


def assistant_message(reply: Reply) -> dict:
    """The model's own reply, as it has to be sent back in the next request.

    The reasoning goes back too, so that the model remembers why it made its tool calls.
    """
    message = {"role": "assistant", "content": reply.text or ""}
    if reply.reasoning:
        message["reasoning_content"] = reply.reasoning
    if reply.tool_calls:
        message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in reply.tool_calls
        ]
    return message


class LLM:
    def __init__(self, client: OpenAI | None = None, quota: Quota | None = None) -> None:
        self.settings = load_llm_settings()
        self.quota = quota or Quota(USAGE_FILE, self.settings.limits)
        # No hidden retries: every request must show up in our own counts and timings.
        self.client = client or OpenAI(
            base_url=self.settings.base_url,
            api_key=get_secret(self.settings.api_key_env),
            max_retries=0,
            timeout=TIMEOUT,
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
            raise ValueError("We have not checked tools together with structured output.")

        request = {
            "model": model,
            "messages": messages,
            "reasoning_effort": self.settings.models[model].reasoning_effort,
            "max_tokens": MAX_REPLY_TOKENS,
        }
        if tools:
            request["tools"] = tools
        if schema:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "strict": True, "schema": schema},
            }

        raw, seconds = self._send(request)
        response = raw.parse()
        choice, usage = response.choices[0], response.usage
        details = usage.prompt_tokens_details
        cached_tokens = (details.cached_tokens or 0) if details else 0
        dollars = self.settings.models[model].cost(
            usage.prompt_tokens, cached_tokens, usage.completion_tokens
        )
        self._record(model, usage.prompt_tokens + usage.completion_tokens, dollars, raw.headers)
        return Reply(
            text=choice.message.content,
            tool_calls=[
                ToolCall(call.id, call.function.name, call.function.arguments)
                for call in choice.message.tool_calls or []
            ],
            input_tokens=usage.prompt_tokens,
            cached_tokens=cached_tokens,
            output_tokens=usage.completion_tokens,
            seconds=seconds,
            dollars=dollars,
            reasoning=getattr(choice.message, "reasoning_content", None),
            cut_off=choice.finish_reason == "length",
        )

    def _record(self, model: str, tokens: int, dollars: float, headers, error=None) -> None:
        self.quota.record(self.settings.provider, model, tokens, dollars, headers, error)

    def _send(self, request: dict):
        """Send a request, with waits and retries. The time covers only the try that worked."""
        model = request["model"]
        # About 4 characters per token. An estimate is enough for the pace and the budget.
        tokens = len(json.dumps(request)) // 4
        highest_cost = self.settings.models[model].cost(tokens, 0, MAX_REPLY_TOKENS)
        waits = iter(RETRY_WAITS)
        while True:
            self.quota.wait_for_room(model, tokens + REPLY_TOKENS, highest_cost)
            start = time.perf_counter()
            try:
                raw = self.client.chat.completions.with_raw_response.create(**request)
                return raw, time.perf_counter() - start
            except APITimeoutError:
                # We may still pay for it and never learn how much, so count the most it can be.
                self._record(model, tokens + MAX_REPLY_TOKENS, highest_cost, {}, "timeout")
                wait = next(waits, None)
                if wait is None:
                    raise
            except APIConnectionError:
                self._record(model, 0, 0, {}, "no connection")
                wait = next(waits, None)
                if wait is None:
                    raise
            except APIStatusError as error:
                headers = error.response.headers
                self._record(model, 0, 0, headers, str(error.status_code))
                if error.status_code < 500 and not isinstance(error, RateLimitError):
                    raise  # our request is wrong, so sending it again cannot help
                wait = next(waits, None)
                if wait is None:
                    raise  # out of tries
                if "retry-after" in headers:  # it may be missing, and then our own waits apply
                    retry_after = float(headers["retry-after"])
                    if retry_after > LONGEST_WAIT:
                        raise StopRun(
                            f"The provider says to wait {retry_after:.0f} seconds for {model}. "
                            "Run this again later to continue."
                        ) from error
                    wait = retry_after + 1
            self.quota.sleep(wait)

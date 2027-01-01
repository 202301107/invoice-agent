"""A thin wrapper around the LLM provider. The rest of the code uses only this file."""

import time
from dataclasses import dataclass

from openai import OpenAI

from invoice_agent.config import get_secret, load_llm_settings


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


class LLM:
    def __init__(self) -> None:
        self.settings = load_llm_settings()
        # No hidden retries: every request must show up in our own counts and timings.
        self.client = OpenAI(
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
        """Send one request. Pass tools or a JSON schema, not both."""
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

        start = time.perf_counter()
        raw = self.client.chat.completions.with_raw_response.create(**request)
        seconds = time.perf_counter() - start

        response = raw.parse()
        message = response.choices[0].message
        details = response.usage.prompt_tokens_details
        return Reply(
            text=message.content,
            tool_calls=[
                ToolCall(call.id, call.function.name, call.function.arguments)
                for call in message.tool_calls or []
            ],
            input_tokens=response.usage.prompt_tokens,
            cached_tokens=(details.cached_tokens or 0) if details else 0,
            output_tokens=response.usage.completion_tokens,
            seconds=seconds,
            rate_limits={k: v for k, v in raw.headers.items() if k.startswith("x-ratelimit-")},
        )

"""Limits, budget, waits and retries, with a fake clock and provider. Nothing really waits."""

import json
from types import SimpleNamespace

import httpx2
import pytest
from openai import APITimeoutError, BadRequestError, InternalServerError, RateLimitError

from invoice_agent.config import Limits, load_llm_settings
from invoice_agent.llm import LLM, MAX_REPLY_TOKENS, TIMEOUT, assistant_message
from invoice_agent.quota import Quota, StopRun

LIMITS = Limits(requests_per_minute=3, tokens_per_minute=6000, dollars=1.0)
MODEL = load_llm_settings().agent_candidates[0]


class Clock:
    def __init__(self):
        self.time = 1000.0
        self.waits = []

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.time += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def quota(tmp_path, clock):
    return Quota(tmp_path / "usage.jsonl", LIMITS, now=lambda: clock.time, sleep=clock.sleep)


def test_waits_when_the_minute_has_no_requests_left(quota, clock):
    for _ in range(3):
        quota.record("p", "m", 1, 0, {})
        clock.time += 10
    quota.wait_for_room("other", 1, 0)  # each model has its own limit
    assert clock.waits == []
    quota.wait_for_room("m", 1, 0)
    assert clock.waits == [31]  # the first request was 30 seconds ago


def test_waits_until_enough_tokens_are_free(quota, clock):
    """It keeps waiting until enough requests are more than a minute old."""
    quota.record("p", "m", 3000, 0, {})
    clock.time += 10
    quota.record("p", "m", 2500, 0, {})
    quota.wait_for_room("m", 500, 0)
    assert clock.waits == []
    quota.wait_for_room("m", 4000, 0)
    assert clock.waits == [51, 10]


def test_a_request_bigger_than_the_limit_only_waits_for_an_empty_minute(quota, clock):
    quota.record("p", "m", 10, 0, {})
    quota.wait_for_room("m", 99_999, 0)
    assert clock.waits == [61]


def test_waits_for_one_request_to_come_back_when_the_provider_says_none_is_left(quota, clock):
    quota.record("p", "m", 1, 0, {"x-ratelimit-remaining-requests": "0"})
    quota.wait_for_room("m", 1, 0)
    assert clock.waits == [21]  # 3 a minute is one every 20 seconds


def test_stops_before_a_request_that_could_pass_the_budget(quota, clock):
    quota.file.write_text('{"time": 1, "model": "m", "tokens": 9, "error": null}\n')  # free plan
    quota.record("p", "m", 1, 0.5, {})
    quota.record("p", "other", 1, 0.25, {})
    restarted = Quota(quota.file, LIMITS, now=lambda: clock.time, sleep=clock.sleep)
    assert restarted.spent() == 0.75
    restarted.wait_for_room("m", 1, 0.25)
    with pytest.raises(StopRun, match=r"\$0.75 is spent"):
        restarted.wait_for_room("m", 1, 0.26)


# --- Retries in the LLM wrapper ---


def failure(kind, status, **headers):
    response = httpx2.Response(
        status, headers=headers, request=httpx2.Request("POST", "https://example.com")
    )
    return kind("failed", response=response, body=None)


def success(finish_reason="stop", headers=None, **message):
    usage = SimpleNamespace(
        prompt_tokens=100,
        completion_tokens=20,
        prompt_tokens_details=SimpleNamespace(cached_tokens=40),
    )
    message = SimpleNamespace(**{"content": "hello", "tool_calls": None} | message)
    choice = SimpleNamespace(message=message, finish_reason=finish_reason)
    response = SimpleNamespace(usage=usage, choices=[choice])
    return SimpleNamespace(headers=headers or {}, parse=lambda: response)


def llm_with(quota, *results, sent=None):
    """An LLM whose provider gives these results in order. Errors are raised."""
    results = list(results)

    def create(**request):
        if sent is not None:
            sent.append(request)
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    completions = SimpleNamespace(with_raw_response=SimpleNamespace(create=create))
    return LLM(client=SimpleNamespace(chat=SimpleNamespace(completions=completions)), quota=quota)


def test_records_provider_all_tokens_and_cost_of_every_request(quota):
    """Cached tokens count towards this provider's limit, but cost less."""
    reply = llm_with(quota, success()).chat(MODEL, [])
    price = load_llm_settings().models[MODEL]
    cost = (60 * price.input + 40 * price.cached + 20 * price.output) / 1_000_000
    assert reply.dollars == pytest.approx(cost)
    [row] = quota.rows()
    assert (row["tokens"], row["provider"]) == (120, load_llm_settings().provider)
    assert row["cost"] == pytest.approx(cost)


def test_each_model_gets_its_own_reasoning_effort(quota):
    sent = []
    models = load_llm_settings().models
    for model in models:
        llm_with(quota, success(), sent=sent).chat(model, [])
    assert [r["reasoning_effort"] for r in sent] == [m.reasoning_effort for m in models.values()]
    assert {r["max_tokens"] for r in sent} == {MAX_REPLY_TOKENS}


def test_reasoning_is_kept_and_sent_back_with_every_tool_call(quota):
    calls = [
        SimpleNamespace(id=i, function=SimpleNamespace(name="t", arguments="{}")) for i in "ab"
    ]
    made = success(content=None, tool_calls=calls, reasoning_content="Look up both.")
    reply = llm_with(quota, made).chat(MODEL, [])
    assert reply.reasoning == "Look up both."
    message = assistant_message(reply)
    assert (message["reasoning_content"], message["content"]) == ("Look up both.", "")
    assert [call["id"] for call in message["tool_calls"]] == ["a", "b"]

    plain = assistant_message(llm_with(quota, success()).chat(MODEL, []))
    assert plain == {"role": "assistant", "content": "hello"}


def test_a_reply_that_hit_the_length_limit_is_marked(quota):
    assert llm_with(quota, success(finish_reason="length")).chat(MODEL, []).cut_off
    assert not llm_with(quota, success()).chat(MODEL, []).cut_off


def test_waits_as_long_as_the_provider_says(quota, clock):
    busy = failure(RateLimitError, 429, **{"retry-after": "7"})
    reply = llm_with(quota, busy, success()).chat(MODEL, [])
    assert reply.text == "hello"
    assert clock.waits == [8]
    assert [row["error"] for row in quota.rows()] == ["429", None]  # the refused one counts too


def test_uses_its_own_waits_when_the_provider_does_not_say_how_long(quota, clock):
    busy = failure(RateLimitError, 429)
    llm_with(quota, busy, busy, success()).chat(MODEL, [])
    assert clock.waits == [5, 20]


def test_a_very_long_retry_after_stops_the_run(quota, clock):
    with pytest.raises(StopRun, match="3600 seconds"):
        llm_with(quota, failure(RateLimitError, 429, **{"retry-after": "3600"})).chat(MODEL, [])
    assert clock.waits == []


def test_retries_provider_errors_with_growing_waits_then_gives_up(quota, clock):
    down = failure(InternalServerError, 500)
    with pytest.raises(InternalServerError):
        llm_with(quota, down, down, down, down).chat(MODEL, [])
    assert [w for w in clock.waits if w in (5, 20, 60)] == [5, 20, 60]


def test_a_timeout_is_counted_at_the_highest_cost_it_can_have(quota):
    slow = APITimeoutError(request=httpx2.Request("POST", "https://example.com"))
    llm_with(quota, slow, success()).chat(MODEL, [])
    first, second = quota.rows()
    assert first["error"] == "timeout"
    assert first["cost"] >= MAX_REPLY_TOKENS * load_llm_settings().models[MODEL].output / 1_000_000
    assert second["error"] is None


def test_the_timeout_leaves_room_for_a_full_reply():
    assert TIMEOUT * 70 > MAX_REPLY_TOKENS


def test_does_not_retry_a_request_that_is_wrong(quota, clock):
    with pytest.raises(BadRequestError):
        llm_with(quota, failure(BadRequestError, 400)).chat(MODEL, [])
    assert clock.waits == []
    assert json.loads(quota.file.read_text())["error"] == "400"

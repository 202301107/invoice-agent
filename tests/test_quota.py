"""Limits, waits and retries, with a fake clock and a fake provider. Nothing really waits."""

from types import SimpleNamespace

import httpx2
import pytest
from openai import BadRequestError, InternalServerError, RateLimitError

from invoice_agent.config import Limits
from invoice_agent.llm import LLM
from invoice_agent.quota import DAY, DailyLimitReached, Quota

LIMITS = Limits(
    requests_per_minute=3,
    requests_per_day=10,
    tokens_per_minute=6000,  # 100 come back each second
    tokens_per_day=20_000,
    stop_at=0.9,
)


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


def test_stops_at_90_percent_of_the_daily_requests(quota, clock):
    for _ in range(9):
        quota.wait_for_room("m", 1)
        quota.record("m", 1, {})
    with pytest.raises(DailyLimitReached, match="9 requests"):
        quota.wait_for_room("m", 1)
    quota.wait_for_room("other", 1)  # each model has its own limit


def test_stops_before_a_request_that_would_pass_90_percent_of_the_daily_tokens(quota):
    quota.record("m", 17_000, {})
    quota.wait_for_room("m", 1_000)
    with pytest.raises(DailyLimitReached, match="17000 tokens"):
        quota.wait_for_room("m", 1_001)


def test_count_survives_a_restart_and_forgets_after_24_hours(quota, clock):
    quota.record("m", 18_000, {})
    restarted = Quota(quota.file, LIMITS, now=lambda: clock.time, sleep=clock.sleep)
    with pytest.raises(DailyLimitReached):
        restarted.wait_for_room("m", 1)
    clock.time += DAY + 1
    restarted.wait_for_room("m", 1)


def test_waits_when_the_minute_has_no_requests_left(quota, clock):
    for _ in range(3):
        quota.record("m", 1, {})
        clock.time += 10
    quota.wait_for_room("m", 1)
    assert clock.waits == [31]  # the first request was 30 seconds ago


def test_waits_until_enough_tokens_have_come_back(quota, clock):
    quota.record("m", 1, {"x-ratelimit-remaining-tokens": "500"})
    clock.time += 5  # 500 more are back, so 1,000 of the 3,000 are there
    quota.wait_for_room("m", 3000)
    assert clock.waits == [21]


# --- Retries in the LLM wrapper ---


def failure(kind, status, **headers):
    response = httpx2.Response(
        status, headers=headers, request=httpx2.Request("POST", "https://example.com")
    )
    return kind("failed", response=response, body=None)


def success():
    usage = SimpleNamespace(
        prompt_tokens=100,
        completion_tokens=20,
        prompt_tokens_details=SimpleNamespace(cached_tokens=40),
    )
    message = SimpleNamespace(content="hello", tool_calls=None)
    response = SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=message)])
    return SimpleNamespace(headers={}, parse=lambda: response)


def llm_with(quota, *results):
    """An LLM whose provider gives these results in order. Errors are raised."""
    results = list(results)

    def create(**request):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    completions = SimpleNamespace(with_raw_response=SimpleNamespace(create=create))
    return LLM(client=SimpleNamespace(chat=SimpleNamespace(completions=completions)), quota=quota)


def test_counts_tokens_without_the_cached_ones(quota):
    llm_with(quota, success()).chat("m", [])
    assert quota.used("m", DAY)[:2] == (1, 80)


def test_waits_as_long_as_the_provider_says(quota, clock):
    busy = failure(RateLimitError, 429, **{"retry-after": "7"})
    reply = llm_with(quota, busy, success()).chat("m", [])
    assert reply.text == "hello"
    assert clock.waits == [8]
    assert quota.used("m", DAY)[0] == 2  # the refused request counts too
    assert '"error": "429"' in quota.file.read_text()


def test_long_retry_after_means_the_day_is_used_up(quota, clock):
    with pytest.raises(DailyLimitReached, match="3600 seconds"):
        llm_with(quota, failure(RateLimitError, 429, **{"retry-after": "3600"})).chat("m", [])
    assert clock.waits == []


def test_retries_provider_errors_with_growing_waits_then_gives_up(quota, clock):
    down = failure(InternalServerError, 500)
    with pytest.raises(InternalServerError):
        llm_with(quota, down, down, down, down).chat("m", [])
    assert clock.waits == [5, 20, 60]


def test_rejected_json_is_a_bad_reply_and_its_tokens_are_estimated(quota, clock):
    error = failure(BadRequestError, 400)
    error.body = {"failed_generation": '{"total": '}
    reply = llm_with(quota, error).chat("m", [], schema={})
    assert reply.rejected
    assert reply.text == '{"total": '
    requests, tokens, _ = quota.used("m", DAY)
    assert requests == 1
    assert tokens > 1500
    assert clock.waits == []


def test_a_rejected_tool_call_is_a_bad_reply_too(quota):
    error = failure(BadRequestError, 400)
    error.body = {"code": "tool_use_failed", "failed_generation": "<call>"}
    assert llm_with(quota, error).chat("m", [], tools=[{}]).rejected


def test_does_not_retry_a_request_that_is_wrong(quota, clock):
    with pytest.raises(BadRequestError):
        llm_with(quota, failure(BadRequestError, 400)).chat("m", [])
    assert clock.waits == []

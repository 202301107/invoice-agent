"""Scoring of agent runs: the cited policies, and the runs that need a look."""

import json

import pytest

from evaluation.run_agent import (
    cost_and_time,
    differences,
    estimate,
    policy_score,
    reports,
    review,
    usage,
)
from invoice_agent.config import load_llm_settings

ANSWER = {"vendor_id": "V-03"}


def step(tool: str, output: dict | None, error: str | None = None) -> dict:
    return {"kind": "tool", "tool": tool, "output": output, "error": error}


def compare(price: str = "0.0000", freight: str = "0", vendor_id: str = "V-03") -> dict:
    lines = [{"price_increase_percent": "0.0000"}, {"price_increase_percent": price}]
    return step(
        "compare_invoice_to_po", {"vendor_id": vendor_id, "lines": lines, "freight": freight}
    )


def totals(difference: str = "0.00") -> dict:
    return step("check_totals", {"checks": [{"difference": "0.00"}, {"difference": difference}]})


def run(*steps: dict, decision: str = "APPROVE", policies=()) -> dict:
    return {"steps": list(steps), "decision": decision, "policy_ids": list(policies)}


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        ([compare(), totals()], []),
        ([compare(price="0.0001"), totals()], ["price"]),
        ([compare(price="-3.0000"), totals()], ["price"]),
        ([compare(freight="450.00"), totals("-0.40")], ["freight", "total"]),
        ([compare(price="9.0000"), compare(), totals()], []),  # the last order is the one used
        ([step("compare_invoice_to_po", None, "no such order")], []),
        ([], []),
    ],
)
def test_finds_what_differed(steps, expected):
    assert differences(run(*steps)) == expected


def test_lists_an_approved_difference_only_when_no_policy_was_cited():
    key = "approved_differences_without_a_policy"
    steps = [compare(price="1.5000"), totals()]
    assert review(run(*steps), ANSWER)[key] == ["price"]
    assert review(run(*steps, policies=["GEN-01"]), ANSWER)[key] == []
    assert review(run(*steps, decision="HOLD"), ANSWER)[key] == []


def test_lists_a_cited_contract_of_another_vendor():
    """VEN-02 is the contract of V-03."""
    key = "cited_contracts_of_another_vendor"
    cited = ["GEN-01", "VEN-02"]
    assert review(run(compare(), policies=cited), ANSWER)[key] == []
    assert review(run(compare(vendor_id="V-07"), policies=cited), ANSWER)[key] == ["VEN-02"]
    # Without an order, the vendor in the answers is used.
    assert review(run(policies=cited), ANSWER)[key] == []
    assert review(run(policies=cited), {"vendor_id": "V-07"})[key] == ["VEN-02"]
    assert review(run(policies=cited), {"vendor_id": None})[key] == ["VEN-02"]


def test_counts_refused_approvals():
    refusal = {"refused": "missing checks", "missing": ["check_totals"]}
    refused = step("submit_recommendation", refusal, "not accepted yet")
    other = step("submit_recommendation", None, "Submit in a reply of its own")
    cases = [
        {"case_id": "a"} | review(run(refused, other, refused), ANSWER),
        {"case_id": "b"} | review(run(other), ANSWER),
    ]
    assert reports(cases)["approvals_refused_for_missing_checks"] == {
        "times": 2,
        "runs": [1, 2],
        "cases": {"a": [["check_totals"], ["check_totals"]]},
    }


def test_scores_cited_policies_against_expected_ones():
    def case(cited, expected):
        return {"policy_ids": cited, "expected_policies": expected}

    cases = [
        case(["GEN-01", "GEN-08"], ["GEN-08", "GEN-01"]),
        case(["GEN-01", "GEN-02"], ["GEN-02"]),  # one too many
        case([], ["GEN-05"]),  # missed
        case(["GEN-07"], []),  # a clean invoice needs none
    ]
    assert policy_score(cases) == {
        "precision": [3, 5],
        "recall": [3, 4],
        "every_expected_policy_cited": [2, 3],
        "exactly_the_expected_policies": [1, 4],
    }


def test_cost_and_time_of_a_run_and_of_all_dev_invoices():
    request = {
        "kind": "model",
        "tool": None,
        "input_tokens": 9_000,
        "cached_tokens": 4_000,
        "output_tokens": 1_000,
        "seconds": 2.0,
        "output": {"dollars": 0.01},
    }
    used = usage(
        {
            "steps": [request, totals(), request],
            "started_at": "2027-01-02 10:00:00+00:00",
            "finished_at": "2027-01-02 10:00:30.500000+00:00",
        }
    )
    assert (used["requests"], used["tool_calls"], used["dollars"]) == (2, 1, 0.02)
    assert (used["model_seconds"], used["total_seconds"]) == (4.0, 30.5)
    limits = load_llm_settings().limits
    assert estimate([used, used], load_llm_settings()) == {
        "invoices": 30,
        "requests": 60,
        "tokens": 600_000,
        "minutes_by_requests": round(60 / limits.requests_per_minute, 1),
        "minutes_by_tokens": round(600_000 / limits.tokens_per_minute, 1),
        "minutes_like_these_runs": 15.2,
        "dollars": 0.6,
    }


def test_scoring_a_run_of_an_earlier_provider_keeps_its_saved_cost_and_time(tmp_path):
    file = tmp_path / "summary.json"
    saved = {"usage": {"dev-07": {"requests": 8}}, "estimate_for_all_dev_invoices": {"days": 3}}
    file.write_text(json.dumps(saved | {"score": "old"}), encoding="utf-8")
    runs = {"dev-07": {"settings": {"provider": "old"}}}
    assert cost_and_time(runs, load_llm_settings(), file) == saved

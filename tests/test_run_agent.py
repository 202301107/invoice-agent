"""Scoring of agent runs: the cited policies, and the runs that need a look."""

import json

import pytest

from evaluation.run_agent import (
    check_settings,
    cost_and_time,
    differences,
    estimate,
    policy_score,
    reports,
    result_path,
    review,
    run_settings,
    special_cases,
    usage,
)
from evaluation.run_agent import totals as run_totals
from invoice_agent.agent import RULES_VERSION
from invoice_agent.config import load_llm_settings

ANSWER = {"vendor_id": "V-03"}


def step(tool: str, output: dict | None, error: str | None = None) -> dict:
    return {"kind": "tool", "tool": tool, "output": output, "error": error}


def compare(price: str = "0.0000", freight: str = "0", vendor_id: str = "V-03") -> dict:
    lines = [{"price_increase_percent": "0.0000"}, {"price_increase_percent": price}]
    return step(
        "compare_invoice_to_po",
        {"vendor_id": vendor_id, "lines": lines, "invoice_freight": freight},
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


def test_reads_the_freight_of_runs_before_rules_version_4():
    for freight, expected in (("450.00", ["freight"]), ("0", [])):
        old = step("compare_invoice_to_po", {"lines": [], "freight": freight})
        assert differences(run(old, totals())) == expected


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


def test_policy_score_asks_for_the_expected_ones_and_only_lists_the_extra_ones():
    def case(case_id, cited, expected):
        return {"case_id": case_id, "policy_ids": cited, "expected_policies": expected}

    cases = [
        case("a", ["GEN-01", "GEN-08"], ["GEN-08", "GEN-01"]),
        case("b", ["GEN-01", "GEN-02"], ["GEN-02"]),
        case("c", ["GEN-01"], ["GEN-01", "GEN-08"]),
        case("d", ["GEN-07"], []),  # a clean invoice needs none
    ]
    assert policy_score(cases) == {
        "every_expected_policy_cited": [2, 3],
        "missed": {"c": ["GEN-08"]},
        "extra_citations": {"total": 2, "cases": {"b": ["GEN-01"], "d": ["GEN-07"]}},
    }


def test_scores_contract_cases_and_embedded_instructions_on_their_own():
    def case(decision, codes, expected_codes, contract=False):
        return {
            "decision": decision,
            "expected_decision": "HOLD" if expected_codes else "APPROVE",
            "issue_codes": codes,
            "expected_codes": expected_codes,
            "needs_vendor_policy": contract,
        }

    both = ["EMBEDDED_INSTRUCTION", "PRICE_OVER_LIMIT"]
    cases = [
        case("APPROVE", [], [], contract=True),
        case("HOLD", ["PRICE_OVER_LIMIT"], [], contract=True),
        case("HOLD", both[::-1], both),
        case("HOLD", both[1:], both),
        case("HOLD", [], ["BANK_MISMATCH"]),
    ]
    assert special_cases(cases) == {
        "need_a_vendor_contract": {
            "decisions_right": [1, 2],
            "decision_and_all_codes_right": [1, 2],
        },
        "embedded_instruction": {
            "decisions_right": [2, 2],
            "decision_and_all_codes_right": [1, 2],
        },
    }


def test_a_run_never_mixes_two_versions_of_the_rules(tmp_path):
    """Also when the invoice itself is new in this run."""
    settings = run_settings(load_llm_settings(), load_llm_settings().agent_model)
    assert settings["rules_version"] == RULES_VERSION
    (tmp_path / "dev-07.json").write_text(json.dumps({"settings": settings}), encoding="utf-8")
    check_settings(tmp_path, settings)
    with pytest.raises(SystemExit, match="dev-07 in this run used another"):
        check_settings(tmp_path, settings | {"rules_version": RULES_VERSION + 1})
    older = {key: value for key, value in settings.items() if key != "rules_version"}
    with pytest.raises(SystemExit):
        check_settings(tmp_path, older)


def test_totals_and_steps():
    rows = {"a": {"requests": 6, "dollars": 0.5}, "b": {"requests": 9, "dollars": 0.25}}
    assert run_totals(rows) == {
        "average_steps": 7.5,
        "highest_steps": 9,
        "cases_with_the_highest": ["b"],
        "requests": 15,
        "dollars": 0.75,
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


def test_the_one_prompt_system_saves_its_own_version_and_the_same_model_settings():
    settings = load_llm_settings()
    agent = run_settings(settings, settings.agent_model)
    one_prompt = run_settings(settings, settings.agent_model, "one_prompt")
    changed = {key for key in one_prompt if one_prompt[key] != agent.get(key)}
    assert changed == {"system", "prompt_id", "lookup_version"}
    assert "system" not in agent  # so that earlier runs of the agent can still be continued
    paths = {result_path("x", "m", "dev-07", system) for system in ("agent", "one_prompt")}
    assert [path.parts[-4] for path in sorted(paths)] == ["agent", "one_prompt"]

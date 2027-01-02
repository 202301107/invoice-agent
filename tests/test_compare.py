"""The comparison of the systems, with small made-up results."""

import pytest

from evaluation.compare import consistency, disagreements, interval, per_invoice, results, tables


def case(case_id="a", decision="HOLD", codes=("X",), expected=("X",), **extra) -> dict:
    return {
        "case_id": case_id,
        "decision": decision,
        "expected_decision": "HOLD" if expected else "APPROVE",
        "issue_codes": list(codes),
        "expected_codes": list(expected),
        "needs_vendor_policy": False,
        "forced_reason": None,
        "policy_ids": [],
    } | extra


@pytest.mark.parametrize(
    ("right", "expected"), [(30, [0.8865, 1.0]), (27, [0.7438, 0.9654]), (21, [0.5212, 0.8334])]
)
def test_the_95_percent_range_is_the_wilson_one(right, expected):
    assert interval(right, 30) == expected


def test_forced_holds_are_counted_both_ways_and_contract_cases_can_be_left_out():
    found = results(
        [
            case("a", forced_reason="stopped", codes=()),
            case("b"),
            case("c", "HOLD", ["X"], [], needs_vendor_policy=True),
        ]
    )
    assert found["score"]["decisions_right"] == [2, 3]
    assert found["score"]["decisions_right_if_forced_holds_are_wrong"] == [1, 3]
    assert found["range_95_if_forced_holds_are_wrong"] == interval(1, 3)
    assert found["without_contract_cases"]["decisions_right"] == [2, 2]
    assert found["without_contract_cases"]["decision_and_all_codes_right"] == [1, 2]


def test_lists_invoices_where_the_decision_or_a_code_differs():
    b = [case("a", codes=["X", "Y"]), case("b", codes=["X"]), case("c", "APPROVE", [], [])]
    c = [case("a", codes=["Y", "X"]), case("b", codes=["X", "Y"]), case("c", "HOLD", ["X"], [])]
    found = disagreements(b, c)
    assert [d["case_id"] for d in found] == ["b", "c"]  # another order is not a difference
    assert found[1] == {
        "case_id": "c",
        "right": ["APPROVE", []],
        "one_prompt": ["APPROVE", []],
        "agent": ["HOLD", ["X"]],
    }


def test_consistency_counts_invoices_and_scores_each_round():
    steady = case("a", codes=["X", "Y"], expected=["X", "Y"])
    rounds = [
        [steady, case("b"), case("c")],
        [steady | {"issue_codes": ["Y", "X"]}, case("b", codes=["X", "Y"]), case("c")],
        [steady, case("b"), case("c", "APPROVE", [])],
    ]
    found = consistency(rounds)
    assert found["decision_changed"] == ["c"]
    assert found["issue_codes_changed"] == ["b", "c"]
    assert [r["decisions_right"] for r in found["rounds"]] == [[3, 3], [3, 3], [2, 3]]
    assert [r["decision_and_all_codes_right"] for r in found["rounds"]] == [[3, 3], [2, 3], [2, 3]]


def request(seconds: float) -> dict:
    tokens = {"input_tokens": 100, "cached_tokens": 50, "output_tokens": 10}
    return {"kind": "model", "seconds": seconds, "output": {"dollars": 0.01}} | tokens


def test_time_is_that_of_model_and_tools_without_waiting():
    run = {
        "steps": [{"kind": "tool", "seconds": 0.5}, request(2.0), request(1.0)],
        "started_at": "2027-01-02 10:00:00+00:00",
        "finished_at": "2027-01-02 10:09:00+00:00",  # mostly waiting for the limit
    }
    used = per_invoice([run])
    assert (used["model_requests"], used["seconds"], used["dollars"]) == (2, 3.5, 0.02)


def test_the_tables_show_every_system_and_every_disagreement():
    b, c = [case("dev-99", codes=[])], [case("dev-99")]
    used = {"model_requests": 1, "tokens_in": 2000, "of_these_cached": 0, "tokens_out": 9}
    used |= {"seconds": 1.5, "dollars": 0.001}
    system = results(c) | {"policies": None, "per_invoice": used}
    names = ("pipeline", "one_prompt", "agent", "always_hold")
    text = tables(
        {
            "systems": {name: system for name in names},
            "b_and_agent_disagree": disagreements(b, c),
            "consistency": {name: consistency([c, c, c]) for name in names[1:3]},
        }
    )
    for expected in (
        "| Right decisions | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 |",
        "| dev-99 | HOLD X | HOLD | HOLD X |",
        "| Decision changed | 0 of 1 | 0 of 1 |",
        "| Tokens in | 2,000 |",
    ):
        assert expected in text

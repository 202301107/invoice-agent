"""The rules of system A, with a fake set of tools. Only the last test needs the database."""

import re
from decimal import Decimal

import pytest

from evaluation.run_pipeline import run, score
from generator.files import load_answers
from invoice_agent import rules
from invoice_agent.config import ROOT
from invoice_agent.models import Invoice
from invoice_agent.pipeline import run_pipeline

INVOICE = Invoice.model_validate(load_answers("dev")[14]["invoice"])


class FakeTools:
    """Returns the facts of a perfect invoice, except for what a test changes."""

    def __init__(self, **changes):
        self.facts = {
            "bank": True,
            "number_status": "found",
            "orders": [self.order("PO-1")],
            "difference": "0",
            "similar": [],
            "increase": "0",
            "freight": "0",
            "order_gst_rate": INVOICE.gst_rate,
            "over_received": 0,
            "unclear": [],
        } | changes

    @staticmethod
    def order(po_id, difference="0", extra=(), missing=()):
        return {
            "po_id": po_id,
            "goods_value_difference_percent": Decimal(difference),
            "invoice_items_not_on_order": list(extra),
            "order_items_not_on_invoice": list(missing),
        }

    def find_vendor(self, name, tax_id):
        return self.facts.get("vendors") or {
            "candidates": [
                {
                    "vendor_id": "V-1",
                    "name_score": 100,
                    "tax_id_matches": True,
                    "bank_account_matches": self.facts["bank"],
                }
            ]
        }

    def find_purchase_order(self, vendor_id, po_number):
        return {"number_status": self.facts["number_status"], "orders": self.facts["orders"]}

    def check_totals(self):
        difference = Decimal(self.facts["difference"])
        return {
            "checks": [{"figure": "total", "printed": 1, "calculated": 1, "difference": difference}]
        }

    def check_duplicate(self, vendor_id):
        return {"similar": self.facts["similar"]}

    def compare_invoice_to_po(self, po_id):
        return {
            "lines": [
                {"invoice_item": "x", "price_increase_percent": Decimal(self.facts["increase"])}
            ],
            "invoice_freight": Decimal(self.facts["freight"]),
            "invoice_gst_rate": INVOICE.gst_rate,
            "order_gst_rate": self.facts["order_gst_rate"],
            "invoice_items_without_a_clear_match": self.facts["unclear"],
        }

    def get_goods_receipts(self, po_id):
        over = self.facts["over_received"]
        return {"lines": [{"item": "x", "billed": 1, "received": 1, "billed_minus_received": over}]}


def past(comparison, same_total):
    return {"invoice_number": "1", "number_comparison": comparison, "same_total": same_total}


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"increase": "2.0000"},  # exactly on each limit is allowed
        {"freight": "2000.00"},
        {"difference": "1.00"},
        {"difference": "-1.00"},
        {"similar": [past("different", True), past("identical", False)]},  # one is not enough
        {"number_status": "not in our records", "orders": [FakeTools.order("PO-1", "5.0000")]},
    ],
)
def test_allowed(changes):
    result = run_pipeline(INVOICE, FakeTools(**changes))
    assert (result.decision, result.issue_codes) == ("APPROVE", [])


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"increase": "2.0001"}, "PRICE_OVER_LIMIT"),
        ({"freight": "2000.01"}, "FREIGHT_OVER_LIMIT"),
        ({"difference": "1.01"}, "TOTALS_MISMATCH"),
        ({"difference": "-1.01"}, "TOTALS_MISMATCH"),
        ({"order_gst_rate": Decimal(28)}, "TOTALS_MISMATCH"),
        ({"over_received": 1}, "QUANTITY_OVER_RECEIVED"),
        ({"bank": False}, "BANK_MISMATCH"),
        ({"similar": [past("one extra character", True)]}, "DUPLICATE_INVOICE"),
        (
            {"number_status": "not in our records", "orders": [FakeTools.order("P", "5.0001")]},
            "NO_MATCHING_PO",
        ),
        (
            {"number_status": "no number given", "orders": [FakeTools.order("P", extra=["x"])]},
            "NO_MATCHING_PO",
        ),
        (
            {"number_status": "no number given", "orders": [FakeTools.order("P", missing=["x"])]},
            "NO_MATCHING_PO",
        ),
    ],
)
def test_held(changes, code):
    result = run_pipeline(INVOICE, FakeTools(**changes))
    assert (result.decision, result.issue_codes) == ("HOLD", [code])
    assert result.reasons
    assert result.forced_reason is None


def test_a_printed_tax_number_we_do_not_know_means_an_unknown_vendor():
    """Even if the name fits perfectly, because the tax number decides."""
    vendor = {"vendor_id": "V-1", "name_score": 100, "tax_id_matches": False}
    result = run_pipeline(INVOICE, FakeTools(vendors={"candidates": [vendor]}))
    assert result.issue_codes == ["UNKNOWN_VENDOR"]


@pytest.mark.parametrize(
    "changes",
    [
        {"unclear": [{"invoice_item": "x"}]},
        {
            "number_status": "no number given",
            "orders": [FakeTools.order("A"), FakeTools.order("B")],
        },
    ],
)
def test_a_check_that_cannot_run_is_a_forced_hold(changes):
    result = run_pipeline(INVOICE, FakeTools(**changes))
    assert (result.decision, result.issue_codes) == ("HOLD", [])
    assert result.forced_reason


def test_a_failed_extraction_is_a_forced_hold():
    result = run_pipeline(None, FakeTools())
    assert (result.decision, result.issue_codes) == ("HOLD", [])
    assert "person" in result.forced_reason


@pytest.mark.parametrize(
    ("policy", "limit"),
    [
        ("GEN-01", f"{rules.PRICE_LIMIT}%"),
        ("GEN-02", f"Rs {rules.FREIGHT_LIMIT:,}"),
        ("GEN-04", f"Rs {rules.ROUNDING_LIMIT}"),
        ("GEN-06", f"{rules.ORDER_MATCH_LIMIT}%"),
    ],
)
def test_limits_are_the_ones_in_the_policies(policy, limit):
    (path,) = (ROOT / "policies").glob(f"{policy}-*.md")
    found = set(re.findall(r"Rs [\d,]+\.\d\d|\d+\.\d\d%", path.read_text(encoding="utf-8")))
    assert found == {limit}


def test_score_counts_forced_holds_and_each_kind_of_mistake():
    def case(decision, expected, codes=(), expected_codes=(), forced=None):
        return {
            "decision": decision,
            "expected_decision": expected,
            "issue_codes": list(codes),
            "expected_codes": list(expected_codes),
            "forced_reason": forced,
            "needs_vendor_policy": False,
        }

    result = score(
        [
            case("APPROVE", "APPROVE"),
            case("HOLD", "APPROVE", ["A"]),
            case("APPROVE", "HOLD", [], ["A"]),
            case("HOLD", "HOLD", ["A"], ["A", "B"]),
            case("HOLD", "HOLD", [], ["B"], forced="unclear"),
        ]
    )
    assert result["decisions_right"] == [3, 5]
    assert result["decisions_right_if_forced_holds_are_wrong"] == [2, 5]
    assert result["bad_invoices_approved"] == [1, 3]
    assert result["good_invoices_held"] == [1, 2]
    assert result["decision_and_all_codes_right"] == [1, 5]
    assert result["issue_codes"]["A"] == {"precision": [1, 2], "recall": [1, 2]}
    assert result["issue_codes"]["B"] == {"precision": [0, 0], "recall": [0, 2]}


def test_with_the_real_tools_one_case_of_each_kind(conn):
    """A quick end-to-end check. The full dev run is evaluation/run_pipeline.py."""
    wanted = {"dev-10", "dev-13", "dev-15", "dev-16", "dev-19", "dev-22"}
    answers = [row for row in load_answers("dev") if row["case_id"] in wanted]
    for case in run(answers, [row["invoice"] for row in answers]):
        assert case["issue_codes"] == case["expected_codes"], case["case_id"]

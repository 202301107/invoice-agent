"""Each tool against the company records. Tests that use the conn fixture need the database."""

from copy import deepcopy
from decimal import Decimal

import pytest

from generator.files import load_answers
from invoice_agent.models import Invoice
from invoice_agent.tools import InvoiceTools, ToolError, percent_above

CASES = {row["case_id"]: row for row in load_answers("dev")}


def tools_for(conn, case_id: str, **changes) -> InvoiceTools:
    """The tools for a dev invoice, with some of its facts changed."""
    return InvoiceTools(conn, Invoice.model_validate(deepcopy(CASES[case_id]["invoice"]) | changes))


# --- Arithmetic, without a database ---


@pytest.mark.parametrize(
    ("price", "base", "shown"),
    [
        ("102.04", "100", "2.0400"),
        ("102.00", "100", "2.0000"),  # exactly on the limit stays exactly on it
        ("102.00001", "100", "2.0001"),  # just above is never rounded down to 2
        ("98.00", "100", "-2.0000"),
        ("306.01", "300", "2.0034"),  # 2.00333... is rounded up
    ],
)
def test_percentages_are_rounded_up_so_a_breach_is_never_hidden(price, base, shown):
    assert str(percent_above(Decimal(price), Decimal(base))) == shown


def differences(case_id: str, **changes) -> dict[str, Decimal]:
    checks = tools_for(None, case_id, **changes).check_totals()["checks"]
    return {c["figure"]: c["difference"] for c in checks if c["difference"]}


def test_totals_that_add_up_have_no_difference():
    assert differences("dev-15") == {}
    assert differences("dev-23") == {}  # with freight


def test_one_wrong_figure_shows_up_once_where_it_was_made():
    assert differences("dev-02") == {"GST": Decimal("3617.28")}
    assert differences("dev-11") == {"total": Decimal("527.10")}
    assert differences("dev-12") == {
        "line 1: Visitor chr": Decimal("49702.50"),
        "GST": Decimal("0.005"),  # rounding
    }


# --- Look-ups ---


def test_find_vendor_by_tax_number_even_if_the_name_is_wrong(conn):
    tools = tools_for(conn, "dev-04")
    best = tools.find_vendor("Something Else", "FAKE-GSTIN-7326")["candidates"][0]
    assert (best["vendor_id"], best["tax_id_matches"]) == ("V-12", True)
    assert best["bank_account_matches"] is True


def test_find_vendor_by_misspelled_name_and_notice_another_bank_account(conn):
    candidates = tools_for(conn, "dev-01").find_vendor("Cinrdal Paints and Coatings")["candidates"]
    assert candidates[0]["vendor_id"] == "V-10"
    assert candidates[0]["tax_id_matches"] is None
    assert candidates[0]["bank_account_matches"] is False
    assert candidates[1]["name_score"] < 50
    assert [c["name_match"] for c in candidates] == ["similar", "different", "different"]


def test_a_vendor_that_only_looks_similar_is_visible(conn):
    """Without a tax number, only the name can show that this may be another company."""
    tools = tools_for(conn, "dev-29", vendor_name="Pelluna Textile LLP", tax_id=None)
    result = tools.find_vendor("Pelluna Textile LLP")
    best = result["candidates"][0]
    assert result["printed_name"] == "Pelluna Textile LLP"
    assert (best["name_match"], best["tax_id_matches"]) == ("similar", None)
    assert best["name"] != result["printed_name"]

    exact = tools.find_vendor(best["name"])["candidates"][0]
    assert (exact["name_match"], exact["name_score"]) == ("exact", 100)


def test_every_item_match_says_exact_or_similar_with_its_score(conn):
    tools = tools_for(conn, "dev-30")
    lines = tools.compare_invoice_to_po("PO-4794")["lines"]
    for line in lines:
        same_text = line["invoice_item"].lower() == line["order_item"].lower()
        assert line["match"] == ("exact" if same_text else "similar")
        assert 70 <= line["match_score"] <= 100
    wanted = [[line[key] for key in ("invoice_item", "match", "match_score")] for line in lines]
    receipts = tools.get_goods_receipts("PO-4794")
    order = tools.find_purchase_order("V-07", "PO-4794")["orders"][0]
    for result in (receipts, order):
        found = result["matched_items"]
        assert [
            [m[key] for key in ("invoice_item", "match", "match_score")] for m in found
        ] == wanted


def test_freight_is_named_for_the_invoice_and_for_the_order(conn):
    """One bare "freight" left the agent guessing whether the order had included it."""
    for case_id, po_id, freight in (("dev-23", "PO-4989", "2300.00"), ("dev-01", "PO-5367", "0")):
        result = tools_for(conn, case_id).compare_invoice_to_po(po_id)
        assert result["invoice_freight"] == Decimal(freight)
        assert result["order_freight"] == 0
        assert result["order_freight_note"] == "Our purchase orders never include freight."
        assert "freight" not in result


def test_our_orders_have_no_freight_column(conn):
    """The note above is only true while this holds."""
    columns = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name IN ('purchase_orders', 'po_lines')"
    ).fetchall()
    assert columns and not [name for (name,) in columns if "freight" in name]


def test_an_order_of_another_vendor_is_visible(conn):
    """The invoice is from V-10, but these tools accept any order, so they say whose it is."""
    tools = tools_for(conn, "dev-01")
    for tool in (tools.compare_invoice_to_po, tools.get_goods_receipts):
        assert tool("PO-5367")["vendor_id"] == "V-10"
        assert tool("PO-8106")["vendor_id"] == "V-07"


def test_find_order_by_its_number(conn):
    result = tools_for(conn, "dev-01").find_purchase_order("V-10", " po-5367 ")
    assert result["number_status"] == "found"
    assert [order["po_id"] for order in result["orders"]] == ["PO-5367"]


def test_find_order_by_value_when_the_number_is_missing_or_mistyped(conn):
    missing = tools_for(conn, "dev-03").find_purchase_order("V-07")
    assert missing["number_status"] == "no number given"
    best = missing["orders"][0]
    assert best["po_id"] == "PO-8106"
    assert best["goods_value_difference_percent"] == 0
    assert best["invoice_items_not_on_order"] == best["order_items_not_on_invoice"] == []

    mistyped = tools_for(conn, "dev-02").find_purchase_order("V-12", "PO-4583")
    assert mistyped["number_status"] == "not in our records"
    assert mistyped["orders"][0]["po_id"] == "PO-4853"


def test_an_order_of_another_vendor_is_not_returned(conn):
    result = tools_for(conn, "dev-01").find_purchase_order("V-10", "PO-8106")
    assert result["number_status"] == "belongs to another vendor"
    assert "PO-8106" not in [order["po_id"] for order in result["orders"]]


def test_goods_receipts_add_up_deliveries_and_compare_with_what_is_billed(conn):
    lines = {
        line["item"]: line
        for line in tools_for(conn, "dev-24").get_goods_receipts("PO-5531")["lines"]
    }
    valve = lines["Brass valve 25mm"]
    assert (valve["billed"], valve["received"], valve["billed_minus_received"]) == (108, 92, 16)
    assert lines["PVC pipe 25mm"]["billed_minus_received"] <= 0


def test_an_item_billed_on_two_lines_is_added_up(conn):
    invoice = deepcopy(CASES["dev-24"]["invoice"])
    tools = tools_for(conn, "dev-24", lines=invoice["lines"] + [invoice["lines"][0]])
    lines = {line["item"]: line for line in tools.get_goods_receipts("PO-5531")["lines"]}
    assert lines["PVC elbow 25mm"]["billed"] == 140


def test_duplicate_needs_the_facts_about_both_number_and_total(conn):
    similar = tools_for(conn, "dev-13").check_duplicate("V-02")["similar"]
    assert [(s["invoice_number"], s["number_comparison"], s["same_total"]) for s in similar] == [
        ("AC-3088", "one extra character", True)
    ]
    other_total = tools_for(conn, "dev-13", total="1.00").check_duplicate("V-02")["similar"]
    assert [s["same_total"] for s in other_total] == [False]
    assert tools_for(conn, "dev-15").check_duplicate("V-03")["similar"] == []


def test_comparison_shows_exact_price_increases(conn):
    result = tools_for(conn, "dev-30").compare_invoice_to_po("PO-4794")
    increases = {
        line["order_item"]: str(line["price_increase_percent"]) for line in result["lines"]
    }
    assert increases == {
        "Steel angle 40mm": "0.0000",
        "Steel sheet 2mm": "0.0000",
        "Safety helmet": "0.0000",
        "Steel rod 12mm": "4.6000",
    }
    assert {line["category"] for line in result["lines"]} == {"steel", "safety"}


def test_an_unclear_item_is_reported_and_never_guessed(conn):
    lines = deepcopy(CASES["dev-09"]["invoice"]["lines"])
    lines[0]["description"] = "Ballpoint pen"  # our order has a blue one and a black one
    tools = tools_for(conn, "dev-09", lines=lines)
    for result in (tools.compare_invoice_to_po("PO-8286"), tools.get_goods_receipts("PO-8286")):
        unclear = result["invoice_items_without_a_clear_match"]
        assert [item["invoice_item"] for item in unclear] == ["Ballpoint pen"]
        assert set(unclear[0]["closest_items"]) == {"Ballpoint pen blue", "Ballpoint pen black"}


def test_errors_say_what_to_do_instead(conn):
    tools = tools_for(conn, "dev-01")
    for call in (tools.find_purchase_order, tools.check_duplicate):
        with pytest.raises(ToolError, match="find_vendor"):
            call("V-99")
    for call in (tools.compare_invoice_to_po, tools.get_goods_receipts):
        with pytest.raises(ToolError, match="find_purchase_order"):
            call("PO-0000")


def test_input_is_never_run_as_sql(conn):
    with pytest.raises(ToolError):
        tools_for(conn, "dev-01").check_duplicate("V-01' OR '1'='1")

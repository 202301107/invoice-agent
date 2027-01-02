"""System A: the same checks in the same order for every invoice, with the general limits only.

There is no LLM here. It cannot read vendor contracts or understand the notes on an invoice, and
that is the point: it is the baseline that the agent has to beat.
"""

from dataclasses import dataclass, field

from invoice_agent.matching import clear_winner
from invoice_agent.models import Invoice
from invoice_agent.rules import FREIGHT_LIMIT, ORDER_MATCH_LIMIT, PRICE_LIMIT, ROUNDING_LIMIT
from invoice_agent.tools import InvoiceTools


@dataclass
class Recommendation:
    decision: str = "APPROVE"
    issue_codes: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    forced_reason: str | None = None  # set when a check could not run, so a person must look

    def hold(self, code: str, reason: str) -> None:
        self.decision = "HOLD"
        self.reasons.append(reason)
        if code not in self.issue_codes:
            self.issue_codes.append(code)

    def force_hold(self, reason: str) -> None:
        self.decision = "HOLD"
        self.forced_reason = reason


def run_pipeline(invoice: Invoice | None, tools: InvoiceTools) -> Recommendation:
    """Check one invoice. None means that the extraction failed."""
    result = Recommendation()
    if invoice is None:
        result.force_hold("The invoice could not be read, so a person has to read it.")
        return result

    vendor = choose_vendor(invoice, tools)
    if vendor is None:
        result.hold("UNKNOWN_VENDOR", f"{invoice.vendor_name} is not one of our vendors.")
        return result  # there is nothing to compare the rest with
    if not vendor["bank_account_matches"]:
        result.hold("BANK_MISMATCH", "The bank account is not the one in our records.")

    check_sums(tools, result)
    check_duplicates(vendor["vendor_id"], tools, result)

    orders = fitting_orders(vendor["vendor_id"], invoice, tools)
    if not orders:
        result.hold("NO_MATCHING_PO", "None of this vendor's orders fits the invoice.")
    elif len(orders) > 1:
        result.force_hold(f"{len(orders)} orders fit equally well, so a person has to choose.")
    else:
        check_order(orders[0], tools, result)
    return result


def choose_vendor(invoice: Invoice, tools: InvoiceTools) -> dict | None:
    """GEN-07: the tax number decides. Without one, the name must be a clear match."""
    candidates = tools.find_vendor(invoice.vendor_name, invoice.tax_id)["candidates"]
    if invoice.tax_id:
        return next((c for c in candidates if c["tax_id_matches"]), None)
    winner = clear_winner([c["name_score"] for c in candidates])
    return None if winner is None else candidates[winner]


def fitting_orders(vendor_id: str, invoice: Invoice, tools: InvoiceTools) -> list[str]:
    """GEN-06: the order with this number, or else those with the same items and value."""
    found = tools.find_purchase_order(vendor_id, invoice.po_number)
    if found["number_status"] == "found":
        return [found["orders"][0]["po_id"]]
    return [
        order["po_id"]
        for order in found["orders"]
        if order["goods_value_difference_percent"] is not None
        and order["goods_value_difference_percent"] <= ORDER_MATCH_LIMIT
        and not order["invoice_items_not_on_order"]
        and not order["order_items_not_on_invoice"]
    ]


def check_sums(tools: InvoiceTools, result: Recommendation) -> None:
    """GEN-04: every printed figure may be off by the rounding limit."""
    for check in tools.check_totals()["checks"]:
        if abs(check["difference"]) > ROUNDING_LIMIT:
            result.hold(
                "TOTALS_MISMATCH",
                f"{check['figure']}: printed {check['printed']}, calculated {check['calculated']}.",
            )


def check_duplicates(vendor_id: str, tools: InvoiceTools, result: Recommendation) -> None:
    """GEN-05: the same total and nearly the same number. One of the two is not enough."""
    for past in tools.check_duplicate(vendor_id)["similar"]:
        if past["same_total"] and past["number_comparison"] != "different":
            result.hold(
                "DUPLICATE_INVOICE",
                f"Same total as {past['invoice_number']}, number {past['number_comparison']}.",
            )


def check_order(po_id: str, tools: InvoiceTools, result: Recommendation) -> None:
    """GEN-01, GEN-02, GEN-03, and the GST rate from GEN-04."""
    order = tools.compare_invoice_to_po(po_id)
    for line in order["lines"]:
        if line["price_increase_percent"] > PRICE_LIMIT:
            result.hold(
                "PRICE_OVER_LIMIT",
                f"{line['invoice_item']}: {line['price_increase_percent']}% above the order.",
            )
    if order["invoice_freight"] > FREIGHT_LIMIT:
        result.hold("FREIGHT_OVER_LIMIT", f"Freight is Rs {order['invoice_freight']}.")
    if order["invoice_gst_rate"] != order["order_gst_rate"]:
        result.hold("TOTALS_MISMATCH", "The GST rate differs from the order.")

    for line in tools.get_goods_receipts(po_id)["lines"]:
        if line["billed_minus_received"] > 0:
            result.hold(
                "QUANTITY_OVER_RECEIVED",
                f"{line['item']}: billed {line['billed']}, received {line['received']}.",
            )

    unclear = order["invoice_items_without_a_clear_match"]
    if unclear:
        names = ", ".join(item["invoice_item"] for item in unclear)
        result.force_hold(f"Could not tell which order line this is: {names}.")

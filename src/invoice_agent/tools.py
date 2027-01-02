"""The tools that look things up and compare. They report facts, never a verdict.

Every figure of the invoice is read from the saved invoice, so the model never has to retype one.
All arithmetic is done here with Decimal.
"""

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

import psycopg
from psycopg.rows import dict_row

from invoice_agent.matching import clear_winner, compare_numbers, item_score, match_kind, name_score
from invoice_agent.models import Invoice

FOUR_DECIMALS = Decimal("0.0001")
# The order table has no freight column, so this is true of every order.
NO_ORDER_FREIGHT = "Our purchase orders never include freight."


class ToolError(Exception):
    """The input cannot be used. The message tells the model what to do instead."""


def percent_above(value: Decimal, base: Decimal) -> Decimal:
    """How far value is above base. Rounded up, so that rounding can never hide a breach."""
    return ((value - base) * 100 / base).quantize(FOUR_DECIMALS, rounding=ROUND_CEILING)


@dataclass(frozen=True)
class ItemMatch:
    order_line: dict
    kind: str  # "exact" or "similar"
    score: int


def match_items(invoice: Invoice, order_lines: list[dict]) -> list[ItemMatch | None]:
    """The order line for each invoice line, or None when there is no clear match."""
    matches = []
    for line in invoice.lines:
        scores = [item_score(line.description, o["description"]) for o in order_lines]
        winner = clear_winner(scores)
        if winner is None:
            matches.append(None)
            continue
        found, score = order_lines[winner], scores[winner]
        kind = match_kind(line.description, found["description"], score)
        matches.append(ItemMatch(found, kind, score))
    return matches


class InvoiceTools:
    """The tools for one invoice. Use a read-only connection."""

    def __init__(self, conn: psycopg.Connection, invoice: Invoice) -> None:
        self.conn = conn
        self.invoice = invoice

    def _rows(self, query: str, *values: object) -> list[dict]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(query, values).fetchall()

    def _check_vendor(self, vendor_id: str) -> None:
        if not self._rows("SELECT 1 FROM vendors WHERE vendor_id = %s", vendor_id):
            raise ToolError(
                f"There is no vendor {vendor_id!r}. Use a vendor_id that find_vendor returned."
            )

    def _order(self, po_id: str) -> tuple[dict, list[dict]]:
        orders = self._rows("SELECT * FROM purchase_orders WHERE po_id = %s", po_id)
        if not orders:
            raise ToolError(
                f"There is no order {po_id!r}. Use a po_id that find_purchase_order returned."
            )
        lines = self._rows("SELECT * FROM po_lines WHERE po_id = %s ORDER BY line_no", po_id)
        return orders[0], lines

    def _matched(self, matches: list[ItemMatch | None]) -> list[dict]:
        """Which order item each invoice item was matched to, and how sure that is."""
        return [
            {
                "invoice_item": line.description,
                "order_item": match.order_line["description"],
                "match": match.kind,
                "match_score": match.score,
            }
            for line, match in zip(self.invoice.lines, matches, strict=True)
            if match
        ]

    def _unmatched(self, matches: list[ItemMatch | None], order_lines: list[dict]) -> list[dict]:
        """Invoice lines without a clear match, with the order lines that come closest."""
        unmatched = []
        for line, match in zip(self.invoice.lines, matches, strict=True):
            if match is None:
                names = [o["description"] for o in order_lines]
                names.sort(key=lambda name: -item_score(line.description, name))
                unmatched.append({"invoice_item": line.description, "closest_items": names[:2]})
        return unmatched

    def find_vendor(self, name: str, tax_id: str | None = None) -> dict:
        """Our vendors that fit best, and whether their bank account is the one on the invoice."""
        candidates = []
        for vendor in self._rows("SELECT * FROM vendors"):
            score = name_score(name, vendor["name"])
            candidates.append(
                {
                    "vendor_id": vendor["vendor_id"],
                    "name": vendor["name"],
                    "name_match": match_kind(name, vendor["name"], score),
                    "name_score": score,
                    "tax_id_matches": None if tax_id is None else tax_id == vendor["tax_id"],
                    "bank_account_matches": self.invoice.bank_account == vendor["bank_account"],
                }
            )
        candidates.sort(key=lambda c: (not c["tax_id_matches"], -c["name_score"]))
        return {"printed_name": self.invoice.vendor_name, "candidates": candidates[:3]}

    def find_purchase_order(self, vendor_id: str, po_number: str | None = None) -> dict:
        """The order with this number. Without a usable number, the closest orders by value."""
        self._check_vendor(vendor_id)
        orders = self._rows("SELECT * FROM purchase_orders WHERE vendor_id = %s", vendor_id)
        number = po_number.strip().upper() if po_number else None
        found = [order for order in orders if order["po_id"] == number]
        if found:
            status = "found"
        elif number is None:
            status = "no number given"
        elif self._rows("SELECT 1 FROM purchase_orders WHERE po_id = %s", number):
            status = "belongs to another vendor"
        else:
            status = "not in our records"

        goods_value = self.invoice.goods_value
        lines = self._rows(
            "SELECT l.* FROM po_lines l JOIN purchase_orders USING (po_id) WHERE vendor_id = %s",
            vendor_id,
        )
        candidates = []
        for order in found or orders:
            order_lines = [line for line in lines if line["po_id"] == order["po_id"]]
            matches = match_items(self.invoice, order_lines)
            billed = {match.order_line["line_no"] for match in matches if match}
            candidates.append(
                {
                    "po_id": order["po_id"],
                    "order_date": order["order_date"],
                    "goods_value": order["goods_value"],
                    "goods_value_difference_percent": None
                    if goods_value == 0
                    else percent_above(
                        goods_value + abs(order["goods_value"] - goods_value), goods_value
                    ),
                    "matched_items": self._matched(matches),
                    "invoice_items_not_on_order": [
                        line.description
                        for line, match in zip(self.invoice.lines, matches, strict=True)
                        if match is None
                    ],
                    "order_items_not_on_invoice": [
                        o["description"] for o in order_lines if o["line_no"] not in billed
                    ],
                }
            )
        candidates.sort(key=lambda c: abs(c["goods_value"] - goods_value))
        return {
            "number_status": status,
            "invoice_goods_value": goods_value,
            "orders_of_this_vendor": len(orders),
            "orders": candidates[:5],
        }

    def get_goods_receipts(self, po_id: str) -> dict:
        """For each order line: how much was ordered, received and billed."""
        order, order_lines = self._order(po_id)
        received = {
            row["line_no"]: row
            for row in self._rows(
                "SELECT line_no, sum(quantity) AS quantity, count(*) AS deliveries "
                "FROM goods_receipts WHERE po_id = %s GROUP BY line_no",
                po_id,
            )
        }
        matches = match_items(self.invoice, order_lines)
        lines = []
        for order_line in order_lines:
            arrived = received.get(order_line["line_no"], {"quantity": 0, "deliveries": 0})
            # Two invoice lines may bill the same item, so add them up.
            billed = sum(
                line.quantity
                for line, match in zip(self.invoice.lines, matches, strict=True)
                if match and match.order_line is order_line
            )
            lines.append(
                {
                    "item": order_line["description"],
                    "ordered": order_line["quantity"],
                    "received": arrived["quantity"],
                    "deliveries": arrived["deliveries"],
                    "billed": billed,
                    "billed_minus_received": billed - arrived["quantity"],
                }
            )
        return {
            "vendor_id": order["vendor_id"],
            "lines": lines,
            "matched_items": self._matched(matches),
            "invoice_items_without_a_clear_match": self._unmatched(matches, order_lines),
        }

    def check_duplicate(self, vendor_id: str) -> dict:
        """Past invoices of this vendor with the same total or a similar number."""
        self._check_vendor(vendor_id)
        past_invoices = self._rows(
            "SELECT * FROM past_invoices WHERE vendor_id = %s ORDER BY invoice_date", vendor_id
        )
        similar = []
        for past in past_invoices:
            comparison = compare_numbers(self.invoice.invoice_number, past["invoice_number"])
            same_total = past["total"] == self.invoice.total
            if same_total or comparison != "different":
                similar.append(
                    {
                        "invoice_number": past["invoice_number"],
                        "number_comparison": comparison,
                        "invoice_date": past["invoice_date"],
                        "po_id": past["po_id"],
                        "total": past["total"],
                        "same_total": same_total,
                    }
                )
        return {
            "invoice_number": self.invoice.invoice_number,
            "past_invoices_checked": len(past_invoices),
            "similar": similar,
        }

    def compare_invoice_to_po(self, po_id: str) -> dict:
        """Differences between the invoice and the order: prices, freight and the GST rate."""
        order, order_lines = self._order(po_id)
        matches = match_items(self.invoice, order_lines)
        lines = []
        for line, match in zip(self.invoice.lines, matches, strict=True):
            if match:
                lines.append(
                    {
                        "invoice_item": line.description,
                        "order_item": match.order_line["description"],
                        "match": match.kind,
                        "match_score": match.score,
                        "category": match.order_line["category"],
                        "invoice_unit_price": line.unit_price,
                        "order_unit_price": match.order_line["unit_price"],
                        "price_increase_percent": percent_above(
                            line.unit_price, match.order_line["unit_price"]
                        ),
                    }
                )
        return {
            "vendor_id": order["vendor_id"],
            "lines": lines,
            "invoice_items_without_a_clear_match": self._unmatched(matches, order_lines),
            "invoice_freight": self.invoice.freight or Decimal(0),
            "order_freight": Decimal(0),
            "order_freight_note": NO_ORDER_FREIGHT,
            "invoice_gst_rate": self.invoice.gst_rate,
            "order_gst_rate": order["gst_rate"],
        }

    def check_totals(self) -> dict:
        """Recalculate every printed sum. Each step starts from the printed figures before it.

        So one wrong figure shows up once, where it was made, and not again in every later sum.
        """
        invoice = self.invoice
        freight = invoice.freight or Decimal(0)
        sums = [
            (f"line {i}: {line.description}", line.amount, line.quantity * line.unit_price)
            for i, line in enumerate(invoice.lines, 1)
        ]
        sums += [
            ("goods value", invoice.goods_value, sum(line.amount for line in invoice.lines)),
            ("GST", invoice.gst_amount, (invoice.goods_value + freight) * invoice.gst_rate / 100),
            ("total", invoice.total, invoice.goods_value + freight + invoice.gst_amount),
        ]
        return {
            "checks": [
                {
                    "figure": figure,
                    "printed": printed,
                    "calculated": calculated,
                    "difference": printed - calculated,
                }
                for figure, printed, calculated in sums
            ]
        }

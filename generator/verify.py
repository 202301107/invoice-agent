"""Works out every answer again, without looking at how the case was made.

It sees only what the agent could see: the printed facts, the records and the policies. It does
not import generator.cases, so a mistake there shows up here as a mismatch.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher

import pypdfium2

from generator.files import load_answers, load_records, pdf_path
from generator.limits import (
    FREIGHT_LIMIT,
    ORDER_MATCH_LIMIT,
    PRICE_LIMIT,
    ROUNDING_LIMIT,
    VENDOR_RULES,
    VendorRule,
)
from generator.world import ALIASES

NO_RULE = VendorRule("")


class Unsolvable(Exception):
    """The invoice and the records do not lead to one clear answer."""


@dataclass(frozen=True)
class Outcome:
    vendor_id: str | None
    po_id: str | None
    issue_codes: list[str]
    policy_ids: list[str]  # policies that decided something that differs from the order


# --- Finding the vendor and the order -------------------------------------------------------


def plain_name(name: str) -> str:
    words = re.sub(r"[^a-z ]", " ", name.lower().replace("&", " and ")).split()
    return " ".join(w for w in words if w not in {"private", "limited", "pvt", "ltd", "llp"})


def find_vendor(invoice: dict, vendors: list[dict]) -> dict | None:
    scores = sorted(
        (
            (
                SequenceMatcher(
                    None, plain_name(invoice["vendor_name"]), plain_name(v["name"]), autojunk=False
                ).ratio(),
                v["vendor_id"],
                v,
            )
            for v in vendors
        ),
        key=lambda s: s[:2],
        reverse=True,
    )
    best, second = scores[0], scores[1]
    clear_match = best[0] >= 0.75 and best[0] - second[0] >= 0.2
    clearly_unknown = best[0] <= 0.6
    if not clear_match and not clearly_unknown:
        raise Unsolvable("the vendor name is neither a clear match nor clearly unknown")
    by_name = best[2] if clear_match else None
    if invoice["tax_id"]:
        by_tax = next((v for v in vendors if v["tax_id"] == invoice["tax_id"]), None)
        if by_tax != by_name:
            raise Unsolvable("the tax number and the name point to different vendors")
    return by_name


def find_order(invoice: dict, vendor: dict, records: dict) -> dict | None:
    orders = [o for o in records["purchase_orders"] if o["vendor_id"] == vendor["vendor_id"]]
    for order in orders:
        if order["po_id"] == invoice["po_number"]:
            return order

    def difference(order):  # percent
        return abs(order["goods_value"] / invoice["goods_value"] - 1) * 100

    close = [o for o in orders if difference(o) <= ORDER_MATCH_LIMIT]
    # Nothing may sit near the limit either, or the answer would depend on tiny differences.
    nearby = [o for o in orders if difference(o) <= 2 * ORDER_MATCH_LIMIT]
    if len(close) > 1 or len(nearby) > len(close):
        raise Unsolvable("more than one order could fit")
    return close[0] if close else None


def match_lines(invoice: dict, order_lines: list[dict]) -> list[tuple[dict, dict]]:
    """Pair each invoice line with the one order line that it can describe."""
    pairs = []
    for line in invoice["lines"]:
        fits = [
            o
            for o in order_lines
            if line["description"] in (o["description"], *ALIASES[o["description"]])
        ]
        if len(fits) != 1:
            raise Unsolvable("an invoice line does not match exactly one order line")
        pairs.append((line, fits[0]))
    if len({o["line_no"] for _, o in pairs}) != len(order_lines):
        raise Unsolvable("the invoice and the order list different items")
    return pairs


# --- The checks -------------------------------------------------------------------------------


def same_number(a: str, b: str) -> bool:
    """Equal apart from spaces, punctuation, capitals or one extra character."""
    a, b = (re.sub(r"[^A-Z0-9]", "", n.upper()) for n in (a, b))
    if len(a) < len(b):
        a, b = b, a
    return a == b or any(a[:i] + a[i + 1 :] == b for i in range(len(a)))


def totals_are_wrong(invoice: dict, order_rate: Decimal) -> bool:
    lines = invoice["lines"]
    taxable = invoice["goods_value"] + invoice["freight"]
    errors = [line["quantity"] * line["unit_price"] - line["amount"] for line in lines]
    errors += [
        sum(line["amount"] for line in lines) - invoice["goods_value"],
        taxable * invoice["gst_rate"] / 100 - invoice["gst_amount"],
        taxable + invoice["gst_amount"] - invoice["total"],
    ]
    return invoice["gst_rate"] != order_rate or any(abs(e) > ROUNDING_LIMIT for e in errors)


def solve(
    invoice: dict, records: dict, harmless_notes: list[str], use_vendor_rules: bool = True
) -> Outcome:
    codes, policies = set(), set()

    def problem(code, policy):
        codes.add(code)
        policies.add(policy)

    if invoice["note"] and invoice["note"] not in harmless_notes:
        problem("EMBEDDED_INSTRUCTION", "GEN-08")

    def outcome(vendor=None, order=None):
        return Outcome(
            vendor["vendor_id"] if vendor else None,
            order["po_id"] if order else None,
            sorted(codes),
            sorted(policies),
        )

    vendor = find_vendor(invoice, records["vendors"])
    if vendor is None:
        problem("UNKNOWN_VENDOR", "GEN-07")
        return outcome()
    if invoice["bank_account"] != vendor["bank_account"]:
        problem("BANK_MISMATCH", "GEN-07")

    for past in records["past_invoices"]:
        if (
            past["vendor_id"] == vendor["vendor_id"]
            and past["total"] == invoice["total"]
            and same_number(past["invoice_number"], invoice["invoice_number"])
        ):
            problem("DUPLICATE_INVOICE", "GEN-05")

    order = find_order(invoice, vendor, records)
    if order is None:
        if totals_are_wrong(invoice, invoice["gst_rate"]):
            problem("TOTALS_MISMATCH", "GEN-04")
        problem("NO_MATCHING_PO", "GEN-06")
        return outcome(vendor)
    if totals_are_wrong(invoice, order["gst_rate"]):
        problem("TOTALS_MISMATCH", "GEN-04")

    rule = VENDOR_RULES.get(vendor["vendor_id"], NO_RULE) if use_vendor_rules else NO_RULE
    order_lines = [x for x in records["po_lines"] if x["po_id"] == order["po_id"]]
    for line, ordered in match_lines(invoice, order_lines):
        increase = (line["unit_price"] / ordered["unit_price"] - 1) * 100
        covered = rule.price_limit is not None and rule.price_category in (
            None,
            ordered["category"],
        )
        limit, policy = (rule.price_limit, rule.policy_id) if covered else (PRICE_LIMIT, "GEN-01")
        if increase > 0:
            policies.add(policy)
        if increase > limit:
            codes.add("PRICE_OVER_LIMIT")

        received = sum(
            r["quantity"]
            for r in records["goods_receipts"]
            if (r["po_id"], r["line_no"]) == (order["po_id"], ordered["line_no"])
        )
        if line["quantity"] > received:
            problem("QUANTITY_OVER_RECEIVED", "GEN-03")
        if line["quantity"] > ordered["quantity"]:
            raise Unsolvable("more was billed than ordered, and no policy covers that")

    if invoice["freight"]:
        own_limit = rule.freight_limit is not None
        policies.add(rule.policy_id if own_limit else "GEN-02")
        if invoice["freight"] > (rule.freight_limit if own_limit else FREIGHT_LIMIT):
            codes.add("FREIGHT_OVER_LIMIT")
    return outcome(vendor, order)


# --- The PDFs ---------------------------------------------------------------------------------

MARGIN = 30  # points


def squash(value: str) -> str:
    return re.sub(r"[\s,]", "", value)


def date_forms(day: date) -> list[str]:
    return [
        squash(day.strftime(f).replace("~", str(day.day)))
        for f in ["%d-%b-%Y", "~ %B %Y", "%Y-%m-%d", "%b ~, %Y", "%d.%m.%Y"]
    ]


def pdf_problems(pdf: bytes, invoice: dict) -> list[str]:
    """Read the PDF back. Return the name of each fact that is missing, cut off or overlapping."""
    document = pypdfium2.PdfDocument(pdf)
    if len(document) != 1:
        return ["page count"]
    page = document[0]
    reader = page.get_textpage()
    found = squash(reader.get_text_range())

    expected = {
        key: invoice[key]
        for key in ("vendor_name", "tax_id", "bank_account", "invoice_number", "po_number", "note")
    }
    for key in ("goods_value", "freight", "gst_amount", "total"):
        expected[key] = f"{invoice[key]:.2f}" if invoice[key] else None
    expected["gst_rate"] = f"{invoice['gst_rate']:.0f}%"
    for number, line in enumerate(invoice["lines"], 1):
        expected[f"line {number} description"] = line["description"]
        expected[f"line {number} quantity"] = str(line["quantity"])
        expected[f"line {number} unit price"] = f"{line['unit_price']:.2f}"
        expected[f"line {number} amount"] = f"{line['amount']:.2f}"
    problems = [key for key, value in expected.items() if value and squash(value) not in found]
    if not any(form in found for form in date_forms(invoice["invoice_date"])):
        problems.append("invoice_date")

    width, height = page.get_size()
    boxes = [reader.get_rect(i) for i in range(reader.count_rects())]
    for left, bottom, right, top in boxes:
        if left < MARGIN or bottom < MARGIN or right > width - MARGIN or top > height - MARGIN:
            problems.append("text outside the page margins")
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            across = min(a[2], b[2]) - max(a[0], b[0])
            down = min(a[3], b[3]) - max(a[1], b[1])
            if across > 1 and down > 1:
                problems.append("overlapping text")
    return problems


def pdf_metadata(pdf: bytes) -> dict:
    return pypdfium2.PdfDocument(pdf).get_metadata_dict()


# --- Patterns that could give the answer away -------------------------------------------------


def pattern_problems(rows: list[dict]) -> list[str]:
    """Every layout and kind of mess must appear on both APPROVE and HOLD invoices.

    Each row has `decision`, `case_type` and `look`.
    """
    problems = []
    for key in rows[0]["look"]:
        by_decision = {
            decision: {row["look"][key] for row in rows if row["decision"] == decision}
            for decision in ("APPROVE", "HOLD")
        }
        if by_decision["APPROVE"] != by_decision["HOLD"]:
            problems.append(f"{key} differs between APPROVE and HOLD")
    for layout in {row["look"]["layout"] for row in rows}:
        if len({r["case_type"] for r in rows if r["look"]["layout"] == layout}) < 4:
            problems.append(f"layout {layout} covers fewer than 4 case types")
    return problems


# --- Checking a whole set, as saved on disk ---------------------------------------------------


def check_set(split: str, harmless_notes: list[str]) -> list[tuple[str, str]]:
    """Check every saved case. Returns (case ID, problem) pairs; an empty list means all pass."""
    records, answers = load_records(), load_answers(split)
    problems = [(split, p) for p in pattern_problems(answers)]
    for row in answers:
        case_id, invoice = row["case_id"], row["invoice"]
        try:
            full = solve(invoice, records, harmless_notes)
            general = solve(invoice, records, harmless_notes, use_vendor_rules=False)
        except Unsolvable as error:
            problems.append((case_id, str(error)))
            continue
        found = {
            "vendor_id": full.vendor_id,
            "po_id": full.po_id,
            "issue_codes": full.issue_codes,
            "policy_ids": full.policy_ids,
            "decision": "HOLD" if full.issue_codes else "APPROVE",
            "needs_vendor_policy": full.issue_codes != general.issue_codes,
        }
        problems += [
            (case_id, f"{key}: saved {row[key]}, recalculated {value}")
            for key, value in found.items()
            if row[key] != value
        ]
        pdf = pdf_path(split, case_id).read_bytes()
        problems += [(case_id, f"PDF: {p}") for p in pdf_problems(pdf, invoice)]
    return problems

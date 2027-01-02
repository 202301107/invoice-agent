"""Checks that the model only copied: every value must be printed on the invoice.

This never looks at whether the sums add up. A wrong total passes as long as it was copied as it
is printed. Only spaces and line breaks may differ.
"""

import re
from decimal import Decimal

from invoice_agent.models import NUMBER, Invoice, read_number
from invoice_agent.pdf_text import SEPARATOR

# A value must stand alone, so "DEL/315" and "DEL" are not found in "DEL/3155".
BEFORE = r"(?<![^\s(:#])"
AFTER = r"(?=[.,;:)]*(?:\s|$))"
# An ID may contain a space, so "JTH" fails when the invoice says "JTH 3164". More of the ID
# follows if the next word in the same column has a digit, or is a few capitals at its end.
NO_MORE_ID = r"(?![ \t]+(?:[-/][ \t]*)?(?:[^\s|]*\d|[A-Z]{1,3}[ \t]*(?:$| \|)))"
# A note must be a whole line or column. Only a one-word heading such as "Notes:" may be missing.
LINE_START = r"(?:^|(?<=\| ))(?:\w+:\s*)?"
LINE_END = r"(?=\s*$| \|)"
CURRENCY = re.compile(r"(?:\bRs\.?|\bINR|₹)\s*(?=\d)", re.IGNORECASE)


def any_spacing(value: str) -> str:
    """A pattern that matches the value whatever its spaces and line breaks are."""
    return r"\s*".join(re.escape(character) for character in value if not character.isspace())


def same(a: str, b: str) -> bool:
    return "".join(a.split()) == "".join(b.split())


def stands_alone(value: str, text: str) -> bool:
    return re.search(BEFORE + any_spacing(value) + AFTER, text) is not None


def is_whole_id(value: str, text: str) -> bool:
    return re.search(BEFORE + any_spacing(value) + NO_MORE_ID + AFTER, text, re.M) is not None


def is_description(value: str, row_number: int, text: str) -> bool:
    """On a line with columns, the description must be a whole column and not a part of it."""
    for line in text.splitlines():
        cells = line.split(SEPARATOR)
        if len(cells) == 1 and stands_alone(value, line):
            return True
        for cell in cells if len(cells) > 1 else []:
            without_row_number = re.sub(rf"^{row_number}[.)]?\s+", "", cell)
            if same(value, cell) or same(value, without_row_number):
                return True
    return False


def is_note(value: str, text: str) -> bool:
    """Each line of the note, or the note as a whole if it was printed over several lines."""

    def whole_line(part: str) -> bool:
        return re.search(LINE_START + any_spacing(part) + LINE_END, text, re.MULTILINE) is not None

    return whole_line(value) or all(whole_line(part) for part in value.splitlines() if part.strip())


def printed_numbers(invoice: Invoice, text: str) -> set[Decimal]:
    """Every number that stands alone, leaving out the sizes inside item descriptions."""
    for line in invoice.lines:
        text = re.sub(BEFORE + any_spacing(line.description) + AFTER, " ", text)
    text = CURRENCY.sub(" ", text)
    words = (word.strip("()=@:;").rstrip(".,%") for word in text.split())
    return {read_number(word) for word in words if NUMBER.fullmatch(word)}


def not_printed(invoice: Invoice, text: str) -> list[str]:
    """One message for each value that is not on the invoice."""
    missing = []

    def need(found: bool, field: str, value: object) -> None:
        if not found:
            missing.append(f"- {field}: {str(value)!r} is not printed on the invoice like this")

    need(stands_alone(invoice.vendor_name, text), "vendor_name", invoice.vendor_name)
    for field in ("tax_id", "bank_account", "invoice_number", "po_number"):
        value = getattr(invoice, field)
        need(value is None or is_whole_id(value, text), field, value)
    need(invoice.note is None or is_note(invoice.note, text), "note", invoice.note)

    numbers = printed_numbers(invoice, text)
    for field in ("goods_value", "freight", "gst_rate", "gst_amount", "total"):
        value = getattr(invoice, field)
        need(value is None or value in numbers, field, value)
    for i, line in enumerate(invoice.lines):
        found = is_description(line.description, i + 1, text)
        need(found, f"lines.{i}.description", line.description)
        for field in ("quantity", "unit_price", "amount"):
            value = getattr(line, field)
            need(value in numbers, f"lines.{i}.{field}", value)
    return missing

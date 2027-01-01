"""The invoice as structured data. Validation checks the format only, never the arithmetic.

If wrong sums failed validation, the retry would push the model to "fix" them, and that would
hide the very problem we want to catch.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

# 1,57,950.00 (Indian commas), 107,100.00 (western commas), or 157950.00
NUMBER = re.compile(r"\d{1,3}(,\d{2,3})*,\d{3}(\.\d+)?|\d+(\.\d+)?")


def read_number(value: object) -> object:
    """Turn a printed number into a Decimal. Anything unclear is an error, never a guess."""
    if not isinstance(value, str):
        return value
    text = re.sub(r"^(Rs\.?|INR|₹)\s*|\s*%$", "", value.strip(), flags=re.IGNORECASE)
    if not NUMBER.fullmatch(text):
        raise ValueError(f"{value!r} is not a number such as 1234.50 or 1,234.50")
    return Decimal(text.replace(",", ""))


Number = Annotated[Decimal, BeforeValidator(read_number)]
Text = Annotated[str, Field(min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InvoiceLine(Strict):
    description: Text
    quantity: Number
    unit: Text | None
    unit_price: Number
    amount: Number


class Invoice(Strict):
    """What the PDF says, right or wrong. None means that the invoice does not show it."""

    vendor_name: Text
    tax_id: Text | None
    bank_account: Text | None
    invoice_number: Text
    invoice_date: date
    po_number: Text | None
    lines: Annotated[list[InvoiceLine], Field(min_length=1)]
    goods_value: Number
    freight: Number | None
    gst_rate: Number
    gst_amount: Number
    total: Number
    note: Text | None

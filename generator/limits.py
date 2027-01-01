"""The policy limits as numbers. A test checks that the policy documents say the same."""

from dataclasses import dataclass
from decimal import Decimal

PRICE_LIMIT = Decimal("2.00")  # percent above the order price
FREIGHT_LIMIT = Decimal("2000.00")  # rupees before GST
ROUNDING_LIMIT = Decimal("1.00")  # rupees
ORDER_MATCH_LIMIT = Decimal("5.00")  # percent difference in goods value


@dataclass(frozen=True)
class VendorRule:
    policy_id: str
    price_limit: Decimal | None = None
    price_category: str | None = None  # None means the price limit covers every item
    freight_limit: Decimal | None = None


VENDOR_RULES = {
    "V-07": VendorRule("VEN-01", price_limit=Decimal("5.00"), price_category="steel"),
    "V-03": VendorRule("VEN-02", price_limit=Decimal("0.50")),
    "V-11": VendorRule("VEN-03", freight_limit=Decimal("6000.00")),
    "V-05": VendorRule("VEN-04", freight_limit=Decimal("0.00")),
}

"""The general limits from the policy documents, for the fixed pipeline. It knows no contracts.

A test checks that the documents state the same numbers.
"""

from decimal import Decimal

PRICE_LIMIT = Decimal("2.00")  # GEN-01: percent above the order price
FREIGHT_LIMIT = Decimal("2000.00")  # GEN-02: rupees before GST
ROUNDING_LIMIT = Decimal("1.00")  # GEN-04: rupees
ORDER_MATCH_LIMIT = Decimal("5.00")  # GEN-06: percent difference in goods value

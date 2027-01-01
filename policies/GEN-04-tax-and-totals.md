# GEN-04: Tax and totals

**Applies to:** all vendors.

Recalculate the invoice:

1. Each line amount is the quantity times the unit price.
2. The goods value is the sum of the line amounts.
3. GST is charged on the goods value plus any freight, at the rate on the purchase order.
4. The total is the goods value plus freight plus GST.

Vendors may round. Any of these figures may be off by up to and including Rs 1.00. A larger difference means holding the invoice with the code TOTALS_MISMATCH. So does a GST rate that differs from the order.

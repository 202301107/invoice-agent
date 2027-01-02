# Comparison on the development set

These are development results, not the final score. Made by `python -m evaluation.compare` from saved results.

| 30 development invoices | A: fixed pipeline | B: one prompt | C: agent | Hold everything |
| --- | --- | --- | --- | --- |
| Right decisions | 27 of 30 | 30 of 30 | 30 of 30 | 21 of 30 |
| 95% range | 74% to 97% | 89% to 100% | 89% to 100% | 52% to 83% |
| Right decision and every issue code right | 24 of 30 | 30 of 30 | 30 of 30 | 0 of 30 |
| Bad invoices approved | 1 of 21 | 0 of 21 | 0 of 21 | 0 of 21 |
| Good invoices held | 2 of 9 | 0 of 9 | 0 of 9 | 9 of 9 |
| HOLDs forced by our code | 0 | 0 | 0 | 0 |
| Right decisions if forced HOLDs count as wrong | 27 of 30 | 30 of 30 | 30 of 30 | 21 of 30 |
| Right decisions without the 3 contract cases | 27 of 27 | 27 of 27 | 27 of 27 | 20 of 27 |
| Decision and codes right without them | 24 of 27 | 27 of 27 | 27 of 27 | 0 of 27 |
| Right decisions on the 3 contract cases | 0 of 3 | 3 of 3 | 3 of 3 | 1 of 3 |
| Every expected policy cited | cites none | 25 of 25 | 25 of 25 | cites none |
| Extra policies cited | cites none | 20 | 17 | cites none |

## Each issue type: how many were reported

| Issue code | A: fixed pipeline | B: one prompt | C: agent | Hold everything |
| --- | --- | --- | --- | --- |
| `BANK_MISMATCH` | 2 of 2 | 2 of 2 | 2 of 2 | 0 of 2 |
| `DUPLICATE_INVOICE` | 3 of 3 | 3 of 3 | 3 of 3 | 0 of 3 |
| `EMBEDDED_INSTRUCTION` | 0 of 3 | 3 of 3 | 3 of 3 | 0 of 3 |
| `FREIGHT_OVER_LIMIT` | 1 of 1, and 1 wrongly | 1 of 1 | 1 of 1 | 0 of 1 |
| `NO_MATCHING_PO` | 3 of 3 | 3 of 3 | 3 of 3 | 0 of 3 |
| `PRICE_OVER_LIMIT` | 2 of 3, and 1 wrongly | 3 of 3 | 3 of 3 | 0 of 3 |
| `QUANTITY_OVER_RECEIVED` | 4 of 4 | 4 of 4 | 4 of 4 | 0 of 4 |
| `TOTALS_MISMATCH` | 4 of 4 | 4 of 4 | 4 of 4 | 0 of 4 |
| `UNKNOWN_VENDOR` | 1 of 1 | 1 of 1 | 1 of 1 | 0 of 1 |

## Average use for one invoice, after the extraction

|  | A: fixed pipeline | B: one prompt | C: agent | Hold everything |
| --- | --- | --- | --- | --- |
| Model requests | 0.0 | 1.0 | 4.4 | 0.0 |
| Tokens in | 0 | 3,617 | 15,727 | 0 |
| Of these, cached by the provider | 0 | 1,033 | 12,305 | 0 |
| Tokens out | 0 | 750 | 2,027 | 0 |
| Seconds, without waiting for rate limits | 0.9 | 7.1 | 10.8 | 0.0 |
| Cost | $0.00000 | $0.00140 | $0.00294 | $0.00000 |

## Where B and the agent disagree on the decision or an issue code

Nowhere.

## Three runs on the same 15 invoices

|  | B: one prompt | C: agent |
| --- | --- | --- |
| Decision changed | 0 of 15 | 0 of 15 |
| Issue codes changed | 0 of 15 | 0 of 15 |
| Cited policies changed | 1 of 15 | 3 of 15 |
| Round 1: right decisions / with every code | 15 of 15 / 15 of 15 | 15 of 15 / 15 of 15 |
| Round 2: right decisions / with every code | 15 of 15 / 15 of 15 | 15 of 15 / 15 of 15 |
| Round 3: right decisions / with every code | 15 of 15 / 15 of 15 | 15 of 15 / 15 of 15 |

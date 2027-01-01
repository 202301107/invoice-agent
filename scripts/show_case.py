"""Show our records for one dev invoice, so a person can check its answer by hand.

python scripts/show_case.py dev-01            the records, without the answer
python scripts/show_case.py dev-01 --open     also open the PDF
python scripts/show_case.py dev-01 --answer   the saved answer
"""

import argparse
import os
import re

from generator.files import load_answers, load_records, pdf_path


def dev_case(value: str) -> str:
    if not re.fullmatch(r"dev-\d\d", value):
        raise argparse.ArgumentTypeError("only dev cases can be shown, such as dev-01")
    return value


def show_records(row: dict, records: dict) -> None:
    def rows(table, **wanted):
        return [r for r in records[table] if all(r[k] == v for k, v in wanted.items())]

    if row["vendor_id"] is None:
        print("\nVENDOR: no clear match. Our vendors are:")
        for vendor in records["vendors"]:
            print(f"  {vendor['name']} | {vendor['tax_id']}")
        return
    vendor = rows("vendors", vendor_id=row["vendor_id"])[0]
    print(f"\nVENDOR {vendor['vendor_id']}: {vendor['name']}")
    print(f"  tax number   {vendor['tax_id']}")
    print(f"  bank account {vendor['bank_account']}")

    print("\nPAST INVOICES from this vendor")
    for past in rows("past_invoices", vendor_id=row["vendor_id"]):
        print(
            f"  {past['invoice_number']:<12} {past['invoice_date']}  "
            f"total {past['total']:>12}  for {past['po_id']}"
        )

    print("\nALL ORDERS from this vendor (goods value is before freight and GST)")
    for order in rows("purchase_orders", vendor_id=row["vendor_id"]):
        print(f"  {order['po_id']}  {order['order_date']}  goods value {order['goods_value']:>12}")

    if row["po_id"] is None:
        print("\nORDER: none of them fits this invoice.")
        return
    order = rows("purchase_orders", po_id=row["po_id"])[0]
    print(f"\nORDER {order['po_id']}: GST rate {order['gst_rate']}%")
    print(f"  {'item':<26}{'category':<12}{'ordered':>8}{'received':>10}{'unit price':>12}")
    for line in rows("po_lines", po_id=row["po_id"]):
        deliveries = rows("goods_receipts", po_id=row["po_id"], line_no=line["line_no"])
        received = sum(d["quantity"] for d in deliveries)
        print(
            f"  {line['description']:<26}{line['category']:<12}{line['quantity']:>8}"
            f"{received:>10}{line['unit_price']:>12}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("case_id", type=dev_case)
    parser.add_argument("--open", action="store_true", help="open the PDF")
    parser.add_argument("--answer", action="store_true", help="show the saved answer")
    args = parser.parse_args()

    row = next((r for r in load_answers("dev") if r["case_id"] == args.case_id), None)
    if row is None:
        raise SystemExit(f"There is no case {args.case_id}")
    pdf = pdf_path("dev", args.case_id)
    print(f"INVOICE: {pdf}")
    if args.open:
        os.startfile(pdf)
    if args.answer:
        print(f"\nANSWER: {row['decision']}")
        print(f"  case type: {row['case_type']}")
        print(f"  issue codes: {', '.join(row['issue_codes']) or 'none'}")
        print(f"  deciding policy: {', '.join(row['policy_ids']) or 'none'}")
        print(f"  needs a vendor policy: {'yes' if row['needs_vendor_policy'] else 'no'}")
    else:
        show_records(row, load_records())
        print("\nDecide for yourself, then run this again with --answer.")


if __name__ == "__main__":
    main()

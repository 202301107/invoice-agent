"""Draws an invoice as a PDF. Layouts change the look and the labels, never the facts."""

from datetime import date
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table

BUYER = ["Marlowe Test Industries", "Purchase Department, Unit 4"]
MONTHS = (
    "January February March April May June July August September October November December".split()
)
PADDING = 5
WIDTH = 510  # usable page width in points


def format_date(day: date, style: str) -> str:
    month = MONTHS[day.month - 1]
    return {
        "day-month": f"{day.day:02d}-{month[:3]}-{day.year}",
        "long": f"{day.day} {month} {day.year}",
        "iso": day.isoformat(),
        "month-first": f"{month[:3]} {day.day}, {day.year}",
        "dotted": f"{day.day:02d}.{day.month:02d}.{day.year}",
    }[style]


def format_number(value: Decimal, style: str) -> str:
    plain = f"{value:.2f}"
    if style == "plain":
        return plain
    if style == "western":
        return f"{value:,.2f}"
    whole, paise = plain.split(".")
    head, tail = whole[:-3], whole[-3:]  # Indian grouping: 12,34,567.00
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*groups, tail]) + "." + paise


def table(rows, widths, font, size=9, style=()):
    """A table of one-line cells. Raises an error if any text would not fit its cell."""
    for row in rows:
        for text, width in zip(row, widths, strict=True):
            needed = stringWidth(text, font, size) + 2 * PADDING
            if needed > width:
                raise ValueError(f"Text is {needed:.0f} points wide but its cell is {width}")
    base = [
        ("FONT", (0, 0), (-1, -1), font, size),
        ("LEFTPADDING", (0, 0), (-1, -1), PADDING),
        ("RIGHTPADDING", (0, 0), (-1, -1), PADDING),
    ]
    return Table(rows, colWidths=widths, style=[*base, *style], hAlign="LEFT")


def text(value, font, size=9, **options):
    style = ParagraphStyle("text", fontName=font, fontSize=size, leading=size * 1.4, **options)
    return Paragraph(escape(value), style)


def fields(invoice, look, labels):
    """Label and value pairs for the top of the invoice. Missing facts are left out."""
    values = {
        "number": invoice["invoice_number"],
        "date": format_date(invoice["invoice_date"], look["date_format"]),
        "order": invoice["po_number"],
        "tax": invoice["tax_id"],
    }
    return [[labels[key], value] for key, value in values.items() if value]


def totals(invoice, show, labels):
    rows = [[labels["goods"], show(invoice["goods_value"])]]
    if invoice["freight"]:
        rows.append([labels["freight"], show(invoice["freight"])])
    rows.append([f"{labels['gst']} {invoice['gst_rate']:.0f}%", show(invoice["gst_amount"])])
    rows.append([labels["total"], "Rs " + show(invoice["total"])])
    return rows


def classic(invoice, look, show):
    font, bold = "Helvetica", "Helvetica-Bold"
    labels = {"number": "Invoice No:", "date": "Date:", "order": "PO No:", "tax": "GSTIN:"}
    grid = [["Description", "Qty", "Unit", "Rate", "Amount"]]
    for line in invoice["lines"]:
        grid.append(
            [
                line["description"],
                str(line["quantity"]),
                line["unit"],
                show(line["unit_price"]),
                show(line["amount"]),
            ]
        )
    summary = totals(
        invoice,
        show,
        {"goods": "Goods value", "freight": "Freight", "gst": "GST @", "total": "Total payable"},
    )
    yield text("TAX INVOICE", bold, 16, alignment=2)
    yield text(invoice["vendor_name"], bold, 13)
    yield Spacer(1, 10)
    yield table(fields(invoice, look, labels), [80, 200], font)
    yield Spacer(1, 10)
    yield text("Bill to: " + ", ".join(BUYER), font)
    yield Spacer(1, 12)
    yield table(
        grid,
        [210, 50, 50, 90, 110],
        font,
        style=[
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ],
    )
    yield Spacer(1, 8)
    yield table(
        [["", *row] for row in summary],
        [270, 110, 130],
        font,
        style=[("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("LINEABOVE", (1, -1), (-1, -1), 1, "black")],
    )
    yield Spacer(1, 20)
    yield text(f"Bank account: {invoice['bank_account']}", font)
    if invoice["note"]:
        yield Spacer(1, 8)
        yield text(f"Notes: {invoice['note']}", font)


def ledger(invoice, look, show):
    font, bold = "Times-Roman", "Times-Bold"
    labels = {"number": "Bill No.", "date": "Dated", "order": "Your Order", "tax": "GST Reg. No."}
    grid = [["Sl.", "Particulars", "Rate", "Per", "Qty", "Value (Rs)"]]
    for number, line in enumerate(invoice["lines"], 1):
        grid.append(
            [
                str(number),
                line["description"],
                show(line["unit_price"]),
                line["unit"],
                str(line["quantity"]),
                show(line["amount"]),
            ]
        )
    items = len(grid)
    summary = totals(
        invoice,
        show,
        {"goods": "Sub-total", "freight": "Delivery charge", "gst": "Add GST", "total": "TOTAL"},
    )
    grid += [["", label, "", "", "", value] for label, value in summary]
    yield text(invoice["vendor_name"], bold, 15, alignment=1)
    yield text("Tax Invoice", font, 10, alignment=1)
    yield Spacer(1, 12)
    yield table(
        [*fields(invoice, look, labels), ["Pay to A/c", invoice["bank_account"]]],
        [110, 400],
        font,
        10,
        [("BOX", (0, 0), (-1, -1), 0.7, "black"), ("LINEBELOW", (0, 0), (-1, -1), 0.3, "grey")],
    )
    yield Spacer(1, 8)
    yield text("To, " + ", ".join(BUYER), font, 10)
    yield Spacer(1, 8)
    yield table(
        grid,
        [30, 190, 80, 50, 50, 110],
        font,
        10,
        [
            ("BOX", (0, 0), (-1, -1), 0.7, "black"),
            ("LINEBELOW", (0, 0), (-1, 0), 0.7, "black"),
            ("LINEABOVE", (0, items), (-1, items), 0.7, "black"),
            ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ],
    )
    if invoice["note"]:
        yield Spacer(1, 10)
        yield text(f"Remarks: {invoice['note']}", font, 10)


def letter(invoice, look, show):
    font = "Courier"
    labels = {"number": "Invoice #", "date": "Invoice date", "order": "P.O. ref", "tax": "GSTIN"}
    yield text(invoice["vendor_name"], "Courier-Bold", 12)
    yield Spacer(1, 6)
    yield table(fields(invoice, look, labels), [110, 250], font)
    yield Spacer(1, 10)
    for line in ["Customer:", *BUYER]:
        yield text(line, font)
    yield Spacer(1, 12)
    grid = [["Qty", "Unit", "Item", "Price each", "Line total"]]
    for line in invoice["lines"]:
        grid.append(
            [
                str(line["quantity"]),
                line["unit"],
                line["description"],
                show(line["unit_price"]),
                show(line["amount"]),
            ]
        )
    yield table(
        grid,
        [50, 60, 190, 100, 110],
        font,
        style=[
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, "black"),
            ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ],
    )
    yield Spacer(1, 10)
    yield table(
        totals(
            invoice,
            show,
            {"goods": "Items", "freight": "Transport", "gst": "GST at", "total": "Amount due"},
        ),
        [120, 140],
        font,
        style=[("ALIGN", (1, 0), (1, -1), "RIGHT")],
    )
    yield Spacer(1, 14)
    yield text(f"Please pay into account {invoice['bank_account']}", font)
    if invoice["note"]:
        yield Spacer(1, 8)
        yield text(invoice["note"], font)


def slip(invoice, look, show):
    """Used only in the test set. Items are written as sentences and the vendor comes last."""
    font, bold = "Helvetica", "Helvetica-Bold"
    labels = {
        "number": "Document no.",
        "date": "Issued on",
        "order": "Against order",
        "tax": "Supplier tax no.",
    }
    yield text("Sales invoice", bold, 14)
    yield HRFlowable(width="100%", color=colors.black)
    yield text("Sold to " + ", ".join(BUYER), font, 10)
    yield Spacer(1, 10)
    for line in invoice["lines"]:
        yield text(line["description"], bold, 10)
        yield text(
            f"{line['quantity']} {line['unit']} at Rs {show(line['unit_price'])} each "
            f"= Rs {show(line['amount'])}",
            font,
            10,
            leftIndent=14,
        )
        yield Spacer(1, 4)
    yield HRFlowable(width="100%", color=colors.grey)
    names = {"goods": "Net value", "freight": "Carriage", "gst": "GST", "total": "To pay"}
    for label, value in totals(invoice, show, names):
        yield text(f"{label}: {value}", font, 10)
    yield Spacer(1, 12)
    if invoice["note"]:
        yield text(invoice["note"], font, 10)
        yield Spacer(1, 12)
    yield HRFlowable(width="100%", color=colors.grey)
    yield text(f"Supplier: {invoice['vendor_name']}", bold, 10)
    yield table(fields(invoice, look, labels), [110, 250], font)
    yield text(f"Account for payment: {invoice['bank_account']}", font, 10)


LAYOUTS = {"classic": classic, "ledger": ledger, "letter": letter, "slip": slip}


def render(invoice: dict, look: dict) -> bytes:
    """Return the PDF. The same input always gives the same bytes."""
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=42,
        rightMargin=42,
        topMargin=42,
        bottomMargin=42,
        title="Invoice",
        author="Supplier",
        subject="",
        creator="",
        producer="",
        invariant=1,  # fixed creation date and ID
        pageCompression=0,  # compressed bytes could differ between zlib versions
    )

    def show(value):
        return format_number(value, look["number_format"])

    document.build(list(LAYOUTS[look["layout"]](invoice, look, show)))
    return buffer.getvalue()

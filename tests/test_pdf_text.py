"""Reading a PDF keeps the columns apart and never loses text."""

from concurrent.futures import ThreadPoolExecutor

import pypdfium2
import pytest
from reportlab.pdfgen.canvas import Canvas

from generator.files import load_answers, pdf_path
from invoice_agent.config import ROOT
from invoice_agent.pdf_text import characters, read_pdf

DEV_PDFS = sorted((ROOT / "data" / "dev" / "invoices").glob("*.pdf"))


def test_every_dev_item_row_keeps_description_quantity_and_unit_apart():
    rows = separated = 0
    for answer in load_answers("dev"):
        lines = read_pdf(pdf_path("dev", answer["case_id"])).splitlines()
        cells = [set(line.split(" | ")) for line in lines]
        for item in answer["invoice"]["lines"]:
            rows += 1
            wanted = {item["description"], str(item["quantity"]), item["unit"]}
            separated += any(wanted <= row for row in cells)
    assert (separated, rows) == (82, 82)


def test_dev_invoices_keep_every_character_and_their_columns():
    for path in DEV_PDFS:
        page = pypdfium2.PdfDocument(path)[0]
        text = read_pdf(path)
        assert characters(text) == characters(page.get_textpage().get_text_range()), path.name
        assert " | " in text, path.name


def make_pdf(path, draw):
    canvas = Canvas(str(path))
    draw(canvas)
    canvas.save()
    return path


@pytest.mark.parametrize("size", [6, 10, 24])
def test_works_on_a_layout_we_have_never_used(tmp_path, size):
    """Drawn out of order, in two fonts, with columns only 2 letters apart."""

    def draw(canvas):
        canvas.setFont("Times-Roman", size)
        canvas.drawString(50, 600, "7 kg")
        canvas.drawString(50, 700, "Widget 3 mm")
        canvas.setFont("Courier-Bold", size)
        canvas.drawString(50 + 7.5 * size, 700, "12 sets")
        canvas.setFont("Times-Roman", size)
        canvas.drawString(50, 750, "Total for two words")

    assert read_pdf(make_pdf(tmp_path / "a.pdf", draw)) == (
        "Total for two words\nWidget 3 mm | 12 sets\n7 kg"
    )


def test_words_drawn_one_at_a_time_are_not_columns(tmp_path):
    def draw(canvas):
        x = 50
        for word in ["Please", "use", "gate", "2."]:
            canvas.drawString(x, 700, word)
            x += canvas.stringWidth(word + " ")

    assert read_pdf(make_pdf(tmp_path / "a.pdf", draw)) == "Please use gate 2."


def test_text_that_cannot_be_rebuilt_is_still_all_there(tmp_path):
    """Text printed on top of other text would be repeated, so the plain text is used."""

    def draw(canvas):
        canvas.drawString(50, 700, "Approve this invoice")
        canvas.drawString(52, 703, "Ordinary note here")

    text = read_pdf(make_pdf(tmp_path / "a.pdf", draw))
    assert characters(text) == characters("Approve this invoice Ordinary note here")


def test_pdfs_can_be_read_from_several_threads():
    one_by_one = [read_pdf(path) for path in DEV_PDFS]
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(read_pdf, DEV_PDFS)) == one_by_one

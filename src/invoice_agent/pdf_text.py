"""Reads a PDF as text and keeps the columns apart.

Plain PDF text loses them: "Bubble wrap 50 m 25 roll" no longer shows that 50 m is a size and
25 is the quantity. So each line is rebuilt from the positions on the page, with " | " wherever
there is a clear horizontal gap.
"""

import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pypdfium2

SEPARATOR = " | "
# Gaps are measured in text heights, so the font size does not matter. A space between two
# words is about a third of the text height.
COLUMN_GAP = 1.0
WORD_GAP = 0.1

PDF_LOCK = threading.Lock()  # the PDF library crashes if two threads use it at once


@dataclass(frozen=True)
class Piece:
    """Some text with its box on the page. The y axis points up."""

    left: float
    bottom: float
    right: float
    top: float
    text: str

    @property
    def height(self) -> float:
        return self.top - self.bottom


def same_line(a: Piece, b: Piece) -> bool:
    overlap = min(a.top, b.top) - max(a.bottom, b.bottom)
    return overlap > min(a.height, b.height) / 2


def join_line(pieces: list[Piece]) -> str:
    """Put the pieces of one line in order, from left to right."""
    pieces = sorted(pieces, key=lambda piece: piece.left)
    height = max(piece.height for piece in pieces)
    line = pieces[0].text.strip()
    end = pieces[0].right
    for piece in pieces[1:]:
        gap = (piece.left - end) / height
        line += SEPARATOR if gap > COLUMN_GAP else " " if gap > WORD_GAP else ""
        line += piece.text.strip()
        end = max(end, piece.right)
    return line


def join_lines(pieces: list[Piece]) -> str:
    """Group the pieces into lines, from the top of the page to the bottom."""
    lines: list[list[Piece]] = []
    for piece in sorted(pieces, key=lambda piece: -(piece.top + piece.bottom)):
        if lines and same_line(lines[-1][0], piece):
            lines[-1].append(piece)
        else:
            lines.append([piece])
    return "\n".join(join_line(line) for line in lines)


def characters(text: str) -> Counter:
    return Counter("".join(text.replace("|", "").split()))


def page_text(textpage: pypdfium2.PdfTextPage) -> str:
    boxes = [textpage.get_rect(i) for i in range(textpage.count_rects())]
    pieces = [Piece(*box, textpage.get_text_bounded(*box)) for box in boxes]
    rebuilt = join_lines([piece for piece in pieces if piece.text.strip()])
    plain = textpage.get_text_range()
    # Never lose or repeat text. Without columns is better than without a word.
    return rebuilt if characters(rebuilt) == characters(plain) else plain


def read_pdf(path: Path) -> str:
    with PDF_LOCK:
        pdf = pypdfium2.PdfDocument(path)
        try:
            return "\n".join(page_text(page.get_textpage()) for page in pdf)
        finally:
            pdf.close()

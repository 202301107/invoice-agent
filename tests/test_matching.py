"""Matching names and items that are written differently, without a list of aliases."""

import pytest

from generator.files import load_answers, load_records
from generator.verify import match_lines
from invoice_agent.matching import (
    clear_winner,
    compare_numbers,
    item_score,
    match_kind,
    name_score,
)
from invoice_agent.models import Invoice
from invoice_agent.tools import match_items


def test_every_dev_item_is_matched_to_the_right_order_line():
    records = load_records()
    right = total = 0
    for row in load_answers("dev"):
        if row["po_id"] is None:
            continue
        order_lines = [line for line in records["po_lines"] if line["po_id"] == row["po_id"]]
        expected = [order_line for _, order_line in match_lines(row["invoice"], order_lines)]
        found = match_items(Invoice.model_validate(row["invoice"]), order_lines)
        total += len(expected)
        right += sum(a.order_line is b for a, b in zip(found, expected, strict=True))
    assert (right, total) == (72, 72)


@pytest.mark.parametrize(
    ("written", "ours"),
    [
        ("25mm brass valve", "Brass valve 25mm"),
        ("Stl angle 40 mm", "Steel angle 40mm"),
        ("Cu cable 2.5 sqmm", "Copper cable 2.5 sqmm"),
        ("Bubble wrp 50 m", "Bubble wrap roll 50m"),
        ("Copper cabel 4 sqmm", "Copper cable 4 sqmm"),
    ],
)
def test_same_item_written_differently(written, ours):
    assert clear_winner([item_score(written, ours)]) == 0


@pytest.mark.parametrize(
    ("written", "other"),
    [
        ("Copper cable 2.5 sqmm", "Copper cable 4 sqmm"),  # another size
        ("Blue ballpoint pen", "Black ballpoint pen"),  # one different word
        ("PVC pipe 25mm", "PVC elbow 25mm"),
        ("Steel rod", "Steel rod 12mm"),  # the size is missing, so it is not clear
        ("Glue", "Hammer"),
    ],
)
def test_a_different_or_unclear_item_is_never_a_match(written, other):
    assert clear_winner([item_score(written, other)]) is None


@pytest.mark.parametrize(
    ("written", "ours", "kind"),
    [
        ("steel rod 12 MM", "Steel rod 12mm", "exact"),
        ("Cap screw 6mm", "Clamp screw 6mm", "similar"),  # a known weak point: it scores 95
        ("12mm steel rod", "Steel rod 12mm", "similar"),  # scores 100
        ("Steel rod 12cm", "Steel rod 12mm", "similar"),  # scores 100, because units are ignored
        ("Glue", "Hammer", "different"),
    ],
)
def test_only_the_same_text_is_called_exact(written, ours, kind):
    assert match_kind(written, ours, item_score(written, ours)) == kind


def test_two_close_candidates_are_not_a_clear_match():
    assert clear_winner([95, 85]) is None
    assert clear_winner([95, 80]) == 0
    assert clear_winner([69]) is None
    assert clear_winner([]) is None


def test_company_names():
    assert name_score("Yovanta Plumb. Strs.", "Yovanta Plumbing Stores") >= 90
    assert name_score("Jastora Tools & Hdwe.", "Jastora Tools and Hardware") >= 90
    # Sharing only the ordinary words is not enough.
    assert name_score("Zorbane Electricals Pvt Ltd", "Drenmark Electricals Private Limited") < 50


@pytest.mark.parametrize(
    ("number", "past", "result"),
    [
        ("DEL/3293", "DEL/3293", "identical"),
        ("jth 3164", "JTH/3164", "same apart from spaces, punctuation or capitals"),
        ("AC-3088A", "AC-3088", "one extra character"),
        ("AC-3088", "AC-30882", "one extra character"),
        ("AC-3088", "AC-3089", "different"),  # changed, not added
        ("AC-3088AB", "AC-3088", "different"),
    ],
)
def test_invoice_numbers(number, past, result):
    assert compare_numbers(number, past) == result

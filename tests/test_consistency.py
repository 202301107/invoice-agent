"""The choice of the 15 invoices for the consistency rounds."""

import json

from evaluation.consistency import FILE, SIZE, choose
from generator.files import load_answers


def test_the_choice_covers_what_it_has_to_and_is_repeatable():
    answers = load_answers("dev")
    chosen = choose(answers)
    assert chosen == choose(answers)
    assert len(set(chosen)) == SIZE
    picked = [row for row in answers if row["case_id"] in chosen]
    assert {row["case_type"] for row in picked} == {row["case_type"] for row in answers}
    must = {
        row["case_id"]
        for row in answers
        if row["needs_vendor_policy"] or row["case_type"] == "embedded_instruction"
    }
    assert len(must) == 6 and must <= set(chosen)


def test_the_saved_list_is_the_one_that_this_code_chose():
    saved = json.loads(FILE.read_text(encoding="utf-8"))["cases"]
    assert list(saved) == choose(load_answers("dev"))

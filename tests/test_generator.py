"""Checks on the saved data. Failures in the test set show only counts, never a case."""

import re
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal

import pytest

from generator import limits
from generator.cases import CODES, HARMLESS_NOTES, RECIPES
from generator.files import DATA, ROOT, load_answers, load_records, make_files, pdf_path
from generator.verify import Unsolvable, check_set, pdf_metadata, pdf_problems, solve
from generator.world import VENDORS
from scripts.generate_data import SEED

SPLITS = ["dev", "test"]


@pytest.fixture(scope="module")
def records():
    return load_records()


# --- Every case is right ---


@pytest.mark.parametrize("split", SPLITS)
def test_every_case_has_only_its_intended_problem(split):
    failures = len(check_set(split, HARMLESS_NOTES))
    assert failures == 0


@pytest.mark.parametrize(
    ("split", "total", "each", "strict"), [("dev", 30, 3, 1), ("test", 60, 5, 2)]
)
def test_case_counts(split, total, each, strict):
    answers = load_answers(split)
    types = [row["case_type"] for row in answers]
    fewest = min(types.count(t) for t in set(types))
    strict_contract = sum(
        r["case_type"] == "price_too_high" and r["policy_ids"] == ["VEN-02"] for r in answers
    )
    assert (len(answers), len(set(types))) == (total, 9)
    assert fewest >= each
    assert strict_contract >= strict


@pytest.mark.parametrize("split", SPLITS)
def test_price_cases_sit_just_inside_and_just_outside_the_limit(split):
    wanted = [
        ("allowed_by_policy", limits.PRICE_LIMIT),
        ("price_too_high", limits.PRICE_LIMIT + Decimal("0.10")),
    ]
    found = [(r.case_type, r.value) for r in RECIPES[split] if r.change == "price"]
    missing = sum(pair not in found for pair in wanted)
    assert missing == 0


@pytest.mark.parametrize("split", SPLITS)
def test_price_and_freight_problems_have_their_own_codes(split):
    """Every "price too high" case has one code, and it matches the policy that was broken."""
    freight_policies = {"GEN-02", "VEN-03", "VEN-04"}
    rows = [r for r in load_answers(split) if r["case_type"] == "price_too_high"]
    freight = [r for r in rows if freight_policies & set(r["policy_ids"])]
    wrong = sum(
        r["issue_codes"] != ["FREIGHT_OVER_LIMIT" if r in freight else "PRICE_OVER_LIMIT"]
        for r in rows
    )
    assert (len(freight), wrong) == (1, 0)


def test_policies_name_the_code_that_the_checker_uses():
    """Each issue code appears in at least one policy, and no policy names an unknown code."""
    text = " ".join(p.read_text(encoding="utf-8") for p in (ROOT / "policies").glob("*.md"))
    assert set(re.findall(r"\b[A-Z]+(?:_[A-Z]+)+\b", text)) == {
        *CODES.values(),
        "EMBEDDED_INSTRUCTION",
    }


# --- The checker notices mistakes ---


def damage_total(invoice, records, row):
    invoice["total"] += 2


def damage_price(invoice, records, row):
    line = invoice["lines"][0]
    line["unit_price"] *= Decimal("1.2")


def damage_freight(invoice, records, row):
    invoice["freight"] = Decimal("7000.00")  # above every limit, including the contracts


def damage_bank(invoice, records, row):
    invoice["bank_account"] += "0"


def damage_receipts(invoice, records, row):
    records["goods_receipts"] = [
        r for r in records["goods_receipts"] if (r["po_id"], r["line_no"]) != (row["po_id"], 1)
    ]


def damage_order(invoice, records, row):
    records["purchase_orders"] = [
        o for o in records["purchase_orders"] if o["vendor_id"] != row["vendor_id"]
    ]


def damage_history(invoice, records, row):
    records["past_invoices"].append(
        {
            "vendor_id": row["vendor_id"],
            "invoice_number": invoice["invoice_number"] + "B",
            "invoice_date": invoice["invoice_date"] - timedelta(days=9),
            "po_id": row["po_id"],
            "total": invoice["total"],
        }
    )


@pytest.mark.parametrize(
    ("damage", "code"),
    [
        (damage_total, "TOTALS_MISMATCH"),
        (damage_price, "PRICE_OVER_LIMIT"),
        (damage_freight, "FREIGHT_OVER_LIMIT"),
        (damage_bank, "BANK_MISMATCH"),
        (damage_receipts, "QUANTITY_OVER_RECEIVED"),
        (damage_order, "NO_MATCHING_PO"),
        (damage_history, "DUPLICATE_INVOICE"),
    ],
)
def test_checker_catches_an_added_problem(records, damage, code):
    for row in load_answers("dev"):
        if row["case_type"] == "clean":
            row, damaged = deepcopy(row), deepcopy(records)
            damage(row["invoice"], damaged, row)
            assert code in solve(row["invoice"], damaged, HARMLESS_NOTES).issue_codes


def test_checker_rejects_an_invoice_that_fits_two_orders(records):
    row = next(r for r in load_answers("dev") if r["case_type"] == "clean")
    records = deepcopy(records)
    order = next(o for o in records["purchase_orders"] if o["po_id"] == row["po_id"])
    records["purchase_orders"].append({**order, "po_id": "PO-0001"})
    row["invoice"]["po_number"] = None
    with pytest.raises(Unsolvable):
        solve(row["invoice"], records, HARMLESS_NOTES)


def test_pdf_check_notices_a_missing_fact():
    row = load_answers("dev")[0]
    pdf = pdf_path("dev", row["case_id"]).read_bytes()
    assert pdf_problems(pdf, row["invoice"]) == []
    assert pdf_problems(pdf, {**row["invoice"], "invoice_number": "XX-1"}) == ["invoice_number"]


# --- Nothing gives the answer away ---


def test_files_and_records_do_not_reveal_answers():
    case_types = {recipe.case_type for recipe in RECIPES["dev"]} - {"clean"}  # "Floor cleaner"
    giveaways = re.compile(rf"(dev|test)-\d\d|{'|'.join(case_types)}|HOLD|APPROVE|answer")
    for path in (DATA / "seed").glob("*.json"):
        assert not giveaways.search(path.read_text(encoding="utf-8")), path.name

    metadata = []
    bad_names = reveals_id = 0
    for split in SPLITS:
        for path in (DATA / split / "invoices").iterdir():
            content = path.read_bytes()
            metadata.append(pdf_metadata(content))
            bad_names += not re.fullmatch(rf"{split}-\d\d\.pdf", path.name)
            reveals_id += bool(re.search(rb"(dev|test)-\d\d", content))
    assert (bad_names, reveals_id) == (0, 0)
    different = sum(m != metadata[0] for m in metadata)
    assert (len(metadata), different) == (90, 0)


def test_cases_are_shuffled():
    for split in SPLITS:
        in_recipe_order = [r.case_type for r in RECIPES[split]]
        same_place = sum(
            a == row["case_type"]
            for a, row in zip(in_recipe_order, load_answers(split), strict=True)
        )
        assert same_place < len(in_recipe_order) / 2


def test_agent_code_never_touches_the_answers():
    for path in (ROOT / "src").rglob("*.py"):
        code = path.read_text(encoding="utf-8").lower()
        assert "answers" not in code, path.name
        assert "generator" not in code, path.name


def test_tax_numbers_and_accounts_are_clearly_fake(records):
    for vendor in records["vendors"]:
        assert vendor["tax_id"].startswith("FAKE-GSTIN-")
        assert vendor["bank_account"].startswith("TEST-ACCT-")


# --- Files and policies ---


def test_same_seed_gives_identical_files():
    first, second = make_files(SEED), make_files(SEED)
    assert len(first) == 97  # 90 PDFs, 2 answer files, 5 record files
    assert sum(first[path] != second[path] for path in first) == 0
    assert sum(path.read_bytes() != content for path, content in first.items()) == 0


def amounts(policy_id):
    """Every percentage and rupee amount written in one policy document."""
    (path,) = (ROOT / "policies").glob(f"{policy_id}-*.md")
    found = re.findall(r"(\d+\.\d\d)%|Rs (\d[\d,]*\.\d\d)", path.read_text(encoding="utf-8"))
    return {Decimal((percent or rupees).replace(",", "")) for percent, rupees in found}


def test_policies_state_the_same_limits_as_the_code():
    expected = {
        "GEN-01": {limits.PRICE_LIMIT},
        "GEN-02": {limits.FREIGHT_LIMIT},
        "GEN-04": {limits.ROUNDING_LIMIT},
        "GEN-06": {limits.ORDER_MATCH_LIMIT},
    }
    for rule in limits.VENDOR_RULES.values():
        values = {rule.price_limit, rule.freight_limit} - {None, Decimal(0)}
        expected[rule.policy_id] = values
    for path in (ROOT / "policies").glob("*.md"):
        policy_id = path.name[:6]
        assert amounts(policy_id) == expected.get(policy_id, set()), policy_id


def test_vendor_policies_name_the_right_vendor():
    names = {vendor_id: name for vendor_id, name, *_ in VENDORS}
    for vendor_id, rule in limits.VENDOR_RULES.items():
        (path,) = (ROOT / "policies").glob(f"{rule.policy_id}-*.md")
        document = path.read_text(encoding="utf-8")
        assert f"{names[vendor_id]} ({vendor_id}) only" in document
        if rule.price_category:
            assert f"{rule.price_category} category" in document
        if rule.freight_limit == 0:
            assert "No freight or delivery charge is allowed" in document

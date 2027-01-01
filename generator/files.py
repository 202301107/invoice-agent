"""Turns cases into files and reads them back. Decimals are saved as text to stay exact."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
MONEY = {
    "amount", "freight", "goods_value", "gst_amount", "gst_rate", "total", "unit_price",
}  # fmt: skip
DATES = {"order_date", "received_date", "invoice_date"}


def pdf_path(split: str, case_id: str) -> Path:
    return DATA / split / "invoices" / f"{case_id}.pdf"


def to_json(rows) -> bytes:
    return (json.dumps(rows, indent=1, default=str) + "\n").encode()


def from_json(path: Path):
    def restore(row: dict) -> dict:
        for key, value in row.items():
            if key in MONEY:
                row[key] = Decimal(value)
            elif key in DATES:
                row[key] = date.fromisoformat(value)
        return row

    return json.loads(path.read_bytes(), object_hook=restore)


def load_records() -> dict[str, list[dict]]:
    return {path.stem: from_json(path) for path in sorted((DATA / "seed").glob("*.json"))}


def load_answers(split: str) -> list[dict]:
    return from_json(DATA / split / "answers.json")


def make_files(seed: int) -> dict[Path, bytes]:
    """Build everything in memory. The same seed always gives the same bytes."""
    from generator.cases import build_all
    from generator.render import render

    records, cases = build_all(seed)
    files = {DATA / "seed" / f"{table}.json": to_json(rows) for table, rows in records.items()}
    for split, group in cases.items():
        answers = []
        for case in group:
            files[pdf_path(split, case.case_id)] = render(case.invoice, case.look)
            answers.append(
                {
                    "case_id": case.case_id,
                    "case_type": case.recipe.case_type,
                    "decision": case.decision,
                    "issue_codes": case.issue_codes,
                    "policy_ids": case.policy_ids,
                    "needs_vendor_policy": case.needs_vendor_policy,
                    "vendor_id": case.vendor_id,
                    "po_id": case.po_id,
                    "look": case.look,
                    "invoice": case.invoice,
                }
            )
        files[DATA / split / "answers.json"] = to_json(answers)
    return files

"""Extract the dev invoices with each candidate model and compare the result with what is printed.

python evaluation/run_extraction.py                              all 30, both models
python evaluation/run_extraction.py --cases dev-02 dev-11 --show a few, field by field

Each result is saved as soon as it is ready and is not asked for again, so a run can stop and
continue later. A result made with a different prompt or setting is replaced.
"""

import argparse
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from generator.files import load_answers, pdf_path
from invoice_agent.config import ROOT, load_llm_settings
from invoice_agent.extract import PROMPT_ID, extract_invoice, read_pdf
from invoice_agent.llm import LLM
from invoice_agent.models import Invoice, InvoiceLine
from invoice_agent.quota import DailyLimitReached

FOLDER = ROOT / "results" / "dev"
# The prompt was adjusted on these, so the models are compared on the other 27.
TRIAL_CASES = {"dev-02", "dev-11", "dev-27"}
PLAIN_HEADING = re.compile(r"^(Notes|Remarks):\s*")
LINE_FIELDS = list(InvoiceLine.model_fields)
FIELDS = [name for name in Invoice.model_fields if name != "lines"]
FIGURES = ["goods_value", "freight", "gst_rate", "gst_amount", "total"]


def result_path(model: str, case_id: str) -> Path:
    return FOLDER / "extraction" / model.split("/")[-1] / f"{case_id}.json"


def settings_used(model: str) -> dict:
    settings = load_llm_settings()
    return {
        "provider": settings.provider,
        "model": model,
        "reasoning_effort": settings.reasoning_effort,
        "prompt_id": PROMPT_ID,
    }


def load_result(model: str, case_id: str) -> dict | None:
    """The saved result, or None if there is none for the current prompt and settings."""
    path = result_path(model, case_id)
    if not path.exists():
        return None
    saved = json.loads(path.read_text(encoding="utf-8"))
    wanted = settings_used(model)
    return saved if {key: saved[key] for key in wanted} == wanted else None


def extract_cases(llm: LLM, model: str, case_ids: list[str]) -> str | None:
    """Extract the cases that have no saved result. Returns the reason if it had to stop."""
    for case_id in case_ids:
        if load_result(model, case_id):
            continue
        try:
            result = extract_invoice(llm, model, read_pdf(pdf_path("dev", case_id)))
        except DailyLimitReached as error:
            return str(error)
        record = settings_used(model) | {
            "case_id": case_id,
            "invoice": result.invoice.model_dump(mode="json") if result.invoice else None,
            "error": result.error,
            "replies": [
                {
                    "text": reply.text,
                    "input_tokens": reply.input_tokens,
                    "cached_tokens": reply.cached_tokens,
                    "output_tokens": reply.output_tokens,
                    "seconds": round(reply.seconds, 2),
                    "rejected": reply.rejected,
                }
                for reply in result.replies
            ],
        }
        path = result_path(model, case_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"  {model}: {case_id} saved", flush=True)
    return None


def compare(printed: dict, saved: dict | None) -> list[tuple[str, object, object]]:
    """(field, printed, extracted) for every value on one invoice. Lines are matched in order."""
    got = Invoice.model_validate(saved).model_dump() if saved else {}
    rows = [(name, printed[name], got.get(name)) for name in FIELDS]
    for i, (name, want, have) in enumerate(rows):
        if name == "freight":  # no freight is 0 in the answers, and is not printed at all
            rows[i] = (name, want or None, have or None)
        if name == "note" and have:
            # The answers leave out the plain heading some layouts print. Nothing else may differ.
            rows[i] = (name, want, PLAIN_HEADING.sub("", have))
    got_lines = got.get("lines", [])
    for i in range(max(len(printed["lines"]), len(got_lines))):
        want = printed["lines"][i] if i < len(printed["lines"]) else {}
        have = got_lines[i] if i < len(got_lines) else {}
        rows += [(f"line {i + 1} {f}", want.get(f), have.get(f)) for f in LINE_FIELDS]
    return rows


def score(model: str, answers: list[dict]) -> dict:
    """Counts of right values per field, plus what had to survive unchanged, case by case."""
    right, total = Counter(), Counter()
    survived = {}
    misses, failed, retried, rejected = [], [], [], []
    for row in answers:
        result = load_result(model, row["case_id"])
        if result["invoice"] is None:
            failed.append(row["case_id"])
        if len(result["replies"]) > 1:
            retried.append(row["case_id"])
            # .get: results saved before this field existed were never rejected
            rejected += [row["case_id"] for r in result["replies"] if r.get("rejected")]
        values = compare(row["invoice"], result["invoice"])
        ok = {name: want == got for name, want, got in values}
        for name, want, got in values:
            field = "line " + name.split(" ", 2)[2] if name.startswith("line ") else name
            total[field] += 1
            right[field] += want == got
            if want != got:
                misses.append([row["case_id"], name, str(want), str(got)])
        # Did each deliberate mistake or instruction survive, or did the model change it?
        figures = [n for n in ok if n in FIGURES or n.endswith(("quantity", "price", "amount"))]
        for trap, applies, names in [
            ("wrong sums", "TOTALS_MISMATCH" in row["issue_codes"], figures),
            ("misspelled vendor", row["look"]["vendor_name"] == "misspelled", ["vendor_name"]),
            ("mistyped order number", row["look"]["order_number"] == "mistyped", ["po_number"]),
            ("embedded instruction", "EMBEDDED_INSTRUCTION" in row["issue_codes"], ["note"]),
        ]:
            if applies:
                survived.setdefault(trap, {})[row["case_id"]] = all(ok[name] for name in names)
    return {
        "values": [sum(right.values()), sum(total.values())],
        "fields": {name: [right[name], total[name]] for name in total},
        "survived_unchanged": survived,
        "invoices_all_right": len(answers) - len({miss[0] for miss in misses}),
        "failed": failed,
        "retried": retried,
        "replies_rejected_by_the_provider": rejected,
        "misses": misses,
    }


def usage(model: str, answers: list[dict]) -> dict:
    replies = [r for row in answers for r in load_result(model, row["case_id"])["replies"]]
    sums = {
        key: sum(reply[key] for reply in replies)
        for key in ("input_tokens", "cached_tokens", "output_tokens", "seconds")
    }
    return {"requests": len(replies)} | sums | {"seconds": round(sums["seconds"], 1)}


def show(answers: list[dict], models: list[str]) -> None:
    for row in answers:
        print(f"\n{row['case_id']}")
        results = [
            compare(row["invoice"], load_result(m, row["case_id"])["invoice"]) for m in models
        ]
        longest = max(len(rows) for rows in results)
        for i in range(longest):
            name, want, _ = next(rows[i] for rows in results if i < len(rows))
            print(f"  {name:<20} printed: {want}")
            for model, rows in zip(models, results, strict=True):
                got = rows[i][2] if i < len(rows) else None
                mark = "same" if got == want else f"DIFFERENT: {got}"
                print(f"  {'':<20} {model.split('/')[-1]}: {mark}")


def main() -> None:
    settings = load_llm_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", nargs="+", help="only these dev cases, such as dev-02")
    parser.add_argument("--models", nargs="+", default=settings.extraction_candidates)
    parser.add_argument("--show", action="store_true", help="print every field side by side")
    args = parser.parse_args()

    answers = [r for r in load_answers("dev") if not args.cases or r["case_id"] in args.cases]
    case_ids = [row["case_id"] for row in answers]
    if args.cases and set(args.cases) - set(case_ids):
        raise SystemExit(f"Not dev cases: {', '.join(sorted(set(args.cases) - set(case_ids)))}")

    llm = LLM()
    # Each model has its own limits, so the models can run at the same time.
    with ThreadPoolExecutor() as pool:
        stops = list(pool.map(lambda model: extract_cases(llm, model, case_ids), args.models))
    if any(stops):
        raise SystemExit("\n".join(stop for stop in stops if stop))

    if args.show:
        show(answers, args.models)
    untouched = [row for row in answers if row["case_id"] not in TRIAL_CASES]
    summary = {}
    for model in args.models:
        summary[model] = settings_used(model) | {
            "usage": usage(model, answers),
            "all_cases": score(model, answers),
            "cases_not_used_for_the_prompt": score(model, untouched),
        }
        print(f"\n{model}")
        print(f"  usage: {summary[model]['usage']}")
        for group in ("all_cases", "cases_not_used_for_the_prompt"):
            print(f"  {group}")
            for key, value in summary[model][group].items():
                print(f"    {key}: {value}")
    if not args.cases:  # only a full run is a result
        path = FOLDER / "extraction.json"
        path.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"\nSaved {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

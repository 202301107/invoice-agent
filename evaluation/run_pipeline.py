"""Run system A, the fixed pipeline, on the dev set and score it.

python -m evaluation.run_pipeline
python -m evaluation.run_pipeline --run run-3 --model openai/gpt-oss-120b   an older extraction

It runs twice: on what the model extracted, and on the true facts of each invoice. The difference
shows which mistakes come from the extraction. It makes no LLM requests.
"""

import argparse
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from evaluation.run_extraction import load_result, write_json
from generator.files import load_answers
from invoice_agent.config import ROOT, load_llm_settings
from invoice_agent.db import connect_readonly
from invoice_agent.models import Invoice
from invoice_agent.pipeline import run_pipeline
from invoice_agent.tools import InvoiceTools

EXTRACTION_RUN = "deepseek-1"  # the extraction that everything uses
FOLDER = ROOT / "results" / "dev" / "pipeline"


def score(cases: list[dict]) -> dict:
    """Decisions are counted, and so is each issue code, because a right HOLD can be luck."""

    def right(rows: list[dict], forced_is_wrong: bool = False) -> list[int]:
        good = [r for r in rows if r["decision"] == r["expected_decision"]]
        if forced_is_wrong:
            good = [r for r in good if not r["forced_reason"]]
        return [len(good), len(rows)]

    bad = [r for r in cases if r["expected_decision"] == "HOLD"]
    good = [r for r in cases if r["expected_decision"] == "APPROVE"]
    hits, given, expected = Counter(), Counter(), Counter()
    for row in cases:
        given.update(row["issue_codes"])
        expected.update(row["expected_codes"])
        hits.update(set(row["issue_codes"]) & set(row["expected_codes"]))
    return {
        "decisions_right": right(cases),
        "decisions_right_if_forced_holds_are_wrong": right(cases, forced_is_wrong=True),
        "decisions_right_without_contract_cases": right(
            [r for r in cases if not r["needs_vendor_policy"]]
        ),
        "always_hold_would_get": [len(bad), len(cases)],
        "bad_invoices_approved": [sum(r["decision"] == "APPROVE" for r in bad), len(bad)],
        "good_invoices_held": [sum(r["decision"] == "HOLD" for r in good), len(good)],
        "forced_holds": sum(bool(r["forced_reason"]) for r in cases),
        "decision_and_all_codes_right": [
            sum(
                r["decision"] == r["expected_decision"]
                and set(r["issue_codes"]) == set(r["expected_codes"])
                for r in cases
            ),
            len(cases),
        ],
        "issue_codes": {
            code: {
                "precision": [hits[code], given[code]],
                "recall": [hits[code], expected[code]],
            }
            for code in sorted(given | expected)
        },
    }


def run(answers: list[dict], facts: list[dict | None]) -> list[dict]:
    """Run the pipeline on these invoices. None means that the extraction failed."""
    cases = []
    with connect_readonly() as conn:
        for row, fact in zip(answers, facts, strict=True):
            invoice = Invoice.model_validate(fact) if fact else None
            started = time.perf_counter()
            result = run_pipeline(invoice, InvoiceTools(conn, invoice))
            seconds = round(time.perf_counter() - started, 1)  # nearly all of it is the database
            cases.append(
                {
                    "case_id": row["case_id"],
                    "case_type": row["case_type"],
                    "needs_vendor_policy": row["needs_vendor_policy"],
                    "decision": result.decision,
                    "expected_decision": row["decision"],
                    "issue_codes": result.issue_codes,
                    "expected_codes": row["issue_codes"],
                    "reasons": result.reasons,
                    "forced_reason": result.forced_reason,
                    "seconds": seconds,
                }
            )
    return cases


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", default=EXTRACTION_RUN, help="the extraction run to use")
    parser.add_argument("--model", default=load_llm_settings().extraction_model)
    args = parser.parse_args()
    answers = load_answers("dev")
    extracted = [load_result(args.run, args.model, row["case_id"])["invoice"] for row in answers]
    true_facts = [row["invoice"] for row in answers]
    with ThreadPoolExecutor() as pool:  # each run has its own database connection
        jobs = {
            "extracted": pool.submit(run, answers, extracted),
            "true_facts": pool.submit(run, answers, true_facts),
        }
    sources = {source: job.result() for source, job in jobs.items()}

    for source, cases in sources.items():
        summary = score(cases)
        used = {"extraction_model": args.model, "extraction_run": args.run}
        write_json(
            FOLDER / (f"extracted-{args.run}.json" if source == "extracted" else f"{source}.json"),
            {"input": used if source == "extracted" else "true facts", "summary": summary}
            | {"cases": cases},
        )
        print(f"\nOn {source.replace('_', ' ')}")
        print(json.dumps(summary, indent=1).replace("\n    ", " ").replace("\n   ]", " ]"))
        for r in cases:
            if r["decision"] != r["expected_decision"] or r["issue_codes"] != r["expected_codes"]:
                print(
                    f"  {r['case_id']} {r['case_type']}: {r['decision']} {r['issue_codes']}, "
                    f"should be {r['expected_decision']} {r['expected_codes']} "
                    f"{r['reasons']} {r['forced_reason'] or ''}"
                )


if __name__ == "__main__":
    main()

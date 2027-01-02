"""Run the agent on dev invoices, score it, and measure what it used.

python -m evaluation.run_agent --run pilot-1 --cases dev-07 dev-08 dev-04
python -m evaluation.run_agent --run pilot-1 --cases dev-07 --score-only   make no requests

It uses the saved extraction results. Each finished run is saved at once, with all its steps, and
is not repeated. An invoice that was cut off halfway starts again from the beginning.
"""

import argparse
import json
from decimal import Decimal
from math import ceil
from pathlib import Path

from evaluation.run_extraction import load_result, write_json
from evaluation.run_pipeline import EXTRACTION_RUN, score
from generator.files import load_answers
from invoice_agent.agent import MISSING_CHECKS, ORDER_CHECKS, PROMPT_ID, SUBMIT, Agent
from invoice_agent.config import ROOT, LLMSettings, load_llm_settings
from invoice_agent.db import connect, connect_readonly
from invoice_agent.llm import LLM
from invoice_agent.models import Invoice
from invoice_agent.quota import DailyLimitReached
from invoice_agent.retrieval import load_passages
from invoice_agent.run_log import RunLog, read_run

FOLDER = ROOT / "results" / "dev" / "agent"
DEV_CASES = 30


def result_path(run: str, model: str, case_id: str) -> Path:
    return FOLDER / run / model.split("/")[-1] / f"{case_id}.json"


def run_settings(settings: LLMSettings, model: str) -> dict:
    return {
        "provider": settings.provider,
        "model": model,
        "reasoning_effort": settings.reasoning_effort,
        "prompt_id": PROMPT_ID,
        "extraction_model": settings.extraction_model,
        "extraction_run": EXTRACTION_RUN,
    }


def run_case(llm: LLM, run: str, model: str, case_id: str) -> None:
    path = result_path(run, model, case_id)
    settings = run_settings(llm.settings, model)
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8"))["settings"] != settings:
            raise SystemExit(f"{run} used another prompt or setting. Choose a new run name.")
        return
    facts = load_result(EXTRACTION_RUN, llm.settings.extraction_model, case_id)["invoice"]
    with connect_readonly() as conn, connect() as writer:
        log = RunLog(writer, run, case_id, settings)
        Agent(llm, model, conn, Invoice.model_validate(facts), log).run()
        write_json(path, read_run(writer, log.run_id))
    print(f"  {case_id} saved as run {log.run_id}", flush=True)


def usage(run: dict, settings: LLMSettings) -> dict:
    """What one run used. The limits do not count cached tokens, but the price does."""
    steps = [s for s in run["steps"] if s["kind"] == "model"]
    sums = {k: sum(s[k] for s in steps) for k in ("input_tokens", "cached_tokens", "output_tokens")}
    price = settings.prices[run["settings"]["model"]]
    new_tokens = sums["input_tokens"] - sums["cached_tokens"]
    dollars = (
        new_tokens * price.input
        + sums["cached_tokens"] * price.cached
        + sums["output_tokens"] * price.output
    ) / 1_000_000
    return {
        "requests": len(steps),
        "tool_calls": sum(s["kind"] == "tool" for s in run["steps"]),
        **sums,
        "counted_tokens": new_tokens + sums["output_tokens"],
        "model_seconds": round(sum(s["seconds"] for s in steps), 1),
        "paid_plan_dollars": round(dollars, 6),
    }


def estimate(rows: list[dict], settings: LLMSettings) -> dict:
    """What all dev invoices would need if they were like these ones."""
    limits = settings.limits
    share = DEV_CASES / len(rows)
    total = {key: sum(row[key] for row in rows) * share for key in rows[0]}
    by_requests = total["requests"] / (limits.requests_per_day * limits.stop_at)
    by_tokens = total["counted_tokens"] / (limits.tokens_per_day * limits.stop_at)
    return {
        "invoices": DEV_CASES,
        "requests": round(total["requests"]),
        "counted_tokens": round(total["counted_tokens"]),
        "days_by_requests": round(by_requests, 1),
        "days_by_tokens": round(by_tokens, 1),
        "days": ceil(max(by_requests, by_tokens)),
        "paid_plan_dollars": round(total["paid_plan_dollars"], 3),
    }


def outputs(run: dict, *tools: str) -> list[dict]:
    """What these tools returned in this run, in order. Failed calls are left out."""
    return [s["output"] for s in run["steps"] if s["tool"] in tools and not s["error"]]


def differences(run: dict) -> list[str]:
    """What differed on the invoice, according to the last order compared and the sums.

    An order has no freight of its own, so any freight is a difference.
    """
    compared = (outputs(run, "compare_invoice_to_po") or [{"lines": [], "freight": 0}])[-1]
    sums = (outputs(run, "check_totals") or [{"checks": []}])[-1]
    found = {
        "price": any(Decimal(line["price_increase_percent"]) for line in compared["lines"]),
        "freight": bool(Decimal(compared["freight"])),
        "total": any(Decimal(check["difference"]) for check in sums["checks"]),
    }
    return [name for name, differs in found.items() if differs]


def review(run: dict, answer: dict) -> dict:
    """Things about one run that the decision alone does not show."""
    owners = {p.policy_id: p.vendor_id for p in load_passages() if p.vendor_id}
    orders = outputs(run, *ORDER_CHECKS)
    vendor_id = orders[-1]["vendor_id"] if orders else answer["vendor_id"]
    refused = [
        s["output"]["missing"]
        for s in run["steps"]
        if s["tool"] == SUBMIT and (s["output"] or {}).get("refused") == MISSING_CHECKS
    ]
    approved_without_policy = run["decision"] == "APPROVE" and not run["policy_ids"]
    return {
        "approvals_refused_for_missing_checks": refused,
        "approved_differences_without_a_policy": differences(run)
        if approved_without_policy
        else [],
        "cited_contracts_of_another_vendor": [
            p for p in run["policy_ids"] if owners.get(p, vendor_id) != vendor_id
        ],
    }


def policy_score(cases: list[dict]) -> dict:
    """Cited policies against expected ones. A forced HOLD cites none, so it misses them all."""
    pairs = [(set(c["policy_ids"]), set(c["expected_policies"])) for c in cases]
    hits = sum(len(cited & expected) for cited, expected in pairs)
    needed = [(cited, expected) for cited, expected in pairs if expected]
    return {
        "precision": [hits, sum(len(cited) for cited, _ in pairs)],
        "recall": [hits, sum(len(expected) for _, expected in pairs)],
        "every_expected_policy_cited": [sum(c >= e for c, e in needed), len(needed)],
        "exactly_the_expected_policies": [sum(c == e for c, e in pairs), len(pairs)],
    }


def reports(cases: list[dict]) -> dict:
    """The cases that need a look, by case ID."""

    def those_with(key: str) -> dict:
        return {c["case_id"]: c[key] for c in cases if c[key]}

    refused = those_with("approvals_refused_for_missing_checks")
    return {
        "approvals_refused_for_missing_checks": {
            "times": sum(map(len, refused.values())),
            "runs": [len(refused), len(cases)],
            "cases": refused,
        },
        "approved_differences_without_a_policy": those_with(
            "approved_differences_without_a_policy"
        ),
        "cited_contracts_of_another_vendor": those_with("cited_contracts_of_another_vendor"),
    }


def main() -> None:
    settings = load_llm_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, help="name of the run, such as pilot-1")
    parser.add_argument("--cases", nargs="+", help="only these dev cases, such as dev-07")
    parser.add_argument("--model", default=settings.agent_candidates[0])
    parser.add_argument("--score-only", action="store_true", help="make no requests")
    args = parser.parse_args()

    answers = {row["case_id"]: row for row in load_answers("dev")}
    case_ids = args.cases or list(answers)
    if set(case_ids) - set(answers):
        raise SystemExit(f"Not dev cases: {', '.join(sorted(set(case_ids) - set(answers)))}")
    if not args.score_only:
        llm = LLM()
        for case_id in case_ids:
            try:
                run_case(llm, args.run, args.model, case_id)
            except DailyLimitReached as error:
                raise SystemExit(str(error)) from error

    cases, used = [], {}
    for case_id in case_ids:
        path = result_path(args.run, args.model, case_id)
        run, answer = json.loads(path.read_text(encoding="utf-8")), answers[case_id]
        used[case_id] = usage(run, settings)
        cases.append(
            {
                "case_id": case_id,
                "case_type": answer["case_type"],
                "needs_vendor_policy": answer["needs_vendor_policy"],
                "decision": run["decision"],
                "expected_decision": answer["decision"],
                "issue_codes": run["issue_codes"],
                "expected_codes": answer["issue_codes"],
                "policy_ids": run["policy_ids"],
                "expected_policies": answer["policy_ids"],
                "forced_reason": run["forced_reason"],
            }
            | review(run, answer)
        )
    summary = {
        "score": score(cases),
        "policies": policy_score(cases),
        "reports": reports(cases),
        "usage": used,
        "estimate_for_all_dev_invoices": estimate(list(used.values()), settings),
        "cases": cases,
    }
    folder = result_path(args.run, args.model, "x").parent
    write_json(folder / "summary.json", summary)
    for case in cases:
        print(json.dumps(case))
    print("policies:", summary["policies"])
    print("reports:", summary["reports"])
    for case_id, row in used.items():
        print(case_id, row)
    print("estimate:", summary["estimate_for_all_dev_invoices"])


if __name__ == "__main__":
    main()

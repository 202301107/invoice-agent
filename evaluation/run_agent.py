"""Run the agent or the one-prompt system on dev invoices, score it, and measure what it used.

python -m evaluation.run_agent --run pilot-1 --cases dev-07 dev-08 dev-04
python -m evaluation.run_agent --run pilot-1 --cases dev-07 --score-only   make no requests
python -m evaluation.run_agent --system one_prompt --run b-pilot-1

It uses the saved extraction results. Each finished run is saved at once, with all its steps, and
is not repeated. An invoice that was cut off halfway starts again from the beginning.
"""

import argparse
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from evaluation.run_extraction import check_provider, load_result, write_json
from evaluation.run_pipeline import EXTRACTION_RUN, score
from generator.files import load_answers
from invoice_agent.agent import (
    MISSING_CHECKS,
    ORDER_CHECKS,
    PROMPT_ID,
    RULES_VERSION,
    SUBMIT,
    Agent,
)
from invoice_agent.config import ROOT, LLMSettings, load_llm_settings
from invoice_agent.db import connect, connect_readonly
from invoice_agent.llm import LLM
from invoice_agent.models import Invoice
from invoice_agent.one_prompt import LOOKUP_VERSION, PROMPT_TEXT, OnePrompt
from invoice_agent.one_prompt import PROMPT_ID as ONE_PROMPT_ID
from invoice_agent.quota import StopRun
from invoice_agent.retrieval import load_passages
from invoice_agent.run_log import RunLog, read_run

FOLDER = ROOT / "results" / "dev"
SYSTEMS = {"agent": Agent, "one_prompt": OnePrompt}
DEV_CASES = 30


def result_path(run: str, model: str, case_id: str, system: str = "agent") -> Path:
    return FOLDER / system / run / model.split("/")[-1] / f"{case_id}.json"


def run_settings(settings: LLMSettings, model: str, system: str = "agent") -> dict:
    one_prompt = {
        "system": "one_prompt",
        "prompt_id": ONE_PROMPT_ID,
        "lookup_version": LOOKUP_VERSION,
    }
    return {
        "provider": settings.provider,
        "model": model,
        "reasoning_effort": settings.models[model].reasoning_effort,
        "prompt_id": PROMPT_ID,
        "rules_version": RULES_VERSION,
        "extraction_model": settings.extraction_model,
        "extraction_run": EXTRACTION_RUN,
    } | (one_prompt if system == "one_prompt" else {})


def check_settings(folder: Path, settings: dict) -> None:
    """Every invoice of a run must use the same prompt, rules and settings, not only this one."""
    for path in folder.glob("dev-*.json"):
        if json.loads(path.read_text(encoding="utf-8"))["settings"] != settings:
            raise SystemExit(
                f"{path.stem} in this run used another prompt, rule or setting. "
                "Choose a new run name."
            )


def run_case(llm: LLM, run: str, model: str, case_id: str, system: str = "agent") -> None:
    path = result_path(run, model, case_id, system)
    settings = run_settings(llm.settings, model, system)
    check_settings(path.parent, settings)
    if path.exists():
        return
    facts = load_result(EXTRACTION_RUN, llm.settings.extraction_model, case_id)["invoice"]
    with connect_readonly() as conn, connect() as writer:
        log = RunLog(writer, run, case_id, settings)
        SYSTEMS[system](llm, model, conn, Invoice.model_validate(facts), log).run()
        write_json(path, read_run(writer, log.run_id))
    print(f"  {case_id} saved as run {log.run_id}", flush=True)


def usage(run: dict) -> dict:
    """What one run used. Its cost was saved with each request."""
    steps = [s for s in run["steps"] if s["kind"] == "model"]
    sums = {k: sum(s[k] for s in steps) for k in ("input_tokens", "cached_tokens", "output_tokens")}
    started, finished = (datetime.fromisoformat(run[k]) for k in ("started_at", "finished_at"))
    return {
        "requests": len(steps),
        "tool_calls": sum(s["kind"] == "tool" for s in run["steps"]),
        **sums,
        "model_seconds": round(sum(s["seconds"] for s in steps), 1),
        "total_seconds": round((finished - started).total_seconds(), 1),  # waiting included
        "dollars": round(sum(s["output"]["dollars"] for s in steps), 6),
    }


def estimate(rows: list[dict], settings: LLMSettings) -> dict:
    """What all dev invoices would need with one model if they were like these ones.

    The limits set the shortest possible time. Cached tokens count towards them.
    """
    limits = settings.limits
    share = DEV_CASES / len(rows)
    total = {key: sum(row[key] for row in rows) * share for key in rows[0]}
    tokens = total["input_tokens"] + total["output_tokens"]
    return {
        "invoices": DEV_CASES,
        "requests": round(total["requests"]),
        "tokens": round(tokens),
        "minutes_by_requests": round(total["requests"] / limits.requests_per_minute, 1),
        "minutes_by_tokens": round(tokens / limits.tokens_per_minute, 1),
        "minutes_like_these_runs": round(total["total_seconds"] / 60, 1),
        "dollars": round(total["dollars"], 3),
    }


def outputs(run: dict, *tools: str) -> list[dict]:
    """What these tools returned in this run, in order. Failed calls are left out."""
    return [s["output"] for s in run["steps"] if s["tool"] in tools and not s["error"]]


def differences(run: dict) -> list[str]:
    """What differed on the invoice, according to the last order compared and the sums.

    An order has no freight of its own, so any freight is a difference. Runs before rules version 4
    saved the invoice's freight as "freight".
    """
    compared = (outputs(run, "compare_invoice_to_po") or [{"lines": [], "invoice_freight": 0}])[-1]
    freight = compared["invoice_freight"] if "invoice_freight" in compared else compared["freight"]
    sums = (outputs(run, "check_totals") or [{"checks": []}])[-1]
    found = {
        "price": any(Decimal(line["price_increase_percent"]) for line in compared["lines"]),
        "freight": bool(Decimal(freight)),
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


def case_row(run: dict, answer: dict) -> dict:
    """One run next to the right answer."""
    return {
        "case_id": answer["case_id"],
        "case_type": answer["case_type"],
        "needs_vendor_policy": answer["needs_vendor_policy"],
        "decision": run["decision"],
        "expected_decision": answer["decision"],
        "issue_codes": run["issue_codes"],
        "expected_codes": answer["issue_codes"],
        "policy_ids": run["policy_ids"],
        "expected_policies": answer["policy_ids"],
        "forced_reason": run["forced_reason"],
    } | review(run, answer)


def policy_score(cases: list[dict]) -> dict:
    """The main score: was every expected policy cited?

    The answer key lists only the main rule of each case. Others can matter too, so extra
    citations are listed and not counted as mistakes. A forced HOLD cites nothing.
    """
    needed = [c for c in cases if c["expected_policies"]]
    missed = {
        c["case_id"]: sorted(set(c["expected_policies"]) - set(c["policy_ids"])) for c in needed
    }
    extra = {
        c["case_id"]: sorted(set(c["policy_ids"]) - set(c["expected_policies"])) for c in cases
    }
    return {
        "every_expected_policy_cited": [sum(not m for m in missed.values()), len(needed)],
        "missed": {case_id: ids for case_id, ids in missed.items() if ids},
        "extra_citations": {
            "total": sum(map(len, extra.values())),
            "cases": {case_id: ids for case_id, ids in extra.items() if ids},
        },
    }


def special_cases(cases: list[dict]) -> dict:
    """The cases that the fixed pipeline cannot get right."""

    def right(rows: list[dict]) -> dict:
        decided = [r for r in rows if r["decision"] == r["expected_decision"]]
        coded = [r for r in decided if set(r["issue_codes"]) == set(r["expected_codes"])]
        return {
            "decisions_right": [len(decided), len(rows)],
            "decision_and_all_codes_right": [len(coded), len(rows)],
        }

    return {
        "need_a_vendor_contract": right([c for c in cases if c["needs_vendor_policy"]]),
        "embedded_instruction": right(
            [c for c in cases if "EMBEDDED_INSTRUCTION" in c["expected_codes"]]
        ),
    }


def totals(used: dict[str, dict]) -> dict:
    """Steps are model requests. The limit is on these, not on tool calls."""
    steps = {case_id: row["requests"] for case_id, row in used.items()}
    return {
        "average_steps": round(sum(steps.values()) / len(steps), 1),
        "highest_steps": max(steps.values()),
        "cases_with_the_highest": [c for c, n in steps.items() if n == max(steps.values())],
        **{
            key: round(sum(row[key] for row in used.values()), 6)
            for key in next(iter(used.values()))
        },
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


def cost_and_time(runs: dict[str, dict], settings: LLMSettings, file: Path) -> dict:
    """What these runs used, and an estimate for all dev invoices.

    Runs from an earlier provider keep what their summary says, because that provider's limits
    and prices are no longer in config.toml.
    """
    if any(run["settings"]["provider"] != settings.provider for run in runs.values()):
        saved = json.loads(file.read_text(encoding="utf-8"))
        keys = ("totals", "usage", "estimate_for_all_dev_invoices")
        return {key: saved[key] for key in keys if key in saved}
    used = {case_id: usage(run) for case_id, run in runs.items()}
    return {
        "totals": totals(used),
        "usage": used,
        "estimate_for_all_dev_invoices": estimate(list(used.values()), settings),
    }


def main() -> None:
    settings = load_llm_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, help="name of the run, such as pilot-1")
    parser.add_argument("--system", choices=SYSTEMS, default="agent")
    parser.add_argument("--cases", nargs="+", help="only these dev cases, such as dev-07")
    parser.add_argument("--model", default=settings.agent_model)
    parser.add_argument("--score-only", action="store_true", help="make no requests")
    args = parser.parse_args()

    answers = {row["case_id"]: row for row in load_answers("dev")}
    case_ids = args.cases or list(answers)
    if set(case_ids) - set(answers):
        raise SystemExit(f"Not dev cases: {', '.join(sorted(set(case_ids) - set(answers)))}")
    if not args.score_only:
        llm = LLM()
        folder = FOLDER / args.system / args.run
        check_provider(folder, settings.provider)
        if args.system == "one_prompt":  # so that every version of its prompt can be read later
            check_settings(
                result_path(args.run, args.model, "x", args.system).parent,
                run_settings(settings, args.model, args.system),
            )
            write_json(folder / "prompt.json", json.loads(PROMPT_TEXT))
        for case_id in case_ids:
            try:
                run_case(llm, args.run, args.model, case_id, args.system)
            except StopRun as error:
                raise SystemExit(str(error)) from error

    runs = {}
    for case_id in case_ids:
        path = result_path(args.run, args.model, case_id, args.system)
        runs[case_id] = json.loads(path.read_text(encoding="utf-8"))
    cases = [case_row(run, answers[case_id]) for case_id, run in runs.items()]
    file = result_path(args.run, args.model, "summary", args.system)
    summary = {
        "score": score(cases),
        "special_cases": special_cases(cases),
        "policies": policy_score(cases),
        "reports": reports(cases),
        **cost_and_time(runs, settings, file),
        "cases": cases,
    }
    write_json(file, summary)
    for case in cases:
        print(json.dumps(case))
    for key in ("score", "special_cases", "policies", "reports", "totals"):
        print(f"{key}: {summary.get(key)}")
    for case_id, row in summary["usage"].items():
        print(case_id, row)
    print("estimate:", summary["estimate_for_all_dev_invoices"])


if __name__ == "__main__":
    main()

"""Compare the three systems and "hold every invoice" from saved results. Makes no requests.

python -m evaluation.compare

It writes results/dev/comparison.json and the same as tables in results/dev/comparison.md.
"""

import json
import math
from pathlib import Path

from evaluation.consistency import FILE as CHOSEN
from evaluation.consistency import ROUNDS
from evaluation.run_agent import case_row, policy_score, result_path, special_cases, usage
from evaluation.run_extraction import write_json
from evaluation.run_pipeline import EXTRACTION_RUN, score
from generator.files import load_answers
from invoice_agent.config import ROOT, load_llm_settings

FOLDER = ROOT / "results" / "dev"
# The runs on all 30 dev invoices that are compared.
RUNS = {"one_prompt": "b-dev-1", "agent": "deepseek-dev-2"}
NAMES = {
    "pipeline": "A: fixed pipeline",
    "one_prompt": "B: one prompt",
    "agent": "C: agent",
    "always_hold": "Hold everything",
}


def interval(right: int, of: int) -> list[float]:
    """The 95% Wilson range of a share. It stays sensible when nearly all are right."""
    z = 1.96
    share, spread = right / of, z * z / of
    middle = share + spread / 2
    width = z * math.sqrt(share * (1 - share) / of + spread / (4 * of))
    return [round(max(0, x / (1 + spread)), 4) for x in (middle - width, middle + width)]


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def per_invoice(runs: list[dict]) -> dict:
    """What one invoice used on average, after the extraction.

    Time is that of the model and the tools. Waiting for the limit of requests a minute is left
    out, because it depends on the account and not on the system.
    """
    used = [usage(run) for run in runs]

    def average(values: list, digits: int) -> float:
        return round(sum(values) / len(values), digits)

    return {
        "model_requests": average([u["requests"] for u in used], 1),
        "tokens_in": average([u["input_tokens"] for u in used], 0),
        "of_these_cached": average([u["cached_tokens"] for u in used], 0),
        "tokens_out": average([u["output_tokens"] for u in used], 0),
        "seconds": average([sum(s["seconds"] for s in run["steps"]) for run in runs], 1),
        "dollars": average([u["dollars"] for u in used], 5),
    }


def results(cases: list[dict]) -> dict:
    scored = score(cases)
    right, of = scored["decisions_right"]
    without_contract = [case for case in cases if not case["needs_vendor_policy"]]
    return {
        "score": scored,
        "range_95": interval(right, of),
        "range_95_if_forced_holds_are_wrong": interval(
            *scored["decisions_right_if_forced_holds_are_wrong"]
        ),
        "without_contract_cases": score(without_contract),
        "special_cases": special_cases(cases),
    }


def outcome(case: dict) -> tuple[str, list[str]]:
    return case["decision"], sorted(case["issue_codes"])


def disagreements(one_prompt: list[dict], agent: list[dict]) -> list[dict]:
    """Invoices where the decision or the issue codes differ."""
    return [
        {
            "case_id": b["case_id"],
            "right": [b["expected_decision"], b["expected_codes"]],
            "one_prompt": list(outcome(b)),
            "agent": list(outcome(c)),
        }
        for b, c in zip(one_prompt, agent, strict=True)
        if outcome(b) != outcome(c)
    ]


def consistency(rounds: list[list[dict]]) -> dict:
    """How often three runs on the same invoice did not all give the same answer."""
    by_case = list(zip(*rounds, strict=True))

    def changed(key) -> list[str]:
        return [same[0]["case_id"] for same in by_case if len({key(case) for case in same}) > 1]

    return {
        "invoices": len(by_case),
        "decision_changed": changed(lambda case: case["decision"]),
        "issue_codes_changed": changed(lambda case: tuple(sorted(case["issue_codes"]))),
        "policies_changed": changed(lambda case: tuple(sorted(set(case["policy_ids"])))),
        "rounds": [
            {
                key: scored[key]
                for key in (
                    "decisions_right",
                    "decision_and_all_codes_right",
                    "bad_invoices_approved",
                    "good_invoices_held",
                    "forced_holds",
                )
            }
            for scored in map(score, rounds)
        ],
    }


def table(head: list[str], rows: list[list]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def of(pair: list[int]) -> str:
    return f"{pair[0]} of {pair[1]}"


def percent(ends: list[float]) -> str:
    return f"{ends[0]:.0%} to {ends[1]:.0%}"


def tables(report: dict) -> str:
    systems = report["systems"]

    def line(name: str, value) -> list[str]:
        return [name, *(value(system) for system in systems.values())]

    def policies(system: dict, show) -> str:
        return show(system["policies"]) if system["policies"] else "cites none"

    head = ["30 development invoices", *(NAMES[name] for name in systems)]
    main = [
        line("Right decisions", lambda s: of(s["score"]["decisions_right"])),
        line("95% range", lambda s: percent(s["range_95"])),
        line(
            "Right decision and every issue code right",
            lambda s: of(s["score"]["decision_and_all_codes_right"]),
        ),
        line("Bad invoices approved", lambda s: of(s["score"]["bad_invoices_approved"])),
        line("Good invoices held", lambda s: of(s["score"]["good_invoices_held"])),
        line("HOLDs forced by our code", lambda s: s["score"]["forced_holds"]),
        line(
            "Right decisions if forced HOLDs count as wrong",
            lambda s: of(s["score"]["decisions_right_if_forced_holds_are_wrong"]),
        ),
        line(
            "Right decisions without the 3 contract cases",
            lambda s: of(s["without_contract_cases"]["decisions_right"]),
        ),
        line(
            "Decision and codes right without them",
            lambda s: of(s["without_contract_cases"]["decision_and_all_codes_right"]),
        ),
        line(
            "Right decisions on the 3 contract cases",
            lambda s: of(s["special_cases"]["need_a_vendor_contract"]["decisions_right"]),
        ),
        line(
            "Every expected policy cited",
            lambda s: policies(s, lambda p: of(p["every_expected_policy_cited"])),
        ),
        line(
            "Extra policies cited",
            lambda s: policies(s, lambda p: p["extra_citations"]["total"]),
        ),
    ]
    codes = sorted({code for s in systems.values() for code in s["score"]["issue_codes"]})

    def found(system: dict, code: str) -> str:
        counts = system["score"]["issue_codes"][code]
        wrong = counts["precision"][1] - counts["precision"][0]
        return of(counts["recall"]) + (f", and {wrong} wrongly" if wrong else "")

    usage_rows = [
        line(name, lambda s, key=key, form=form: form.format(s["per_invoice"][key]))
        for name, key, form in (
            ("Model requests", "model_requests", "{:.1f}"),
            ("Tokens in", "tokens_in", "{:,.0f}"),
            ("Of these, cached by the provider", "of_these_cached", "{:,.0f}"),
            ("Tokens out", "tokens_out", "{:,.0f}"),
            ("Seconds, without waiting for rate limits", "seconds", "{:.1f}"),
            ("Cost", "dollars", "${:.5f}"),
        )
    ]
    parts = [
        "# Comparison on the development set",
        "These are development results, not the final score. "
        "Made by `python -m evaluation.compare` from saved results.",
        table(head, main),
        "## Each issue type: how many were reported",
        table(
            ["Issue code", *(NAMES[name] for name in systems)],
            [line(f"`{code}`", lambda s, code=code: found(s, code)) for code in codes],
        ),
        "## Average use for one invoice, after the extraction",
        table(["", *(NAMES[name] for name in systems)], usage_rows),
        "## Where B and the agent disagree on the decision or an issue code",
    ]
    rows = [
        [
            d["case_id"],
            *(
                f"{x[0]} {', '.join(x[1])}".strip()
                for x in (d["right"], d["one_prompt"], d["agent"])
            ),
        ]
        for d in report["b_and_agent_disagree"]
    ]
    parts.append(table(["Invoice", "Right", "B", "Agent"], rows) if rows else "Nowhere.")
    if report["consistency"]:
        repeated = report["consistency"]
        count = next(iter(repeated.values()))["invoices"]
        rows = [
            [name, *(show(system) for system in repeated.values())]
            for name, show in (
                ("Decision changed", lambda s: f"{len(s['decision_changed'])} of {count}"),
                ("Issue codes changed", lambda s: f"{len(s['issue_codes_changed'])} of {count}"),
                ("Cited policies changed", lambda s: f"{len(s['policies_changed'])} of {count}"),
                *(
                    (
                        f"Round {n + 1}: right decisions / with every code",
                        lambda s, n=n: " / ".join(
                            of(s["rounds"][n][key])
                            for key in ("decisions_right", "decision_and_all_codes_right")
                        ),
                    )
                    for n in range(len(ROUNDS))
                ),
            )
        ]
        parts += [
            f"## Three runs on the same {count} invoices",
            table(["", *(NAMES[name] for name in repeated)], rows),
        ]
    return "\n\n".join(parts) + "\n"


def main() -> None:
    settings = load_llm_settings()
    model = settings.agent_model
    answers = {row["case_id"]: row for row in load_answers("dev")}

    def runs_of(system: str, run: str, case_ids) -> list[dict]:
        return [read(result_path(run, model, case_id, system)) for case_id in case_ids]

    def rows(runs: list[dict]) -> list[dict]:
        return [case_row(run, answers[run["invoice_ref"]]) for run in runs]

    fixed = read(FOLDER / "pipeline" / f"extracted-{EXTRACTION_RUN}.json")["cases"]
    hold = [
        case | {"decision": "HOLD", "issue_codes": [], "forced_reason": None, "seconds": 0}
        for case in fixed
    ]
    runs = {system: runs_of(system, run, answers) for system, run in RUNS.items()}
    cases = {
        "pipeline": fixed,
        **{system: rows(saved) for system, saved in runs.items()},
        "always_hold": hold,
    }
    nothing = dict.fromkeys(
        ("model_requests", "tokens_in", "of_these_cached", "tokens_out", "dollars"), 0
    )
    report = {
        "runs": {"extraction": EXTRACTION_RUN, **RUNS, "model": model},
        "systems": {
            name: results(found)
            | {
                "policies": policy_score(found) if name in runs else None,
                "per_invoice": per_invoice(runs[name])
                if name in runs
                else nothing | {"seconds": round(sum(c["seconds"] for c in found) / len(found), 1)},
            }
            for name, found in cases.items()
        },
        "b_and_agent_disagree": disagreements(cases["one_prompt"], cases["agent"]),
        "consistency": {},
    }
    chosen = list(read(CHOSEN)["cases"])
    rounds = [result_path(run, model, c, s) for s in RUNS for run in ROUNDS for c in chosen]
    if all(path.exists() for path in rounds):
        report["consistency"] = {
            system: consistency([rows(runs_of(system, run, chosen)) for run in ROUNDS])
            for system in RUNS
        }
    else:
        print("The consistency rounds are not complete, so they are left out.\n")
    write_json(FOLDER / "comparison.json", report)
    text = tables(report)
    (FOLDER / "comparison.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()

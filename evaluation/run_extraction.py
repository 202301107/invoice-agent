"""Extract the dev invoices and compare the result with what is printed.

python -m evaluation.run_extraction --run run-2                  all 30
python -m evaluation.run_extraction --run run-2 --cases dev-07 --show   one, field by field
python -m evaluation.run_extraction --run run-3 --score-only --models openai/gpt-oss-120b
    score saved results again, also those of a model we no longer call
python -m evaluation.run_extraction --run run-3 --replay run-2 --models openai/gpt-oss-120b
    use the first replies saved in run-2, and ask the model only where a retry is needed

Every attempt is saved as soon as it arrives, and finished invoices are not asked for again, so a
run can stop and continue later. Use a new run name after changing the prompt.
"""

import argparse
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from generator.files import load_answers, pdf_path
from invoice_agent.config import ROOT, load_llm_settings
from invoice_agent.extract import PROMPT_ID, Attempt, extract_invoice
from invoice_agent.llm import LLM, Reply
from invoice_agent.models import Invoice, InvoiceLine
from invoice_agent.pdf_text import read_pdf
from invoice_agent.quota import StopRun

FOLDER = ROOT / "results" / "dev" / "extraction"
# Before run-1 the prompt was adjusted on these three only. Since then, all 30 have shaped it.
TRIAL_CASES = {"dev-02", "dev-11", "dev-27"}
PLAIN_HEADING = re.compile(r"^(Notes|Remarks):\s*")
LINE_FIELDS = list(InvoiceLine.model_fields)
FIELDS = [name for name in Invoice.model_fields if name != "lines"]
FIGURES = ["goods_value", "freight", "gst_rate", "gst_amount", "total"]


def result_path(run: str, model: str, case_id: str) -> Path:
    return FOLDER / run / model.split("/")[-1] / f"{case_id}.json"


def load_result(run: str, model: str, case_id: str) -> dict | None:
    path = result_path(run, model, case_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def check_provider(folder: Path, provider: str) -> None:
    """Models have the same name at two providers, so a run may hold results of only one."""
    for path in folder.rglob("*-*.json"):  # dev-01.json and so on, not summary.json
        record = json.loads(path.read_text(encoding="utf-8"))
        used = record.get("settings", record)["provider"]
        if used != provider:
            raise SystemExit(f"{folder.name} has results from {used}. Choose a new run name.")


class Replay:
    """Answers the first question with a saved reply. Anything after that goes to the model."""

    def __init__(self, llm: LLM, saved: dict) -> None:
        self.llm = llm
        self.first = saved["attempts"][0]

    def chat(self, model: str, messages: list[dict], schema: dict) -> Reply:
        if self.first is None:
            return self.llm.chat(model, messages, schema=schema)
        a, self.first = self.first, None
        tokens = a["input_tokens"], a["cached_tokens"], a["output_tokens"]
        return Reply(a["text"], [], *tokens, a["seconds"], dollars=0, cut_off=a["cut_off"])


def extract_case(llm: LLM, run: str, model: str, case_id: str, replay: str | None) -> None:
    """Extract one invoice, unless it is finished. A restart keeps the earlier attempts."""
    settings = {
        "provider": llm.settings.provider,
        "model": model,
        "reasoning_effort": llm.settings.models[model].reasoning_effort,
        "prompt_id": PROMPT_ID,
        "case_id": case_id,
        "invoice_text": read_pdf(pdf_path("dev", case_id)),
    }
    record = load_result(run, model, case_id)
    if record and {key: record.get(key) for key in settings} != settings:
        raise SystemExit(f"{run} used another prompt or setting. Choose a new run name.")
    if record and record["finished"]:
        return
    record = record or settings | {"finished": False, "attempts": []}
    start = 1 + max((a["start"] for a in record["attempts"]), default=0)

    source = llm
    if replay:
        saved = load_result(replay, model, case_id)
        if {key: saved[key] for key in settings} != settings:
            raise SystemExit(f"{replay} used another prompt or setting, so it cannot be replayed.")
        source = Replay(llm, saved)

    def save(attempt: Attempt) -> None:
        reply = attempt.reply
        replayed = replay is not None and not record["attempts"]
        record["attempts"].append(
            {
                "start": start,  # above 1 when the run stopped and this invoice began again
                "replayed_from": replay if replayed else None,
                "cut_off": reply.cut_off,
                "error": attempt.error,
                "text": reply.text,
                "input_tokens": reply.input_tokens,
                "cached_tokens": reply.cached_tokens,
                "output_tokens": reply.output_tokens,
                "seconds": round(reply.seconds, 2),
                "dollars": reply.dollars,  # 0 when replayed, because it was paid for before
            }
        )
        write_json(result_path(run, model, case_id), record)

    result = extract_invoice(source, model, record["invoice_text"], save)
    record["finished"] = True
    record["invoice"] = result.invoice.model_dump(mode="json") if result.invoice else None
    write_json(result_path(run, model, case_id), record)
    print(f"  {model}: {case_id} saved", flush=True)


def extract_cases(
    llm: LLM, run: str, model: str, case_ids: list[str], replay: str | None
) -> str | None:
    """Returns the reason if it had to stop."""
    for case_id in case_ids:
        try:
            extract_case(llm, run, model, case_id, replay)
        except StopRun as error:
            return str(error)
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


def score(run: str, model: str, answers: list[dict]) -> dict:
    """Counts of right values per field, plus what had to survive unchanged, case by case."""
    right, total = Counter(), Counter()
    survived = {}
    misses, failed, retried, rejected, cut_off, restarted = [], [], [], [], [], []
    for row in answers:
        result = load_result(run, model, row["case_id"])
        attempts = result["attempts"]
        if result["invoice"] is None:
            failed.append(row["case_id"])
        if len(attempts) > 1:
            retried.append(row["case_id"])
        if any(a["start"] > 1 for a in attempts):
            restarted.append(row["case_id"])
        rejected += [row["case_id"] for a in attempts if a.get("rejected_by_provider")]
        cut_off += [row["case_id"] for a in attempts if a.get("cut_off")]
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
    summary = {
        "values": [sum(right.values()), sum(total.values())],
        "fields": {name: [right[name], total[name]] for name in total},
        "survived_unchanged": survived,
        "invoices_all_right": len(answers) - len({miss[0] for miss in misses}),
        "failed": failed,
        "needed_more_than_one_attempt": retried,
        "restarted_after_the_run_stopped": restarted,
        "replies_rejected_by_the_provider": rejected,
        "misses": misses,
    }
    records = [load_result(run, model, row["case_id"]) for row in answers]
    if all("cut_off" in a for record in records for a in record["attempts"]):
        summary["replies_cut_off"] = cut_off  # not recorded with the earlier provider
    return summary


def usage(run: str, model: str, answers: list[dict]) -> dict:
    """Totals over every attempt. Dollars were not recorded on the earlier provider's free plan."""
    attempts = [a for row in answers for a in load_result(run, model, row["case_id"])["attempts"]]
    keys = ("input_tokens", "cached_tokens", "output_tokens", "seconds")
    sums = {key: sum(a[key] or 0 for a in attempts) for key in keys}
    result = {"attempts": len(attempts)} | sums | {"seconds": round(sums["seconds"], 1)}
    if all("dollars" in a for a in attempts):
        result["dollars"] = round(sum(a["dollars"] for a in attempts), 6)
    return result


def show(run: str, models: list[str], answers: list[dict]) -> None:
    for row in answers:
        for model in models:
            print(f"\n{row['case_id']} {model}")
            result = load_result(run, model, row["case_id"])
            for name, want, got in compare(row["invoice"], result["invoice"]):
                mark = "same" if want == got else f"DIFFERENT: {got}"
                print(f"  {name:<20} printed: {want}  |  {mark}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, help="name of the run, such as run-2")
    parser.add_argument("--cases", nargs="+", help="only these dev cases, such as dev-02")
    parser.add_argument("--models", nargs="+", default=[load_llm_settings().extraction_model])
    parser.add_argument("--replay", help="reuse the first replies of this run")
    parser.add_argument("--show", action="store_true", help="print every field side by side")
    parser.add_argument("--score-only", action="store_true", help="make no requests")
    args = parser.parse_args()

    answers = [r for r in load_answers("dev") if not args.cases or r["case_id"] in args.cases]
    case_ids = [row["case_id"] for row in answers]
    if args.cases and set(args.cases) - set(case_ids):
        raise SystemExit(f"Not dev cases: {', '.join(sorted(set(args.cases) - set(case_ids)))}")

    if not args.score_only:
        llm = LLM()
        check_provider(FOLDER / args.run, llm.settings.provider)
        # Each model has its own limits, so the models can run at the same time.
        with ThreadPoolExecutor() as pool:
            jobs = [
                pool.submit(extract_cases, llm, args.run, model, case_ids, args.replay)
                for model in args.models
            ]
        stops = [job.result() for job in jobs]
        if any(stops):
            raise SystemExit("\n".join(stop for stop in stops if stop))

    if args.show:
        show(args.run, args.models, answers)
    groups = {"all_cases": answers}
    if args.run == "run-1":
        untouched = [row for row in answers if row["case_id"] not in TRIAL_CASES]
        groups["cases_not_used_for_the_prompt"] = untouched
    summary = {}
    for model in args.models:
        summary[model] = {"usage": usage(args.run, model, answers)}
        print(f"\n{model}\n  usage: {summary[model]['usage']}")
        for group, rows in groups.items():
            summary[model][group] = score(args.run, model, rows)
            print(f"  {group}")
            for key, value in summary[model][group].items():
                print(f"    {key}: {value}")
    if not args.cases:  # only a full run is a result
        path = FOLDER / args.run / "summary.json"
        write_json(path, summary)
        print(f"\nSaved {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

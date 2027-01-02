"""Choose the 15 dev invoices that the agent and the one-prompt system each check three times.

python -m evaluation.consistency

The list is saved before any of these runs, and is never chosen again. It holds all contract cases,
all embedded instructions, one case of every other type, and random extras.
"""

import json
import random

from evaluation.run_extraction import write_json
from generator.files import load_answers
from invoice_agent.config import ROOT

FILE = ROOT / "results" / "dev" / "consistency" / "cases.json"
SEED = 2027
SIZE = 15
ROUNDS = ("consistency-1", "consistency-2", "consistency-3")


def choose(answers: list[dict]) -> list[str]:
    draw = random.Random(SEED)
    chosen = [
        row["case_id"]
        for row in answers
        if row["needs_vendor_policy"] or row["case_type"] == "embedded_instruction"
    ]
    types = {row["case_id"]: row["case_type"] for row in answers}
    for case_type in sorted(set(types.values()) - {types[case_id] for case_id in chosen}):
        chosen.append(draw.choice([c for c, kind in types.items() if kind == case_type]))
    chosen += draw.sample([c for c in types if c not in chosen], SIZE - len(chosen))
    return sorted(chosen)


def main() -> None:
    if FILE.exists():
        print("Already chosen:")
    else:
        answers = load_answers("dev")
        cases = choose(answers)
        types = {row["case_id"]: row["case_type"] for row in answers}
        write_json(FILE, {"seed": SEED, "cases": {case_id: types[case_id] for case_id in cases}})
    saved = json.loads(FILE.read_text(encoding="utf-8"))["cases"]
    for case_id, case_type in saved.items():
        print(case_id, case_type)


if __name__ == "__main__":
    main()

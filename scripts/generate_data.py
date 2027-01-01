"""Make the records, the invoices and the answers, then check every case.

Problems in the dev set are printed in full. For the test set, only counts are printed.
"""

from collections import Counter

from generator.cases import HARMLESS_NOTES
from generator.files import load_answers, load_records, make_files
from generator.freeze import HASH_FILE
from generator.verify import check_set

SEED = 20270101


def main() -> None:
    if HASH_FILE.exists():
        raise SystemExit("The test set is frozen, so nothing was generated.")
    for path, content in make_files(SEED).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    print("Records:", ", ".join(f"{len(rows)} {name}" for name, rows in load_records().items()))
    failed = False
    for split in ("dev", "test"):
        problems = check_set(split, HARMLESS_NOTES)
        failed = failed or bool(problems)
        answers = load_answers(split)
        bad = {case_id for case_id, _ in problems if case_id != split}
        print(f"\n{split}: {len(answers) - len(bad)} cases pass, {len(bad)} fail")
        print("  pattern checks:", "FAIL" if any(c == split for c, _ in problems) else "pass")
        print("  decisions:", dict(Counter(row["decision"] for row in answers)))
        print("  types:", dict(sorted(Counter(row["case_type"] for row in answers).items())))
        print("  need a vendor policy:", sum(row["needs_vendor_policy"] for row in answers))
        if split == "dev":
            for case_id, problem in problems:
                print(f"  {case_id}: {problem}")
    if failed:
        raise SystemExit("\nSome checks failed.")


if __name__ == "__main__":
    main()

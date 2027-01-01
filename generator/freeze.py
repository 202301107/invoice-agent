"""Freezes the test set by saving one hash of everything that decides its answers.

python -m generator.freeze          save the hash, once
python -m generator.freeze --check  confirm that nothing has changed
"""

import hashlib
import sys
from pathlib import Path

from generator.files import DATA, ROOT

HASH_FILE = DATA / "test_set.sha256"


def frozen_files(root: Path = ROOT) -> list[Path]:
    """The test invoices and answers, plus the records and policies that the answers rely on."""
    folders = [root / "data" / "test", root / "data" / "seed", root / "policies"]
    return sorted(path for folder in folders for path in folder.rglob("*") if path.is_file())


def current_hash(root: Path = ROOT) -> str:
    total = hashlib.sha256()
    for path in frozen_files(root):
        total.update(path.relative_to(root).as_posix().encode() + b"\0")
        total.update(hashlib.sha256(path.read_bytes()).digest())
    return total.hexdigest()


def check_frozen(root: Path = ROOT, hash_file: Path = HASH_FILE) -> None:
    """Stop with an error unless the test set is frozen and unchanged."""
    if not hash_file.exists():
        raise RuntimeError("The test set is not frozen yet.")
    if hash_file.read_text(encoding="ascii").strip() != current_hash(root):
        raise RuntimeError("The test set, records or policies changed after the freeze.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check_frozen()
        print("The test set is frozen and unchanged.")
    elif HASH_FILE.exists():
        raise SystemExit("Already frozen. Use --check to confirm that nothing changed.")
    else:
        HASH_FILE.write_text(current_hash() + "\n", encoding="ascii", newline="\n")
        print(f"Frozen {len(frozen_files())} files. Hash saved in {HASH_FILE.relative_to(ROOT)}")

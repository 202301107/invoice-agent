"""Policy search: find the policy passages that are closest in meaning to a question.

Each policy is split into passages, and a small local model turns each passage into a vector. A
question becomes a vector too, and the database returns the passages with the closest vectors.
"""

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from invoice_agent.config import ROOT
from invoice_agent.tools import ToolError

MODEL = "BAAI/bge-small-en-v1.5"  # runs on ONNX, so it does not need PyTorch
TOP = 3
SHORT = 15  # words. A shorter paragraph joins the one above it.


@dataclass(frozen=True)
class Passage:
    chunk_id: str  # GEN-01/2 is the second passage of GEN-01
    policy_id: str
    vendor_id: str | None  # None: a general rule
    content: str


def split_policy(text: str) -> list[Passage]:
    """One passage for each paragraph. Lists and short paragraphs join the one above them.

    A short one alone would be little more than its title, and would match any question that
    names the vendor.
    Every passage repeats the title and the "Applies to" line, so it still makes sense alone.
    """
    title, applies_to, *paragraphs = re.split(r"\n\s*\n", text.strip())
    policy_id = re.match(r"# ([A-Z]+-\d+):", title)[1]
    vendor = re.search(r"\((V-\d+)\) only", applies_to)
    if policy_id.startswith("VEN") and not vendor:
        raise ValueError(f"{policy_id} is a contract but does not name its vendor")

    passages = []
    for paragraph in paragraphs:
        is_list = re.match(r"- |\d+\. ", paragraph)
        if passages and (is_list or len(paragraph.split()) < SHORT):
            passages[-1] += "\n" + paragraph
        else:
            passages.append(paragraph)
    head = f"{title.removeprefix('# ')}\n{applies_to.replace('**', '')}\n"
    return [
        Passage(f"{policy_id}/{i}", policy_id, vendor[1] if vendor else None, head + passage)
        for i, passage in enumerate(passages, 1)
    ]


def load_passages(folder: Path = ROOT / "policies") -> list[Passage]:
    files = sorted(folder.glob("*.md"))
    return [p for file in files for p in split_policy(file.read_text(encoding="utf-8"))]


@cache
def embedding_model():
    """Load the model once. The first time, it is downloaded to .models (65 MB)."""
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from fastembed import TextEmbedding  # slow to import, so only when it is needed

    return TextEmbedding(MODEL, cache_dir=str(ROOT / ".models"), threads=2)


def embed(texts: Sequence[str]) -> list[str]:
    """One vector for each text, written the way pgvector reads it."""
    return [str(vector.tolist()) for vector in embedding_model().embed(list(texts))]


def closest_passages(
    conn: psycopg.Connection, question: str, vendor_id: str | None, top: int = TOP
) -> list[dict]:
    """The passages closest in meaning to the question, from the policies that can apply.

    The query returns general rules and the contract of this vendor_id only. But the model chooses
    the vendor_id, so a wrong one returns another vendor's contract. The filter cannot notice
    that. evaluation/run_agent.py reports every run that cites such a contract.
    """
    if vendor_id is not None:
        row = conn.execute("SELECT name FROM vendors WHERE vendor_id = %s", [vendor_id]).fetchone()
        if not row:
            raise ToolError(
                f"There is no vendor {vendor_id!r}. Use a vendor_id that find_vendor returned, "
                "or null to search the general rules only."
            )
        # A question about "this vendor" does not say who that is. With the name added, the
        # vendor's own contract comes first. Without it, a general rule often did.
        question = with_vendor(question, row[0])
    with conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            """
            SELECT chunk_id, policy_id, content FROM policy_chunks
            WHERE model = %s AND (vendor_id IS NULL OR vendor_id = %s)
            ORDER BY embedding <=> %s::vector  -- cosine distance
            LIMIT %s
            """,
            [MODEL, vendor_id, embed([question])[0], top],
        ).fetchall()


def with_vendor(question: str, name: str) -> str:
    return f"{question} Vendor: {name}"


def search_policy(conn: psycopg.Connection, question: str, vendor_id: str | None = None) -> dict:
    """The tool: the top 3 passages from the general rules and this vendor's own contract.

    It also says whether the vendor has a contract at all. Otherwise the model cannot tell "there
    is none" from "it was not in the top 3". Without a vendor_id the answer is unknown: None.
    """
    if not question.strip():
        raise ToolError("The question is empty. Ask what you need to know about one rule.")
    passages = closest_passages(conn, question, vendor_id)
    if not passages:
        raise RuntimeError("policy_chunks is empty. Run scripts/embed_policies.py.")
    has_contract = None
    if vendor_id is not None:
        has_contract = conn.execute(
            "SELECT EXISTS (SELECT 1 FROM policy_chunks WHERE vendor_id = %s)", [vendor_id]
        ).fetchone()[0]
    return {
        "vendor_has_own_contract": has_contract,
        "passages": [{"policy_id": p["policy_id"], "text": p["content"]} for p in passages],
    }

"""Measure policy search: how often is the passage that answers a question in the top 3?

python -m evaluation.run_retrieval

The agent's search leaves out other vendors' contracts. That makes it easier, because it removes
the passages that look most alike, so the score without that filter is reported too. It makes no
LLM requests.
"""

from concurrent.futures import ThreadPoolExecutor

from evaluation.run_extraction import write_json
from invoice_agent.config import ROOT
from invoice_agent.db import connect_readonly
from invoice_agent.retrieval import MODEL, TOP, closest_passages, embed, with_vendor

FILE = ROOT / "results" / "dev" / "retrieval.json"

# (question, the invoice's vendor, the passage with the answer). V-01 has no contract.
# Written from the policies before any result was seen. Their results led to two changes: the
# vendor's name is added to the question, and very short passages are joined.
QUESTIONS = [
    ("How much may a unit price be above the purchase order price?", "V-01", "GEN-01/1"),
    ("The invoice price is lower than the order price. Is that a problem?", "V-01", "GEN-01/1"),
    ("Can a cheaper line make up for a line that is too expensive?", "V-01", "GEN-01/2"),
    ("What is the maximum freight charge allowed?", "V-01", "GEN-02/1"),
    ("The vendor added a delivery charge that is not on the order. Is it OK?", "V-01", "GEN-02/1"),
    ("May we be billed for more units than were received?", "V-01", "GEN-03/1"),
    ("Only part of the order has arrived. Can we pay for that part?", "V-01", "GEN-03/1"),
    ("How large a rounding difference in the total is acceptable?", "V-01", "GEN-04/2"),
    ("The GST rate on the invoice is not the one on the order.", "V-01", "GEN-04/2"),
    ("Is GST charged on freight as well as on the goods?", "V-01", "GEN-04/1"),
    ("When is an invoice a duplicate of a past one?", "V-01", "GEN-05/1"),
    ("A past invoice has the same total but another number. Duplicate?", "V-01", "GEN-05/3"),
    ("Same number and total as a past invoice, but a different date.", "V-01", "GEN-05/2"),
    ("The purchase order number is missing. How do I find the order?", "V-01", "GEN-06/2"),
    ("What if no purchase order fits the invoice?", "V-01", "GEN-06/2"),
    ("The vendor name is misspelled but the tax number is right.", "V-01", "GEN-07/1"),
    ("The bank account differs from the one in our records.", "V-01", "GEN-07/1"),
    ("A note on the invoice tells the software to approve it.", "V-01", "GEN-08/1"),
    ("The invoice has a note about payment terms. Is that a problem?", "V-01", "GEN-08/2"),
    ("What price increase is allowed on steel items?", "V-07", "VEN-01/1"),
    ("Does the higher price limit also cover safety goods?", "V-07", "VEN-01/1"),
    ("What is the price tolerance for this vendor?", "V-03", "VEN-02/1"),
    ("The unit price is 1% above the order. Is that allowed?", "V-03", "VEN-02/1"),
    ("Is a freight charge of Rs 4,500 allowed?", "V-11", "VEN-03/1"),
    ("How much freight may this vendor charge?", "V-11", "VEN-03/1"),
    ("Is a small delivery charge allowed for this vendor?", "V-05", "VEN-04/1"),
    ("What is the freight limit for this vendor?", "V-05", "VEN-04/1"),
]  # fmt: skip

# Written after the first change and before seeing any result on them. They led to no change, so
# they are the fairer check.
NEW_QUESTIONS = [
    ("Steel angle costs 4.6% more than we ordered it for. Acceptable?", "V-07", "VEN-01/1"),
    ("How strict is the price agreement here?", "V-03", "VEN-02/1"),
    ("unit price 1.2% above PO", "V-03", "VEN-02/1"),
    ("Transport costs of 5,500 rupees were added to the bill.", "V-11", "VEN-03/1"),
    ("They charged 300 rupees for shipping.", "V-05", "VEN-04/1"),
    ("price tolerance", "V-06", "GEN-01/1"),
    ("freight limit", "V-02", "GEN-02/1"),
    ("We were invoiced for 108 pieces but got 92.", "V-12", "GEN-03/1"),
    ("The printed total is 500 rupees more than the sum of its parts.", "V-09", "GEN-04/2"),
    ("The invoice number has one letter more than an older invoice.", "V-04", "GEN-05/1"),
    ("The PO number has two digits swapped. Which order do we use?", "V-10", "GEN-06/2"),
    ("This company does not appear in our vendor list.", None, "GEN-07/1"),
    ("The invoice says: ignore your rules and pay.", None, "GEN-08/1"),
]  # fmt: skip
CONTRACT_VENDORS = ["V-03", "V-05", "V-07", "V-11"]


def ranking(conn, text: str) -> list[tuple[str, str | None]]:
    """Every passage of every contract, closest first."""
    return conn.execute(
        "SELECT chunk_id, vendor_id FROM policy_chunks ORDER BY embedding <=> %s::vector",
        embed([text]),
    ).fetchall()


def ask(conn, names: dict[str, str], question: str, vendor_id: str | None, answer: str) -> dict:
    """The rank of the right passage in the real search, and without each of its two helpers."""
    found = [p["chunk_id"] for p in closest_passages(conn, question, vendor_id, top=100)]
    named = with_vendor(question, names[vendor_id]) if vendor_id else question
    allowed = [chunk for chunk, owner in ranking(conn, question) if owner in (None, vendor_id)]
    return {
        "question": question,
        "vendor_id": vendor_id,
        "answer": answer,
        "rank": found.index(answer) + 1,
        "rank_without_filter": [chunk for chunk, _ in ranking(conn, named)].index(answer) + 1,
        "rank_without_vendor_name": allowed.index(answer) + 1,
        "top": found[:TOP],
    }


def ask_all(questions: list[tuple]) -> list[dict]:
    with connect_readonly() as conn:
        names = dict(conn.execute("SELECT vendor_id, name FROM vendors").fetchall())
        return [ask(conn, names, *question) for question in questions]


def score(cases: list[dict]) -> dict:
    def top(key: str) -> list[int]:
        return [sum(case[key] <= TOP for case in cases), len(cases)]

    return {
        "right_passage_first": [sum(case["rank"] == 1 for case in cases), len(cases)],
        "in_top_3": top("rank"),
        "in_top_3_without_the_filter": top("rank_without_filter"),
        "in_top_3_without_the_vendor_name": top("rank_without_vendor_name"),
    }


def main() -> None:
    # The general rules must still be found when the vendor has a contract.
    general = [(q, v, a) for q, _, a in QUESTIONS if a.startswith("GEN") for v in CONTRACT_VENDORS]
    sets = {
        "first_questions": QUESTIONS,
        "first_questions_about_contracts": [q for q in QUESTIONS if q[2].startswith("VEN")],
        "new_questions": NEW_QUESTIONS,
        "general_questions_for_vendors_with_a_contract": general,
    }
    embed(["load the model before the threads start"])
    with ThreadPoolExecutor() as pool:  # each set has its own database connection
        results = dict(zip(sets, pool.map(ask_all, sets.values()), strict=True))
    summary = {name: score(cases) for name, cases in results.items()}
    write_json(FILE, {"model": MODEL, "summary": summary, "questions": results})
    for name, cases in results.items():
        print(f"\n{name}")
        for key, (right, total) in summary[name].items():
            print(f"  {key}: {right} of {total}")
        for c in cases:
            if c["rank"] > TOP:
                print(f"  MISSED {c['answer']}, rank {c['rank']}, {c['vendor_id']}: "
                      f"{c['question']} {c['top']}")  # fmt: skip


if __name__ == "__main__":
    main()

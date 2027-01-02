"""Split the policies into passages, embed them and store them. Run again after changing one."""

from invoice_agent.db import connect
from invoice_agent.retrieval import MODEL, embed, load_passages


def main() -> None:
    passages = load_passages()
    vectors = embed([p.content for p in passages])
    with connect() as conn, conn.cursor() as cursor:  # one transaction: all of it, or nothing
        cursor.execute("DELETE FROM policy_chunks")
        cursor.executemany(
            "INSERT INTO policy_chunks VALUES (%s, %s, %s, %s, %s, %s)",
            [
                (p.chunk_id, p.policy_id, p.vendor_id, p.content, MODEL, vector)
                for p, vector in zip(passages, vectors, strict=True)
            ],
        )
    print(f"Stored {len(passages)} passages from {len({p.policy_id for p in passages})} policies.")


if __name__ == "__main__":
    main()

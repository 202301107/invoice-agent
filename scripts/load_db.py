"""Create the five tables and fill them from data/seed. Replaces those five tables only.

Replacing a table removes the permissions on it, so the read-only login gets them again.
"""

from psycopg import sql

from generator.files import ROOT, load_records
from invoice_agent.db import connect

# Parents first, because the other tables refer to them.
TABLES = ["vendors", "purchase_orders", "po_lines", "goods_receipts", "past_invoices"]


def main() -> None:
    records = load_records()
    with connect() as conn:  # one transaction: all of it is saved, or none of it
        conn.execute((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
        for table in TABLES:
            rows = records[table]
            columns = list(rows[0])
            insert = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                sql.Identifier(table),
                sql.SQL(", ").join(map(sql.Identifier, columns)),
                sql.SQL(", ").join(map(sql.Placeholder, columns)),
            )
            with conn.cursor() as cursor:
                cursor.executemany(insert, rows)
                cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
                print(f"{table}: {cursor.fetchone()[0]} rows")

        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'invoice_reader'").fetchone():
            conn.execute((ROOT / "db" / "readonly_role.sql").read_text(encoding="utf-8"))
            print("The read-only login can read these tables.")
        else:
            print("There is no read-only login yet. Run scripts/create_readonly_role.py.")


if __name__ == "__main__":
    main()

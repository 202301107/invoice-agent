"""Check that the database connects and that pgvector can be installed."""

from invoice_agent.db import connect

with connect() as conn:
    server = conn.execute("SHOW server_version").fetchone()[0]
    vector = conn.execute(
        "SELECT default_version FROM pg_available_extensions WHERE name = 'vector'"
    ).fetchone()

print(f"Connected to PostgreSQL {server}")
if vector is None:
    raise SystemExit("pgvector is NOT available on this server")
print(f"pgvector {vector[0]} is available")

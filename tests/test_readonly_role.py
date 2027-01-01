"""The agent's database login can read the company tables and can do nothing else."""

import os

import psycopg
import pytest
from dotenv import load_dotenv

from invoice_agent.config import ROOT
from invoice_agent.db import connect_readonly
from scripts.create_readonly_role import add_to_env

TABLES = ["vendors", "purchase_orders", "po_lines", "goods_receipts", "past_invoices"]


@pytest.fixture(scope="module")
def connection():
    load_dotenv(ROOT / ".env")
    if not os.environ.get("AGENT_DATABASE_URL"):
        pytest.skip("needs the database: AGENT_DATABASE_URL is not set")
    try:
        connection = connect_readonly()
    except psycopg.OperationalError:
        pytest.skip("needs the database: could not connect with AGENT_DATABASE_URL")
    yield connection
    connection.close()


@pytest.fixture
def conn(connection):
    yield connection
    connection.rollback()  # nothing a test does is ever saved


def test_can_read_every_company_table(conn):
    for table in TABLES:
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0


def test_every_session_starts_read_only(conn):
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute("DELETE FROM past_invoices")


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO past_invoices VALUES ('V-01', 'X', '2026-01-01', 'PO-0000', 1)",
        "UPDATE vendors SET bank_account = 'changed'",
        "DELETE FROM past_invoices",
        "TRUNCATE past_invoices",
        "DROP TABLE past_invoices",
        "ALTER TABLE vendors ADD COLUMN extra text",
        "CREATE TABLE new_table (x int)",
        "CREATE ROLE another_login",
    ],
)
def test_cannot_change_anything_even_after_switching_read_only_off(conn, statement):
    """Switching the setting off works, so this shows that the permissions stop the change."""
    conn.execute("SET TRANSACTION READ WRITE")
    assert conn.execute("SHOW transaction_read_only").fetchone()[0] == "off"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement)


def test_cannot_give_itself_permission(conn):
    """PostgreSQL answers this with a warning, not an error, so check that nothing was granted."""
    conn.execute("SET TRANSACTION READ WRITE")
    conn.execute("GRANT INSERT ON vendors TO invoice_reader")
    assert not conn.execute("SELECT has_table_privilege('vendors', 'INSERT')").fetchone()[0]


def test_cannot_become_the_owner(conn):
    owner = conn.execute("SELECT tableowner FROM pg_tables WHERE tablename = 'vendors'").fetchone()[
        0
    ]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(psycopg.sql.SQL("SET ROLE {}").format(psycopg.sql.Identifier(owner)))


def test_has_no_write_permission_on_any_table(conn):
    """Covers tables that are added later, too."""
    rows = conn.execute(
        """
        SELECT tablename FROM pg_tables
        WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
          AND has_table_privilege(
              format('%I.%I', schemaname, tablename), 'INSERT, UPDATE, DELETE, TRUNCATE')
        """
    ).fetchall()
    assert rows == []


def test_env_file_keeps_its_other_lines():
    added = "AGENT_DATABASE_URL=new\n"
    assert add_to_env("KEY=a", "new") == "KEY=a\n" + added
    assert add_to_env("KEY=a\nAGENT_DATABASE_URL=\nB=c\n", "new") == "KEY=a\n" + added + "B=c\n"

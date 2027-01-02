"""The database connection for tests. Without a database, the tests that need it are skipped."""

import os

import psycopg
import pytest
from dotenv import load_dotenv

from invoice_agent.config import ROOT
from invoice_agent.db import connect_readonly


@pytest.fixture(scope="session")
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

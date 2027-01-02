"""The database connection for tests. Without a database, the tests that need it are skipped."""

import os

import psycopg
import pytest
from dotenv import load_dotenv

from invoice_agent.config import ROOT
from invoice_agent.db import connect, connect_readonly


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


class Unsaved:
    """A connection that can write, but whose commits do nothing, so a test leaves no trace."""

    def __init__(self, connection):
        self.connection = connection

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def commit(self):
        pass


@pytest.fixture
def writer():
    load_dotenv(ROOT / ".env")
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("needs the database: DATABASE_URL is not set")
    try:
        connection = connect()
    except psycopg.OperationalError:
        pytest.skip("needs the database: could not connect with DATABASE_URL")
    yield Unsaved(connection)
    connection.rollback()
    connection.close()

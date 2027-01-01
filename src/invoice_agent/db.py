"""Opens database connections: one that can write for our own code, one read-only for the tools."""

import psycopg

from invoice_agent.config import get_secret


def connect() -> psycopg.Connection:
    return psycopg.connect(get_secret("DATABASE_URL"), connect_timeout=30)


def connect_readonly() -> psycopg.Connection:
    return psycopg.connect(get_secret("AGENT_DATABASE_URL"), connect_timeout=30)

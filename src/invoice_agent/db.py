"""Opens a database connection."""

import psycopg

from invoice_agent.config import get_secret


def connect() -> psycopg.Connection:
    return psycopg.connect(get_secret("DATABASE_URL"), connect_timeout=30)

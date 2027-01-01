"""Create the read-only database login for the agent's tools, and save its URL in .env.

Never prints the URL or the password. Stops if .env already has an AGENT_DATABASE_URL.
If the login exists but .env has no URL for it, the login gets a new password.
"""

import re
import secrets
from urllib.parse import urlsplit

from dotenv import dotenv_values
from psycopg import sql

from invoice_agent.config import ROOT, get_secret
from invoice_agent.db import connect

ROLE = "invoice_reader"
NAME = "AGENT_DATABASE_URL"
ENV_FILE = ROOT / ".env"


def add_to_env(text: str, url: str) -> str:
    """Return the .env text with the URL added. An empty line from .env.example is filled in."""
    line = f"{NAME}={url}"
    empty_line = re.compile(rf"^{NAME}=[ \t]*$", re.MULTILINE)
    if empty_line.search(text):
        return empty_line.sub(lambda _: line, text, count=1)
    if text and not text.endswith("\n"):
        text += "\n"
    return f"{text}{line}\n"


def main() -> None:
    if dotenv_values(ENV_FILE).get(NAME):
        raise SystemExit(f"{NAME} is already in .env, so nothing was changed.")

    password = secrets.token_hex(24)
    owner_url = urlsplit(get_secret("DATABASE_URL"))
    with connect() as conn:  # one transaction: the login and its permissions, or neither
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [ROLE]).fetchone()
        conn.execute(
            sql.SQL("{} ROLE {} LOGIN NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}").format(
                sql.SQL("ALTER" if exists else "CREATE"),
                sql.Identifier(ROLE),
                sql.Literal(password),
            )
        )
        conn.execute((ROOT / "db" / "readonly_role.sql").read_text(encoding="utf-8"))

    server = owner_url.netloc.rsplit("@", 1)[-1]
    url = owner_url._replace(netloc=f"{ROLE}:{password}@{server}").geturl()
    with open(ENV_FILE, encoding="utf-8", newline="") as f:
        text = f.read()
    with open(ENV_FILE, "w", encoding="utf-8", newline="") as f:
        f.write(add_to_env(text, url))
    print(f"{'Reset the password of' if exists else 'Created'} the login {ROLE}.")
    print(f"Added {NAME} to .env.")


if __name__ == "__main__":
    main()

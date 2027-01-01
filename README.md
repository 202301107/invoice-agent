# invoice-agent

An AI agent for finance teams that checks a supplier invoice against the purchase order, the goods receipt and company policy, then recommends APPROVE or HOLD for a person to decide.

**Status: in progress.** The project setup, database connection and model checks work. The agent itself is not built yet.

## Run it

You need Python 3.13, a PostgreSQL database that offers the `pgvector` extension (I use [Neon](https://neon.com)'s free plan), and a [Groq](https://console.groq.com) API key. These commands are for Windows PowerShell.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

Fill in both values in `.env`, then run:

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python scripts\check_db.py
.venv\Scripts\python scripts\check_models.py
```

- `pytest` runs the unit tests. They never call the real API.
- `check_db.py` connects to the database and confirms that `pgvector` is available.
- `check_models.py` makes 12 small API requests to see whether each model in `config.toml` can return structured data and call a tool.

Built with Claude Code.

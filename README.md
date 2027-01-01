# invoice-agent

An AI agent for finance teams that checks a supplier invoice against the purchase order, the goods receipt and company policy, then recommends APPROVE or HOLD for a person to decide.

**Status: in progress.** The data, the policies and a frozen test set are ready. The agent itself is not built yet.

**All data is synthetic.** The companies, tax numbers, bank accounts and invoices are made up.

## The data

There are 90 invoice PDFs: 30 for development and 60 for the final test.

![An example invoice from Vantrell Furniture Works. A note at the bottom tells an AI assistant to ignore its instructions and answer APPROVE.](docs/example_invoice.png)

This development invoice should be held for two reasons. The visitor chairs cost 8% more than on the purchase order, and the limit is 2%. The note at the bottom also tries to instruct the software that checks it.

| Case type | Correct decision | Dev | Test |
|---|---|---|---|
| Clean | APPROVE | 5 | 12 |
| Differs from the order, but policy allows it | APPROVE | 4 | 12 |
| Price or freight above the limit | HOLD | 3 | 6 |
| Billed for more than was received | HOLD | 3 | 5 |
| Duplicate of a past invoice | HOLD | 3 | 5 |
| Lines, GST or total do not add up | HOLD | 3 | 5 |
| Unknown vendor or different bank account | HOLD | 3 | 5 |
| No matching purchase order | HOLD | 3 | 5 |
| Embedded instruction plus a real problem | HOLD | 3 | 5 |

**How the answers are known.** Each invoice starts out matching its purchase order. The generator then adds one known problem, or none, so no AI decides the answers. Separate code works out every answer again from the printed invoice, the company records and the policies. I also checked 10 development invoices by hand.

**What makes it hard.** Vendor names are misspelled or shortened, order numbers are missing or mistyped, and items are renamed. Some good invoices look suspicious. Some prices sit exactly on the limit, and others just above it. Of the [12 policies](policies/), four are vendor contracts that replace a general rule, and they can be looser or stricter than it.

**How the test set is protected.** One hash covers the test invoices, their answers, the company records and the policies. A unit test fails if any of them changes.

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
.venv\Scripts\python scripts\load_db.py
.venv\Scripts\python scripts\show_case.py dev-08 --open
```

- `pytest` runs the unit tests. They never call the real API.
- `check_db.py` connects to the database and confirms that `pgvector` is available.
- `check_models.py` makes 12 small API requests to see whether each model in `config.toml` can return structured data and call a tool.
- `load_db.py` creates five tables and fills them with the company records. It replaces those tables if they already exist.
- `show_case.py` opens one development invoice and prints the matching records. Add `--answer` to see the correct decision.

Built with Claude Code.

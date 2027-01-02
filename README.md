# invoice-agent

An AI agent for finance teams that checks a supplier invoice against the purchase order, the goods receipt and company policy, then recommends APPROVE or HOLD for a person to decide.

**Status: in progress.** Reading invoices, the checking tools, policy search and a fixed pipeline work on the development set. The agent is built and is being tried on its first development invoices.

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

## How it works so far

1. **Read the PDF.** Each line is rebuilt from the positions on the page, with ` | ` where there is a clear gap, so columns stay apart.
2. **Extract.** One LLM call turns the text into structured data. It copies what is printed, even when it is wrong, because a wrong total is exactly what the later checks must find.
3. **Check the copy.** Every name, ID, item, note and number must be printed on the invoice. If not, the model gets one retry. If it fails again, the invoice goes to a person. This step never checks sums.
4. **Look up and compare.** Six tools find the vendor and the order, and compare prices, quantities, totals and past invoices. All arithmetic is done in Python with `Decimal`. The tools report facts, not verdicts, and use a database login that can only read. Every item and vendor match is marked "exact" or "similar" and shows its score.
5. **Decide.** For now, a fixed pipeline runs every check in the same order with the general limits. It is the baseline that the agent has to beat.
6. **Or let the agent decide.** The model chooses which check comes next and looks up the rules itself. Our code refuses an APPROVE until the vendor, the order, duplicates, sums, prices and deliveries have all been checked, and tells the model what is missing. It may HOLD at any time.

Items are matched to the order without a list of known aliases. The method compares words in any order, accepts abbreviations, and never matches two different sizes. If there is no clear match, the tool says so.

### The fixed pipeline on the development set

These are development results. The pipeline and the prompt were built on these 30 invoices, so this is not the final score.

| | Result |
|---|---|
| Right decisions | 27 of 30 |
| Holding every invoice would get | 21 of 30 |
| Bad invoices approved | 1 of 21 |
| Good invoices held | 2 of 9 |
| Embedded instructions reported | 0 of 3 |

The result is the same on the extracted data and on the true facts, so none of these mistakes comes from the extraction. All three wrong decisions need a vendor contract, which the pipeline cannot read. It also cannot understand notes, so it never reports an embedded instruction. It held those three invoices only because each one has another problem too.

### Policy search

The 12 policies are split into 19 passages. A small local model (`bge-small-en-v1.5`, run with [fastembed](https://github.com/qdrant/fastembed)) turns each passage into a vector, and PostgreSQL returns the 3 closest to a question. All the policies would fit in one prompt. Retrieval is here to show the technique and to measure it, not because the scale needs it.

| Is the right passage in the top 3? | Result |
|---|---|
| 27 questions that led to changes in the search | 27 of 27 |
| 13 new questions, written after the main change | 13 of 13 |
| 76 checks that a contract does not hide a general rule | 76 of 76 |

**This is an easy test.** The search leaves out other vendors' contracts, which removes the passages that look most alike. There are only 19 passages, and I wrote both the policies and the questions. In these questions, the right passage was in the top 3 even without that filter.

**The code adds the vendor's name to each question.** "What is the price tolerance for this vendor?" does not say who the vendor is. Without the name, the general 2% rule comes first and the vendor's stricter 0.5% contract is not in the top 3. Two of the 40 questions fail that way, and none fail with the name.

### The model provider

The extraction results in this README, and the first agent run on dev-07, were made on [Groq](https://groq.com)'s free plan. The project now uses Baseten. Both offer a model called `gpt-oss-120b`, so every result stores its provider, and a run refuses to mix two of them.

## What failed first and how I fixed it

**The PDF reader threw away the columns.** The model received `Bubble wrp 50 m 25 roll 850.00`, where nothing shows that 50 m is a size and 25 is the quantity. The smaller model failed on two invoices. The larger one did something worse: on its retry it dropped "25 roll" and returned a quantity of 50, which looked fine.

I first tried to fix this in the prompt, but the cause was in my own code. Now the reader keeps the columns apart.

| Values copied correctly, 30 development invoices | `gpt-oss-20b` | `gpt-oss-120b` |
|---|---|---|
| First run | 714 of 770 | 755 of 770 |
| After the new reader and prompt | 761 of 770 | 768 of 770 |
| With the copy check added | not run | 769 of 770 |

How to read these numbers:
- **The reader and the prompt changed together,** so I cannot say how much each one helped.
- **All 30 invoices shaped the prompt,** so the scores are probably a little high. The test set will give the fair number.
- **The choice between the models was close.** I chose the larger one for its higher score. But all 9 misses of the smaller one were extra text in notes, while the larger one had dropped a letter from a bank account. That is why I added the copy check.
- In the last row, the saved replies from the second run were checked again, and only the invoice with the wrong bank account needed a new request.

## Run it

You need Python 3.13, a PostgreSQL database that offers the `pgvector` extension (I use [Neon](https://neon.com)'s free plan), and a [Baseten](https://www.baseten.co) API key. These commands are for Windows PowerShell.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

Fill in `BASETEN_API_KEY` and `DATABASE_URL` in `.env`, then run:

```powershell
.venv\Scripts\python scripts\check_db.py
.venv\Scripts\python scripts\check_models.py
.venv\Scripts\python scripts\load_db.py
.venv\Scripts\python scripts\create_readonly_role.py
.venv\Scripts\python scripts\embed_policies.py
.venv\Scripts\python -m pytest
.venv\Scripts\python -m evaluation.run_pipeline
.venv\Scripts\python -m evaluation.run_retrieval
.venv\Scripts\python scripts\show_case.py dev-08 --open
```

- `check_db.py` connects to the database and confirms that `pgvector` is available.
- `check_models.py` makes 8 small API requests to see whether each model in `config.toml` can return structured data and call a tool. It costs less than one cent.
- `load_db.py` creates all the tables and fills five of them with the company records. It replaces those five if they already exist, and keeps the others.
- `create_readonly_role.py` creates the read-only login for the tools and adds it to `.env`.
- `embed_policies.py` embeds the policies and stores them. The first time, it downloads the model (65 MB).
- `pytest` runs the tests. They never call the real API. Without a database, the tests that need one are skipped.
- `run_pipeline` runs the fixed pipeline on the development set, using the saved extraction results. It makes no API requests.
- `run_retrieval` measures the policy search. It makes no API requests.
- `show_case.py` opens one development invoice and prints the matching records. Add `--answer` to see the correct decision.

To score the saved extraction results again, or to extract the invoices yourself:

```powershell
.venv\Scripts\python -m evaluation.run_extraction --run run-1 --score-only --models openai/gpt-oss-20b openai/gpt-oss-120b
.venv\Scripts\python -m evaluation.run_extraction --run run-2 --score-only --models openai/gpt-oss-20b openai/gpt-oss-120b
.venv\Scripts\python -m evaluation.run_extraction --run run-3 --score-only --models openai/gpt-oss-120b
.venv\Scripts\python -m evaluation.run_extraction --run my-run
```

The last command makes at least 60 API requests, 30 for each model. It records the cost of every request, stops before all spending together passes the budget in `config.toml`, and continues where it stopped.

## Limits

- **A high match score can still be the wrong item.** "Cap screw 6mm" scores 95 out of 100 against "Clamp screw 6mm", because the words are spelled almost the same. I did not tune the matcher for this one example. The tools mark the match as "similar" and show both names, so the agent or a person can notice.
- **A vendor without a tax number is matched by name only.** The tool shows the printed name next to ours and says when they are only similar.
- **The copy check has gaps.** It does not cover the date or the unit. It catches an ID that was cut off at a space ("JTH" for "JTH 3164"), but not one that lost its first part ("3164").

Built with Claude Code.

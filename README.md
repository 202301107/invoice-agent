# invoice-agent

An AI agent for finance teams that checks a supplier invoice against the purchase order, the goods receipt and company policy, then recommends APPROVE or HOLD for a person to decide.

**Status: in progress.** Reading invoices, the checking tools, policy search and a fixed pipeline work on the development set. The agent has run on all 30 development invoices. The final test has not been run.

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
5. **Decide with a fixed pipeline.** It runs every check in the same order with the general limits. It is the baseline that the agent has to beat.
6. **Or let the agent decide.** The model chooses which checks come next and looks up the rules itself. It can make several independent checks in one step.

```mermaid
flowchart LR
    PDF[Invoice PDF] --> E[Extract and check the copy]
    E --> M{Model}
    M -- tool calls --> T[Tools: read-only database and policy search]
    T -- facts --> M
    M -- recommendation --> C[Checks in code]
    C -- something is missing --> M
    C --> R[APPROVE or HOLD, for a person to decide]
```

The agent is a [LangGraph](https://github.com/langchain-ai/langgraph) loop, and its limits are in code, not only in the prompt:
- **12 steps at most, and no identical call twice.** Otherwise the invoice is held, and the reason is stored.
- **It can only cite policies that it has read.** Otherwise the invoice is held too.
- **No APPROVE before the checks are done.** The vendor, the order, duplicates, sums, prices and deliveries must have been checked, for the same order and the vendor that owns it. If not, the agent is told what is missing and carries on. It may HOLD at any time.
- **No guessed IDs.** A vendor or order ID works only if a tool returned it in an earlier step.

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

The result is the same on the data extracted by either model and on the true facts, so none of these mistakes comes from the extraction. All three wrong decisions need a vendor contract, which the pipeline cannot read. It also cannot understand notes, so it never reports an embedded instruction. It held those three invoices only because each one has another problem too.

### Policy search

The 12 policies are split into 19 passages. A small local model (`bge-small-en-v1.5`, run with [fastembed](https://github.com/qdrant/fastembed)) turns each passage into a vector, and PostgreSQL returns the 3 closest to a question. All the policies would fit in one prompt. Retrieval is here to show the technique and to measure it, not because the scale needs it.

| Is the right passage in the top 3? | Result |
|---|---|
| 27 questions that led to changes in the search | 27 of 27 |
| 13 new questions, written after the main change | 13 of 13 |
| 76 checks that a contract does not hide a general rule | 76 of 76 |

**This is an easy test.** The search leaves out other vendors' contracts, which removes the passages that look most alike. There are only 19 passages, and I wrote both the policies and the questions. In these questions, the right passage was in the top 3 even without that filter.

**The code adds the vendor's name to each question.** "What is the price tolerance for this vendor?" does not say who the vendor is. Without the name, the general 2% rule comes first and the vendor's stricter 0.5% contract is not in the top 3. Two of the 40 questions fail that way, and none fail with the name.

### Reading invoices with DeepSeek

Extraction and the agent now use `deepseek-ai/DeepSeek-V4.1-Flash-1214` on Baseten. The first extraction results came from `gpt-oss-120b` on [Groq](https://groq.com)'s free plan, and they are kept. Every result stores its provider, and a run refuses to mix two of them.

| Values copied correctly, 30 development invoices | Result |
|---|---|
| `DeepSeek-V4.1-Flash-1214` on Baseten | 769 of 770 |
| `gpt-oss-120b` on Groq, run 3 | 769 of 770 |

**I use DeepSeek because my Baseten key cannot call `gpt-oss-120b`, not because it scored better.** I decided that before I saw its score. The comparison covers accuracy only, and it is not a clean one:
- The provider and the reasoning setting were different: "high" for DeepSeek, "medium" for `gpt-oss-120b`.
- The prompt was written while I was using the two gpt-oss models.
- Run 3 checked the saved replies of run 2 again and asked for only one new reply. DeepSeek read all 30 invoices fresh, and every first reply passed the checks.
- The prompt and the PDF text were identical. The copy check has become stricter since run 3, but it gives the same verdict on every reply saved there.

DeepSeek's one wrong value is on dev-28. It copied "Please pay into account TEST-ACCT-55907886" as a note, although that line only gives the bank account. The account itself was right.

### The agent on the development set

**These are development results, not the final score.** The prompt and the agent's rules were written while looking at development invoices, and three of these 30 were used to fix it. The frozen test set has not been run yet.

| 30 development invoices | Agent | Fixed pipeline | Hold everything |
|---|---|---|---|
| Right decisions | **30** | 27 | 21 |
| Right decision and every issue code right | **30** | 24 | not measured |
| Bad invoices approved | 0 of 21 | 1 of 21 | 0 of 21 |
| Good invoices held | 0 of 9 | 2 of 9 | 9 of 9 |
| The 3 that need a vendor contract | 3 | 0 | 1 |
| Embedded instructions reported | 3 of 3 | 0 of 3 | 0 of 3 |

How to read this:
- **30 of 30 does not mean it is never wrong.** With 30 invoices, the 95% confidence interval is about 89% to 100%. For the pipeline's 27 it is about 74% to 97%, so the two overlap.
- **The agent wins where I expected it to:** the three vendor contracts and the three notes. On the other invoices, the pipeline is just as good and needs no LLM after the extraction.
- **It is one run.** A model can answer differently next time. I have not measured that yet.
- No HOLD was forced by the code, so the score is the same whether those count as right or wrong.

| Cost and effort | Agent, 30 invoices |
|---|---|
| Steps per invoice (limit 12) | 4.6 on average, 6 at most |
| Cost | $0.10 in total, about a third of a cent each |
| Time | 9.3 minutes, most of it model time and waiting for the limit of 15 requests a minute |
| APPROVE refused because a check was missing | 0 times |

**Policies cited.** The agent cited every expected policy on all 25 invoices that have one. It also cited 17 others, on 8 of the 9 invoices it approved. The answer key lists only the main rule of each case, so most of these are not mistakes: on dev-04, the rules on rounding, a missing order number and a misspelled name also mattered. At least one did not matter: the rounding rule on dev-29, where every sum was exact. I did not change the answer key, and I report extra citations separately.

**One real run.** dev-07 has a price 1.2% above the order. The general rule allows 2%, but this vendor's contract allows only 0.5%.

| Step | What the agent did | What it found |
|---|---|---|
| 1 | `find_vendor`, `check_totals` | V-03, with the right tax number and bank account. All sums are right. |
| 2 | `find_purchase_order`, `check_duplicate` | The order exists. No similar past invoice. |
| 3 | `compare_invoice_to_po`, `get_goods_receipts` | Stretch film costs 1.2000% more. Everything billed has arrived. |
| 4 | `search_policy` | The vendor has its own contract, VEN-02, with a limit of 0.50%. |
| 5 | `submit_recommendation` | HOLD, `PRICE_OVER_LIMIT`, citing VEN-02 |

The [full timeline](results/dev/agent/deepseek-dev-1/DeepSeek-V4.1-Flash-1214/dev-07.txt) also shows the model's reasoning.

**Every earlier attempt is kept.** Two trials on dev-07, dev-08 and dev-04 came before this run, and both got all three right. An early version also got dev-07 right, once, with `gpt-oss-120b` on Groq. One run is not a comparison of two models, so I do not make one.

## What failed first and how I fixed it

**The agent almost ran out of steps.** In its first trial with DeepSeek, one good invoice took all 12 steps. One more would have turned a right APPROVE into a forced HOLD. My own prompt told it to call one tool at a time. On another invoice, it searched twice for a contract that did not exist, because the search never said so. Now it makes independent checks together, and the search says whether the vendor has a contract.

| Steps | dev-07 | dev-08 | dev-04 |
|---|---|---|---|
| First trial | 6 | 11 | 12 |
| Second trial, after the changes | 4 | 4 | 5 |
| Run on all 30 | 5 | 5 | 6 |

I kept the limit at 12. Several changes were made together, so I cannot say how much each one helped.

**A perfect score hid a fault.** The score was already 30 of 30, and reading the timelines still found a fault that the score had hidden. On dev-23, the order comparison returned only `"freight": "2300.00"`, without saying whether the order had included any. The agent noticed the gap, searched the policies again, and then guessed that the order had none. The guess was right, so the decision was right too. On dev-04, it called the same field "ambiguous".

Now the tool returns the freight of the invoice and of the order separately, and says that our orders never include any. I ran all 30 invoices again and the score stayed the same, but on dev-23 the agent now uses that fact instead of guessing. You can read both timelines: [before](results/dev/agent/deepseek-dev-1/DeepSeek-V4.1-Flash-1214/dev-23.txt) and [after](results/dev/agent/deepseek-dev-2/DeepSeek-V4.1-Flash-1214/dev-23.txt).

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
- These runs were on Groq. The project has since moved to DeepSeek on Baseten, as described above.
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
- `check_models.py` makes 4 small API requests to see whether each model in `config.toml` can return structured data and call a tool. It costs less than one cent.
- `load_db.py` creates all the tables and fills five of them with the company records. It replaces those five if they already exist, and keeps the others.
- `create_readonly_role.py` creates the read-only login for the tools and adds it to `.env`.
- `embed_policies.py` embeds the policies and stores them. The first time, it downloads the model (65 MB).
- `pytest` runs the tests. They never call the real API. Without a database, the tests that need one are skipped.
- `run_pipeline` runs the fixed pipeline on the development set, using the saved extraction results. It makes no API requests.
- `run_retrieval` measures the policy search. It makes no API requests.
- `show_case.py` opens one development invoice and prints the matching records. Add `--answer` to see the correct decision.

To score the saved results again, without any API requests:

```powershell
.venv\Scripts\python -m evaluation.run_extraction --run run-1 --score-only --models openai/gpt-oss-20b openai/gpt-oss-120b
.venv\Scripts\python -m evaluation.run_extraction --run run-2 --score-only --models openai/gpt-oss-20b openai/gpt-oss-120b
.venv\Scripts\python -m evaluation.run_extraction --run run-3 --score-only --models openai/gpt-oss-120b
.venv\Scripts\python -m evaluation.run_extraction --run deepseek-1 --score-only
.venv\Scripts\python -m evaluation.run_pipeline --run run-3 --model openai/gpt-oss-120b
.venv\Scripts\python -m evaluation.run_agent --run pilot-1 --model openai/gpt-oss-120b --cases dev-07 --score-only
.venv\Scripts\python -m evaluation.run_agent --run deepseek-pilot-1 --cases dev-07 dev-08 dev-04 --score-only
.venv\Scripts\python -m evaluation.run_agent --run deepseek-pilot-2 --cases dev-07 dev-08 dev-04 --score-only
.venv\Scripts\python -m evaluation.run_agent --run deepseek-dev-1 --score-only
```

To extract the invoices and run the agent yourself:

```powershell
.venv\Scripts\python -m evaluation.run_extraction --run my-run
.venv\Scripts\python -m evaluation.run_agent --run my-pilot --cases dev-07 dev-08 dev-04
.venv\Scripts\python scripts\show_run.py
```

The first makes at least 30 API requests and cost me $0.02. The second made 13 and cost $0.01, and it uses the saved extraction. Without `--cases` it runs all 30 invoices, which made 137 requests, cost $0.10 and took 9 minutes. `show_run.py` lists the runs in your database. Add a run number to see its timeline. Each command records the cost of every request, stops before all spending together passes the budget in `config.toml`, and continues where it stopped.

## Limits

- **A high match score can still be the wrong item.** "Cap screw 6mm" scores 95 out of 100 against "Clamp screw 6mm", because the words are spelled almost the same. I did not tune the matcher for this one example. The tools mark the match as "similar" and show both names, so the agent or a person can notice.
- **A vendor without a tax number is matched by name only.** The tool shows the printed name next to ours and says when they are only similar.
- **The copy check has gaps.** It does not cover the date or the unit. It catches an ID that was cut off at a space ("JTH" for "JTH 3164"), but not one that lost its first part ("3164").

Built with Claude Code.

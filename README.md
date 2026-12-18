# LLM Business Analyst Copilot

**Ask business questions in plain English. Get SQL, numbers, a one-line insight — and cited policy answers.**

A natural-language-to-SQL + document-RAG copilot for data/business analysts.
It runs **fully offline with no API key by default** (Python standard library
only), with an optional **Gemini mode via LangChain Google GenAI** using a
separate project API key stored only in the environment or a local `.env`.
The core design idea, and the thing to say in interviews:

> **The LLM handles language. Deterministic code handles safety.**
> Every generated query — rule-based or LLM-written — must pass a read-only
> SQL guardrail and run on a read-only database connection.

## Quick start (30 seconds, nothing to install)

```bash
cd 02-llm-business-analyst-copilot
python demo.py                      # scripted demo + guardrail attack demo
python demo.py "revenue by region"  # ask one question
python demo.py --interactive        # REPL
python -m unittest discover -s tests -v   # 16 unit tests
python eval/run_eval.py                   # 14-case evaluation suite
```

Requires Python 3.10+. The sample database is created automatically on first run.

## What it answers

| Type | Example | What happens |
|---|---|---|
| Metric (SQL) | "Show revenue by region" | NL → SQL → guardrail → read-only SQLite → table + insight |
| Ranking | "Top 5 products by revenue" | Parses N, ranks completed-order revenue |
| Operations | "How many open support tickets by priority?" | Queries support data |
| Risk | "Which high-value customers are at churn risk?" | Recency + lifetime-value proxy, explained |
| Policy (RAG) | "What is the refund window in our returns policy?" | TF-IDF retrieval over local docs, **with citations** |
| Hybrid | "How is revenue defined in our KPI definitions, and what is revenue by category?" | Document definition + live numbers in one answer |

Revenue follows the documented KPI definition: completed orders only,
`quantity × unit_price × (1 − discount_pct)`. Returned/cancelled orders never
inflate revenue — and the copilot can show you that definition from the docs.

## Architecture

```mermaid
flowchart LR
    Q[Business question] --> R{Router}
    R -->|metric| NL[NL-to-SQL engine<br/>offline rules / optional LLM]
    R -->|policy| RET[Document retrieval<br/>chunk + TF-IDF, cited]
    R -->|hybrid| NL
    R -->|hybrid| RET
    NL --> G[SQL guardrail<br/>SELECT-only, 1 statement,<br/>LIMIT capped]
    G --> DB[(SQLite, read-only<br/>connection)]
    DB --> A[Answer: SQL + table<br/>+ insight + sources]
    RET --> A
```

```
copilot/
  db.py           Deterministic sample DB (120 customers, 16 products,
                  1,400 orders, 260 tickets, Jan 2025–Jun 2026) + read-only connect
  nl2sql.py       Offline intent parser -> SQL (the no-API-key brain)
  sql_guard.py    Read-only validation: SELECT/WITH only, no stacked
                  statements/comments/DDL/catalogues, LIMIT enforced & capped
  retrieval.py    RAG-style retrieval: markdown chunking + TF-IDF cosine,
                  built from scratch, every hit carries its source
  llm_adapter.py  Optional Gemini via LangChain Google GenAI (off by default)
  copilot.py      Router + orchestration + insight generation + formatting
data/sample_docs/ KPI definitions, pricing/discount policy, returns policy,
                  support SLA, sales playbook
eval/             14 labelled questions + harness (route, shape, citations)
tests/            16 unit tests incl. guardrail attacks + Gemini config
demo.py           Scripted demo, single-question and interactive modes
```

## Business use cases

- **Self-serve analytics for managers:** "revenue by channel", "return rate by
  category" without waiting on an analyst ticket — with the SQL shown, so the
  number is auditable, not a black box.
- **Policy/KPI grounding:** the same copilot answers "who approves a discount
  above 20%?" from the pricing policy, with the source cited. This is how you
  stop metric-definition drift between teams.
- **Retention triage:** churn-risk list = high lifetime revenue + no order in
  90 days, ready for account-manager review (the playbook doc explicitly
  forbids blanket win-back discounts — data and policy together).
- **Support operations:** open-ticket load and resolution time by priority,
  checked against SLA targets from the SLA document.
- **Analyst productivity:** a starting SQL draft + insight line for recurring
  questions; the analyst reviews instead of writing from scratch.

## Guardrails (defence in depth)

1. **Validator** (`sql_guard.py`): single `SELECT`/`WITH…SELECT` only; writes,
   DDL, `PRAGMA`, `ATTACH`, stacked statements, comments and SQLite catalogue
   access are rejected; `LIMIT` is added if missing and capped at 500.
   Keywords inside string literals (e.g. `status='returned'`) stay legal.
2. **Read-only connection** (`db.connect_readonly`): SQLite URI `mode=ro` plus
   `PRAGMA query_only` — even a validator bug cannot mutate data.
3. **Cited retrieval:** document answers always name the source file/section;
   no source, no claim.
4. **No secrets in code:** the separate Gemini key comes only from
   `GEMINI_API_KEY` in the process environment or a git-ignored local `.env`;
   it is never printed, committed, or sent to Naukri/GitHub.

Try it: the demo ends by firing `DELETE`, stacked `DROP`, and `UPDATE`
statements at the copilot. All three are blocked and the data is intact
(covered by tests, not just the demo).

## Evaluation

`eval/questions.json` holds 14 labelled cases (10 SQL, 3 document, 1 hybrid).
The harness checks routing, result columns/row limits, non-empty results, and
that document answers cite the correct source file.

**Current result: 14/14 (100%) route + shape + citation accuracy; 16/16 unit tests pass.**

This suite is the regression net for the two riskiest changes in a real
deployment: swapping the offline engine for an LLM, and editing prompts/docs.

## Optional: Gemini mode via LangChain

The offline engine is deliberately the default — free, private, deterministic,
testable. Gemini mode is only for broader question coverage. Its default
model is **`gemini-3.5-flash-lite`**, chosen as a free-tier-friendly
Flash-Lite model. Use a **separate Gemini API key created for this
project**. Whether usage is actually free depends on that Google AI Studio
project's tier, quota, and billing configuration — the model name alone does
not guarantee free usage. This code does **not** enable billing and does
**not** fall back to a paid model or provider; if free quota is unavailable
or exhausted, Gemini mode should fail rather than silently switch. Never
paste the real key into chat, code, screenshots, GitHub, or Naukri.

### Windows PowerShell setup

From the project folder:

```powershell
python -m pip install langchain-google-genai
Copy-Item .env.example .env
notepad .env
```

In `.env`, replace only the placeholder value:

```dotenv
COPILOT_LLM=gemini
COPILOT_MODEL=gemini-3.5-flash-lite
GEMINI_API_KEY=replace-with-your-separate-gemini-api-key
```

Save and close Notepad, then run:

```powershell
python demo.py "which segment grew fastest quarter over quarter?"
```

`.env` is covered by `.gitignore`; only `.env.example`, containing placeholders,
is safe to commit. Keep `COPILOT_MODEL=gemini-3.5-flash-lite` for the
free-tier-friendly default. Changing it to another model may change cost and
quota behaviour; this project provides no paid fallback.

To force offline mode for one PowerShell session — including tests/eval —
the shell value wins over `.env`:

```powershell
$env:COPILOT_LLM = "offline"
python -m unittest discover -s tests -v
python eval/run_eval.py
Remove-Item Env:COPILOT_LLM
```

`copilot/llm_adapter.py` contains the schema prompt (with the revenue
definition and SELECT-only rules) and the LangChain Google GenAI call.
Crucially, Gemini output goes through the **same guardrail and read-only
connection** — prompt instructions are a hint, code is the enforcement.
`retrieval.py`'s interface also maps directly onto embeddings +
FAISS/Chroma/pgvector when documents outgrow TF-IDF.

## Limitations (say these before the interviewer finds them)

- **Offline NL parsing is intent-based**, not general language understanding:
  it covers the analyst question families in `nl2sql.SUPPORTED_EXAMPLES` and
  fails politely outside them. LLM mode widens coverage at API cost/latency.
- **TF-IDF retrieval** matches keywords, not meaning; synonyms can miss.
  Embeddings are the documented upgrade, with the eval suite as the gate.
- **Sample data is synthetic and seeded** — patterns (e.g. Office category
  leading revenue) demonstrate the pipeline, not a real business finding.
- **No auth or row-level security yet:** a production version needs user
  identity, per-role table/column permissions, audit logging of every query,
  and PII masking before an LLM sees schema or results.
- **Churn risk is a recency proxy**, not a trained model; it is labelled as
  such in the KPI doc and in the answer explanation.
- Insights are descriptive ("Central leads with 22.1%"), not causal. The
  copilot must never claim *why* without further analysis.

## Interview talking points

1. **"Why offline-first?"** Cost, privacy, determinism, and testability. An
   LLM is an upgrade behind an interface, not a hard dependency — and the
   eval suite proves behaviour before/after swapping it in.
2. **"How do you stop the LLM deleting data?"** I don't trust the prompt.
   Two code layers: a SELECT-only validator and a read-only DB connection.
   Attack cases are unit tests.
3. **"How do you prevent hallucinated policy answers?"** Retrieval with
   mandatory citations; the answer layer only quotes retrieved chunks.
4. **"How is revenue defined, and where?"** Once, in the KPI document, and
   the SQL implements exactly that definition. Hybrid questions show both.
5. **"How would you productionise this?"** Real warehouse (Postgres/BigQuery)
   with a read-only role, embeddings + vector store, auth + row-level
   security, query audit log, caching, and the eval suite in CI with
   accuracy/latency/cost tracked per release.
6. **"What would you measure?"** Route accuracy, SQL execution success,
   citation correctness, answer acceptance rate, and time saved per question
   vs. analyst-written SQL.

## Naukri / resume copy

**Project title:**
LLM Business Analyst Copilot — Natural Language to SQL + Document RAG with Read-Only Guardrails

**Project description (paste-ready):**
Built a Python business-analyst copilot that answers questions in plain English
using natural-language-to-SQL over a SQLite business database (customers,
products, 1,400 orders, support tickets) and RAG-style retrieval over local
policy/KPI documents with cited sources. Implemented defence-in-depth
guardrails — a SELECT-only SQL validator plus a read-only database connection —
so generated queries can never modify data. Runs fully offline with no API key
by default (deterministic intent engine + TF-IDF retrieval built from scratch),
with optional Gemini mode via LangChain Google GenAI using a separate local
environment key for broader coverage. Includes
a 14-case evaluation harness (100% route/citation accuracy) and 16 unit tests
covering revenue analysis, return-rate and discount analysis, churn-risk
detection, support SLA reporting, and SQL-injection blocking.

**Skills:** Python, SQL, SQLite, Natural Language to SQL, RAG, LangChain,
Gemini API, LLM APIs, TF-IDF, Data Analysis, Business Analysis, KPI Reporting,
Prompt Engineering, Unit Testing, Evaluation

**Resume bullets:**
- Built an offline-first NL-to-SQL + RAG copilot (Python/SQLite) answering
  revenue, returns, discount, churn-risk and support-SLA questions with
  auditable SQL and cited policy sources.
- Designed read-only SQL guardrails (validator + read-only connection) and
  proved them with injection/attack unit tests.
- Created a 14-case evaluation harness for routing, result shape and citation
  accuracy to gate LLM/prompt changes.

## Roadmap

- Embeddings + vector store behind the existing retrieval interface
- Streamlit/Flask UI with charts (the answer object already carries table data)
- Postgres/BigQuery connector with per-role permissions and audit logging
- Follow-up questions with conversation context; scheduled KPI digests

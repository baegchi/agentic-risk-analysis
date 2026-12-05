# Agentic Risk Analysis & Automated Commentary System

Deterministic, auditable risk commentary for a bank's **Capital Risk Analytics** team.
A LangGraph workflow turns a plain-English risk question into exact SQL metrics,
policy-grounded commentary, and a machine-checked verification verdict — with a
full JSONL audit trail per run.

## Architecture

```text
                          ┌──────────────────────────────┐
                          │        User question           │
                          │ "Summarize Q4 sector risk    │
                          │  concentrations & spikes"    │
                          └──────────────┬───────────────┘
                                         ▼
                          ┌──────────────────────────────┐
                   ┌──────▶│ 1. query_planner               │── parses quarter (Q4),
                   │      │    deterministic router      │   picks allowlisted queries
                   │      └──────────────┬───────────────┘
                   │                     ▼ SQL allowlist only (no raw SQL)
                   │      ┌──────────────────────────────┐
                   │      │ 2. sql_analytics_tool         │── parameterized DuckDB:
                   │      │    sector / delinquency /     │   concentrations, 30+ DPD
                   │      │    utilization              │   rate + QoQ spike, exposure/limit
                   │      └──────────────┬───────────────┘
                   │                     ▼
                   │      ┌──────────────────────────────┐
                   │      │ 3. policy_rag_retriever       │── BM25 over data/policies/,
                   │      │    latest version wins      │   cites credit_risk_policy v2.0
                   │      └──────────────┬───────────────┘
                   │                     ▼
                   │ PENDING ┌──────────────────────────────┐
                   └─────────│ 4. commentary_drafter        │── Pydantic-structured
                             │    mock or OpenAI/Gemini    │   commentary, exact numbers;
                             │    + refusal guardrail     │   refuses if evidence missing
                             └──────────────┬───────────────┘
                                            ▼
                             ┌──────────────────────────────┐
                             │ 5. control_verification_node │── regex-parses EVERY number,
                             │    deterministic checker    │   cross-checks vs SQL outputs
                             └──────┬───────────────┬───────┘
                              PASSED│               │PENDING (retries < 2 → redraft)
                                    ▼               ▼
                                  [END]        [commentary_drafter]
                              FAILED after 2 retries → flagged, never silently shipped

  Every run → logs/audit_trace.jsonl (timestamp, SQL, raw outputs, policy version,
              verification status, retries) via src/audit.py
```

## Setup

```bash
cd agentic-risk-analysis
python -m venv .venv && .venv/Scripts/activate        # Windows
pip install -r requirements.txt                       # or: pip install -e .
cp .env.example .env                                  # optional; mock mode needs no keys

# Build the 50,000-loan book (DuckDB)
python scripts/generate_data.py

# Run the demo (mock LLM — no API key needed)
python main.py
# Live LLM (optional): set LLM_MODE=live, LLM_PROVIDER=openai|gemini,
#   OPENAI_API_KEY=... or GEMINI_API_KEY=... in .env, then python main.py
```

## Usage

```bash
python main.py --question "Summarize Q4 sector risk concentrations and delinquency spikes"
python main.py --question "What is the Q3 exposure-to-limit utilization vs cap?" --quarter Q3
pytest -q
```

## Sample output (mock mode, real numbers from the shipped generator seed)

```text
[run] question: Summarize Q4 sector risk concentrations and delinquency spikes vs policy limits
===============================================================================
VERIFIED EXECUTIVE COMMENTARY  [PASSED]
===============================================================================
EXECUTIVE SUMMARY
For Q4, total portfolio exposure is $2,493,038,519.81 across 15,013 loans.
Top sector is Technology at $402,046,307.87 (16.13% of exposure) against a
policy cap of 20.00%. 30+ DPD delinquency stands at 14.87% ($370,782,184.76)
with a QoQ move of -0.12pp (limit 3.00pp). Average exposure-to-limit
utilization is 81.31% (cap 85.00%). Breaches flagged: 0.

[... sector / delinquency / utilization sections, breach list, recommendations ...]

Policy: credit_risk_policy_v2.md (v2.0)
===============================================================================
AUDIT SUMMARY
  quarter               : Q4
  planned queries       : ['summary']
  sql statements run    : 4
  policy cited          : credit_risk_policy_v2.md (v2.0)
  verification          : PASSED (retries=0)
  audit log             : logs/audit_trace.jsonl (N total runs)
```

## Project layout

```text
agentic-risk-analysis/
├── main.py                 # CLI entrypoint (demo + audit summary)
├── scripts/generate_data.py# synthetic 50k-loan DuckDB generator (seeded)
├── data/policies/          # v1 (superseded) + v2 (authoritative) + provisioning
├── src/
│   ├── graph.py            # 5-node LangGraph workflow + run_analysis()
│   ├── tools_sql.py        # allowlisted, parameterized read-only SQL
│   ├── policy_retriever.py # BM25 + latest-version-wins logic
│   ├── verify.py           # deterministic number cross-check
│   ├── schemas.py          # RiskState (TypedDict) + RiskCommentary (Pydantic v2)
│   ├── llm.py              # OpenAI/Gemini/mock provider switch
│   └── audit.py            # JSONL trace logging
├── tests/                  # sql accuracy, version priority, refusal, verification, e2e
└── logs/audit_trace.jsonl  # appended on every run
```

## Governance notes

- **No raw SQL from the model.** The planner selects from `{summary, sector_concentration,
  delinquency, utilization}`; anything else raises instead of executing.
- **Version handling.** BM25 ranks all policies, then each family collapses to its latest
  version with a score bonus, so `credit_risk_policy_v1.md` (25%/5%/90%) can never
  outrank `v2.md` (20%/3%/85%).
- **Verification.** `control_verification_node` extracts every `$`/`%` claim and requires
  each key metric and cited threshold to match SQL outputs within tolerance; unknown
  large dollar amounts are flagged as hallucinations. Failures redraft (max 2 retries),
  then ship as `FAILED` — never silently.
- **Refusal.** Missing metrics or missing policy thresholds → structured refusal, no numbers.

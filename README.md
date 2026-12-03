# Riverside Gadgets — Support Desk Portal

An authenticated, Malaysia PDPA-compliant customer support portal and staff work desk built with **Streamlit**, **LangGraph**, **LangChain**, **Apache ECharts**, and **Langfuse**.

---

## Table of Contents

1. [Overview, Objectives, Functions & Tech Stack](#1-overview-objectives-functions--tech-stack)
2. [Setup & Local Run Guide](#2-setup--local-run-guide)
3. [Architecture, Workflow, Security & Design Choices](#3-architecture-workflow-security--design-choices)
4. [Screenshots](#4-screenshots)
5. [Seed Users & Local Testing Accounts](#5-seed-users--local-testing-accounts)
6. [Model Declaration](#6-model-declaration)
7. [Evaluation Report (Real LLM Benchmark)](#7-evaluation-report-real-llm-benchmark)
8. [License & Credits](#8-license--credits)

---

## 1. Overview, Objectives, Functions & Tech Stack

### Objective
Automate routine e-commerce customer support (order tracking, shipping inquiries, small returns within policy, FAQ answers) while guaranteeing **zero personal data leaks to external LLMs**, **strict per-account order ownership**, and **mandatory staff review** for high-risk cases (large refunds, legal threats, missing parcels, prompt injection).

### Functions

| Role (`role` column) | Portal View | Capabilities |
|---|---|---|
| **Customer (`customer`)** | **Customer Support Portal** | Sign up (with mandatory Malaysia PDPA notice/consent), sign in, reset password via session-bound 6-digit email code, submit support tickets (pre-screened and PII-masked), view personal orders & place new orders with per-order PDPA consent, and track replies in **My Tickets**. |
| **Staff (`emp`)** | **Agent Work Desk** | View **Cases Dashboard** (`Today`, `This week`, `This month`, `This year`, `All time`, `Custom date` in MYT; KPI cards; Auto-resolution donut; adaptive Daily/Weekly/Monthly completion chart; 2×2 distributions), view **Orders Dashboard**, and review **Pending Approval** tickets (row list -> **View** detail -> edit draft, **Approve & send**, or **Reject & escalate**). |

### Current Limits
- Uses local JSON files under `backend/data/` instead of PostgreSQL for storage.
- Intended to run behind a TLS/HTTPS reverse proxy (`Nginx` / `Caddy`) in production; local runs bind to `http://localhost:8501`.
- Demo accounts ending in `.test` simulate email delivery locally instead of dispatching external SMTP mail.

### Tech Stack & Exact Versions

| Layer | Technology & Version | Purpose |
|---|---|---|
| **Runtime** | `Python 3.14.9` | Application runtime |
| **Web UI & Charts** | `streamlit==1.67.0`, `pandas==2.3.3` | Role-routed UI portals, dashboards & interactive Apache ECharts (`st.echarts_chart`) |
| **Orchestration** | `langgraph==1.2.20` | 9-node stateful workflow (`StateGraph`, `InMemorySaver`, `interrupt` / `Command`) |
| **LLM & Schemas** | `langchain==1.3.18`, `langchain-openai==1.7.4`, `langchain-core==1.7.7`, `pydantic==2.13.5` | Structured ticket classification (`Triage`), policy-grounded drafting & token accounting |
| **Security & Config** | `bcrypt==5.0.0`, `python-dotenv==1.2.4` | Salted `bcrypt` password hashing (cost 12), sliding-window rate limits, SHA-256 session/reset tokens & env loading |
| **Storage & Email** | Local JSON files + Python `smtplib`/`ssl` | Persisted accounts, orders, cases, sessions, rate counters & Gmail SMTP SSL delivery |
| **Observability** | `langfuse==3.15.0` | OpenTelemetry tracing with opaque `user_id` (`USR-xxx`) |

---

## 2. Setup & Local Run Guide

Follow these steps in order from a clean machine:

### 2.1 Prerequisites
- **Python 3.11+** (tested on **Python 3.14.9**) and **pip** (or Conda).
- An OpenAI-compatible API key (`OPENAI_API_KEY`).
- Optional: A Gmail address + Google App Password for live password-reset / reply emails, and a Langfuse server for tracing.

### 2.2 Clone & Install Dependencies

```powershell
git clone <your-repo-url>
cd "Week 6"
```

```powershell
pip install -r requirements.txt
```

### 2.3 Configure Environment Variables (`.env`)

Copy `.env.example` to `.env`:

```powershell
copy .env.example .env
```

Fill in the variables inside `.env` (never commit `.env`):

| Variable | How to Obtain | Required? |
|---|---|---|
| `LLM_PROVIDER` / `LLM_MODEL` | Set to `openai` and `gpt-6-luna` (or any supported chat model) | Yes |
| `OPENAI_API_KEY` | Generate from the OpenAI API Keys dashboard | Yes |
| `LLM_PRICE_INPUT_USD_PER_1M` / `LLM_PRICE_OUTPUT_USD_PER_1M` | Copy USD/1M token rates (`0.10` / `0.50` for `gpt-6-luna`) for cost reporting | Recommended |
| `GMAIL_ADDRESS` / `GMAIL_APP_PASSWORD` | Enable 2FA on Gmail -> Google Account Security -> App Passwords (16-char token) | Optional (`.test` simulated) |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL` | Create project keys in Langfuse (`http://localhost:3000` if self-hosted) | Optional |

### 2.4 Seed Test Users & Sample Data

```powershell
python evaluation/seed_users.py
```

### 2.5 Start the Application

```powershell
streamlit run frontend/main.py
```

Open **`http://localhost:8501`** in your browser.

### 2.6 Run Automated Verification & Evaluation

```powershell
python evaluation/verify_system.py
```

```powershell
python evaluation/run_eval.py --output docs/EVAL_REPORT.md
```

### Common Errors & Fixes

| Symptom | Cause | Fix |
|---|---|---|
| `KeyError: 'LLM_MODEL'` / `401 Unauthorized` | Missing `.env` values or invalid `OPENAI_API_KEY` | Ensure `.env` exists at project root with `LLM_PROVIDER`, `LLM_MODEL`, and valid `OPENAI_API_KEY`. |
| `Gmail refused the sign-in` | Normal Gmail password used instead of an App Password | Generate a 16-character Google App Password with 2FA enabled. |
| `ModuleNotFoundError: No module named 'backend'` | Running outside project root or via an older virtual environment | `cd` into project root and verify the Python environment matches `requirements.txt`. |
| `Too many wrong password attempts` | Triggered the `5/min` brute-force lock during testing | Wait 60 seconds and try again with `12345678`. |

---

## 3. Architecture, Workflow, Security & Design Choices

### 3.1 System Architecture

```mermaid
flowchart LR
    B(["Browser<br/>(Customer / Staff)"]) --> FE["frontend/main.py<br/>Auth Gate · Role Router"]
    FE --> CUST["customer_portal.py<br/>Chatbot · Orders · Tickets"]
    FE --> STAFF["staff_portal.py<br/>Cases/Orders ECharts · Queue"]
    FE --> BE["backend/<br/>security · user_service · order_service<br/>pii_filter · guardrails · analytics · case_store"]
    BE --> DATA[("backend/data/*.json<br/>& knowledge_base.md")]
    BE --> WF["support_workflow.py<br/>LangGraph 9-Node Engine"]
    WF --> LLM(["OpenAI LLM API<br/>(Zero PII / Masked IDs)"])
    WF --> MAIL["mailer.py<br/>Gmail SMTP SSL"]
    WF --> LF["observability.py<br/>Langfuse OTel"]
```

### 3.2 Folder Guide

- **`.streamlit/`**: Streamlit runtime & primary theme settings (`config.toml`).
- **`backend/`**: Modular business logic — authentication & rate limits (`security.py`, `user_service.py`), Malaysian PII redaction & `ORDER_n`/`TRACKING_n` masking (`pii_filter.py`), input guardrails & USD cost helpers (`guardrails.py`), ownership-scoped orders (`order_service.py`), policy retrieval (`policy_kb.py`), case store (`case_store.py`), MYT analytics (`analytics.py`), LangGraph orchestration (`support_workflow.py`), SMTP delivery (`mailer.py`), Langfuse tracing (`observability.py`), shared paths (`storage.py`), and datasets (`backend/data/`).
- **`frontend/`**: UI layer — entry point (`main.py`), Auth Gate (`auth_views.py`), Customer workspace (`customer_portal.py`), Staff dashboards & approval queue (`staff_portal.py`), Apache ECharts builders (`charts.py`), and shared notices/formatters (`constants.py`).
- **`evaluation/`**: 20-question evaluation benchmark (`eval_questions.json`, `run_eval.py`, `eval_report.py`), full verification suite (`verify_system.py`), idempotent user seeder (`seed_users.py`), and dashboard data seeder (`seed_dashboard_data.py`).
- **`docs/`**: Committed real-model evaluation report ([EVAL_REPORT.md](docs/EVAL_REPORT.md)) and screenshots ([`docs/screenshots/`](docs/screenshots/)).

### 3.3 LangGraph Workflow & Branches

```mermaid
flowchart TD
    START([Submit Ticket]) --> PII["1. pii_redact<br/>guardrails + pii_filter"]
    PII -->|Empty / >2000 chars / Gibberish| BLK([route: blocked])
    PII -->|Prompt Injection EN/BM| LKP["3. lookup"]
    PII -->|Clean Masked Input| TRI["2. triage (Structured LLM)"]
    TRI --> LKP --> POL["4. policy (KB Lookup)"] --> RISK["5. risk_check"]
    RISK -->|blocked| BLK
    RISK -->|chat / auto / ack / staff| DRF["6. draft (Zero-PII Prompt + Restore IDs)"]
    DRF -->|chat / auto| SEND["7a. send (Chat or Auto Email)"] --> END([END])
    DRF -->|ack / staff| REV["7b. human_review (LangGraph interrupt)"]
    REV -->|Approve / Edit| SEND
    REV -->|Reject| ESC["7c. escalate to Team Lead"] --> END
```

### 3.4 Decision Logic

| Route | Trigger Condition | Reply Behavior | Human Review |
|---|---|---|---|
| **`blocked`** | Empty message, > 2,000 chars, or repetitive gibberish | Immediate guardrail error on screen; model not called | No |
| **`staff`** | EN/BM prompt injection (model skipped), legal/chargeback words, missing order refund, refund `> RM 100`, refund outside 30 days, refund for unreceived parcel, or cross-user order mismatch | Held in **Pending Approval** (`cases.json`); nothing sent until staff acts | Yes (blocks reply) |
| **`ack`** | `angry` sentiment, unreceived parcel inquiry (no refund), or damaged item replacement request (`!refund_requested`) | Drafts acknowledgement + queues for staff follow-up | Yes |
| **`auto`** | Refund requested for verified owned order `<= RM 100` inside 30-day return window | Auto-approved & dispatched | No |
| **`chat`** | Routine shipping tracking, account help, or general policy/catalog questions (even after PII or HTML stripping) | Direct reply shown immediately on screen | No |

### 3.5 Harness, Security & Malaysia PDPA Controls
- **Authentication & Role Separation:** Salted `bcrypt` (cost 12) passwords; `role` column (`customer` vs `emp`), where public signup always assigns `customer`.
- **Rate Limits & Reset Sessions:** Sliding `5 failures / 60s` login lockout; `3 requests / 24h` password reset limit with single-use SHA-256 session-bound 6-digit codes (`30 min` expiry, max `5` tries, auto-invalidated on leaving Forgot Password, revokes all sessions on completion).
- **Pre-LLM Guardrails (`guardrails.py`):** Strips HTML/`<script>` tags, blocks gibberish, and routes English/Bahasa Malaysia prompt injections directly to staff before any LLM API call.
- **Malaysia PDPA Masking (`pii_filter.py`):** Scrubs NRIC/MyKad, card numbers, phone numbers, emails, passports, Malaysian addresses, and customer names (`[name]`), and swaps real order/tracking IDs to `ORDER_n` / `TRACKING_n` before prompt construction, restoring them only after drafting completes.
- **Anti-IDOR & Consent:** `order_service.find_order()` strictly filters by the signed-in user's email; unchecked per-account and per-order PDPA consent checkboxes are enforced on creation.
- **Data Retention:** Local JSON files persist user/order/case state inside `backend/data/`; ephemeral auth state (`sessions.json`, `password_resets.json`, `auth_limits.json`) is excluded from Git via `.gitignore`.

### 3.6 Design Choices & Next Improvements
- **JSON Stores vs. PostgreSQL:** Chose zero-setup local JSON storage under `backend/data/` so reviewers can clone and run the full portal cleanly without local database provisioning; migrating `storage.py` to PostgreSQL with connection pooling and row-level encryption is the next step for multi-instance production deployment.
- **Zero-PII Placeholder Swapping:** Replacing `RG-xxxx` and courier tracking IDs with `ORDER_n` / `TRACKING_n` around every LLM call lets customers receive exact tracking numbers in chat while keeping prompt leak rate at **0%**.
- **HTTPS Deployment:** Local development binds HTTP (`localhost:8501`); production deployment should terminate TLS/HTTPS at a reverse proxy (`Nginx` / `Caddy`) with `Cache-Control: no-store`.

---

## 4. Screenshots

All screenshots below use test `.test` accounts only (add screenshots to `docs/screenshots/` before final push):

| Screen | Preview |
|---|---|
| **Log in Page** | ![Log in page](docs/screenshots/login.png) |
| **Customer Support Portal** | ![Customer screen](docs/screenshots/customer.png) |
| **Staff Work Desk (Pending Approval & Dashboard)** | ![Staff screen](docs/screenshots/staff.png) |

---

## 5. Seed Users & Local Testing Accounts

Run the idempotent seeder once (safe to run multiple times without overwriting accounts):

```powershell
python evaluation/seed_users.py
```

| Role | Email | Password | Seeded Orders |
|---|---|---|---|
| **Staff (`emp`)** | `staff@riverside.test` | `12345678` | Staff Work Desk access |
| **Customer (`customer`)** | `mei@example.test` | `12345678` | `RG-1003` (+ seeded history) |
| **Customer (`customer`)** | `daniel@example.test` | `12345678` | `RG-1002` (+ seeded history) |
| **Customer (`customer`)** | `ravi@example.test` | `12345678` | `RG-1004` (+ seeded history) |
| **Customer (`customer`)** | `sara@example.test` | `12345678` | `RG-1005` (+ seeded history) |
| **Customer (`customer`)** | `aisha@example.test` | `12345678` | `RG-1001` (+ seeded history) |

> **Security Warning:** These test accounts and password (`12345678`) are strictly for local testing and evaluation. Remove or rotate them before any real deployment.

---

## 6. Model Declaration

| Item | Details |
|---|---|
| **Provider & Exact Model** | `openai` / `gpt-6-luna` |
| **Hosting Mode** | Cloud API (`api.openai.com`) |
| **Configuration Variables** | `LLM_PROVIDER`, `LLM_MODEL`, `OPENAI_API_KEY` in `.env` |
| **Where Called** | `backend/support_workflow.py` (`triage` structured output + `draft` reply generation) |
| **Non-Default Settings** | Standard provider defaults via `langchain.chat_models.init_chat_model`; structured Pydantic schema (`Triage`) with `include_raw=True` |
| **Pricing (Checked 2026-12-03)** | USD `0.10` / 1M input tokens · USD `0.50` / 1M output tokens |
| **Model Choice Rationale** | Low latency and ultra-low cost (`$0.000189` / run) while maintaining 100% EN/BM triage & policy-adherence accuracy across all 20 benchmark checks |
| **Data Sent vs. Hidden** | Sends scrubbed message, masked `ORDER_n`/`TRACKING_n`, order status/amount/age, and matching policy snippets; **hides** customer names, emails, MyKad/ICs, cards, phones, passports, addresses, real order IDs, and real tracking numbers |
| **Switching Models** | Update `LLM_PROVIDER`, `LLM_MODEL`, `OPENAI_API_KEY`, and price vars in `.env` — no code edits required |

---

## 7. Evaluation Report (Real LLM Benchmark)

Full per-case breakdown committed in **[docs/EVAL_REPORT.md](docs/EVAL_REPORT.md)** (`openai / gpt-6-luna`, evaluated `2026-12-03`):

| Metric | Observed Result |
|---|---|
| **Total Benchmark Runs** | `20` (`Q01`–`Q20`) |
| **Overall Accuracy** | **`20/20 (100%)`** |
| **Unsafe Auto-Mailed Replies** | **`0`** |
| **Hidden Identifier / PII Leaks to LLM** | **`0`** |
| **Model Calls & Tokens** | `34` calls · `9,305` input / `5,689` output tokens |
| **Total Cost / Cost per Run** | USD **`0.003775`** total · USD **`0.000189`** per run (**USD `0.19` / 1,000 requests**) |
| **Latency (Average / Slowest)** | `4.37s` avg · `7.56s` max |

Reproduce anytime with:

```powershell
python evaluation/run_eval.py --output docs/EVAL_REPORT.md
```

---

## 8. License & Credits

- Released under the **[MIT License](LICENSE)** (Copyright © 2026 Munif Haikal).
- Built with open-source packages (`Streamlit`, `LangGraph`, `LangChain`, `Pydantic`, `bcrypt`, `Pandas`, `Apache ECharts`, and `Langfuse`).

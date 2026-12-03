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
- Intended to run behind a TLS/HTTPS reverse proxy (`Nginx` / `Caddy`) in production; local runs bind to `http://localhost:8501`.
- Demo accounts ending in `.test` simulate email delivery locally instead of dispatching external SMTP mail.
- PostgreSQL runs locally without automated cold archival jobs; retention windows are documented below and can be scheduled with `pg_cron`.

### Tech Stack & Exact Versions

| Layer | Technology & Version | Purpose |
|---|---|---|
| **Runtime** | `Python 3.14.9` | Application runtime |
| **Web UI & Charts** | `streamlit==1.67.0`, `pandas==2.3.3` | Role-routed UI portals, dashboards & interactive Apache ECharts (`st.echarts_chart`) |
| **Database** | `PostgreSQL 18`, `psycopg==3.3.9`, `psycopg-binary==3.3.9` | Relational storage for `users`, `orders`, `cases`, `sessions`, `password_resets`, `auth_limits` (`backend/schema.sql`) |
| **Orchestration** | `langgraph==1.2.20` | 9-node stateful workflow (`StateGraph`, `InMemorySaver`, `interrupt` / `Command`) |
| **LLM & Schemas** | `langchain==1.3.18`, `langchain-openai==1.7.4`, `langchain-core==1.7.7`, `pydantic==2.13.5` | Structured ticket classification (`Triage`), policy-grounded drafting & token accounting |
| **Security & Encryption** | `bcrypt==5.0.0`, `cryptography==50.0.2`, `python-dotenv==1.2.4` | Salted `bcrypt` password hashing (cost 12), Fernet AES encryption at rest (`PRIVACY_KEY`), HMAC blind indexes & rate limits |
| **Email & Observability** | `smtplib`/`ssl`, `langfuse==3.15.0` | Gmail SMTP SSL dispatch & OpenTelemetry tracing with opaque `user_id` (`USR-xxx`) |

---

## 2. Setup & Local Run Guide

Follow these steps in order from a clean machine:

### 2.1 Prerequisites
- **Python 3.11+** (tested on **Python 3.14.9**) and **pip** (or Conda).
- **PostgreSQL 16+** (tested on **PostgreSQL 18**, listening on `127.0.0.1:5432`).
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

### 2.3 Generate Encryption Key & Configure `.env`

Copy `.env.example` to `.env`:

```powershell
copy .env.example .env
```

Generate a fresh Fernet `PRIVACY_KEY`:

```powershell
python backend/manage.py new-key
```

Fill in the variables inside `.env` (never commit `.env`):

| Variable | How to Obtain / Example | Required? |
|---|---|---|
| `LLM_PROVIDER` / `LLM_MODEL` | `openai` / `gpt-6-luna` (or any supported model) | Yes |
| `OPENAI_API_KEY` | Generate from the OpenAI API Keys dashboard | Yes |
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `127.0.0.1` / `5432` / `riverside` / `supportdesk_app` + strong DB password | Yes |
| `PRIVACY_KEY` | Output of `python backend/manage.py new-key` | Yes |
| `LLM_PRICE_INPUT_USD_PER_1M` / `LLM_PRICE_OUTPUT_USD_PER_1M` | USD/1M token rates (`0.10` / `0.50` for `gpt-6-luna`) for cost reporting | Recommended |
| `GMAIL_ADDRESS` / `GMAIL_APP_PASSWORD` | Enable 2FA on Gmail -> Google Account Security -> App Passwords (16-char token) | Optional (`.test` simulated) |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL` | Create project keys in Langfuse (`http://localhost:3000` if self-hosted) | Optional |

### 2.4 Create PostgreSQL Database, Schema & Seed Data

Provision the database and apply `backend/schema.sql`:

```powershell
python backend/manage.py setup-db
```

Seed the test users, orders, and cases into PostgreSQL (safe to run multiple times):

```powershell
python backend/manage.py seed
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
    BE --> CRYPTO["crypto.py (Fernet + HMAC)"] --> PG[("PostgreSQL 18<br/>(6 Tables)")]
    BE --> WF["support_workflow.py<br/>LangGraph 9-Node Engine"]
    WF --> LLM(["OpenAI LLM API<br/>(Zero PII / Masked IDs)"])
    WF --> MAIL["mailer.py<br/>Gmail SMTP SSL"]
    WF --> LF["observability.py<br/>Langfuse OTel"]
```

### 3.2 Folder Guide

- **`.streamlit/`**: Streamlit runtime & primary theme settings (`config.toml`).
- **`backend/`**: PostgreSQL layer (`db.py`, `schema.sql`, `manage.py`), Fernet/HMAC field encryption (`crypto.py`), auth & rate limits (`security.py`, `user_service.py`), Malaysian PII redaction & `ORDER_n`/`TRACKING_n` masking (`pii_filter.py`), input guardrails & cost math (`guardrails.py`), ownership-scoped orders (`order_service.py`), policy retrieval (`policy_kb.py`), case store (`case_store.py`), MYT analytics (`analytics.py`), LangGraph orchestration (`support_workflow.py`), SMTP delivery (`mailer.py`), Langfuse tracing (`observability.py`), shared config (`storage.py`), and starter seed fixtures (`backend/data/`).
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

### 3.5 Database Tables, Encryption & Data Retention

| PostgreSQL Table (`backend/schema.sql`) | Purpose | Protected / Encrypted Fields | Retention Policy |
|---|---|---|---|
| **`users`** | Customer (`customer`) & staff (`emp`) accounts + PDPA timestamps | `password_hash` (`bcrypt` cost 12); `name_enc`, `email_enc` (Fernet); `email_hash` (keyed HMAC-SHA256) | Active account lifetime (730d inactivity target) |
| **`orders`** | Customer purchases & per-order PDPA consent | `customer_name_enc`, `customer_email_enc` (Fernet); `customer_email_hash` (HMAC) | 730 days (statutory order & consent audit) |
| **`cases`** | AI triage results, pending queue, staff edits & resolution status | `customer_name_enc`, `customer_email_enc`, `ticket_enc`, `draft_enc`, `final_reply_enc`, `order_summary_enc`, `staff_note_enc`, `mail_note_enc` (Fernet) | 90 days recommended operational retention |
| **`sessions`** | Active & revoked server-side login sessions | `token_hash` (SHA-256), `email_hash` (HMAC) | Revoked immediately on sign-out / password reset |
| **`password_resets`** | Single-use session-bound 6-digit verification codes | `code_hash` (SHA-256 of `session:code`), `email_enc` (Fernet) | 30-minute expiry; burned on use, exit, or 5 wrong tries |
| **`auth_limits`** | Sliding-window brute-force & reset flood protection | `email_hash` (HMAC) + timestamp | Pruned automatically after 60s (login) / 24h (reset) |

### 3.6 Harness, Security & Malaysia PDPA Controls
- **Authentication & Role Separation:** Salted `bcrypt` (cost 12) passwords; `role` column (`customer` vs `emp`), where public signup always assigns `customer`.
- **Rate Limits & Reset Sessions:** Sliding `5 failures / 60s` login lockout; `3 requests / 24h` password reset limit with single-use SHA-256 session-bound 6-digit codes (`30 min` expiry, max `5` tries, auto-invalidated on leaving Forgot Password, revokes all sessions on completion).
- **Pre-LLM Guardrails (`guardrails.py`):** Strips HTML/`<script>` tags, blocks gibberish, and routes English/Bahasa Malaysia prompt injections directly to staff before any LLM API call.
- **Malaysia PDPA Masking (`pii_filter.py`):** Scrubs NRIC/MyKad, card numbers, phone numbers, emails, passports, Malaysian addresses, and customer names (`[name]`), and swaps real order/tracking IDs to `ORDER_n` / `TRACKING_n` before prompt construction, restoring them only after drafting completes.
- **Anti-IDOR & Consent:** `order_service.find_order()` strictly filters by `customer_email_hash` inside PostgreSQL; unchecked per-account and per-order PDPA consent checkboxes are enforced before inserts.

### 3.7 Design Choices & Next Improvements
- **PostgreSQL 18 + Field-Level Encryption (`PRIVACY_KEY`):** Separating `crypto.py` and `db.py` lets the database store zero plaintext customer emails, names, tickets, or drafts while preserving fast SQL indexing via keyed HMAC-SHA256 `*_hash` columns.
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

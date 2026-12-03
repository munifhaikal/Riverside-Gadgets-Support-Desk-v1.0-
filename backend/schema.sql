-- Riverside Gadgets Support Desk — PostgreSQL Schema
-- Personal columns ending in _enc store Fernet-encrypted ciphertext (PRIVACY_KEY).
-- Email lookups use keyed HMAC-SHA256 digests (*_hash) without storing plaintext emails.

CREATE TABLE IF NOT EXISTS users (
    user_id           TEXT PRIMARY KEY,
    name_enc          TEXT NOT NULL,
    email_hash        TEXT NOT NULL UNIQUE,
    email_enc         TEXT NOT NULL,
    role              TEXT NOT NULL DEFAULT 'customer',
    password_hash     TEXT NOT NULL,
    pdpa_consent      BOOLEAN NOT NULL DEFAULT FALSE,
    consent_timestamp TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS orders (
    order_id            TEXT PRIMARY KEY,
    customer_name_enc   TEXT NOT NULL,
    customer_email_hash TEXT NOT NULL,
    customer_email_enc  TEXT NOT NULL,
    item                TEXT NOT NULL,
    amount_rm           DOUBLE PRECISION NOT NULL,
    status              TEXT NOT NULL DEFAULT 'processing',
    ordered_days_ago    INTEGER NOT NULL DEFAULT 0,
    delivered_days_ago  INTEGER,
    tracking            TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ,
    pdpa_consent        BOOLEAN NOT NULL DEFAULT TRUE,
    consent_timestamp   TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_orders_email_hash ON orders (customer_email_hash);

CREATE TABLE IF NOT EXISTS cases (
    case_id             TEXT PRIMARY KEY,
    thread_id           TEXT NOT NULL UNIQUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at         TIMESTAMPTZ,
    customer_name_enc   TEXT NOT NULL,
    customer_email_hash TEXT NOT NULL,
    customer_email_enc  TEXT NOT NULL,
    ticket_enc          TEXT NOT NULL,
    order_id            TEXT,
    category            TEXT NOT NULL DEFAULT 'other',
    urgency             TEXT NOT NULL DEFAULT 'normal',
    sentiment           TEXT NOT NULL DEFAULT 'calm',
    refund_requested    BOOLEAN NOT NULL DEFAULT FALSE,
    risks               JSONB NOT NULL DEFAULT '[]'::jsonb,
    draft_enc           TEXT NOT NULL DEFAULT '',
    final_reply_enc     TEXT NOT NULL DEFAULT '',
    outcome             TEXT NOT NULL DEFAULT 'auto',
    status              TEXT NOT NULL DEFAULT 'Completed',
    reviewed_by         TEXT,
    order_summary_enc   TEXT NOT NULL DEFAULT '',
    policy_hits         TEXT NOT NULL DEFAULT '',
    staff_note_enc      TEXT NOT NULL DEFAULT '',
    mail_note_enc       TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_cases_email_hash ON cases (customer_email_hash);
CREATE INDEX IF NOT EXISTS idx_cases_status ON cases (status);
CREATE INDEX IF NOT EXISTS idx_cases_created_at ON cases (created_at DESC);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    email_hash  TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked     BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_sessions_email_hash ON sessions (email_hash);

CREATE TABLE IF NOT EXISTS password_resets (
    reset_session_id TEXT PRIMARY KEY,
    code_hash        TEXT NOT NULL,
    email_hash       TEXT NOT NULL,
    email_enc        TEXT NOT NULL,
    created_at       DOUBLE PRECISION NOT NULL,
    expires_at       DOUBLE PRECISION NOT NULL,
    attempts         INTEGER NOT NULL DEFAULT 0,
    verified         BOOLEAN NOT NULL DEFAULT FALSE,
    used             BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_resets_email_hash ON password_resets (email_hash);

CREATE TABLE IF NOT EXISTS auth_limits (
    id           BIGSERIAL PRIMARY KEY,
    email_hash   TEXT NOT NULL,
    kind         TEXT NOT NULL,
    attempted_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auth_limits_lookup
    ON auth_limits (email_hash, kind, attempted_at);

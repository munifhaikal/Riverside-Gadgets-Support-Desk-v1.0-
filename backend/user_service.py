"""User seeding, PDPA-gated customer registration, login, and role projection backed by PostgreSQL."""

import re
import time
from datetime import datetime

from backend import crypto, db, mailer, security, storage

DEMO_PASSWORD = "12345678"
STAFF_EMAIL = "staff@riverside.test"
STAFF_NAME = "Support Agent (Staff)"

AuthError = security.AuthError
MAX_LOGIN_FAILURES_PER_MIN = security.MAX_LOGIN_FAILURES_PER_MIN
MAX_RESETS_PER_DAY = security.MAX_RESETS_PER_DAY
MAX_RESET_CODE_ATTEMPTS = security.MAX_RESET_CODE_ATTEMPTS
RESET_TOKEN_EXPIRY_MINUTES = security.RESET_TOKEN_EXPIRY_MINUTES
MIN_PASSWORD_LENGTH = security.MIN_PASSWORD_LENGTH
revoke_session = security.revoke_session
cancel_password_reset = security.cancel_password_reset
verify_reset_code = security.verify_reset_code
complete_password_reset = security.complete_password_reset


def _iso_str(val) -> str:
    if isinstance(val, datetime):
        return val.isoformat()
    return val or ""


def _row_to_user(row: dict) -> dict:
    return {
        "user_id": row["user_id"],
        "name": crypto.decrypt_text(row["name_enc"]),
        "email": crypto.decrypt_text(row["email_enc"]),
        "role": row.get("role", "customer"),
        "password_hash": row["password_hash"],
        "pdpa_consent": bool(row.get("pdpa_consent", False)),
        "consent_timestamp": _iso_str(row.get("consent_timestamp")),
        "created_at": _iso_str(row.get("created_at")),
    }


def safe_user(user: dict) -> dict:
    """Return user fields safe to place in session state or UI."""
    return {
        "user_id": user["user_id"],
        "name": user["name"],
        "email": user["email"],
        "role": user.get("role", "customer"),
        "pdpa_consent": user.get("pdpa_consent", False),
        "created_at": user.get("created_at", ""),
    }


def _find_row_by_email(email: str) -> dict | None:
    ehash = crypto.blind_index(security.normalize_email(email))
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE email_hash = %s",
            (ehash,),
        ).fetchone()


def ensure_seed_users() -> list[dict]:
    """Ensure starter customer accounts and EMP-001 staff account exist in PostgreSQL."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY user_id ASC").fetchall()

    now_iso = storage.utc_now_iso()
    if rows:
        users = [_row_to_user(r) for r in rows]
        if not any(
            security.normalize_email(u["email"]) == STAFF_EMAIL for u in users
        ):
            staff_hash = security.hash_password(DEMO_PASSWORD)
            with db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users
                        (user_id, name_enc, email_hash, email_enc, role, password_hash, pdpa_consent, consent_timestamp, created_at)
                    VALUES (%s, %s, %s, %s, 'emp', %s, TRUE, %s, %s)
                    ON CONFLICT (user_id) DO NOTHING
                    """,
                    (
                        "EMP-001",
                        crypto.encrypt_text(STAFF_NAME),
                        crypto.blind_index(STAFF_EMAIL),
                        crypto.encrypt_text(STAFF_EMAIL),
                        staff_hash,
                        now_iso,
                        now_iso,
                    ),
                )
            with db.connect() as conn:
                rows = conn.execute("SELECT * FROM users ORDER BY user_id ASC").fetchall()
            users = [_row_to_user(r) for r in rows]
        return users

    seed_users = storage.read_json("users.json", [])
    demo_hash = security.hash_password(DEMO_PASSWORD)

    to_insert: list[dict] = []
    if seed_users:
        for u in seed_users:
            email = security.normalize_email(u.get("email", ""))
            if not email or not email.endswith(".test"):
                continue
            to_insert.append(
                {
                    "user_id": u["user_id"],
                    "name": u["name"],
                    "email": email,
                    "role": "emp" if email == STAFF_EMAIL else u.get("role", "customer"),
                    "password_hash": u.get("password_hash") or demo_hash,
                    "pdpa_consent": bool(u.get("pdpa_consent", True)),
                    "consent_timestamp": u.get("consent_timestamp") or now_iso,
                    "created_at": u.get("created_at") or now_iso,
                }
            )
    else:
        seen: set[str] = set()
        for order in storage.read_json("orders.json", []):
            email = security.normalize_email(order.get("customer_email", ""))
            if email and email not in seen:
                seen.add(email)
                to_insert.append(
                    {
                        "user_id": f"USR-{len(to_insert) + 1:03d}",
                        "name": order["customer_name"],
                        "email": email,
                        "role": "customer",
                        "password_hash": demo_hash,
                        "pdpa_consent": True,
                        "consent_timestamp": now_iso,
                        "created_at": now_iso,
                    }
                )

    if not any(u["email"] == STAFF_EMAIL for u in to_insert):
        to_insert.append(
            {
                "user_id": "EMP-001",
                "name": STAFF_NAME,
                "email": STAFF_EMAIL,
                "role": "emp",
                "password_hash": demo_hash,
                "pdpa_consent": True,
                "consent_timestamp": now_iso,
                "created_at": now_iso,
            }
        )

    with db.connect() as conn:
        for u in to_insert:
            conn.execute(
                """
                INSERT INTO users
                    (user_id, name_enc, email_hash, email_enc, role, password_hash, pdpa_consent, consent_timestamp, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id) DO NOTHING
                """,
                (
                    u["user_id"],
                    crypto.encrypt_text(u["name"]),
                    crypto.blind_index(u["email"]),
                    crypto.encrypt_text(u["email"]),
                    u["role"],
                    u["password_hash"],
                    u["pdpa_consent"],
                    u["consent_timestamp"],
                    u["created_at"],
                ),
            )
        rows = conn.execute("SELECT * FROM users ORDER BY user_id ASC").fetchall()
    return [_row_to_user(r) for r in rows]


def register_user(
    name: str,
    email: str,
    password: str,
    confirm_password: str,
    pdpa_consent: bool,
) -> dict:
    """Register a new customer account with salted bcrypt hashing and mandatory PDPA consent."""
    ensure_seed_users()
    clean_name = (name or "").strip()
    norm_email = security.normalize_email(email)

    if not clean_name:
        raise AuthError("Full name is required.")
    if not mailer.ONE_ADDRESS.fullmatch(norm_email):
        raise AuthError("Enter a valid email address.")
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise AuthError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )
    if password != confirm_password:
        raise AuthError("Passwords do not match.")
    if pdpa_consent is not True:
        raise AuthError(
            "You must accept the Malaysia PDPA privacy notice before creating an account."
        )
    if _find_row_by_email(norm_email) is not None:
        raise AuthError("An account with this email already exists.")

    now_iso = storage.utc_now_iso()
    ehash = crypto.blind_index(norm_email)
    pw_hash = security.hash_password(password)

    with db.connect() as conn:
        id_rows = conn.execute(
            "SELECT user_id FROM users WHERE user_id LIKE 'USR-%'"
        ).fetchall()
        max_num = max(
            (
                int(m.group(1))
                for r in id_rows
                if (m := re.search(r"(\d+)$", r["user_id"]))
            ),
            default=0,
        )
        next_id = f"USR-{max_num + 1:03d}"
        conn.execute(
            """
            INSERT INTO users
                (user_id, name_enc, email_hash, email_enc, role, password_hash, pdpa_consent, consent_timestamp, created_at)
            VALUES (%s, %s, %s, %s, 'customer', %s, TRUE, %s, %s)
            """,
            (
                next_id,
                crypto.encrypt_text(clean_name),
                ehash,
                crypto.encrypt_text(norm_email),
                pw_hash,
                now_iso,
                now_iso,
            ),
        )

    return safe_user(
        {
            "user_id": next_id,
            "name": clean_name,
            "email": norm_email,
            "role": "customer",
            "pdpa_consent": True,
            "created_at": now_iso,
        }
    )


def login_user(email: str, password: str) -> tuple[str, dict]:
    """Authenticate credentials with 5-attempts/minute rate limiting and issue a session token."""
    ensure_seed_users()
    norm_email = security.normalize_email(email)
    if not mailer.ONE_ADDRESS.fullmatch(norm_email) or not password:
        raise AuthError("Invalid email or password.")

    now = time.time()
    recent_failures = security.check_login_rate_limit(norm_email, now=now)

    row = _find_row_by_email(norm_email)
    user = _row_to_user(row) if row else None
    pw_hash = user["password_hash"] if user else security.DUMMY_HASH
    ok = security.verify_password(password, pw_hash) and user is not None

    if not ok:
        security.record_login_failure(recent_failures, norm_email, now=now)

    security.clear_login_failures(norm_email)
    raw_session = security.create_session(user)
    return raw_session, safe_user(user)


def validate_session(raw_token: str | None) -> dict | None:
    """Return safe user details when raw_token maps to an active PostgreSQL session."""
    ensure_seed_users()
    row = security.lookup_session_user_row(raw_token)
    if not row:
        return None
    return safe_user(_row_to_user(row))


def request_password_reset(email: str) -> dict:
    """Start a session-bound 6-digit password reset flow."""
    ensure_seed_users()
    norm_email = security.normalize_email(email)
    row = _find_row_by_email(norm_email)
    user = _row_to_user(row) if row else None
    return security.request_password_reset(norm_email, user)

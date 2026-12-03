"""Password hashing, PostgreSQL rate limits, encrypted session store, and 6-digit password resets."""

import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime

import bcrypt

from backend import crypto, db, mailer

MAX_LOGIN_FAILURES_PER_MIN = 5
LOGIN_WINDOW_SECONDS = 60
MAX_RESETS_PER_DAY = 3
RESET_WINDOW_SECONDS = 86400
RESET_TOKEN_EXPIRY_MINUTES = 30
MAX_RESET_CODE_ATTEMPTS = 5
MIN_PASSWORD_LENGTH = 8

DUMMY_HASH = bcrypt.hashpw(b"dummy-timing-guard", bcrypt.gensalt(rounds=12)).decode(
    "utf-8"
)


class AuthError(Exception):
    """Raised on validation, authentication, rate-limit, or reset-session errors."""


def normalize_email(email: str) -> str:
    """Normalize an email address to trimmed lowercase."""
    return (email or "").strip().lower()


def sha256_hex(value: str) -> str:
    """Return SHA-256 hex digest of a string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Hash a plaintext password using salted bcrypt (cost 12)."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode(
        "utf-8"
    )


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def check_login_rate_limit(norm_email: str, now: float | None = None) -> list[float]:
    """Enforce sliding-window failed-login limit in PostgreSQL before checking credentials."""
    now_ts = time.time() if now is None else now
    cutoff = now_ts - LOGIN_WINDOW_SECONDS
    ehash = crypto.blind_index(norm_email)
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM auth_limits WHERE email_hash = %s AND kind = 'login' AND attempted_at <= %s",
            (ehash, cutoff),
        )
        rows = conn.execute(
            "SELECT attempted_at FROM auth_limits WHERE email_hash = %s AND kind = 'login' ORDER BY attempted_at ASC",
            (ehash,),
        ).fetchall()
    recent = [float(r["attempted_at"]) for r in rows]
    if len(recent) >= MAX_LOGIN_FAILURES_PER_MIN:
        wait_secs = max(1, int(LOGIN_WINDOW_SECONDS - (now_ts - min(recent))))
        raise AuthError(
            f"Too many wrong password attempts (max {MAX_LOGIN_FAILURES_PER_MIN} per minute). "
            f"Try again in {wait_secs}s."
        )
    return recent


def record_login_failure(
    recent_failures: list[float], norm_email: str, now: float | None = None
) -> None:
    """Record a failed login attempt in PostgreSQL and raise generic AuthError."""
    now_ts = time.time() if now is None else now
    ehash = crypto.blind_index(norm_email)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO auth_limits (email_hash, kind, attempted_at) VALUES (%s, 'login', %s)",
            (ehash, now_ts),
        )
    remaining = MAX_LOGIN_FAILURES_PER_MIN - (len(recent_failures) + 1)
    if remaining > 0:
        raise AuthError(
            f"Invalid email or password ({remaining} attempt(s) left before 1-minute lock)."
        )
    raise AuthError(
        f"Invalid email or password. Maximum {MAX_LOGIN_FAILURES_PER_MIN} attempts reached; wait 60s."
    )


def clear_login_failures(norm_email: str) -> None:
    """Clear login failure history after a successful authentication."""
    ehash = crypto.blind_index(norm_email)
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM auth_limits WHERE email_hash = %s AND kind = 'login'",
            (ehash,),
        )


def create_session(user: dict) -> str:
    """Create and persist an opaque server-side session token in PostgreSQL."""
    raw_session = secrets.token_urlsafe(32)
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, email_hash, created_at, revoked)
            VALUES (%s, %s, %s, NOW(), FALSE)
            """,
            (sha256_hex(raw_session), user["user_id"], crypto.blind_index(user["email"])),
        )
    return raw_session


def lookup_session_user_row(raw_token: str | None) -> dict | None:
    """Return raw user row if raw_token maps to an active unrevoked session."""
    if not raw_token:
        return None
    token_hash = sha256_hex(raw_token)
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT u.*
            FROM sessions s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.token_hash = %s AND s.revoked = FALSE
            """,
            (token_hash,),
        ).fetchone()


def revoke_session(raw_token: str | None) -> None:
    """Revoke the current session token immediately on sign-out."""
    if not raw_token:
        return
    with db.connect() as conn:
        conn.execute(
            "UPDATE sessions SET revoked = TRUE WHERE token_hash = %s AND revoked = FALSE",
            (sha256_hex(raw_token),),
        )


def revoke_all_user_sessions(email: str) -> None:
    """Revoke every active session for an email (called after password reset)."""
    ehash = crypto.blind_index(normalize_email(email))
    with db.connect() as conn:
        conn.execute(
            "UPDATE sessions SET revoked = TRUE WHERE email_hash = %s AND revoked = FALSE",
            (ehash,),
        )


def request_password_reset(email: str, user: dict | None) -> dict:
    """Create a session-bound 6-digit reset code (30-min expiry, max 3 requests/24h)."""
    norm_email = normalize_email(email)
    if not mailer.ONE_ADDRESS.fullmatch(norm_email):
        raise AuthError("Enter a valid email address.")

    now = time.time()
    cutoff = now - RESET_WINDOW_SECONDS
    ehash = crypto.blind_index(norm_email)

    with db.connect() as conn:
        conn.execute(
            "DELETE FROM auth_limits WHERE email_hash = %s AND kind = 'reset' AND attempted_at <= %s",
            (ehash, cutoff),
        )
        cnt_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM auth_limits WHERE email_hash = %s AND kind = 'reset'",
            (ehash,),
        ).fetchone()
        if int(cnt_row["cnt"]) >= MAX_RESETS_PER_DAY:
            raise AuthError(
                f"Daily password reset limit reached (max {MAX_RESETS_PER_DAY} requests per 24 hours)."
            )
        conn.execute(
            "INSERT INTO auth_limits (email_hash, kind, attempted_at) VALUES (%s, 'reset', %s)",
            (ehash, now),
        )

    reset_session_id = secrets.token_urlsafe(24)
    result = {
        "message": (
            f"If an account exists for {norm_email}, a 6-digit verification code "
            f"(valid for {RESET_TOKEN_EXPIRY_MINUTES} minutes while in this session) has been prepared."
        ),
        "reset_session_id": reset_session_id,
        "email": norm_email,
        "email_sent": False,
        "demo_code": None,
    }

    if not user:
        return result

    code = f"{secrets.randbelow(1_000_000):06d}"
    with db.connect() as conn:
        conn.execute(
            "UPDATE password_resets SET used = TRUE WHERE email_hash = %s AND used = FALSE",
            (ehash,),
        )
        conn.execute(
            """
            INSERT INTO password_resets
                (reset_session_id, code_hash, email_hash, email_enc, created_at, expires_at, attempts, verified, used)
            VALUES (%s, %s, %s, %s, %s, %s, 0, FALSE, FALSE)
            """,
            (
                reset_session_id,
                sha256_hex(f"{reset_session_id}:{code}"),
                ehash,
                crypto.encrypt_text(norm_email),
                now,
                now + RESET_TOKEN_EXPIRY_MINUTES * 60,
            ),
        )

    if not norm_email.endswith(".test"):
        try:
            mailer.send_email(
                norm_email,
                "Riverside Gadgets — 6-Digit Password Reset Code",
                (
                    f"Hi {user['name']},\n\n"
                    f"Your 6-digit password reset code is: {code}\n\n"
                    f"Enter this code while you are still in the Forgot Password screen "
                    f"(expires in {RESET_TOKEN_EXPIRY_MINUTES} minutes).\n\n"
                    "If you did not request this, you can safely ignore this email."
                ),
            )
            result["email_sent"] = True
        except mailer.MailError:
            result["email_sent"] = False

    if not result["email_sent"]:
        result["demo_code"] = code

    return result


def cancel_password_reset(reset_session_id: str | None) -> None:
    """Invalidate a session-bound reset code as soon as the user leaves Forgot Password."""
    if not reset_session_id:
        return
    with db.connect() as conn:
        conn.execute(
            "UPDATE password_resets SET used = TRUE WHERE reset_session_id = %s AND used = FALSE",
            (reset_session_id,),
        )


def _load_active_reset(conn, reset_session_id: str | None) -> dict:
    if not reset_session_id:
        raise AuthError(
            "Forgot-password session is missing. Please request a new 6-digit code."
        )
    rec = conn.execute(
        "SELECT * FROM password_resets WHERE reset_session_id = %s",
        (reset_session_id,),
    ).fetchone()
    if not rec:
        raise AuthError(
            "Invalid or expired forgot-password session. Request a new code."
        )
    if rec.get("used"):
        raise AuthError(
            "This reset code is no longer active. Please request a new code."
        )
    if time.time() > float(rec["expires_at"]):
        conn.execute(
            "UPDATE password_resets SET used = TRUE WHERE reset_session_id = %s",
            (reset_session_id,),
        )
        conn.commit()
        raise AuthError(
            "This reset code has expired (30-minute limit). Request a new code."
        )
    if int(rec.get("attempts", 0)) >= MAX_RESET_CODE_ATTEMPTS:
        conn.execute(
            "UPDATE password_resets SET used = TRUE WHERE reset_session_id = %s",
            (reset_session_id,),
        )
        conn.commit()
        raise AuthError("Too many wrong verification codes. Please request a new code.")
    return rec


def verify_reset_code(reset_session_id: str | None, code: str) -> dict:
    """Verify the session-bound 6-digit code before unlocking password update."""
    clean_code = (code or "").strip()
    if not re.fullmatch(r"\d{6}", clean_code):
        raise AuthError("Enter the 6-digit numeric verification code.")

    with db.connect() as conn:
        rec = _load_active_reset(conn, reset_session_id)
        expected_hash = sha256_hex(f"{reset_session_id}:{clean_code}")
        if not hmac.compare_digest(rec["code_hash"], expected_hash):
            attempts = int(rec.get("attempts", 0)) + 1
            left = MAX_RESET_CODE_ATTEMPTS - attempts
            if left <= 0:
                conn.execute(
                    "UPDATE password_resets SET attempts = %s, used = TRUE WHERE reset_session_id = %s",
                    (attempts, reset_session_id),
                )
                conn.commit()
                raise AuthError(
                    "Too many wrong verification codes. Please request a new code."
                )
            conn.execute(
                "UPDATE password_resets SET attempts = %s WHERE reset_session_id = %s",
                (attempts, reset_session_id),
            )
            conn.commit()
            raise AuthError(f"Incorrect 6-digit code ({left} attempt(s) left).")

        conn.execute(
            "UPDATE password_resets SET verified = TRUE WHERE reset_session_id = %s",
            (reset_session_id,),
        )
        email = crypto.decrypt_text(rec["email_enc"])
    return {"email": email, "verified": True}


def complete_password_reset(
    reset_session_id: str | None,
    new_password: str,
    confirm_password: str,
) -> None:
    """Update password hash in PostgreSQL after 6-digit verification and revoke active sessions."""
    with db.connect() as conn:
        rec = _load_active_reset(conn, reset_session_id)
        if not rec.get("verified"):
            raise AuthError(
                "Verify your 6-digit code first before resetting your password."
            )
        if len(new_password or "") < MIN_PASSWORD_LENGTH:
            raise AuthError(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
            )
        if new_password != confirm_password:
            raise AuthError("Passwords do not match.")

        ehash = rec["email_hash"]
        target_email = crypto.decrypt_text(rec["email_enc"])
        updated = conn.execute(
            "UPDATE users SET password_hash = %s WHERE email_hash = %s",
            (hash_password(new_password), ehash),
        ).rowcount
        if not updated:
            raise AuthError("Account not found.")

        conn.execute(
            "UPDATE password_resets SET used = TRUE WHERE reset_session_id = %s",
            (reset_session_id,),
        )
        conn.execute(
            "DELETE FROM auth_limits WHERE email_hash = %s AND kind = 'login'",
            (ehash,),
        )
        conn.execute(
            "UPDATE sessions SET revoked = TRUE WHERE email_hash = %s AND revoked = FALSE",
            (ehash,),
        )

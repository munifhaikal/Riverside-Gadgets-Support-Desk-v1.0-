"""Password hashing, sliding-window rate limits, sessions, and 6-digit password resets."""

import hashlib
import hmac
import re
import secrets
import time

import bcrypt

from backend import mailer, storage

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

USERS_FILE = "users.json"
RESETS_FILE = "password_resets.json"
LIMITS_FILE = "auth_limits.json"
SESSIONS_FILE = "sessions.json"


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


def _load_limits() -> dict:
    data = storage.read_json(LIMITS_FILE, {})
    return {
        "login_failures": data.get("login_failures", {}),
        "reset_requests": data.get("reset_requests", {}),
    }


def _prune_recent(
    timestamps: list[float], window_seconds: int, now: float
) -> list[float]:
    cutoff = now - window_seconds
    return [ts for ts in timestamps if ts > cutoff]


def check_login_rate_limit(norm_email: str, now: float | None = None) -> tuple[dict, list[float]]:
    """Enforce sliding-window failed-login limit before verifying credentials."""
    now_ts = time.time() if now is None else now
    limits = _load_limits()
    recent_failures = _prune_recent(
        limits["login_failures"].get(norm_email, []), LOGIN_WINDOW_SECONDS, now_ts
    )
    if len(recent_failures) >= MAX_LOGIN_FAILURES_PER_MIN:
        wait_secs = max(
            1, int(LOGIN_WINDOW_SECONDS - (now_ts - min(recent_failures)))
        )
        raise AuthError(
            f"Too many wrong password attempts (max {MAX_LOGIN_FAILURES_PER_MIN} per minute). "
            f"Try again in {wait_secs}s."
        )
    return limits, recent_failures


def record_login_failure(
    limits: dict, recent_failures: list[float], norm_email: str, now: float | None = None
) -> None:
    """Record a failed login attempt and raise generic AuthError with remaining tries."""
    now_ts = time.time() if now is None else now
    recent_failures.append(now_ts)
    limits["login_failures"][norm_email] = recent_failures
    storage.write_json(LIMITS_FILE, limits)
    remaining = MAX_LOGIN_FAILURES_PER_MIN - len(recent_failures)
    if remaining > 0:
        raise AuthError(
            f"Invalid email or password ({remaining} attempt(s) left before 1-minute lock)."
        )
    raise AuthError(
        f"Invalid email or password. Maximum {MAX_LOGIN_FAILURES_PER_MIN} attempts reached; wait 60s."
    )


def clear_login_failures(limits: dict, norm_email: str) -> None:
    """Clear login failure history after a successful authentication."""
    limits["login_failures"].pop(norm_email, None)
    storage.write_json(LIMITS_FILE, limits)


def create_session(user: dict) -> str:
    """Create and persist an opaque server-side session token."""
    raw_session = secrets.token_urlsafe(32)
    sessions = storage.read_json(SESSIONS_FILE, [])
    sessions.append(
        {
            "token_hash": sha256_hex(raw_session),
            "user_id": user["user_id"],
            "email": user["email"],
            "created_at": storage.utc_now_iso(),
            "revoked": False,
        }
    )
    storage.write_json(SESSIONS_FILE, sessions)
    return raw_session


def lookup_session_email(raw_token: str | None) -> str | None:
    """Return the authenticated email if raw_token maps to an active server session."""
    if not raw_token:
        return None
    token_hash = sha256_hex(raw_token)
    sessions = storage.read_json(SESSIONS_FILE, [])
    match = next(
        (
            s
            for s in sessions
            if not s.get("revoked") and hmac.compare_digest(s["token_hash"], token_hash)
        ),
        None,
    )
    return match["email"] if match else None


def revoke_session(raw_token: str | None) -> None:
    """Revoke the current session token immediately on sign-out."""
    if not raw_token:
        return
    token_hash = sha256_hex(raw_token)
    sessions = storage.read_json(SESSIONS_FILE, [])
    changed = False
    for s in sessions:
        if hmac.compare_digest(s["token_hash"], token_hash) and not s.get("revoked"):
            s["revoked"] = True
            changed = True
    if changed:
        storage.write_json(SESSIONS_FILE, sessions)


def revoke_all_user_sessions(email: str) -> None:
    """Revoke every active session for an email (called after password reset)."""
    norm_email = normalize_email(email)
    sessions = storage.read_json(SESSIONS_FILE, [])
    changed = False
    for s in sessions:
        if s.get("email") == norm_email and not s.get("revoked"):
            s["revoked"] = True
            changed = True
    if changed:
        storage.write_json(SESSIONS_FILE, sessions)


def request_password_reset(email: str, users: list[dict]) -> dict:
    """Create a session-bound 6-digit reset code (30-min expiry, max 3 requests/24h)."""
    norm_email = normalize_email(email)
    if not mailer.ONE_ADDRESS.fullmatch(norm_email):
        raise AuthError("Enter a valid email address.")

    now = time.time()
    limits = _load_limits()
    recent_resets = _prune_recent(
        limits["reset_requests"].get(norm_email, []), RESET_WINDOW_SECONDS, now
    )
    if len(recent_resets) >= MAX_RESETS_PER_DAY:
        raise AuthError(
            f"Daily password reset limit reached (max {MAX_RESETS_PER_DAY} requests per 24 hours)."
        )

    recent_resets.append(now)
    limits["reset_requests"][norm_email] = recent_resets
    storage.write_json(LIMITS_FILE, limits)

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

    user = next((u for u in users if u["email"] == norm_email), None)
    if not user:
        return result

    code = f"{secrets.randbelow(1_000_000):06d}"
    resets = storage.read_json(RESETS_FILE, [])
    for r in resets:
        if r.get("email") == norm_email and not r.get("used"):
            r["used"] = True

    resets.append(
        {
            "reset_session_id": reset_session_id,
            "code_hash": sha256_hex(f"{reset_session_id}:{code}"),
            "email": norm_email,
            "created_at": now,
            "expires_at": now + RESET_TOKEN_EXPIRY_MINUTES * 60,
            "attempts": 0,
            "verified": False,
            "used": False,
        }
    )
    storage.write_json(RESETS_FILE, resets)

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
    resets = storage.read_json(RESETS_FILE, [])
    changed = False
    for r in resets:
        if r.get("reset_session_id") == reset_session_id and not r.get("used"):
            r["used"] = True
            changed = True
    if changed:
        storage.write_json(RESETS_FILE, resets)


def _load_active_reset(reset_session_id: str | None) -> tuple[list[dict], dict]:
    if not reset_session_id:
        raise AuthError(
            "Forgot-password session is missing. Please request a new 6-digit code."
        )
    resets = storage.read_json(RESETS_FILE, [])
    rec = next(
        (r for r in resets if r.get("reset_session_id") == reset_session_id), None
    )
    if not rec:
        raise AuthError(
            "Invalid or expired forgot-password session. Request a new code."
        )
    if rec.get("used"):
        raise AuthError(
            "This reset code is no longer active. Please request a new code."
        )
    if time.time() > rec["expires_at"]:
        rec["used"] = True
        storage.write_json(RESETS_FILE, resets)
        raise AuthError(
            "This reset code has expired (30-minute limit). Request a new code."
        )
    if rec.get("attempts", 0) >= MAX_RESET_CODE_ATTEMPTS:
        rec["used"] = True
        storage.write_json(RESETS_FILE, resets)
        raise AuthError("Too many wrong verification codes. Please request a new code.")
    return resets, rec


def verify_reset_code(reset_session_id: str | None, code: str) -> dict:
    """Verify the session-bound 6-digit code before unlocking password update."""
    clean_code = (code or "").strip()
    if not re.fullmatch(r"\d{6}", clean_code):
        raise AuthError("Enter the 6-digit numeric verification code.")

    resets, rec = _load_active_reset(reset_session_id)
    expected_hash = sha256_hex(f"{reset_session_id}:{clean_code}")
    if not hmac.compare_digest(rec["code_hash"], expected_hash):
        rec["attempts"] = rec.get("attempts", 0) + 1
        left = MAX_RESET_CODE_ATTEMPTS - rec["attempts"]
        if left <= 0:
            rec["used"] = True
            storage.write_json(RESETS_FILE, resets)
            raise AuthError(
                "Too many wrong verification codes. Please request a new code."
            )
        storage.write_json(RESETS_FILE, resets)
        raise AuthError(f"Incorrect 6-digit code ({left} attempt(s) left).")

    rec["verified"] = True
    storage.write_json(RESETS_FILE, resets)
    return {"email": rec["email"], "verified": True}


def complete_password_reset(
    reset_session_id: str | None,
    new_password: str,
    confirm_password: str,
    users: list[dict],
) -> None:
    """Update password hash after 6-digit verification and revoke active sessions."""
    resets, rec = _load_active_reset(reset_session_id)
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

    target_email = rec["email"]
    updated = False
    for u in users:
        if u["email"] == target_email:
            u["password_hash"] = hash_password(new_password)
            updated = True
            break
    if not updated:
        raise AuthError("Account not found.")
    storage.write_json(USERS_FILE, users)

    rec["used"] = True
    storage.write_json(RESETS_FILE, resets)

    limits = _load_limits()
    limits["login_failures"].pop(target_email, None)
    storage.write_json(LIMITS_FILE, limits)

    revoke_all_user_sessions(target_email)

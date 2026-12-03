"""User seeding, PDPA-gated customer registration, login, and role projection."""

import time

from backend import mailer, security, storage

DEMO_PASSWORD = "12345678"
STAFF_EMAIL = "staff@riverside.test"
STAFF_NAME = "Support Agent (Staff)"

# Re-export commonly needed security symbols & constants for clean caller imports.
AuthError = security.AuthError
MAX_LOGIN_FAILURES_PER_MIN = security.MAX_LOGIN_FAILURES_PER_MIN
MAX_RESETS_PER_DAY = security.MAX_RESETS_PER_DAY
MAX_RESET_CODE_ATTEMPTS = security.MAX_RESET_CODE_ATTEMPTS
RESET_TOKEN_EXPIRY_MINUTES = security.RESET_TOKEN_EXPIRY_MINUTES
MIN_PASSWORD_LENGTH = security.MIN_PASSWORD_LENGTH
revoke_session = security.revoke_session
cancel_password_reset = security.cancel_password_reset
verify_reset_code = security.verify_reset_code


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


def ensure_seed_users() -> list[dict]:
    """Seed users.json from orders.json + default staff account, backfilling missing roles."""
    path = storage.data_path(security.USERS_FILE)
    now_iso = storage.utc_now_iso()
    if path.exists():
        users = storage.read_json(security.USERS_FILE, [])
        changed = False
        for u in users:
            if "role" not in u:
                u["role"] = (
                    "emp"
                    if security.normalize_email(u.get("email", "")) == STAFF_EMAIL
                    else "customer"
                )
                changed = True
        if not any(
            security.normalize_email(u.get("email", "")) == STAFF_EMAIL for u in users
        ):
            users.append(
                {
                    "user_id": "EMP-001",
                    "name": STAFF_NAME,
                    "email": STAFF_EMAIL,
                    "role": "emp",
                    "password_hash": security.hash_password(DEMO_PASSWORD),
                    "pdpa_consent": True,
                    "consent_timestamp": now_iso,
                    "created_at": now_iso,
                }
            )
            changed = True
        if changed:
            storage.write_json(security.USERS_FILE, users)
        return users

    demo_hash = security.hash_password(DEMO_PASSWORD)
    seen: set[str] = set()
    users: list[dict] = []
    for order in storage.read_json("orders.json", []):
        email = security.normalize_email(order.get("customer_email", ""))
        if email and email not in seen:
            seen.add(email)
            users.append(
                {
                    "user_id": f"USR-{len(users) + 1:03d}",
                    "name": order["customer_name"],
                    "email": email,
                    "role": "customer",
                    "password_hash": demo_hash,
                    "pdpa_consent": True,
                    "consent_timestamp": now_iso,
                    "created_at": now_iso,
                }
            )
    users.append(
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
    storage.write_json(security.USERS_FILE, users)
    return users


def register_user(
    name: str,
    email: str,
    password: str,
    confirm_password: str,
    pdpa_consent: bool,
) -> dict:
    """Register a new customer account with salted bcrypt hashing and mandatory PDPA consent."""
    users = ensure_seed_users()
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
    if any(u["email"] == norm_email for u in users):
        raise AuthError("An account with this email already exists.")

    now_iso = storage.utc_now_iso()
    next_id = f"USR-{len(users) + 1:03d}"
    user = {
        "user_id": next_id,
        "name": clean_name,
        "email": norm_email,
        "role": "customer",
        "password_hash": security.hash_password(password),
        "pdpa_consent": True,
        "consent_timestamp": now_iso,
        "created_at": now_iso,
    }
    users.append(user)
    storage.write_json(security.USERS_FILE, users)
    return safe_user(user)


def login_user(email: str, password: str) -> tuple[str, dict]:
    """Authenticate credentials with 5-attempts/minute rate limiting and issue a session token."""
    users = ensure_seed_users()
    norm_email = security.normalize_email(email)
    if not mailer.ONE_ADDRESS.fullmatch(norm_email) or not password:
        raise AuthError("Invalid email or password.")

    now = time.time()
    limits, recent_failures = security.check_login_rate_limit(norm_email, now=now)

    user = next((u for u in users if u["email"] == norm_email), None)
    pw_hash = user["password_hash"] if user else security.DUMMY_HASH
    ok = security.verify_password(password, pw_hash) and user is not None

    if not ok:
        security.record_login_failure(limits, recent_failures, norm_email, now=now)

    security.clear_login_failures(limits, norm_email)
    raw_session = security.create_session(user)
    return raw_session, safe_user(user)


def validate_session(raw_token: str | None) -> dict | None:
    """Return safe user details when raw_token maps to an active server session."""
    email = security.lookup_session_email(raw_token)
    if not email:
        return None
    users = ensure_seed_users()
    user = next((u for u in users if u["email"] == email), None)
    return safe_user(user) if user else None


def request_password_reset(email: str) -> dict:
    """Start a session-bound 6-digit password reset flow."""
    users = ensure_seed_users()
    return security.request_password_reset(email, users)


def complete_password_reset(
    reset_session_id: str | None,
    new_password: str,
    confirm_password: str,
) -> None:
    """Set a new salted bcrypt password after 6-digit code verification."""
    users = ensure_seed_users()
    security.complete_password_reset(reset_session_id, new_password, confirm_password, users)

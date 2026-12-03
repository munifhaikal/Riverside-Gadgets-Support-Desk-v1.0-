"""Order lookup (anti-IDOR ownership check), PDPA creation, and formatting backed by PostgreSQL."""

import re
from datetime import datetime

from backend import crypto, db, storage

RETURN_WINDOWS_DAYS = 30
REFUND_LIMIT_RM = 100.0


def _iso_or_none(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def _row_to_order(row: dict) -> dict:
    out = {
        "order_id": row["order_id"],
        "customer_name": crypto.decrypt_text(row["customer_name_enc"]),
        "customer_email": crypto.decrypt_text(row["customer_email_enc"]),
        "item": row["item"],
        "amount_rm": float(row["amount_rm"]),
        "status": row["status"],
        "ordered_days_ago": int(row["ordered_days_ago"]),
        "delivered_days_ago": (
            int(row["delivered_days_ago"])
            if row.get("delivered_days_ago") is not None
            else None
        ),
        "pdpa_consent": bool(row.get("pdpa_consent", True)),
    }
    if row.get("tracking"):
        out["tracking"] = row["tracking"]
    if row.get("created_at") is not None:
        out["created_at"] = _iso_or_none(row["created_at"])
    if row.get("consent_timestamp") is not None:
        out["consent_timestamp"] = _iso_or_none(row["consent_timestamp"])
    return out


def ensure_seed_orders() -> list[dict]:
    """Seed PostgreSQL orders table once from backend/data/orders.json if empty."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM orders ORDER BY order_id ASC"
        ).fetchall()
    if rows:
        return [_row_to_order(r) for r in rows]

    starter = storage.read_json("orders.json", [])
    with db.connect() as conn:
        for o in starter:
            conn.execute(
                """
                INSERT INTO orders
                    (order_id, customer_name_enc, customer_email_hash, customer_email_enc,
                     item, amount_rm, status, ordered_days_ago, delivered_days_ago,
                     tracking, created_at, pdpa_consent, consent_timestamp)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (order_id) DO NOTHING
                """,
                (
                    o["order_id"],
                    crypto.encrypt_text(o["customer_name"]),
                    crypto.blind_index(o["customer_email"]),
                    crypto.encrypt_text(o["customer_email"].strip().lower()),
                    o["item"],
                    float(o["amount_rm"]),
                    o.get("status", "processing"),
                    int(o.get("ordered_days_ago", 0)),
                    o.get("delivered_days_ago"),
                    o.get("tracking") or "",
                    o.get("created_at"),
                    bool(o.get("pdpa_consent", True)),
                    o.get("consent_timestamp"),
                ),
            )
        rows = conn.execute("SELECT * FROM orders ORDER BY order_id ASC").fetchall()
    return [_row_to_order(r) for r in rows]


def load_orders() -> list[dict]:
    """Return all orders from PostgreSQL."""
    return ensure_seed_orders()


def list_user_orders(email: str) -> list[dict]:
    """Return all orders strictly belonging to the authenticated customer email."""
    target = (email or "").strip().lower()
    if not target:
        return []
    ensure_seed_orders()
    ehash = crypto.blind_index(target)
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM orders
            WHERE customer_email_hash = %s
            ORDER BY ordered_days_ago ASC, created_at DESC NULLS LAST
            """,
            (ehash,),
        ).fetchall()
    return [_row_to_order(r) for r in rows]


def find_order(
    order_id: str | None,
    email: str | None,
    user_orders: list[dict] | None = None,
) -> tuple[dict | None, str]:
    """Look up an order strictly scoped to the signed-in user's email (anti-IDOR)."""
    if not email or not email.strip():
        return None, "unauthenticated"

    mine = list_user_orders(email) if user_orders is None else user_orders
    if order_id and order_id.strip():
        wanted = re.sub(r"\s+", "", order_id).upper()
        for order in mine:
            if order["order_id"].upper() == wanted:
                return order, "verified"
        return None, "mismatch"

    if mine:
        latest = min(mine, key=lambda o: o["ordered_days_ago"])
        return latest, "verified"
    return None, "not_found"


def create_order(
    email: str,
    customer_name: str,
    item: str,
    amount_rm: float,
    pdpa_consent: bool,
) -> dict:
    """Create a new order in PostgreSQL after enforcing explicit per-order PDPA consent."""
    if pdpa_consent is not True:
        raise ValueError(
            "Explicit Malaysia PDPA consent is required before creating a new order."
        )
    clean_item = (item or "").strip()
    if not clean_item:
        raise ValueError("Item name cannot be empty.")
    if amount_rm <= 0:
        raise ValueError("Order amount must be greater than RM 0.00.")

    ensure_seed_orders()
    clean_email = email.strip().lower()
    clean_name = (customer_name or "").strip() or clean_email.split("@")[0]
    now_iso = storage.utc_now_iso()
    rounded_amt = round(float(amount_rm), 2)

    with db.connect() as conn:
        id_rows = conn.execute("SELECT order_id FROM orders").fetchall()
        max_num = max(
            (
                int(m.group(1))
                for r in id_rows
                if (m := re.search(r"(\d+)$", r["order_id"]))
            ),
            default=1000,
        )
        new_id = f"RG-{max_num + 1}"
        conn.execute(
            """
            INSERT INTO orders
                (order_id, customer_name_enc, customer_email_hash, customer_email_enc,
                 item, amount_rm, status, ordered_days_ago, delivered_days_ago,
                 tracking, created_at, pdpa_consent, consent_timestamp)
            VALUES (%s, %s, %s, %s, %s, %s, 'processing', 0, NULL, '', %s, TRUE, %s)
            """,
            (
                new_id,
                crypto.encrypt_text(clean_name),
                crypto.blind_index(clean_email),
                crypto.encrypt_text(clean_email),
                clean_item,
                rounded_amt,
                now_iso,
                now_iso,
            ),
        )

    return {
        "order_id": new_id,
        "customer_name": clean_name,
        "customer_email": clean_email,
        "item": clean_item,
        "amount_rm": rounded_amt,
        "status": "processing",
        "ordered_days_ago": 0,
        "delivered_days_ago": None,
        "created_at": now_iso,
        "pdpa_consent": True,
        "consent_timestamp": now_iso,
    }


def describe_order(order: dict | None) -> str:
    """Format an order record into a concise factual summary for the UI and prompt."""
    if order is None:
        return "No matching order was found for the signed-in account."
    lines = [
        f"Order {order['order_id']}: {order['item']}, RM {order['amount_rm']:.2f}, status {order['status']}.",
        f"Ordered {order['ordered_days_ago']} days ago.",
    ]
    if order.get("tracking"):
        lines.append(f"Tracking number: {order['tracking']}.")
    if order.get("delivered_days_ago") is not None:
        inside = order["delivered_days_ago"] <= RETURN_WINDOWS_DAYS
        lines.append(
            f"Delivered {order['delivered_days_ago']} days ago. Inside the {RETURN_WINDOWS_DAYS}-day return window: {'yes' if inside else 'no'}."
        )
    return " ".join(lines)


def greetings(order: dict | None) -> str:
    """Return a short personalized e-mail greeting line using customer's first name."""
    return f"Hi {order['customer_name'].split()[0]}," if order else "Hi there,"

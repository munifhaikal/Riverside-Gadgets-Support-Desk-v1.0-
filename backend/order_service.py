"""Order lookup (strict anti-IDOR ownership check), creation with PDPA consent, and formatting."""

import re

from backend import storage

RETURN_WINDOWS_DAYS = 30
REFUND_LIMIT_RM = 100.0
ORDERS_FILE = "orders.json"


def load_orders() -> list[dict]:
    """Load all persisted orders from backend/data/orders.json."""
    return storage.read_json(ORDERS_FILE, [])


def list_user_orders(email: str) -> list[dict]:
    """Return all orders strictly belonging to the authenticated customer email."""
    target = (email or "").strip().lower()
    if not target:
        return []
    return [o for o in load_orders() if o.get("customer_email", "").lower() == target]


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
    """Create a new order for the signed-in user after enforcing explicit per-order PDPA consent."""
    if pdpa_consent is not True:
        raise ValueError(
            "Explicit Malaysia PDPA consent is required before creating a new order."
        )
    clean_item = (item or "").strip()
    if not clean_item:
        raise ValueError("Item name cannot be empty.")
    if amount_rm <= 0:
        raise ValueError("Order amount must be greater than RM 0.00.")

    orders = load_orders()
    max_num = max(
        (
            int(m.group(1))
            for o in orders
            if (m := re.search(r"(\d+)$", o.get("order_id", "")))
        ),
        default=1000,
    )
    now_iso = storage.utc_now_iso()
    new_order = {
        "order_id": f"RG-{max_num + 1}",
        "customer_name": (customer_name or "").strip() or email.split("@")[0],
        "customer_email": email.strip().lower(),
        "item": clean_item,
        "amount_rm": round(float(amount_rm), 2),
        "status": "processing",
        "ordered_days_ago": 0,
        "delivered_days_ago": None,
        "created_at": now_iso,
        "pdpa_consent": True,
        "consent_timestamp": now_iso,
    }
    orders.append(new_order)
    storage.write_json(ORDERS_FILE, orders)
    return new_order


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

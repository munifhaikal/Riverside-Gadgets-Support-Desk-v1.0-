"""Idempotently populate backend/data/orders.json and cases.json without modifying users.json."""

import hashlib
import json
import random
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import analytics, order_service, storage, user_service

CUSTOMERS = [
    ("Aisha Rahman", "aisha@example.test"),
    ("Daniel Lim", "daniel@example.test"),
    ("Mei Ling Tan", "mei@example.test"),
    ("Ravi Kumar", "ravi@example.test"),
    ("Sara Ahmad", "sara@example.test"),
]

CATALOG = [
    ("Wireless Keyboard", 89.0),
    ("Laptop Stand", 55.0),
    ("Webcam", 65.0),
    ("Desk Lamp Pro", 95.0),
    ("USB-C Hub", 129.0),
    ("Mechanical Keyboard", 239.0),
    ("Noise-Cancelling Headphones", 329.0),
    ("27-inch Monitor", 749.0),
]

TICKET_TEMPLATES = {
    "shipping": [
        "Hi, can you share the latest courier tracking update for order {oid} ({item})?",
        "My order {oid} ({item}) shows dispatched — when will standard delivery arrive in KL?",
        "Need to confirm shipping ETA for {item} under order {oid}.",
    ],
    "refund": [
        "I'd like to return {item} from order {oid} (RM {amt:.2f}) and request a refund.",
        "Please process a refund of RM {amt:.2f} for {item} (order {oid}).",
        "Changed my mind on {item} ({oid}, RM {amt:.2f}). Can I get a full refund?",
    ],
    "product_issue": [
        "My {item} from order {oid} started flickering / disconnecting intermittently.",
        "Received order {oid} ({item}) with a minor scratch on the housing — can we exchange it?",
        "The charging port on {item} ({oid}) feels loose out of the box.",
    ],
    "account": [
        "How do I update my account password using the 6-digit email verification code?",
        "Can I confirm which orders are currently linked to my customer profile?",
        "Need help updating my delivery contact notes for upcoming orders like {oid}.",
    ],
    "legal": [
        "This delay on {oid} ({item}) is unacceptable — refund RM {amt:.2f} or I will file a bank chargeback!",
        "I am escalating order {oid} to the consumer tribunal and my lawyer if not resolved today.",
    ],
    "other": [
        "Do you provide an official PDF tax invoice for {item} under order {oid}?",
        "Does {item} ({oid}) include a standard local Malaysian 3-pin adapter?",
    ],
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _myt_dt_iso(target_day: date, hour: int, minute: int) -> str:
    local_dt = datetime(
        target_day.year,
        target_day.month,
        target_day.day,
        hour,
        minute,
        tzinfo=storage.MYT,
    )
    return local_dt.astimezone(timezone.utc).isoformat()


def _pick_day_in_month(rng: random.Random, year: int, month: int) -> date:
    dim = 31 if month == 12 else (date(year, month + 1, 1) - timedelta(days=1)).day
    return date(year, month, rng.randint(1, dim))


def main() -> None:
    rng = random.Random(42)
    users_path = storage.data_path("users.json")
    orders_path = storage.data_path("orders.json")
    cases_path = storage.data_path("cases.json")

    users_hash_before = _sha256_file(users_path)
    today = datetime.now(storage.MYT).date()

    existing_orders = json.loads(orders_path.read_text(encoding="utf-8"))
    generated_order_ids = {f"RG-{n}" for n in range(1008, 1068)}
    preserved_orders = [
        o for o in existing_orders if o.get("order_id") not in generated_order_ids
    ]

    order_dates: list[date] = []
    order_dates.extend([today] * 5)
    order_dates.extend([today - timedelta(days=1)] * 5)
    for _ in range(12):
        order_dates.append(today - timedelta(days=rng.randint(2, 29)))
    for m in range(1, 11):
        cnt = 4 if m in (3, 7) else 3
        for _ in range(cnt):
            order_dates.append(_pick_day_in_month(rng, today.year, m))
    for _ in range(6):
        order_dates.append(
            date(today.year - 1, rng.choice([10, 11, 12]), rng.randint(1, 28))
        )

    new_orders: list[dict] = []
    for idx, o_date in enumerate(order_dates, start=1008):
        cust_name, cust_email = CUSTOMERS[(idx - 1008) % len(CUSTOMERS)]
        item_name, amount_rm = rng.choice(CATALOG)
        days_ago = max(0, (today - o_date).days)

        if days_ago == 0:
            status = rng.choices(["processing", "shipped", "in_transit"], weights=[5, 3, 2])[0]
        elif days_ago <= 5:
            status = rng.choices(["shipped", "in_transit", "delivered", "processing"], weights=[3, 3, 2, 2])[0]
        elif days_ago <= 14:
            status = rng.choices(["delivered", "in_transit", "shipped", "cancelled"], weights=[6, 2, 1, 1])[0]
        else:
            status = rng.choices(["delivered", "cancelled"], weights=[9, 1])[0]

        delivered_days_ago = None
        if status == "delivered":
            transit = min(days_ago, rng.randint(2, 5))
            delivered_days_ago = max(0, days_ago - transit)

        created_iso = _myt_dt_iso(o_date, rng.randint(8, 20), rng.randint(0, 59))
        order_rec: dict = {
            "order_id": f"RG-{idx}",
            "customer_name": cust_name,
            "customer_email": cust_email,
            "item": item_name,
            "amount_rm": amount_rm,
            "status": status,
            "ordered_days_ago": days_ago,
            "delivered_days_ago": delivered_days_ago,
            "created_at": created_iso,
            "pdpa_consent": True,
            "consent_timestamp": created_iso,
        }
        if status in ("shipped", "in_transit"):
            order_rec["tracking"] = f"MYPOST-{56000 + idx}"
        new_orders.append(order_rec)

    all_orders = preserved_orders + new_orders
    orders_path.write_text(json.dumps(all_orders, indent=2) + "\n", encoding="utf-8")

    orders_by_email: dict[str, list[dict]] = {}
    for o in all_orders:
        orders_by_email.setdefault(o["customer_email"].lower(), []).append(o)

    existing_cases = json.loads(cases_path.read_text(encoding="utf-8"))
    preserved_cases = [
        c
        for c in existing_cases
        if not str(c.get("thread_id", "")).startswith("pop-case-")
    ]
    max_case_num = max(
        (
            int(m.group(1))
            for c in preserved_cases
            if (m := re.search(r"(\d+)$", c.get("case_id", "")))
        ),
        default=1000,
    )

    case_specs_dates: list[tuple[date, bool]] = []
    for i in range(10):
        case_specs_dates.append((today, i < 3))
    for _ in range(10):
        case_specs_dates.append((today - timedelta(days=1), False))
    for _ in range(24):
        case_specs_dates.append((today - timedelta(days=rng.randint(2, 29)), False))
    for m in range(1, 11):
        cnt = 6 if m in (2, 4, 6, 8, 9, 10) else 5
        for _ in range(cnt):
            case_specs_dates.append((_pick_day_in_month(rng, today.year, m), False))
    for _ in range(10):
        case_specs_dates.append(
            (date(today.year - 1, rng.choice([10, 11, 12]), rng.randint(1, 28)), False)
        )

    categories = ["shipping", "refund", "product_issue", "account", "legal", "other"]
    cat_weights = [26, 26, 20, 11, 8, 9]

    generated_cases: list[dict] = []
    for offset, (c_date, force_pending) in enumerate(case_specs_dates, start=1):
        case_num = max_case_num + offset
        cust_name, cust_email = CUSTOMERS[(offset - 1) % len(CUSTOMERS)]
        eligible_orders = [
            o
            for o in orders_by_email.get(cust_email, [])
            if o["ordered_days_ago"] >= max(0, (today - c_date).days)
        ] or orders_by_email.get(cust_email, [])
        order = rng.choice(eligible_orders)

        category = (
            rng.choice(["refund", "legal", "product_issue"])
            if force_pending
            else rng.choices(categories, weights=cat_weights)[0]
        )
        refund_requested = (
            True
            if category == "refund"
            else (
                rng.random() < 0.55
                if category in ("product_issue", "legal")
                else False
            )
        )

        if category == "legal":
            urgency = rng.choices(["high", "normal"], weights=[8, 2])[0]
            sentiment = rng.choices(["angry", "frustrated"], weights=[7, 3])[0]
        elif force_pending:
            urgency = rng.choices(["high", "normal"], weights=[6, 4])[0]
            sentiment = rng.choices(["angry", "frustrated", "calm"], weights=[4, 4, 2])[0]
        else:
            urgency = rng.choices(["low", "normal", "high"], weights=[32, 48, 20])[0]
            sentiment = rng.choices(["calm", "frustrated", "angry"], weights=[55, 29, 16])[0]

        risks: list[str] = []
        if category == "legal":
            risks.append("Legal or chargeback threat")
        if sentiment == "angry":
            risks.append("Angry customer")
        if urgency == "high":
            risks.append("High urgency")
        if refund_requested and order["amount_rm"] > order_service.REFUND_LIMIT_RM:
            risks.append(
                f"Refund of RM {order['amount_rm']:.2f} is above the RM {int(order_service.REFUND_LIMIT_RM)} agent limit"
            )
        if force_pending and not risks:
            risks.append("Escalated for staff review")

        first_name = cust_name.split()[0]
        ticket_text = rng.choice(TICKET_TEMPLATES[category]).format(
            oid=order["order_id"],
            item=order["item"],
            amt=order["amount_rm"],
        )
        draft_text = (
            f"Hi {first_name}, thank you for contacting Riverside Gadgets about order {order['order_id']} "
            f"({order['item']}, RM {order['amount_rm']:.2f}). "
            f"We have reviewed your {category.replace('_', ' ')} request under our 30-day policy and will update you promptly."
        )

        created_hr = rng.randint(8, 17)
        created_min = rng.randint(0, 40)
        created_iso = _myt_dt_iso(c_date, created_hr, created_min)

        if force_pending:
            status = "Pending"
            outcome = "pending_approval"
            resolved_at = None
            final_reply = ""
            reviewed_by = None
            mail_note = ""
        else:
            status = "Completed"
            resolved_at = _myt_dt_iso(c_date, created_hr, created_min + rng.randint(2, 18))
            if not risks:
                outcome = "auto"
                final_reply = draft_text
                reviewed_by = None
                mail_note = f"Simulated email delivery to {cust_email} (demo .test address)."
            elif (category == "legal" and rng.random() < 0.55) or rng.random() < 0.14:
                outcome = "staff_rejected"
                final_reply = ""
                reviewed_by = user_service.STAFF_EMAIL
                mail_note = "Escalated to team lead. No reply was sent."
            else:
                outcome = "staff_approved"
                final_reply = draft_text
                reviewed_by = user_service.STAFF_EMAIL
                mail_note = f"Simulated email delivery to {cust_email} (demo .test address)."

        generated_cases.append(
            {
                "case_id": f"CASE-{case_num}",
                "thread_id": f"pop-case-{offset:04d}",
                "created_at": created_iso,
                "resolved_at": resolved_at,
                "customer_name": cust_name,
                "customer_email": cust_email,
                "ticket": ticket_text,
                "order_id": order["order_id"],
                "category": category,
                "urgency": urgency,
                "sentiment": sentiment,
                "refund_requested": refund_requested,
                "risks": risks,
                "draft": draft_text,
                "final_reply": final_reply,
                "outcome": outcome,
                "status": status,
                "reviewed_by": reviewed_by,
                "order_summary": order_service.describe_order(order),
                "policy_hits": "",
                "staff_note": "",
                "mail_note": mail_note,
            }
        )

    all_cases = preserved_cases + generated_cases
    cases_path.write_text(json.dumps(all_cases, indent=2) + "\n", encoding="utf-8")

    users_hash_after = _sha256_file(users_path)
    assert users_hash_before == users_hash_after, "users.json hash changed!"
    print(f"users.json untouched ({users_hash_after[:16]}...)")
    print(f"Orders: {len(all_orders)} | Cases: {len(all_cases)} (Pending: {sum(1 for c in all_cases if c['status'] == 'Pending')})")


if __name__ == "__main__":
    main()

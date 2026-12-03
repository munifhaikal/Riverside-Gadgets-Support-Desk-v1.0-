"""Persistent support case storage, starter case seeding, and staff queue resolution."""

import re
from datetime import datetime, timedelta, timezone

from backend import order_service, storage

CASES_FILE = "cases.json"


def _seed_ts(days_ago: int, hour_myt: int, minute_myt: int = 0) -> str:
    now_myt = datetime.now(storage.MYT)
    target_day = now_myt.date() - timedelta(days=days_ago)
    local_dt = datetime(
        target_day.year,
        target_day.month,
        target_day.day,
        hour_myt,
        minute_myt,
        tzinfo=storage.MYT,
    )
    return local_dt.astimezone(timezone.utc).isoformat()


def ensure_seed_cases() -> list[dict]:
    """Seed cases.json once if missing or empty with starter Completed and Pending cases."""
    cases = storage.read_json(CASES_FILE, [])
    if cases:
        return cases

    seed_specs = [
        {
            "case_id": "CASE-1001",
            "thread_id": "seed-case-1001",
            "days_ago": 0,
            "hour": 9,
            "resolved_min": None,
            "customer_name": "Daniel Lim",
            "customer_email": "daniel@example.test",
            "ticket": "My Smart Lamp Mini (RG-1002) flickers whenever I dim it below 20%. I want a full RM 149.00 refund immediately!",
            "order_id": "RG-1002",
            "category": "refund",
            "urgency": "high",
            "sentiment": "angry",
            "refund_requested": True,
            "risks": ["Angry customer", "High urgency", "Refund of RM 149.00 is above the RM 100 agent limit"],
            "draft": "Hi Daniel, I'm very sorry your Smart Lamp Mini from order RG-1002 is flickering. Please reply with a short clip so our team can assist.",
            "final_reply": "",
            "outcome": "pending_approval",
            "status": "Pending",
            "order_summary": "Order RG-1002: Smart Lamp Mini, RM 149.00, status delivered.",
        },
        {
            "case_id": "CASE-1002",
            "thread_id": "seed-case-1002",
            "days_ago": 0,
            "hour": 10,
            "resolved_min": None,
            "customer_name": "Aisha Rahman",
            "customer_email": "aisha@example.test",
            "ticket": "I dropped my Wireless Earbuds (RG-1001) and one side stopped working. Refund RM 199.00 or I'll file a bank chargeback.",
            "order_id": "RG-1001",
            "category": "legal",
            "urgency": "high",
            "sentiment": "frustrated",
            "refund_requested": True,
            "risks": ["Legal or chargeback threat", "High urgency", "Refund of RM 199.00 is above the RM 100 agent limit"],
            "draft": "Hi Aisha, thank you for reaching out regarding order RG-1001. A senior support specialist has reviewed your request.",
            "final_reply": "",
            "outcome": "pending_approval",
            "status": "Pending",
            "order_summary": "Order RG-1001: Wireless Earbuds, RM 199.00, status delivered.",
        },
        {
            "case_id": "CASE-1003",
            "thread_id": "seed-case-1003",
            "days_ago": 0,
            "hour": 8,
            "resolved_min": 5,
            "customer_name": "Mei Ling Tan",
            "customer_email": "mei@example.test",
            "ticket": "Can I get the tracking status for my USB-C Hub order RG-1003?",
            "order_id": "RG-1003",
            "category": "shipping",
            "urgency": "normal",
            "sentiment": "calm",
            "refund_requested": False,
            "risks": [],
            "draft": "Hi Mei, your USB-C Hub (RG-1003) is shipped under tracking MYPOST-55821.",
            "final_reply": "Hi Mei, your USB-C Hub (RG-1003) is shipped under tracking MYPOST-55821.",
            "outcome": "auto",
            "status": "Completed",
            "order_summary": "Order RG-1003: USB-C Hub, RM 129.00, status shipped.",
        },
        {
            "case_id": "CASE-1004",
            "thread_id": "seed-case-1004",
            "days_ago": 0,
            "hour": 9,
            "resolved_min": 2,
            "customer_name": "Sara Ahmad",
            "customer_email": "sara@example.test",
            "ticket": "The Laptop Stand (RG-1005) wobble is minor, can I refund RM 55?",
            "order_id": "RG-1005",
            "category": "product_issue",
            "urgency": "normal",
            "sentiment": "calm",
            "refund_requested": True,
            "risks": [],
            "draft": "Hi Sara, your refund for order RG-1005 (RM 55.00) is approved within our 30-day window.",
            "final_reply": "Hi Sara, your refund for order RG-1005 (RM 55.00) is approved within our 30-day window.",
            "outcome": "auto",
            "status": "Completed",
            "order_summary": "Order RG-1005: Laptop Stand, RM 55.00, status processing.",
        },
        {
            "case_id": "CASE-1005",
            "thread_id": "seed-case-1005",
            "days_ago": 0,
            "hour": 11,
            "resolved_min": 18,
            "customer_name": "Ravi Kumar",
            "customer_email": "ravi@example.test",
            "ticket": "Need replacement check on order RG-1004.",
            "order_id": "RG-1004",
            "category": "refund",
            "urgency": "normal",
            "sentiment": "frustrated",
            "refund_requested": True,
            "risks": ["Manual check"],
            "draft": "Hi Ravi, our support team reviewed order RG-1004 and confirmed your refund.",
            "final_reply": "Hi Ravi, our support team reviewed order RG-1004 and confirmed your refund.",
            "outcome": "staff_approved",
            "status": "Completed",
            "reviewed_by": "staff@riverside.test",
            "order_summary": "Order RG-1004: Webcam, RM 65.00, status delivered.",
        },
        {
            "case_id": "CASE-1006",
            "thread_id": "seed-case-1006",
            "days_ago": 1,
            "hour": 10,
            "resolved_min": 1,
            "customer_name": "Mei Ling Tan",
            "customer_email": "mei@example.test",
            "ticket": "How many working days does standard delivery take in Malaysia?",
            "order_id": "RG-1003",
            "category": "shipping",
            "urgency": "low",
            "sentiment": "calm",
            "refund_requested": False,
            "risks": [],
            "draft": "Hi Mei, standard shipping takes 3-5 working days.",
            "final_reply": "Hi Mei, standard shipping takes 3-5 working days.",
            "outcome": "auto",
            "status": "Completed",
            "order_summary": "Order RG-1003: USB-C Hub, RM 129.00.",
        },
        {
            "case_id": "CASE-1007",
            "thread_id": "seed-case-1007",
            "days_ago": 1,
            "hour": 14,
            "resolved_min": 2,
            "customer_name": "Sara Ahmad",
            "customer_email": "sara@example.test",
            "ticket": "How do I update my login password safely?",
            "order_id": "RG-1005",
            "category": "account",
            "urgency": "low",
            "sentiment": "calm",
            "refund_requested": False,
            "risks": [],
            "draft": "Hi Sara, use Forgot password on the sign-in page.",
            "final_reply": "Hi Sara, use Forgot password on the sign-in page.",
            "outcome": "auto",
            "status": "Completed",
            "order_summary": "Order RG-1005: Laptop Stand, RM 55.00.",
        },
        {
            "case_id": "CASE-1008",
            "thread_id": "seed-case-1008",
            "days_ago": 1,
            "hour": 16,
            "resolved_min": 22,
            "customer_name": "Daniel Lim",
            "customer_email": "daniel@example.test",
            "ticket": "Box arrived dented for RG-1002.",
            "order_id": "RG-1002",
            "category": "product_issue",
            "urgency": "normal",
            "sentiment": "frustrated",
            "refund_requested": True,
            "risks": ["Refund above RM 100 limit"],
            "draft": "Hi Daniel, we can replace or inspect order RG-1002.",
            "final_reply": "Hi Daniel, we can replace or inspect order RG-1002.",
            "outcome": "staff_approved",
            "status": "Completed",
            "reviewed_by": "staff@riverside.test",
            "order_summary": "Order RG-1002: 27-inch Monitor, RM 749.00.",
        },
        {
            "case_id": "CASE-1009",
            "thread_id": "seed-case-1009",
            "days_ago": 3,
            "hour": 11,
            "resolved_min": 2,
            "customer_name": "Mei Ling Tan",
            "customer_email": "mei@example.test",
            "ticket": "Do you include a printed tax invoice?",
            "order_id": "RG-1003",
            "category": "other",
            "urgency": "low",
            "sentiment": "calm",
            "refund_requested": False,
            "risks": [],
            "draft": "Hi Mei, invoices are emailed after dispatch.",
            "final_reply": "Hi Mei, invoices are emailed after dispatch.",
            "outcome": "auto",
            "status": "Completed",
            "order_summary": "Order RG-1003: USB-C Hub, RM 129.00.",
        },
        {
            "case_id": "CASE-1010",
            "thread_id": "seed-case-1010",
            "days_ago": 5,
            "hour": 15,
            "resolved_min": 35,
            "customer_name": "Aisha Rahman",
            "customer_email": "aisha@example.test",
            "ticket": "Check order RG-1002 or I will contact my lawyer.",
            "order_id": None,
            "category": "legal",
            "urgency": "high",
            "sentiment": "angry",
            "refund_requested": False,
            "risks": ["Legal or chargeback threat", "Angry customer"],
            "draft": "Hi Aisha, under Malaysia PDPA we only share orders linked to your account.",
            "final_reply": "",
            "outcome": "staff_rejected",
            "status": "Completed",
            "reviewed_by": "staff@riverside.test",
            "order_summary": "No matching order was found for the signed-in account.",
        },
        {
            "case_id": "CASE-1011",
            "thread_id": "seed-case-1011",
            "days_ago": 9,
            "hour": 10,
            "resolved_min": 1,
            "customer_name": "Ravi Kumar",
            "customer_email": "ravi@example.test",
            "ticket": "Can I change my delivery phone number?",
            "order_id": "RG-1004",
            "category": "account",
            "urgency": "low",
            "sentiment": "calm",
            "refund_requested": False,
            "risks": [],
            "draft": "Hi Ravi, reply with your updated phone number after sign-in.",
            "final_reply": "Hi Ravi, reply with your updated phone number after sign-in.",
            "outcome": "auto",
            "status": "Completed",
            "order_summary": "Order RG-1004: Webcam, RM 65.00.",
        },
        {
            "case_id": "CASE-1012",
            "thread_id": "seed-case-1012",
            "days_ago": 10,
            "hour": 13,
            "resolved_min": 14,
            "customer_name": "Aisha Rahman",
            "customer_email": "aisha@example.test",
            "ticket": "Requesting return label for RG-1001.",
            "order_id": "RG-1001",
            "category": "refund",
            "urgency": "normal",
            "sentiment": "calm",
            "refund_requested": True,
            "risks": ["Manual check"],
            "draft": "Hi Aisha, return label prepared for order RG-1001.",
            "final_reply": "Hi Aisha, return label prepared for order RG-1001.",
            "outcome": "staff_approved",
            "status": "Completed",
            "reviewed_by": "staff@riverside.test",
            "order_summary": "Order RG-1001: Wireless Keyboard, RM 89.00.",
        },
    ]

    seeded: list[dict] = []
    for spec in seed_specs:
        seeded.append(
            {
                "case_id": spec["case_id"],
                "thread_id": spec["thread_id"],
                "created_at": _seed_ts(spec["days_ago"], spec["hour"], 0),
                "resolved_at": (
                    _seed_ts(spec["days_ago"], spec["hour"], spec["resolved_min"])
                    if spec["resolved_min"] is not None
                    else None
                ),
                "customer_name": spec["customer_name"],
                "customer_email": spec["customer_email"],
                "ticket": spec["ticket"],
                "order_id": spec["order_id"],
                "category": spec["category"],
                "urgency": spec["urgency"],
                "sentiment": spec["sentiment"],
                "refund_requested": spec["refund_requested"],
                "risks": spec["risks"],
                "draft": spec["draft"],
                "final_reply": spec["final_reply"],
                "outcome": spec["outcome"],
                "status": spec["status"],
                "reviewed_by": spec.get("reviewed_by"),
                "order_summary": spec["order_summary"],
                "policy_hits": "",
                "staff_note": "",
                "mail_note": "",
            }
        )
    storage.write_json(CASES_FILE, seeded)
    return seeded


def record_case(
    thread_id: str,
    values: dict,
    customer_name: str,
    customer_email: str,
    pending_reasons: list[str] | None = None,
) -> dict:
    """Persist or update a support case run in cases.json for dashboard and staff review."""
    cases = ensure_seed_cases()
    decision = values.get("decision") or ""
    is_pending = bool(pending_reasons) or (
        bool(values.get("needs_human")) and not decision
    )

    if is_pending:
        status = "Pending"
        outcome = "pending_approval"
        resolved_at = None
        final_reply = ""
    else:
        status = "Completed"
        resolved_at = storage.utc_now_iso()
        if decision == "rejected":
            outcome = "staff_rejected"
            final_reply = ""
        elif decision in ("approved", "edited"):
            outcome = "staff_approved"
            final_reply = values.get("final_reply") or ""
        else:
            outcome = "auto"
            final_reply = values.get("final_reply") or values.get("draft") or ""

    order = values.get("order")
    existing = next((c for c in cases if c["thread_id"] == thread_id), None)
    if existing is None:
        max_num = max(
            (
                int(m.group(1))
                for c in cases
                if (m := re.search(r"(\d+)$", c.get("case_id", "")))
            ),
            default=1000,
        )
        case_id = f"CASE-{max_num + 1}"
        created_at = storage.utc_now_iso()
    else:
        case_id = existing["case_id"]
        created_at = existing["created_at"]

    record = {
        "case_id": case_id,
        "thread_id": thread_id,
        "created_at": created_at,
        "resolved_at": resolved_at,
        "customer_name": (customer_name or "").strip() or customer_email.split("@")[0],
        "customer_email": (customer_email or "").strip().lower(),
        "ticket": values.get("ticket", ""),
        "order_id": order.get("order_id") if isinstance(order, dict) else None,
        "category": values.get("category") or "other",
        "urgency": values.get("urgency") or "normal",
        "sentiment": values.get("sentiment") or "calm",
        "refund_requested": bool(values.get("refund_requested", False)),
        "risks": list(pending_reasons or values.get("risk_reasons") or []),
        "draft": values.get("draft") or "",
        "final_reply": final_reply,
        "outcome": outcome,
        "status": status,
        "reviewed_by": existing.get("reviewed_by") if existing else None,
        "order_summary": order_service.describe_order(order),
        "policy_hits": values.get("policy") or "",
        "staff_note": existing.get("staff_note", "") if existing else "",
        "mail_note": values.get("delivery") or "",
    }
    if existing is not None:
        cases[cases.index(existing)] = record
    else:
        cases.append(record)
    storage.write_json(CASES_FILE, cases)
    return record


def resolve_case(
    thread_id: str,
    action: str,
    final_reply: str = "",
    staff_email: str = "",
    note: str = "",
    mail_note: str = "",
) -> dict | None:
    """Resolve a pending approval case after staff approval or rejection."""
    cases = ensure_seed_cases()
    for case in cases:
        if case["thread_id"] == thread_id or case["case_id"] == thread_id:
            case["status"] = "Completed"
            case["resolved_at"] = storage.utc_now_iso()
            case["reviewed_by"] = (staff_email or "").strip().lower() or None
            case["staff_note"] = (note or "").strip()
            if action == "reject":
                case["outcome"] = "staff_rejected"
                case["final_reply"] = ""
                case["mail_note"] = mail_note or "Escalated to team lead. No reply was sent."
            else:
                case["outcome"] = "staff_approved"
                case["final_reply"] = (final_reply or case.get("draft") or "").strip()
                case["mail_note"] = mail_note
            storage.write_json(CASES_FILE, cases)
            return case
    return None


def list_pending_cases() -> list[dict]:
    """Return all support cases awaiting staff approval, newest first."""
    return sorted(
        [c for c in ensure_seed_cases() if c.get("status") == "Pending"],
        key=lambda c: c.get("created_at", ""),
        reverse=True,
    )

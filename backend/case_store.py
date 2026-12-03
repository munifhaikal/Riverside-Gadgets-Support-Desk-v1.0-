"""Persistent support case storage in PostgreSQL with Fernet-encrypted customer fields."""

import re
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from backend import crypto, db, order_service, storage


def _iso_or_none(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def _row_to_case(row: dict) -> dict:
    return {
        "case_id": row["case_id"],
        "thread_id": row["thread_id"],
        "created_at": _iso_or_none(row.get("created_at")) or "",
        "resolved_at": _iso_or_none(row.get("resolved_at")),
        "customer_name": crypto.decrypt_text(row["customer_name_enc"]),
        "customer_email": crypto.decrypt_text(row["customer_email_enc"]),
        "ticket": crypto.decrypt_text(row["ticket_enc"]),
        "order_id": row.get("order_id"),
        "category": row.get("category", "other"),
        "urgency": row.get("urgency", "normal"),
        "sentiment": row.get("sentiment", "calm"),
        "refund_requested": bool(row.get("refund_requested", False)),
        "risks": list(row.get("risks") or []),
        "draft": crypto.decrypt_text(row.get("draft_enc", "")),
        "final_reply": crypto.decrypt_text(row.get("final_reply_enc", "")),
        "outcome": row.get("outcome", "auto"),
        "status": row.get("status", "Completed"),
        "reviewed_by": row.get("reviewed_by"),
        "order_summary": crypto.decrypt_text(row.get("order_summary_enc", "")),
        "policy_hits": row.get("policy_hits", ""),
        "staff_note": crypto.decrypt_text(row.get("staff_note_enc", "")),
        "mail_note": crypto.decrypt_text(row.get("mail_note_enc", "")),
    }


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


def _fallback_seed_cases() -> list[dict]:
    specs = [
        (
            "CASE-1001",
            "seed-case-1001",
            0,
            9,
            None,
            "Daniel Lim",
            "daniel@example.test",
            "My Monitor (RG-1002) flickers on dim levels. Refund RM 749.00!",
            "RG-1002",
            "refund",
            "high",
            "angry",
            True,
            ["Angry customer", "High urgency", "Refund above RM 100 limit"],
            "Hi Daniel, our team is reviewing your refund request for order RG-1002.",
            "",
            "pending_approval",
            "Pending",
            None,
        ),
        (
            "CASE-1002",
            "seed-case-1002",
            0,
            10,
            None,
            "Aisha Rahman",
            "aisha@example.test",
            "Keyboard stopped working, fix it or chargeback!",
            "RG-1001",
            "legal",
            "high",
            "frustrated",
            True,
            ["Legal or chargeback threat"],
            "Hi Aisha, our specialist team has received your case.",
            "",
            "pending_approval",
            "Pending",
            None,
        ),
        (
            "CASE-1003",
            "seed-case-1003",
            0,
            8,
            5,
            "Mei Ling Tan",
            "mei@example.test",
            "Where is my USB-C Hub RG-1003?",
            "RG-1003",
            "shipping",
            "normal",
            "calm",
            False,
            [],
            "Hi Mei, tracking number is MYPOST-55821.",
            "Hi Mei, tracking number is MYPOST-55821.",
            "auto",
            "Completed",
            None,
        ),
        (
            "CASE-1004",
            "seed-case-1004",
            1,
            10,
            2,
            "Sara Ahmad",
            "sara@example.test",
            "How do I reset my password?",
            "RG-1005",
            "account",
            "low",
            "calm",
            False,
            [],
            "Use Forgot password on login.",
            "Use Forgot password on login.",
            "auto",
            "Completed",
            None,
        ),
    ]
    return [
        {
            "case_id": cid,
            "thread_id": tid,
            "created_at": _seed_ts(days_ago, hr, 0),
            "resolved_at": _seed_ts(days_ago, hr, rmin) if rmin is not None else None,
            "customer_name": cname,
            "customer_email": cemail,
            "ticket": ticket,
            "order_id": oid,
            "category": cat,
            "urgency": urg,
            "sentiment": sent,
            "refund_requested": ref,
            "risks": risks,
            "draft": draft,
            "final_reply": final_reply,
            "outcome": outcome,
            "status": status,
            "reviewed_by": rev,
            "order_summary": "",
            "policy_hits": "",
            "staff_note": "",
            "mail_note": "",
        }
        for cid, tid, days_ago, hr, rmin, cname, cemail, ticket, oid, cat, urg, sent, ref, risks, draft, final_reply, outcome, status, rev in specs
    ]


def _insert_case_row(conn, c: dict) -> None:
    conn.execute(
        """
        INSERT INTO cases
            (case_id, thread_id, created_at, resolved_at, customer_name_enc, customer_email_hash,
             customer_email_enc, ticket_enc, order_id, category, urgency, sentiment,
             refund_requested, risks, draft_enc, final_reply_enc, outcome, status,
             reviewed_by, order_summary_enc, policy_hits, staff_note_enc, mail_note_enc)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (thread_id) DO NOTHING
        """,
        (
            c["case_id"],
            c["thread_id"],
            c["created_at"],
            c.get("resolved_at"),
            crypto.encrypt_text(c.get("customer_name", "")),
            crypto.blind_index(c.get("customer_email", "")),
            crypto.encrypt_text(c.get("customer_email", "").strip().lower()),
            crypto.encrypt_text(c.get("ticket", "")),
            c.get("order_id"),
            c.get("category", "other"),
            c.get("urgency", "normal"),
            c.get("sentiment", "calm"),
            bool(c.get("refund_requested", False)),
            Jsonb(list(c.get("risks") or [])),
            crypto.encrypt_text(c.get("draft", "")),
            crypto.encrypt_text(c.get("final_reply", "")),
            c.get("outcome", "auto"),
            c.get("status", "Completed"),
            c.get("reviewed_by"),
            crypto.encrypt_text(c.get("order_summary", "")),
            c.get("policy_hits", ""),
            crypto.encrypt_text(c.get("staff_note", "")),
            crypto.encrypt_text(c.get("mail_note", "")),
        ),
    )


def ensure_seed_cases() -> list[dict]:
    """Seed PostgreSQL cases table once from backend/data/cases.json if empty."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM cases ORDER BY created_at DESC").fetchall()
    if rows:
        return [_row_to_case(r) for r in rows]

    starter = storage.read_json("cases.json", []) or _fallback_seed_cases()
    with db.connect() as conn:
        for c in starter:
            _insert_case_row(conn, c)
        rows = conn.execute("SELECT * FROM cases ORDER BY created_at DESC").fetchall()
    return [_row_to_case(r) for r in rows]


def load_all_cases(customer_email: str | None = None) -> list[dict]:
    """Return cases from PostgreSQL ordered newest first, optionally scoped to one email."""
    ensure_seed_cases()
    target = (customer_email or "").strip().lower()
    with db.connect() as conn:
        if target:
            rows = conn.execute(
                "SELECT * FROM cases WHERE customer_email_hash = %s ORDER BY created_at DESC",
                (crypto.blind_index(target),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM cases ORDER BY created_at DESC"
            ).fetchall()
    return [_row_to_case(r) for r in rows]


def record_case(
    thread_id: str,
    values: dict,
    customer_name: str,
    customer_email: str,
    pending_reasons: list[str] | None = None,
) -> dict:
    """Persist or update a support case run in PostgreSQL."""
    ensure_seed_cases()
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
    clean_name = (customer_name or "").strip() or customer_email.split("@")[0]
    clean_email = (customer_email or "").strip().lower()
    risks = list(pending_reasons or values.get("risk_reasons") or [])
    order_summary = order_service.describe_order(order)
    draft_txt = values.get("draft") or ""
    delivery_txt = values.get("delivery") or ""

    with db.connect() as conn:
        existing = conn.execute(
            "SELECT * FROM cases WHERE thread_id = %s",
            (thread_id,),
        ).fetchone()
        if existing is None:
            id_rows = conn.execute("SELECT case_id FROM cases").fetchall()
            max_num = max(
                (
                    int(m.group(1))
                    for r in id_rows
                    if (m := re.search(r"(\d+)$", r["case_id"]))
                ),
                default=1000,
            )
            case_id = f"CASE-{max_num + 1}"
            created_at = storage.utc_now_iso()
        else:
            case_id = existing["case_id"]
            created_at = _iso_or_none(existing["created_at"]) or storage.utc_now_iso()

        conn.execute(
            """
            INSERT INTO cases
                (case_id, thread_id, created_at, resolved_at, customer_name_enc, customer_email_hash,
                 customer_email_enc, ticket_enc, order_id, category, urgency, sentiment,
                 refund_requested, risks, draft_enc, final_reply_enc, outcome, status,
                 reviewed_by, order_summary_enc, policy_hits, staff_note_enc, mail_note_enc)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (thread_id) DO UPDATE SET
                resolved_at = EXCLUDED.resolved_at,
                ticket_enc = EXCLUDED.ticket_enc,
                order_id = EXCLUDED.order_id,
                category = EXCLUDED.category,
                urgency = EXCLUDED.urgency,
                sentiment = EXCLUDED.sentiment,
                refund_requested = EXCLUDED.refund_requested,
                risks = EXCLUDED.risks,
                draft_enc = EXCLUDED.draft_enc,
                final_reply_enc = EXCLUDED.final_reply_enc,
                outcome = EXCLUDED.outcome,
                status = EXCLUDED.status,
                order_summary_enc = EXCLUDED.order_summary_enc,
                policy_hits = EXCLUDED.policy_hits,
                mail_note_enc = EXCLUDED.mail_note_enc
            """,
            (
                case_id,
                thread_id,
                created_at,
                resolved_at,
                crypto.encrypt_text(clean_name),
                crypto.blind_index(clean_email),
                crypto.encrypt_text(clean_email),
                crypto.encrypt_text(values.get("ticket", "")),
                order.get("order_id") if isinstance(order, dict) else None,
                values.get("category") or "other",
                values.get("urgency") or "normal",
                values.get("sentiment") or "calm",
                bool(values.get("refund_requested", False)),
                Jsonb(risks),
                crypto.encrypt_text(draft_txt),
                crypto.encrypt_text(final_reply),
                outcome,
                status,
                existing.get("reviewed_by") if existing else None,
                crypto.encrypt_text(order_summary),
                values.get("policy") or "",
                existing.get("staff_note_enc", "") if existing else "",
                crypto.encrypt_text(delivery_txt),
            ),
        )
        saved = conn.execute(
            "SELECT * FROM cases WHERE thread_id = %s", (thread_id,)
        ).fetchone()
    return _row_to_case(saved)


def resolve_case(
    thread_id: str,
    action: str,
    final_reply: str = "",
    staff_email: str = "",
    note: str = "",
    mail_note: str = "",
) -> dict | None:
    """Resolve a pending approval case in PostgreSQL after staff approval or rejection."""
    ensure_seed_cases()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM cases WHERE thread_id = %s OR case_id = %s",
            (thread_id, thread_id),
        ).fetchone()
        if not row:
            return None

        resolved_at = storage.utc_now_iso()
        reviewed_by = (staff_email or "").strip().lower() or None
        staff_note_enc = crypto.encrypt_text((note or "").strip())
        if action == "reject":
            outcome = "staff_rejected"
            final_reply_enc = ""
            mail_note_enc = crypto.encrypt_text(
                mail_note or "Escalated to team lead. No reply was sent."
            )
        else:
            outcome = "staff_approved"
            reply_val = (
                final_reply or crypto.decrypt_text(row.get("draft_enc", ""))
            ).strip()
            final_reply_enc = crypto.encrypt_text(reply_val)
            mail_note_enc = crypto.encrypt_text(mail_note)

        conn.execute(
            """
            UPDATE cases
            SET status = 'Completed',
                resolved_at = %s,
                reviewed_by = %s,
                staff_note_enc = %s,
                outcome = %s,
                final_reply_enc = %s,
                mail_note_enc = %s
            WHERE case_id = %s
            """,
            (
                resolved_at,
                reviewed_by,
                staff_note_enc,
                outcome,
                final_reply_enc,
                mail_note_enc,
                row["case_id"],
            ),
        )
        updated = conn.execute(
            "SELECT * FROM cases WHERE case_id = %s", (row["case_id"],)
        ).fetchone()
    return _row_to_case(updated)


def list_pending_cases() -> list[dict]:
    """Return all support cases awaiting staff approval from PostgreSQL, newest first."""
    ensure_seed_cases()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM cases WHERE status = 'Pending' ORDER BY created_at DESC"
        ).fetchall()
    return [_row_to_case(r) for r in rows]

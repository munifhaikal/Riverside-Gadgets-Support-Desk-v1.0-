"""Staff Work Desk: Cases Dashboard, Orders Dashboard, and master-detail Pending Approval queue."""

from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from backend import (
    analytics,
    case_store,
    mailer,
    order_service,
    storage,
    support_workflow,
)
from frontend import auth_views, charts, constants


def _render_staff_sidebar(user: dict, pending_count: int) -> None:
    with st.sidebar:
        st.header("Staff Account")
        with st.container(border=True):
            st.markdown(f"**{user['name']}**")
            st.caption(f"ID: `{user['user_id']}` · Role: `emp`")
            st.caption(f"`{user['email']}`")
            st.button(
                "Sign out",
                icon=":material/logout:",
                width="stretch",
                on_click=auth_views.sign_out,
            )

        st.divider()
        st.metric("Pending Approval Queue", pending_count, border=True)
        st.markdown("**Staff Escalation Rules**")
        st.caption(
            f"Tickets pause in Pending Approval when refund > RM {support_workflow.REFUND_LIMIT_RM}, "
            "customer is angry/damaged replacement, legal/chargeback words appear, order verification fails, "
            "or prompt injection is detected."
        )


def _render_date_filter(
    key_prefix: str, default_period: str
) -> tuple[str, date | None, date | None, str]:
    period = (
        st.segmented_control(
            "Period",
            list(analytics.VALID_PERIODS),
            default=default_period,
            key=f"{key_prefix}_period",
        )
        or default_period
    )
    today = datetime.now(storage.MYT).date()
    start_date: date | None = None
    end_date: date | None = None

    if period == "Custom date":
        picked = st.date_input(
            "Select date range (MYT)",
            value=(today - timedelta(days=30), today),
            key=f"{key_prefix}_custom_range",
        )
        if isinstance(picked, (tuple, list)):
            if len(picked) == 2:
                start_date, end_date = picked[0], picked[1]
            elif len(picked) == 1:
                start_date = end_date = picked[0]
        elif isinstance(picked, date):
            start_date = end_date = picked

        lo, hi = analytics.resolve_period_dates(
            period, start_date=start_date, end_date=end_date
        )
        start_date, end_date = lo, hi
        if lo and hi:
            display_label = (
                lo.isoformat() if lo == hi else f"{lo.isoformat()} to {hi.isoformat()}"
            )
            st.caption(f"Active MYT range: {display_label}")
        else:
            display_label = "Custom date"
            st.caption("Select a start and end date in MYT.")
    else:
        lo, hi = analytics.resolve_period_dates(period)
        display_label = period
        if lo and hi:
            span = lo.isoformat() if lo == hi else f"{lo.isoformat()} to {hi.isoformat()}"
            st.caption(f"Active MYT range: {span}")
        else:
            st.caption("Active MYT range: All dates")

    return period, start_date, end_date, display_label


def _chart_slug(
    key_prefix: str, period: str, start_date: date | None, end_date: date | None
) -> str:
    base = f"{key_prefix}_{period.lower().replace(' ', '_')}"
    if period == "Custom date":
        s = start_date.isoformat() if start_date else "none"
        e = end_date.isoformat() if end_date else "none"
        return f"{base}_{s}_{e}"
    return base


def _render_cases_dashboard() -> None:
    period, start_date, end_date, display_label = _render_date_filter(
        "cases", default_period="This week"
    )
    cases = analytics.list_cases(
        period=period, start_date=start_date, end_date=end_date
    )
    slug = _chart_slug("cases", period, start_date, end_date)

    st.subheader("Cases & Auto-Resolution Overview")
    total_cases = len(cases)
    pending_cases = sum(1 for c in cases if c.get("status") == "Pending")
    completed_cases = sum(1 for c in cases if c.get("status") == "Completed")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total cases", total_cases, border=True)
    k2.metric("Pending", pending_cases, border=True)
    k3.metric("Completed", completed_cases, border=True)
    k4.metric("Period", display_label, border=True)

    if cases:
        outcome_labels = {
            "auto": "Auto-completed",
            "staff_approved": "Staff Approved",
            "staff_rejected": "Staff Rejected",
            "pending_approval": "Pending",
        }
        auto_df = charts.count_frame(
            [outcome_labels.get(c.get("outcome", ""), "Pending") for c in cases],
            "Resolution",
            order_labels=["Auto-completed", "Staff Approved", "Staff Rejected", "Pending"],
        )
        auto_count = sum(1 for c in cases if c.get("outcome") == "auto")
        auto_rate = round((auto_count / completed_cases) * 100) if completed_cases else 0

        granularity = analytics.completion_granularity(
            period, start_date=start_date, end_date=end_date
        )
        title_prefix = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly"}[
            granularity
        ]

        by_bucket: dict[str, dict] = {}
        for c in cases:
            sort_key, bucket_label = analytics.completion_bucket(
                c.get("created_at"), granularity
            )
            bucket = by_bucket.setdefault(
                sort_key,
                {
                    "Bucket": bucket_label,
                    "Auto-completed": 0,
                    "Staff Resolved": 0,
                    "Pending": 0,
                },
            )
            outcome = c.get("outcome")
            if outcome == "auto":
                bucket["Auto-completed"] += 1
            elif outcome in ("staff_approved", "staff_rejected"):
                bucket["Staff Resolved"] += 1
            else:
                bucket["Pending"] += 1
        completion_rows = [by_bucket[k] for k in sorted(by_bucket)]
        completion_df = pd.DataFrame(completion_rows)

        c_left, c_right = st.columns(2)
        with c_left:
            charts.render_chart_card(
                f"Auto-resolution completion ({auto_rate}% of completed cases automated)",
                charts.build_donut_option(auto_df, "Resolution"),
                alt="Case completion breakdown across auto-completed, staff approved, staff rejected, and pending",
                key=f"chart_auto_donut_{slug}",
            )
        with c_right:
            charts.render_chart_card(
                f"{title_prefix} completion: Auto vs. Staff vs. Pending",
                charts.build_stacked_completion_option(completion_df, x_col="Bucket"),
                alt=f"{title_prefix} stacked counts of auto-completed, staff resolved, and pending support cases",
                key=f"chart_completion_stack_{granularity}_{slug}",
            )

        cat_df = charts.count_frame(
            [c.get("category", "other").replace("_", " ").title() for c in cases],
            "Category",
        )
        urg_df = charts.count_frame(
            [c.get("urgency", "normal").title() for c in cases],
            "Urgency",
            order_labels=["High", "Normal", "Low"],
        )
        sent_df = charts.count_frame(
            [c.get("sentiment", "calm").title() for c in cases],
            "Sentiment",
            order_labels=["Calm", "Frustrated", "Angry"],
        )
        ref_df = charts.count_frame(
            ["Yes" if c.get("refund_requested") else "No" for c in cases],
            "Refund Requested",
            order_labels=["Yes", "No"],
        )

        r1c1, r1c2 = st.columns(2)
        with r1c1:
            charts.render_chart_card(
                "Category distribution",
                charts.build_bar_option(cat_df, "Category", horizontal=True),
                alt="Support case distribution by category",
                key=f"chart_case_cat_{slug}",
            )
        with r1c2:
            charts.render_chart_card(
                "Urgency distribution",
                charts.build_bar_option(urg_df, "Urgency"),
                alt="Support case distribution by urgency level",
                key=f"chart_case_urg_{slug}",
            )

        r2c1, r2c2 = st.columns(2)
        with r2c1:
            charts.render_chart_card(
                "Sentiment distribution",
                charts.build_bar_option(sent_df, "Sentiment"),
                alt="Support case distribution by customer sentiment",
                key=f"chart_case_sent_{slug}",
            )
        with r2c2:
            charts.render_chart_card(
                "Refund requested",
                charts.build_donut_option(ref_df, "Refund Requested"),
                alt="Share of cases requesting a refund",
                key=f"chart_case_ref_{slug}",
            )

        with st.expander(f"Cases in {display_label} ({total_cases})", expanded=False):
            case_rows = [
                {
                    "Case ID": c["case_id"],
                    "Created (MYT)": constants.format_myt_dt(c.get("created_at")),
                    "Customer": c.get("customer_email", ""),
                    "Order": c.get("order_id") or "-",
                    "Category": c.get("category", "").replace("_", " "),
                    "Urgency": c.get("urgency", ""),
                    "Sentiment": c.get("sentiment", ""),
                    "Refund": "Yes" if c.get("refund_requested") else "No",
                    "Outcome": c.get("outcome", "").replace("_", " "),
                    "Status": c.get("status", ""),
                }
                for c in cases
            ]
            st.dataframe(case_rows, width="stretch", hide_index=True)
    else:
        st.info(f"No support cases recorded for **{display_label}**.")


def _render_orders_dashboard() -> None:
    period, start_date, end_date, display_label = _render_date_filter(
        "orders", default_period="This year"
    )
    orders = analytics.list_orders_by_period(
        period=period, start_date=start_date, end_date=end_date
    )
    slug = _chart_slug("orders", period, start_date, end_date)

    st.subheader("Orders Overview")
    total_orders = len(orders)
    delivered_orders = sum(1 for o in orders if o.get("status") == "delivered")
    active_orders = sum(
        1
        for o in orders
        if o.get("status") in ("processing", "shipped", "in_transit")
    )
    total_rm = sum(float(o.get("amount_rm", 0.0)) for o in orders)

    o1, o2, o3, o4 = st.columns(4)
    o1.metric("Total orders", total_orders, border=True)
    o2.metric("Delivered", delivered_orders, border=True)
    o3.metric("Processing / Shipped / In transit", active_orders, border=True)
    o4.metric("Order value", f"RM {total_rm:,.2f}", border=True)

    if orders:
        status_df = charts.count_frame(
            [o.get("status", "processing").replace("_", " ").title() for o in orders],
            "Status",
        )
        tier_df = charts.count_frame(
            [
                f"<= RM {int(order_service.REFUND_LIMIT_RM)} (Auto limit)"
                if float(o.get("amount_rm", 0)) <= order_service.REFUND_LIMIT_RM
                else f"> RM {int(order_service.REFUND_LIMIT_RM)} (Staff review)"
                for o in orders
            ],
            "Refund-Limit Tier",
        )
        item_df = charts.count_frame([o.get("item", "Unknown") for o in orders], "Item")

        def _window_bucket(order: dict) -> str:
            status = order.get("status", "")
            delivered = order.get("delivered_days_ago")
            if status == "cancelled":
                return "Cancelled"
            if delivered is None:
                return "Not yet delivered"
            if int(delivered) <= order_service.RETURN_WINDOWS_DAYS:
                return "Inside 30-day window"
            return "Outside 30-day window"

        win_df = charts.count_frame([_window_bucket(o) for o in orders], "Return Window")

        or1c1, or1c2 = st.columns(2)
        with or1c1:
            charts.render_chart_card(
                "Order status distribution",
                charts.build_donut_option(status_df, "Status"),
                alt="Order distribution by fulfilment status",
                key=f"chart_order_status_{slug}",
            )
        with or1c2:
            charts.render_chart_card(
                "Refund-limit tier (RM 100 rule)",
                charts.build_donut_option(tier_df, "Refund-Limit Tier"),
                alt="Orders split by RM 100 automatic refund threshold",
                key=f"chart_order_tier_{slug}",
            )

        or2c1, or2c2 = st.columns(2)
        with or2c1:
            charts.render_chart_card(
                "Orders by item",
                charts.build_bar_option(item_df, "Item", horizontal=True),
                alt="Order volume per product item",
                key=f"chart_order_item_{slug}",
            )
        with or2c2:
            charts.render_chart_card(
                "30-day return window status",
                charts.build_bar_option(win_df, "Return Window"),
                alt="Order distribution by 30-day return eligibility window",
                key=f"chart_order_win_{slug}",
            )

        with st.expander(f"Orders in {display_label} ({total_orders})", expanded=False):
            st.dataframe(orders, width="stretch", hide_index=True)
    else:
        st.info(
            f"No orders match **{display_label}**. Try **This year** or **All time**, or place a new order as a customer."
        )


def _handle_staff_decision(
    app_graph,
    case: dict,
    action: str,
    edited_reply: str,
    note: str,
    staff_email: str,
) -> None:
    tid = case["thread_id"]
    delivery = ""
    live_review = support_workflow.pending_review(app_graph, tid)
    if live_review is not None:
        original = live_review.get("draft", "")
        answer = {
            "action": (
                "reject"
                if action == "reject"
                else (
                    "edit"
                    if edited_reply.strip() != original.strip()
                    else "approve"
                )
            ),
            "text": edited_reply,
            "note": note,
        }
        constants.stream_into_status(
            support_workflow.resume_case(app_graph, tid, answer),
            f"Resolving {case['case_id']}...",
        )
        delivery = support_workflow.case_state(app_graph, tid).get("delivery", "")
    elif action == "approve":
        customer_email = case.get("customer_email", "")
        order_id = case.get("order_id")
        subject = "Your support request" + (f" - order {order_id}" if order_id else "")
        if customer_email.strip().lower().endswith(".test"):
            delivery = f"Simulated email delivery to {customer_email} (demo .test address)."
        else:
            try:
                delivery = mailer.send_email(customer_email, subject, edited_reply)
            except mailer.MailError as err:
                delivery = f"Simulated email delivery to {customer_email} ({err})."

    resolved = case_store.resolve_case(
        thread_id=tid,
        action=action,
        final_reply=edited_reply,
        staff_email=staff_email,
        note=note,
        mail_note=delivery,
    )
    if resolved:
        st.session_state.staff_flash = (
            f"{resolved['case_id']} rejected and escalated to team lead."
            if action == "reject"
            else f"{resolved['case_id']} approved and sent. {delivery}".strip()
        )
    st.session_state.selected_pending_case_id = None
    st.rerun()


def _render_pending_approval_tab(
    user: dict, pending_cases: list[dict], app_graph
) -> None:
    st.subheader("Pending approval queue")
    if flash := st.session_state.pop("staff_flash", None):
        st.success(flash)

    if not pending_cases:
        st.session_state.selected_pending_case_id = None
        st.success("All caught up! No tickets are waiting for staff approval.")
        return

    selected_id = st.session_state.get("selected_pending_case_id")
    selected_case = next(
        (c for c in pending_cases if c["case_id"] == selected_id), None
    )
    if selected_id and selected_case is None:
        st.session_state.selected_pending_case_id = None

    if selected_case is None:
        st.caption("Select **View** on any row to inspect details and approve or reject.")
        h1, h2, h3, h4, h5, h6, h7 = st.columns([1.0, 1.5, 1.5, 1.0, 0.9, 2.3, 0.8])
        h1.markdown("**Case ID**")
        h2.markdown("**Submitted (MYT)**")
        h3.markdown("**Customer**")
        h4.markdown("**Category**")
        h5.markdown("**Urgency**")
        h6.markdown("**Ticket & Risks**")
        h7.markdown("**Action**")

        for case in pending_cases:
            with st.container(border=True):
                c1, c2, c3, c4, c5, c6, c7 = st.columns([1.0, 1.5, 1.5, 1.0, 0.9, 2.3, 0.8])
                c1.markdown(f"**{case['case_id']}**")
                c2.caption(constants.format_myt_dt(case.get("created_at")))
                c3.markdown(
                    f"{case.get('customer_name', '')}\n\n`{case.get('customer_email', '')}`"
                )
                c4.write(case.get("category", "").replace("_", " ").title())
                c5.write(case.get("urgency", "").title())
                snippet = (case.get("ticket") or "").strip()
                if len(snippet) > 85:
                    snippet = snippet[:82] + "..."
                risks = "; ".join(case.get("risks", []))
                c6.markdown(
                    f"{snippet}\n\n`{len(case.get('risks', []))} risk(s): {risks}`"
                )
                if c7.button(
                    "View",
                    icon=":material/visibility:",
                    key=f"view_pending_{case['case_id']}",
                    width="stretch",
                ):
                    st.session_state.selected_pending_case_id = case["case_id"]
                    st.rerun()
        return

    if st.button(
        "Back to pending list",
        icon=":material/arrow_back:",
        key="back_to_pending_list",
    ):
        st.session_state.selected_pending_case_id = None
        st.rerun()

    case = selected_case
    tid = case["thread_id"]
    with st.container(border=True):
        h1, h2 = st.columns([3, 1])
        h1.markdown(
            f"### {case['case_id']} — {case['customer_name']} (`{case['customer_email']}`)"
        )
        h2.caption(f"Submitted: {constants.format_myt_dt(case.get('created_at'))}")

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Category", case.get("category", "").replace("_", " "), border=True)
        m2.metric("Urgency", case.get("urgency", ""), border=True)
        m3.metric("Sentiment", case.get("sentiment", ""), border=True)
        m4.metric(
            "Refund requested",
            "yes" if case.get("refund_requested") else "no",
            border=True,
        )

        if case.get("risks"):
            st.warning("Human review needed: " + " | ".join(case["risks"]))
        st.markdown("**Customer ticket:**")
        st.info(case.get("ticket", ""))
        if case.get("order_summary"):
            st.caption(case["order_summary"])
        if case.get("policy_hits"):
            with st.expander("Matched policy text"):
                st.text(case["policy_hits"])

        edited_reply = st.text_area(
            "Draft reply (editable)",
            value=case.get("draft", ""),
            key=f"staff_edit_{tid}",
            height=180,
        )
        note = st.text_input(
            "Staff note (used when rejecting)",
            key=f"staff_note_{tid}",
        )
        b1, b2 = st.columns(2)
        approve_clicked = b1.button(
            "Approve & send",
            type="primary",
            key=f"staff_approve_{tid}",
            width="stretch",
        )
        reject_clicked = b2.button(
            "Reject & escalate",
            key=f"staff_reject_{tid}",
            width="stretch",
        )
        if approve_clicked:
            _handle_staff_decision(
                app_graph, case, "approve", edited_reply, note, user["email"]
            )
        elif reject_clicked:
            _handle_staff_decision(
                app_graph, case, "reject", edited_reply, note, user["email"]
            )


def render_staff_portal(user: dict, app_graph) -> None:
    """Render the Staff Work Page with Cases Dashboard, Orders Dashboard, and Pending Approval."""
    pending_cases = case_store.list_pending_cases()
    _render_staff_sidebar(user, len(pending_cases))

    st.title("Agent work desk")
    st.caption(
        "Authenticated staff workspace (`role == emp`): Cases & Orders analytics dashboards and human-in-the-loop approval queue."
    )

    tab_cases, tab_orders, tab_pending = st.tabs(
        [
            "Cases Dashboard",
            "Orders Dashboard",
            f"Pending Approval ({len(pending_cases)})",
        ]
    )
    with tab_cases:
        _render_cases_dashboard()

    with tab_orders:
        _render_orders_dashboard()

    with tab_pending:
        _render_pending_approval_tab(user, pending_cases, app_graph)

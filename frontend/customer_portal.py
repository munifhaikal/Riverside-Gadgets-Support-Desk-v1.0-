"""Customer Support Portal: AI ticket triage/drafting, My Orders & PDPA checkout, My Tickets."""

import streamlit as st

from backend import analytics, case_store, order_service, support_workflow
from frontend import auth_views, constants


def _ask(action: str) -> None:
    st.session_state.action = action


def render_customer_portal(user: dict, app_graph) -> None:
    """Render the customer workspace (`role == 'customer'`)."""
    if "history" not in st.session_state:
        st.session_state.history = []
    if "thread_id" not in st.session_state:
        st.session_state.thread_id = None
    if "order_form_seq" not in st.session_state:
        st.session_state.order_form_seq = 0
    if "ticket_text" not in st.session_state:
        st.session_state.ticket_text = ""

    user_samples = constants.tickets_for_user(user["email"])

    def load_sample() -> None:
        idx = st.session_state.sample_idx
        if 0 <= idx < len(user_samples):
            st.session_state.ticket_text = user_samples[idx]["text"]

    with st.sidebar:
        st.header("Signed-in Account")
        with st.container(border=True):
            st.markdown(f"**{user['name']}**")
            st.caption(f"ID: `{user['user_id']}` · Role: `{user.get('role', 'customer')}`")
            st.caption(f"`{user['email']}`")
            st.button(
                "Sign out",
                icon=":material/logout:",
                width="stretch",
                on_click=auth_views.sign_out,
            )

        st.divider()
        st.selectbox(
            "Load sample ticket",
            range(len(user_samples)),
            format_func=lambda i: user_samples[i]["title"],
            key="sample_idx",
            on_change=load_sample,
        )
        if not st.session_state.ticket_text and user_samples:
            st.session_state.ticket_text = user_samples[0]["text"]

        st.markdown("**Workflow & PDPA Controls**")
        st.markdown(
            "1. Guardrails & full Malaysian PII masking\n"
            "2. Triage ticket (LLM structured output)\n"
            "3. Look up order (signed-in account only)\n"
            "4. Retrieve matching policy\n"
            "5. Deterministic risk & route check\n"
            "6. Draft reply (with ORDER/TRACKING codes restored)\n"
            "7. Staff review (if escalated) -> Send / Escalate"
        )
        st.caption(
            f"Staff approval triggers: refund > RM {support_workflow.REFUND_LIMIT_RM}, angry/damaged complaint, "
            "legal terms, missing order, prompt injection, or cross-user order mismatch."
        )

    st.title("Customer ticket support desk")
    st.write(
        "Authenticated LangGraph support portal with strict order ownership isolation, Malaysian PII redaction, and per-order Malaysia PDPA consent."
    )

    tab_chat, tab_orders, tab_tickets = st.tabs(
        ["Support Chatbot", "My Orders & New Order", "My Tickets"]
    )

    with tab_chat:
        st.subheader("Incoming ticket")
        st.text_input("Signed-in email (locked)", value=user["email"], disabled=True)
        st.text_area("Customer ticket", key="ticket_text", height=150)
        st.button(
            "Submit ticket", type="primary", on_click=_ask, args=("run",), width="stretch"
        )

        st.divider()
        st.subheader("Ticket case state")

        action = st.session_state.pop("action", None)
        if action == "run":
            if not st.session_state.ticket_text.strip():
                st.warning("Please enter a support message first.")
            else:
                st.session_state.thread_id = support_workflow.new_thread_id()
                constants.stream_into_status(
                    support_workflow.start_case(
                        app_graph,
                        st.session_state.thread_id,
                        st.session_state.ticket_text,
                        user["email"],
                        user_id=user["user_id"],
                        customer_name=user["name"],
                    ),
                    "Agent is running...",
                )
                run_values = support_workflow.case_state(
                    app_graph, st.session_state.thread_id
                )
                if not run_values.get("blocked_reason"):
                    run_review = support_workflow.pending_review(
                        app_graph, st.session_state.thread_id
                    )
                    case_store.record_case(
                        thread_id=st.session_state.thread_id,
                        values=run_values,
                        customer_name=user["name"],
                        customer_email=user["email"],
                        pending_reasons=run_review.get("reasons") if run_review else None,
                    )

        thread = st.session_state.thread_id
        if not thread:
            st.caption("Press Submit ticket to start processing a case.")
        else:
            values = support_workflow.case_state(app_graph, thread)
            review = support_workflow.pending_review(app_graph, thread)

            if values.get("blocked_reason"):
                st.error(f"Input rejected by guardrails: {values['blocked_reason']}")
            else:
                if values.get("pii_detected"):
                    st.warning(
                        f"PDPA safeguard: Masked {', '.join(values['pii_detected'])} before calling the LLM."
                    )
                if values.get("verification_status") == "mismatch":
                    st.error(
                        "Ownership check: That order ID does not belong to your signed-in account. No third-party order data was accessed."
                    )

                if values.get("category"):
                    c1, c2, c3, c4 = st.columns(4)
                    c1.metric("Category", values["category"].replace("_", " "), border=True)
                    c2.metric("Urgency", values["urgency"], border=True)
                    c3.metric("Sentiment", values["sentiment"], border=True)
                    c4.metric(
                        "Refund requested",
                        "yes" if values.get("refund_requested") else "no",
                        border=True,
                    )
                    st.caption(f"The customer wants: {values['summary']}")
                if "order" in values:
                    st.info(order_service.describe_order(values["order"]))
                if values.get("policy"):
                    with st.expander("Policy text agent was allowed to use"):
                        st.text(values["policy"])

                if review:
                    st.info(
                        "Your ticket has been queued for **Staff Approval** ("
                        + "; ".join(review["reasons"])
                        + "). A support agent will review and reply shortly — track progress in **My Tickets**."
                    )
                elif values.get("decision"):
                    decision = values["decision"]
                    if decision == "rejected":
                        st.error("Escalated to a team lead. No reply was sent.")
                    else:
                        label = {
                            "auto": "Processed automatically: no risk found.",
                            "approved": "Sent after staff approval.",
                            "edited": "Sent after staff edit & approval.",
                        }.get(decision, "Processed.")
                        st.success(label)
                        if values.get("delivery"):
                            st.caption(values["delivery"])
                        st.text_area(
                            "Reply",
                            value=values.get("final_reply", ""),
                            height=240,
                            disabled=True,
                        )

            with st.expander("Agent Log"):
                for line in values.get("log", []):
                    st.write("- " + line)

    with tab_orders:
        st.subheader(f"Orders for {user['email']}")
        my_orders = order_service.list_user_orders(user["email"])
        if my_orders:
            st.dataframe(my_orders, width="stretch", hide_index=True)
        else:
            st.info("You have no orders yet. Create your first order below.")

        st.divider()
        st.subheader("Create a new order")
        if created_msg := st.session_state.pop("last_created_order", None):
            st.success(created_msg)
        seq = st.session_state.order_form_seq
        with st.form(f"create_order_form_{seq}"):
            item_name = st.text_input("Product / Item name", placeholder="Mechanical Keyboard")
            amount_rm = st.number_input("Amount (RM)", min_value=1.0, value=89.0, step=1.0)
            st.info(constants.PDPA_ORDER_NOTICE, icon=":material/privacy_tip:")
            order_consent = st.checkbox(
                "I consent to Riverside Gadgets processing this order under the Malaysia PDPA notice above.",
                value=False,
                key=f"order_consent_{seq}",
            )
            create_btn = st.form_submit_button(
                "Place order", type="primary", width="stretch"
            )

        if create_btn:
            try:
                created_order = order_service.create_order(
                    email=user["email"],
                    customer_name=user["name"],
                    item=item_name,
                    amount_rm=float(amount_rm),
                    pdpa_consent=order_consent,
                )
            except ValueError as err:
                st.error(str(err))
            else:
                st.session_state.order_form_seq += 1
                st.session_state.last_created_order = (
                    f"Order **{created_order['order_id']}** ({created_order['item']}, "
                    f"RM {created_order['amount_rm']:.2f}) created with recorded PDPA consent!"
                )
                st.rerun()

    with tab_tickets:
        st.subheader("My support tickets")
        my_cases = analytics.list_cases(period="All time", customer_email=user["email"])
        if my_cases:
            rows = [
                {
                    "Case ID": c["case_id"],
                    "Submitted (MYT)": constants.format_myt_dt(c.get("created_at")),
                    "Category": c.get("category", "").replace("_", " "),
                    "Status": c.get("status", ""),
                    "Outcome": c.get("outcome", "").replace("_", " "),
                    "Final Reply": (c.get("final_reply") or "Awaiting staff review")[:120],
                }
                for c in my_cases
            ]
            st.dataframe(rows, width="stretch", hide_index=True)
        else:
            st.caption("No submitted tickets for your account yet.")

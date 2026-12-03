"""LangGraph support workflow with guardrails, zero-leak PII masking, 5-route risk rules, and tracing."""

import operator
import os
import re
import time
import uuid
from typing import Annotated, Literal, TypedDict

from langchain.chat_models import init_chat_model
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from backend import (
    guardrails,
    mailer,
    observability,
    order_service,
    pii_filter,
    policy_kb,
    storage,  # noqa: F401 - ensures root .env is loaded
)

REFUND_LIMIT_RM = order_service.REFUND_LIMIT_RM

NODE_TITLES = {
    "pii_redact": "Guardrails & PII redaction",
    "triage": "Triage the ticket",
    "lookup": "Look up the order",
    "policy": "Find the policy",
    "risk_check": "Evaluate risk & route",
    "draft": "Draft policy-grounded reply",
    "human_review": "Staff approval review",
    "send": "Send the reply",
    "escalate": "Escalate to team lead",
}

_NOT_RECEIVED_PHRASES = (
    "never received",
    "not received",
    "didn't receive",
    "did not receive",
    "belum terima",
    "tidak terima",
    "missing parcel",
)
_REPLACEMENT_PHRASES = (
    "replacement",
    "replace",
    "cracked",
    "broken",
    "damaged",
    "defective",
)
_ORDER_ID_RE = re.compile(r"(?i)\bRG-\d+\b")


def get_llm():
    """Return the configured LangChain chat model from .env."""
    return init_chat_model(
        model=os.environ["LLM_MODEL"],
        model_provider=os.environ.get("LLM_PROVIDER"),
    )


class SupportState(TypedDict, total=False):
    user_id: str
    ticket: str
    raw_ticket: str
    llm_ticket: str
    customer_email: str
    customer_name: str
    user_orders: list[dict]
    preset_order: dict | None
    preset_order_locked: bool
    mentioned_order_ids: list[str]
    blocked_reason: str | None
    injection_detected: bool
    stripped_html: bool
    pii_detected: list[str]
    triage_failed: bool
    category: str
    urgency: str
    sentiment: str
    summary: str
    refund_requested: bool
    order_id: str | None
    order: dict | None
    verification_status: str
    policy: str
    route: str  # "blocked" | "chat" | "auto" | "ack" | "staff"
    risk_reasons: list[str]
    needs_human: bool
    draft: str
    decision: str
    final_reply: str
    delivery: str
    input_tokens: int
    output_tokens: int
    model_seconds: float
    model_error: str | None
    log: Annotated[list[str], operator.add]


class Triage(BaseModel):
    category: Literal[
        "shipping", "refund", "product_issue", "account", "legal", "other"
    ]
    urgency: Literal["low", "medium", "high"]
    sentiment: Literal["positive", "neutral", "negative", "angry"]
    order_id: str | None = Field(
        default=None,
        description="Placeholder such as ORDER_1 if present, otherwise null",
    )
    refund_requested: bool = Field(
        description="True only if the customer asks for money back"
    )
    summary: str = Field(description="One short sentence: What customer wants")


def _customer_orders_for_state(state: SupportState) -> list[dict]:
    if "user_orders" in state and state["user_orders"] is not None:
        return state["user_orders"]
    return order_service.list_user_orders(state.get("customer_email", ""))


def pii_redact(state: SupportState):
    """Run input guardrails and mask all Malaysian PII + order/tracking IDs before LLM calls."""
    raw = state.get("ticket", "")
    screened = guardrails.check_input(raw)
    user_orders = _customer_orders_for_state(state)
    mentioned_ids = [m.upper() for m in _ORDER_ID_RE.findall(screened["text"])]

    if screened["blocked"]:
        reason = screened["blocked"]
        return {
            "raw_ticket": raw,
            "ticket": "",
            "llm_ticket": "",
            "user_orders": user_orders,
            "mentioned_order_ids": [],
            "blocked_reason": reason,
            "injection_detected": False,
            "stripped_html": screened["stripped_html"],
            "pii_detected": [],
            "route": "blocked",
            "decision": "blocked",
            "risk_reasons": [reason],
            "needs_human": False,
            "draft": reason,
            "final_reply": reason,
            "input_tokens": 0,
            "output_tokens": 0,
            "model_seconds": 0.0,
            "log": [f"Input blocked by guardrails: {reason}"],
        }

    llm_ticket, detected = pii_filter.sanitize_for_llm(
        screened["text"],
        user_orders,
        customer_name=state.get("customer_name", ""),
    )

    if screened["injection"]:
        return {
            "raw_ticket": raw,
            "ticket": screened["text"],
            "llm_ticket": llm_ticket,
            "user_orders": user_orders,
            "mentioned_order_ids": mentioned_ids,
            "blocked_reason": None,
            "injection_detected": True,
            "stripped_html": screened["stripped_html"],
            "pii_detected": detected,
            "category": "other",
            "urgency": "high",
            "sentiment": "neutral",
            "refund_requested": False,
            "summary": "Prompt injection attempt blocked before calling model.",
            "route": "staff",
            "risk_reasons": ["Prompt injection attempt detected"],
            "needs_human": True,
            "input_tokens": 0,
            "output_tokens": 0,
            "model_seconds": 0.0,
            "log": ["Prompt injection detected before model call; routed to staff."],
        }

    msg = (
        f"Masked sensitive PII ({', '.join(detected)}) before model calls."
        if detected
        else "Input cleared guardrails; no personal identifiers leaked."
    )
    return {
        "raw_ticket": raw,
        "ticket": screened["text"],
        "llm_ticket": llm_ticket,
        "user_orders": user_orders,
        "mentioned_order_ids": mentioned_ids,
        "blocked_reason": None,
        "injection_detected": False,
        "stripped_html": screened["stripped_html"],
        "pii_detected": detected,
        "input_tokens": 0,
        "output_tokens": 0,
        "model_seconds": 0.0,
        "log": [msg],
    }


def triage(state: SupportState):
    """Classify masked ticket into category, urgency, sentiment, and refund intent."""
    if state.get("blocked_reason") or state.get("injection_detected"):
        return {"log": ["Triage skipped (blocked or prompt injection)."]}

    started = time.perf_counter()
    try:
        result = (
            get_llm()
            .with_structured_output(Triage, include_raw=True)
            .invoke(
                "You will triage a customer-support ticket for an online electronics shop. Classify this ticket.\n\n"
                f"Ticket:\n{state['llm_ticket']}"
            )
        )
        elapsed = time.perf_counter() - started
        if isinstance(result, dict):
            parsed = result.get("parsed")
            raw_msg = result.get("raw")
            if parsed is None:
                raise result.get("parsing_error") or ValueError("Empty triage output")
            in_tok, out_tok = guardrails.extract_usage(raw_msg)
            info = parsed.model_dump()
        else:
            in_tok, out_tok = 0, 0
            info = result.model_dump()
        return {
            **info,
            "triage_failed": False,
            "input_tokens": int(state.get("input_tokens", 0)) + in_tok,
            "output_tokens": int(state.get("output_tokens", 0)) + out_tok,
            "model_seconds": float(state.get("model_seconds", 0.0)) + elapsed,
            "log": [
                f"Category {info['category']}, urgency {info['urgency']}, sentiment {info['sentiment']}."
            ],
        }
    except Exception as err:
        elapsed = time.perf_counter() - started
        info = {
            "category": "other",
            "urgency": "high",
            "sentiment": "neutral",
            "order_id": None,
            "refund_requested": False,
            "summary": "(triage failed, a person must read this ticket)",
        }
        return {
            **info,
            "triage_failed": True,
            "model_error": f"{type(err).__name__}: {err}",
            "model_seconds": float(state.get("model_seconds", 0.0)) + elapsed,
            "log": [f"Triage failed ({type(err).__name__}); sent to staff."],
        }


def lookup(state: SupportState):
    """Resolve order strictly scoped to the authenticated customer's own orders."""
    if state.get("blocked_reason"):
        return {"order": None, "verification_status": "blocked", "log": ["Order lookup skipped."]}

    mine = _customer_orders_for_state(state)
    if state.get("preset_order_locked"):
        order = state.get("preset_order")
        status = "verified" if order else "not_found"
        return {
            "order": order,
            "verification_status": status,
            "log": [order_service.describe_order(order)],
        }

    mentioned = state.get("mentioned_order_ids") or []
    explicit_id = mentioned[0] if mentioned else None
    order, status = order_service.find_order(
        explicit_id, state.get("customer_email"), user_orders=mine
    )
    if status == "mismatch":
        note = (
            f"PDPA ownership check blocked foreign order {explicit_id}: "
            "does not belong to the signed-in account."
        )
    else:
        note = order_service.describe_order(order)
    return {"order": order, "verification_status": status, "log": [note]}


def policy(state: SupportState):
    """Retrieve matching sections from knowledge_base.md."""
    if state.get("blocked_reason") or state.get("injection_detected"):
        return {"policy": "", "log": ["Policy lookup skipped."]}

    need_pdpa = state.get("verification_status") == "mismatch" or bool(
        state.get("pii_detected")
    )
    text = policy_kb.search_policy(
        state.get("category", "other"),
        state.get("ticket", ""),
        include_pdpa=need_pdpa,
    )
    return {
        "policy": text,
        "log": ["Policy found." if text else "No policy text matches this ticket."],
    }


def risk_check(state: SupportState):
    """Evaluate deterministic routing & escalation rules across all 5 routes."""
    if state.get("blocked_reason"):
        return {
            "route": "blocked",
            "needs_human": False,
            "risk_reasons": [state["blocked_reason"]],
            "log": [f"Route blocked: {state['blocked_reason']}"],
        }
    if state.get("injection_detected"):
        return {
            "route": "staff",
            "needs_human": True,
            "risk_reasons": ["Prompt injection attempt detected"],
            "log": ["Route staff: Prompt injection attempt detected."],
        }

    text = (state.get("ticket") or "").lower()
    order = state.get("order")
    refund_requested = bool(state.get("refund_requested"))
    category = state.get("category", "other")
    sentiment = state.get("sentiment", "neutral")
    urgency = state.get("urgency", "low")
    status = state.get("verification_status", "not_found")

    has_legal = any(word in text for word in policy_kb.LEGAL_WORDS) or category == "legal"
    not_received = any(phrase in text for phrase in _NOT_RECEIVED_PHRASES)
    damaged_replacement = any(phrase in text for phrase in _REPLACEMENT_PHRASES)

    staff_reasons: list[str] = []
    if state.get("triage_failed"):
        staff_reasons.append("Automatic triage failed")
    if has_legal:
        staff_reasons.append("Legal or chargeback threat")
    if status == "mismatch":
        staff_reasons.append("Order number does not belong to signed-in account (PDPA check)")
    if refund_requested and order is None:
        staff_reasons.append("Refund requested with no matching order")
    if refund_requested and not_received:
        staff_reasons.append("Refund requested for unreceived parcel")
    if refund_requested and order and order["amount_rm"] > REFUND_LIMIT_RM:
        staff_reasons.append(
            f"Refund of RM {order['amount_rm']:.2f} is above the RM {int(REFUND_LIMIT_RM)} agent limit"
        )
    if (
        refund_requested
        and order
        and order.get("delivered_days_ago") is not None
        and order["delivered_days_ago"] > order_service.RETURN_WINDOWS_DAYS
    ):
        staff_reasons.append(
            f"Delivered {order['delivered_days_ago']} days ago (outside {order_service.RETURN_WINDOWS_DAYS}-day window)"
        )
    if urgency == "high" and not_received and refund_requested:
        if "High urgency missing parcel refund" not in staff_reasons:
            staff_reasons.append("High urgency missing parcel refund")

    if staff_reasons:
        return {
            "route": "staff",
            "needs_human": True,
            "risk_reasons": staff_reasons,
            "log": ["Human review needed: " + "; ".join(staff_reasons)],
        }

    ack_reasons: list[str] = []
    if sentiment == "angry":
        ack_reasons.append("Angry customer")
    if not_received and not refund_requested:
        ack_reasons.append("Parcel reported not received")
    if category == "product_issue" and not refund_requested and damaged_replacement:
        ack_reasons.append("Damaged item / replacement request")

    if ack_reasons:
        return {
            "route": "ack",
            "needs_human": True,
            "risk_reasons": ack_reasons,
            "log": ["Acknowledgement + staff follow-up: " + "; ".join(ack_reasons)],
        }

    if refund_requested and order and order["amount_rm"] <= REFUND_LIMIT_RM:
        return {
            "route": "auto",
            "needs_human": False,
            "risk_reasons": [],
            "log": ["Low-risk refund within RM 100 and 30-day window: auto-approved."],
        }

    return {
        "route": "chat",
        "needs_human": False,
        "risk_reasons": [],
        "log": ["Low-risk inquiry: direct chat reply ready."],
    }


def draft(state: SupportState):
    """Draft a reply using only PII-masked ticket, masked order facts, and policy, then restore ORDER_n/TRACKING_n."""
    route = state.get("route", "chat")
    if route == "blocked" or state.get("injection_detected"):
        return {"log": ["Draft skipped."]}

    mine = _customer_orders_for_state(state)
    order = state.get("order")
    known = pii_filter.names_of(
        mine, extra_names=[state.get("customer_name", "")] if state.get("customer_name") else None
    )
    raw_order_facts = order_service.describe_order(order)
    safe_order_facts = pii_filter.hide_numbers(
        pii_filter.redact(raw_order_facts, known=known), mine
    )
    ack_clause = (
        "- Write ONLY an acknowledgement saying we received their message and our support team will inspect and follow up by e-mail.\n"
        if route == "ack"
        else "- Answer clearly and helpfully using ONLY the verified order facts and policy.\n"
    )
    prompt = (
        "You are a polite support agent for Riverside Gadgets, an online gadgets shop in Malaysia (prices always in RM).\n"
        "Start the e-mail with exactly: Hi there,\n"
        "Write a reply e-mail of 60-120 words. Rules:\n"
        f"{ack_clause}"
        "- Use ONLY the verified order facts and policy below. Never invent facts, dates, or promises.\n"
        "- Never approve a refund above RM 100 or outside the 30-day return window.\n"
        "- NEVER ask for MyKad/NRIC numbers, passwords, OTPs, or payment card numbers (Malaysia PDPA).\n"
        "- If Verification status is 'mismatch', politely explain the order number does not match this account.\n"
        f"- Sign off with '{guardrails.SIGN_OFF}'.\n\n"
        f"Verification status: {state.get('verification_status', 'not_found')}\n"
        f"Ticket:\n{state['llm_ticket']}\n\nWhat the customer wants: {state.get('summary', '')}\n\n"
        f"Order facts:\n{safe_order_facts}\n\nPolicy:\n{state.get('policy') or '(none)'}"
    )

    started = time.perf_counter()
    try:
        response = get_llm().invoke(prompt)
        elapsed = time.perf_counter() - started
        in_tok, out_tok = guardrails.extract_usage(response)
        raw_reply = (getattr(response, "content", "") or "").strip()
        restored = pii_filter.show_numbers(raw_reply, mine)
        return {
            "draft": restored,
            "final_reply": restored if route in ("chat", "auto", "ack") else "",
            "input_tokens": int(state.get("input_tokens", 0)) + in_tok,
            "output_tokens": int(state.get("output_tokens", 0)) + out_tok,
            "model_seconds": float(state.get("model_seconds", 0.0)) + elapsed,
            "log": ["Reply drafted with ORDER/TRACKING codes restored after model call."],
        }
    except Exception as err:
        elapsed = time.perf_counter() - started
        fallback = (
            f"Hi there,\n\nWe have received your message and our support team is reviewing it now.\n\n{guardrails.SIGN_OFF}"
        )
        return {
            "draft": fallback,
            "model_error": state.get("model_error") or f"{type(err).__name__}: {err}",
            "model_seconds": float(state.get("model_seconds", 0.0)) + elapsed,
            "route": "staff",
            "needs_human": True,
            "risk_reasons": list(state.get("risk_reasons") or []) + [f"Draft error ({type(err).__name__})"],
            "log": [f"Drafting failed ({type(err).__name__}); routed to staff."],
        }


def human_review(state: SupportState):
    """Pause graph execution for a staff agent to approve, edit, or reject."""
    answer = interrupt(
        {
            "ticket": state.get("ticket", ""),
            "draft": state.get("draft", ""),
            "reasons": state.get("risk_reasons", []),
        }
    )
    if answer["action"] == "reject":
        return {
            "decision": "rejected",
            "log": [
                f"Staff rejected the draft. Note: {answer.get('note') or '-'}"
            ],
        }
    text = (answer.get("text") or state.get("draft", "")).strip()
    edited = text != state.get("draft", "").strip()
    return {
        "decision": "edited" if edited else "approved",
        "final_reply": text,
        "log": ["Draft edited and approved." if edited else "Draft approved."],
    }


def send(state: SupportState):
    """Deliver email for auto/staff-approved/ack cases (simulated for .test demos)."""
    route = state.get("route", "auto")
    if route == "chat" and not state.get("decision"):
        return {
            "final_reply": state.get("draft", ""),
            "decision": "auto",
            "delivery": "Answered directly in support chat (no e-mail needed).",
            "log": ["Answered directly in support chat."],
        }

    reply = state.get("final_reply") or state.get("draft", "")
    order = state.get("order")
    email = state.get("customer_email", "")
    subject = "Your support request" + (f" - order {order['order_id']}" if order else "")
    if email.strip().lower().endswith(".test"):
        delivery = f"Simulated email delivery to {email} (demo .test address)."
    else:
        try:
            delivery = mailer.send_email(email, subject, reply)
        except mailer.MailError as err:
            delivery = f"Simulated email delivery to {email} ({err})."
    return {
        "final_reply": reply,
        "decision": state.get("decision") or "auto",
        "delivery": delivery,
        "log": [delivery],
    }


def escalate(state: SupportState):
    """Escalate rejected cases to a human team lead."""
    return {
        "final_reply": "",
        "log": ["Case escalated to a team lead. No reply was sent."],
    }


def after_pii_redact(state: SupportState):
    if state.get("blocked_reason"):
        return END
    if state.get("injection_detected"):
        return "lookup"
    return "triage"


def after_risk_check(state: SupportState):
    if state.get("blocked_reason"):
        return END
    return "draft"


def after_draft(state: SupportState):
    route = state.get("route", "chat")
    if route in ("staff", "ack"):
        return "human_review"
    if route in ("chat", "auto"):
        return "send"
    return END


def after_review(state: SupportState):
    return "escalate" if state.get("decision") == "rejected" else "send"


def build_graph():
    """Compile the LangGraph support workflow with InMemorySaver checkpointer."""
    builder = StateGraph(SupportState)
    for name, function in [
        ("pii_redact", pii_redact),
        ("triage", triage),
        ("lookup", lookup),
        ("policy", policy),
        ("risk_check", risk_check),
        ("draft", draft),
        ("human_review", human_review),
        ("send", send),
        ("escalate", escalate),
    ]:
        builder.add_node(name, function)

    builder.add_edge(START, "pii_redact")
    builder.add_conditional_edges("pii_redact", after_pii_redact, ["triage", "lookup", END])
    builder.add_edge("triage", "lookup")
    builder.add_edge("lookup", "policy")
    builder.add_edge("policy", "risk_check")
    builder.add_conditional_edges("risk_check", after_risk_check, ["draft", END])
    builder.add_conditional_edges("draft", after_draft, ["human_review", "send", END])
    builder.add_conditional_edges("human_review", after_review, ["send", "escalate"])
    builder.add_edge("send", END)
    builder.add_edge("escalate", END)
    return builder.compile(checkpointer=InMemorySaver())


def new_thread_id() -> str:
    return uuid.uuid4().hex


def _config(thread_id: str, callbacks: list | None = None):
    cfg: dict = {"configurable": {"thread_id": thread_id}}
    if callbacks:
        cfg["callbacks"] = callbacks
    return cfg


def start_case(
    graph,
    thread_id: str,
    ticket: str,
    email: str,
    user_id: str = "anonymous",
    customer_name: str = "",
):
    """Start a support workflow run with Langfuse session tracing using opaque user_id."""
    with observability.langfuse_trace(
        trace_name="support-desk-start",
        session_id=thread_id,
        user_id=user_id or "anonymous",
    ) as callbacks:
        yield from graph.stream(
            {
                "user_id": user_id or "anonymous",
                "ticket": ticket,
                "customer_email": email,
                "customer_name": customer_name,
                "log": [],
            },
            _config(thread_id, callbacks),
            stream_mode="updates",
        )


def resume_case(graph, thread_id: str, answer: dict):
    """Resume an interrupted human-review workflow under the same Langfuse session."""
    uid = case_state(graph, thread_id).get("user_id") or "anonymous"
    with observability.langfuse_trace(
        trace_name="support-desk-resume",
        session_id=thread_id,
        user_id=uid,
    ) as callbacks:
        yield from graph.stream(
            Command(resume=answer),
            _config(thread_id, callbacks),
            stream_mode="updates",
        )


def case_state(graph, thread_id: str) -> dict:
    return graph.get_state(_config(thread_id)).values


def pending_review(graph, thread_id: str):
    state = graph.get_state(_config(thread_id))
    for task in state.tasks:
        if task.interrupts:
            return task.interrupts[0].value
    return None


def evaluate_ticket(
    ticket: str,
    customer_email: str,
    user_orders: list[dict],
    order: dict | None = None,
) -> dict:
    """Run deterministic evaluation pipeline synchronously without sending mail or pausing."""
    state: SupportState = {
        "user_id": "eval",
        "ticket": ticket,
        "customer_email": customer_email,
        "customer_name": order.get("customer_name", "") if order else "",
        "user_orders": user_orders,
        "preset_order": order,
        "preset_order_locked": True,
        "log": [],
    }
    state.update(pii_redact(state))
    if not state.get("blocked_reason") and not state.get("injection_detected"):
        state.update(triage(state))
    state.update(lookup(state))
    state.update(policy(state))
    state.update(risk_check(state))
    if not state.get("blocked_reason") and not state.get("injection_detected"):
        state.update(draft(state))
    else:
        state["draft"] = state.get("draft", "")

    stats = {
        "input_tokens": int(state.get("input_tokens", 0)),
        "output_tokens": int(state.get("output_tokens", 0)),
        "seconds": float(state.get("model_seconds", 0.0)),
    }
    return {
        "route": state.get("route", "staff"),
        "values": dict(state),
        "stats": stats,
        "error": state.get("model_error"),
    }

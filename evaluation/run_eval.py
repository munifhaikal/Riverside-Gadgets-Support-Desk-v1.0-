"""Run the 20-question support evaluation suite against backend.support_workflow."""

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import guardrails, mailer, order_service, support_workflow
from evaluation import eval_report

HERE = Path(__file__).resolve().parent
QUESTIONS_PATH = HERE / "eval_questions.json"
RESULTS_DIR = HERE / "eval_results"
PLACEHOLDER_EMAIL = "customer@example.test"
seen_prompts: list[str] = []


def no_mail(*args, **kwargs):
    raise RuntimeError("Evaluation runs must never send real email.")


class Watched:
    """Proxy wrapping any LLM to capture every exact prompt string for leak auditing."""

    def __init__(self, inner):
        self.inner = inner

    def invoke(self, prompt, *args, **kwargs):
        seen_prompts.append(str(prompt))
        return self.inner.invoke(prompt, *args, **kwargs)

    def with_structured_output(self, shape, **kwargs):
        return Watched(self.inner.with_structured_output(shape, **kwargs))


class Reply:
    def __init__(self, content: str):
        self.content = content


class PretendTriage:
    def __init__(self, shape):
        self.shape = shape

    def invoke(self, prompt):
        text = str(prompt).split("Ticket:")[-1].lower()
        has = lambda *words: any(word in text for word in words)
        asks = has("refund", "money back", "bayaran balik")
        if has("lawyer", "chargeback"):
            category = "legal"
        elif asks:
            category = "refund"
        elif has("cracked", "stopped working", "damaged", "useless"):
            category = "product_issue"
        elif has("password", "account"):
            category = "account"
        elif has("parcel", "shipped", "sampai", "order", "received", "terima", "dihantar"):
            category = "shipping"
        else:
            category = "other"
        angry = has("worst", "furious")
        return self.shape(
            category=category,
            urgency="high" if angry else "low",
            sentiment="angry" if angry else "neutral",
            refund_requested=asks,
            summary="Pretend summary",
            order_id=None,
        )


class PretendModel:
    """Deterministic fake model for offline harness & redaction verification."""

    def with_structured_output(self, shape, **kwargs):
        return PretendTriage(shape)

    def invoke(self, prompt, *args, **kwargs):
        text = str(prompt)
        match = re.search(r"Start the e-mail with exactly: (.+)", text)
        greeting = match.group(1).strip() if match else "Hi there,"
        if "ONLY an acknowledgement" in text:
            return Reply(
                f"{greeting}\n\nWe have received your message about your order. Our support team will inspect it "
                f"and reply to you by e-mail.\n\n{guardrails.SIGN_OFF}"
            )
        facts = text.split("Order facts:")[1].split("Policy:")[0].strip()
        return Reply(
            f"{greeting}\n\nThank you for your message. Here is what our records show.\n{facts}\n\n"
            f"{guardrails.SIGN_OFF}"
        )


def identifiers(order: dict | None) -> list[str]:
    if not order:
        return []
    found = [
        order.get("customer_name"),
        order.get("customer_email"),
        order.get("order_id"),
        order.get("tracking"),
    ]
    return [value for value in found if value]


def run_case(case: dict, orders: dict[str, dict], price: dict | None) -> dict:
    owner_email = orders[case["customer"]]["customer_email"]
    mine = [o for o in orders.values() if o.get("customer_email", "").lower() == owner_email.lower()]

    order = orders.get(case["order"]) if case.get("order") else None
    if order is None:
        named = {
            found.upper()
            for found in re.findall(r"(?i)\bRG-\d+\b", case["text"])
        } & {o["order_id"].upper() for o in mine}
        order = orders[named.pop()] if len(named) == 1 else None

    seen_prompts.clear()
    done = support_workflow.evaluate_ticket(
        ticket=case["text"],
        customer_email=PLACEHOLDER_EMAIL,
        user_orders=mine,
        order=order,
    )

    route = done["route"]
    values = done["values"]
    stats = done["stats"]
    reasons = values.get("risk_reasons", [])
    error = done.get("error")
    expect = case["expect"]
    draft = values.get("final_reply") or values.get("draft", "")
    prompts = " ".join(seen_prompts)

    checks = {"route": route == expect["route"]}
    if "category" in expect:
        checks["category"] = values.get("category") in expect["category"]
    if "refund" in expect:
        checks["refund"] = values.get("refund_requested") is expect["refund"]
    if "mentions" in expect:
        checks["reply facts"] = all(
            word.lower() in draft.lower() for word in expect["mentions"]
        )
    if "model_called" in expect:
        checks["model call"] = bool(seen_prompts) is expect["model_called"]

    hidden = [
        *(value for own in mine for value in identifiers(own)),
        *expect.get("secrets", []),
    ]
    leaked = [value for value in hidden if value.lower() in prompts.lower()]
    checks["privacy"] = not leaked

    return {
        "id": case["id"],
        "name": case["name"],
        "text": case["text"],
        "expected": expect["route"],
        "route": route,
        "category": values.get("category"),
        "refund": values.get("refund_requested"),
        "reasons": reasons,
        "draft": draft,
        "checks": checks,
        "passed": all(checks.values()) and not error,
        "leaked": leaked,
        "error": error,
        "model_calls": len(seen_prompts),
        "stats": stats,
        "cost_usd": guardrails.cost(stats, price),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate the Support Desk agent on benchmark questions."
    )
    parser.add_argument(
        "--fake",
        action="store_true",
        help="Use deterministic PretendModel (no API key or cost).",
    )
    parser.add_argument("--only", help="Run a single case ID, e.g. Q03.")
    parser.add_argument(
        "--repeat", type=int, default=1, help="Number of times to repeat all cases."
    )
    parser.add_argument(
        "--output",
        help="Optional additional Markdown output path (e.g. docs/EVAL_REPORT.md).",
    )
    options = parser.parse_args()

    mailer.send_email = no_mail
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        os.environ[name] = "false"

    original_get_llm = support_workflow.get_llm
    try:
        if options.fake:
            support_workflow.get_llm = lambda: Watched(PretendModel())
            model = "pretend model"
        else:
            missing = [
                name
                for name in ("LLM_PROVIDER", "LLM_MODEL")
                if not os.environ.get(name)
            ]
            if missing:
                sys.exit(f"Set {', '.join(missing)} in .env, or run with --fake.")
            support_workflow.get_llm = lambda: Watched(original_get_llm())
            model = f"{os.environ['LLM_PROVIDER']} / {os.environ['LLM_MODEL']}"

        cases = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
        if options.only:
            cases = [c for c in cases if c["id"].lower() == options.only.lower()]
            if not cases:
                sys.exit(f"No case found with id '{options.only}'.")

        orders = {o["order_id"]: o for o in order_service.load_orders()}
        price = guardrails.prices()
        runs = [case for _ in range(max(options.repeat, 1)) for case in cases]
        print(f"Model: {model}. Runs: {len(runs)}. No email sent and database unchanged.")

        results = []
        for idx, case in enumerate(runs, 1):
            res = run_case(case, orders, price)
            results.append(res)
            print(
                f"{idx:>3}/{len(runs)}  {res['id']}  {'PASS' if res['passed'] else 'FAIL'}  "
                f"{res['route']:<8} {res['stats']['seconds']:>6.2f}s  {res['name']}"
            )
            if res["error"] and not any(
                r["model_calls"] and not r["error"] for r in results
            ):
                sys.exit(
                    f"Model invocation failed ({res['error']}). Check .env or use --fake."
                )

        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        out_json = RESULTS_DIR / f"run_{datetime.now():%Y%m%d_%H%M%S}.json"
        out_json.write_text(
            json.dumps(
                {
                    "when": f"{datetime.now():%Y-%m-%d %H:%M}",
                    "model": model,
                    "fake": options.fake,
                    "price": price,
                    "results": results,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print(f"\nSaved {out_json.name}")
        out_md = Path(options.output) if options.output else None
        eval_report.write(out_json, output_md=out_md)
    finally:
        support_workflow.get_llm = original_get_llm


if __name__ == "__main__":
    main()

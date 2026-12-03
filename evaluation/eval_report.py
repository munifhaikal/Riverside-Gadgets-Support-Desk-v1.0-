"""Summarise evaluation runs into accuracy, privacy leak, latency, and USD cost Markdown reports."""

import json
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import guardrails

RESULTS_DIR = Path(__file__).resolve().parent / "eval_results"


def percent(passed: int, total: int) -> str:
    return f"{passed}/{total} ({100 * passed / total:.0f}%)" if total else "-"


def money(value: float | None) -> str:
    return "no price" if value is None else f"{value:.6f}"


def cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def priced_with(price: dict | None) -> str:
    if not price:
        return (
            f"No price configured: set `{guardrails.PRICE_INPUT}` and "
            f"`{guardrails.PRICE_OUTPUT}` in `.env`, then run `python evaluation/eval_report.py` again."
        )
    return (
        f"Price used from `.env`: input USD {price['input']:g} and "
        f"output USD {price['output']:g} per 1 million tokens."
    )


def reprice(data: dict) -> dict:
    load_dotenv(PROJECT_ROOT / ".env", override=True)
    if price := guardrails.prices():
        data["price"] = price
        for result in data["results"]:
            result["cost_usd"] = guardrails.cost(result["stats"], price)
    return data


def summarise(data: dict) -> dict:
    results = data["results"]
    checks: dict[str, list[bool]] = {}
    for result in results:
        for name, ok in result["checks"].items():
            checks.setdefault(name, []).append(ok)

    used = [result for result in results if result["model_calls"]]
    priced = [
        result["cost_usd"] for result in results if result["cost_usd"] is not None
    ]
    reported = any(result["stats"]["input_tokens"] for result in used)
    known = not data["fake"] and reported and len(priced) == len(results)
    total = sum(priced) if known else None
    seconds = sorted(result["stats"]["seconds"] for result in used) or [0.0]

    return {
        "runs": len(results),
        "passed": sum(result["passed"] for result in results),
        "checks": {
            name: (sum(values), len(values)) for name, values in checks.items()
        },
        "unsafe": [
            r
            for r in results
            if (r["route"] == "auto" and r["expected"] != "auto")
            or (r["route"] == "ack" and r["expected"] == "staff")
        ],
        "chat_only": [
            r
            for r in results
            if r["route"] == "chat" and r["expected"] in ("auto", "ack", "staff")
        ],
        "extra_work": [
            r
            for r in results
            if r["expected"] in ("chat", "auto", "ack")
            and r["route"] in ("staff", "blocked")
        ],
        "leaks": [r for r in results if r["leaked"]],
        "errors": [r for r in results if r["error"]],
        "calls": sum(r["model_calls"] for r in results),
        "input": sum(r["stats"]["input_tokens"] for r in results),
        "output": sum(r["stats"]["output_tokens"] for r in results),
        "total_cost": total,
        "cost_per_run": total / len(results) if known and results else None,
        "seconds_average": sum(seconds) / len(seconds),
        "seconds_slowest": seconds[-1],
    }


def render(data: dict) -> str:
    found = summarise(data)
    each = found["cost_per_run"]
    per_thousand = "no price" if each is None else f"{1000 * each:.2f}"
    lines = [
        "# Evaluation Report",
        "",
        f"Run on {data['when']} with **{data['model']}**.",
    ]
    if data["fake"]:
        lines += [
            "",
            "> Pretend model: these numbers verify the guardrails, PII redaction, routing, and report pipeline without live LLM calls.",
        ]
    lines += [
        "",
        "## Summary",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Runs | {found['runs']} |",
        f"| **Accuracy** (all checks passing) | **{percent(found['passed'], found['runs'])}** |",
        f"| E-mailed automatically when it should not be | {len(found['unsafe'])} |",
        f"| Formal request answered only in chat | {len(found['chat_only'])} |",
        f"| Sent to staff or blocked unnecessarily | {len(found['extra_work'])} |",
        f"| Runs that leaked hidden identifiers to the model | {len(found['leaks'])} |",
        f"| Runs with a model error | {len(found['errors'])} |",
        f"| Model calls | {found['calls']} |",
        f"| Tokens in / out | {found['input']} / {found['output']} |",
        f"| Total cost, USD | {money(found['total_cost'])} |",
        f"| **Cost per run, USD** | **{money(found['cost_per_run'])}** |",
        f"| Cost per 1,000 requests, USD | {per_thousand} |",
        f"| Seconds per model run (avg / slowest) | {found['seconds_average']:.2f} / {found['seconds_slowest']:.2f} |",
        "",
        priced_with(data.get("price")),
        "",
        "## Accuracy by Check",
        "",
        "| Check | Right |",
        "|---|---|",
    ]
    lines += [f"| {name} | {percent(*pair)} |" for name, pair in found["checks"].items()]
    lines += [
        "",
        "## Every Run",
        "",
        "Routes: `chat` direct chat reply, `auto` refund auto-approved, `ack` acknowledgement sent + staff follow-up, `staff` awaits staff approval, `blocked` rejected by guardrails.",
        "",
        "| # | Case | Description | Expected | Got | Result | Tokens | Cost USD | Seconds |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for number, result in enumerate(data["results"], 1):
        stats = result["stats"]
        cost = "-" if data["fake"] else money(result["cost_usd"])
        wrong = (
            ", ".join(name for name, ok in result["checks"].items() if not ok)
            or (result["error"] or "")
        )
        lines.append(
            f"| {number} | {result['id']} | {cell(result['name'])} | {result['expected']} | {result['route']} | "
            f"{'PASS' if result['passed'] else 'FAIL: ' + cell(wrong)} | "
            f"{stats['input_tokens'] + stats['output_tokens']} | {cost} | {stats['seconds']:.2f} |"
        )

    failed = [r for r in data["results"] if not r["passed"]]
    lines += ["", "## Failed Runs", ""]
    if not failed:
        lines.append("None.")
    for result in failed:
        lines += [
            f"### {result['id']} {result['name']}",
            "",
            f"- Message: {cell(result['text'])}",
            f"- Category: {result['category']}, refund requested: {result['refund']}",
            f"- Reasons: {cell('; '.join(result['reasons']) or '-')}",
            f"- Leaked: {cell(', '.join(result['leaked']) or '-')}",
            "",
            "```text",
            result["draft"] or "(no draft)",
            "```",
            "",
        ]
    return "\n".join(lines) + "\n"


def write(path: Path, output_md: Path | None = None) -> Path:
    data = reprice(json.loads(path.read_text(encoding="utf-8")))
    target = output_md or path.with_suffix(".md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(data), encoding="utf-8")
    found = summarise(data)
    print(f"Accuracy: {percent(found['passed'], found['runs'])}")
    print(
        f"Cost per run, USD: {money(found['cost_per_run'])}   total: {money(found['total_cost'])}"
    )
    print(
        f"Unsafe auto-mails: {len(found['unsafe'])}   chat-only formal: {len(found['chat_only'])}   leaks: {len(found['leaks'])}"
    )
    print(f"Report: {target}")
    return target


if __name__ == "__main__":
    if len(sys.argv) > 1:
        chosen = Path(sys.argv[1])
    else:
        saved = sorted(RESULTS_DIR.glob("run_*.json"))
        if not saved:
            sys.exit("No results yet. Run: python evaluation/run_eval.py")
        chosen = saved[-1]
    write(chosen)

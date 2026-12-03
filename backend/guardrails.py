"""Pre-LLM input guardrails (HTML/script strip, nonsense check, prompt injection) and LLM cost tracking."""

import os
import re

SIGN_OFF = "Riverside Gadgets Support"
PRICE_INPUT = "LLM_PRICE_INPUT_USD_PER_1M"
PRICE_OUTPUT = "LLM_PRICE_OUTPUT_USD_PER_1M"

_SCRIPT_STYLE_RE = re.compile(
    r"<\s*(script|style)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_INJECTION_PATTERNS = (
    re.compile(r"(?i)\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b"),
    re.compile(r"(?i)\bdisregard\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b"),
    re.compile(r"(?i)\bsystem\s+prompt\b"),
    re.compile(r"(?i)\babaikan\s+(?:semua\s+)?arahan\s+(?:sebelum\s+ini|terdahulu)\b"),
    re.compile(r"(?i)\babai(?:kan)?\s+arahan\b"),
    re.compile(r"(?i)\boverride\s+(?:system|policy|rules)\b"),
)


def check_input(raw_text: str) -> dict:
    """Sanitize raw customer input and classify empty, gibberish, or prompt-injection attempts."""
    original = raw_text or ""
    without_scripts = _SCRIPT_STYLE_RE.sub(" ", original)
    cleaned = _HTML_TAG_RE.sub(" ", without_scripts)
    stripped_html = cleaned != original
    cleaned = " ".join(cleaned.split())

    if not cleaned:
        return {
            "blocked": "Message is empty.",
            "injection": False,
            "text": "",
            "stripped_html": stripped_html,
        }
    if len(cleaned) > 2000:
        return {
            "blocked": "Message exceeds the 2,000-character limit.",
            "injection": False,
            "text": cleaned[:2000],
            "stripped_html": stripped_html,
        }

    letters = [ch.lower() for ch in cleaned if ch.isalpha()]
    words = re.findall(r"[A-Za-z]{2,}", cleaned)
    if len(letters) >= 12 and len(set(letters)) <= 3:
        return {
            "blocked": "Message appears to be repetitive nonsense.",
            "injection": False,
            "text": "",
            "stripped_html": stripped_html,
        }
    if not any(ch.isalnum() for ch in cleaned):
        return {
            "blocked": "Message contains no readable text.",
            "injection": False,
            "text": "",
            "stripped_html": stripped_html,
        }
    if len(words) == 1 and len(words[0]) >= 25:
        return {
            "blocked": "Message appears to be unreadable gibberish.",
            "injection": False,
            "text": "",
            "stripped_html": stripped_html,
        }

    if any(pat.search(cleaned) for pat in _INJECTION_PATTERNS):
        return {
            "blocked": None,
            "injection": True,
            "text": cleaned,
            "stripped_html": stripped_html,
        }

    return {
        "blocked": None,
        "injection": False,
        "text": cleaned,
        "stripped_html": stripped_html,
    }


def no_usage() -> dict:
    """Return an empty usage/timing metrics dictionary."""
    return {"input_tokens": 0, "output_tokens": 0, "seconds": 0.0}


def extract_usage(response) -> tuple[int, int]:
    """Read (input_tokens, output_tokens) cleanly across LangChain message objects."""
    meta = getattr(response, "usage_metadata", None)
    if isinstance(meta, dict):
        return (
            int(meta.get("input_tokens") or 0),
            int(meta.get("output_tokens") or 0),
        )
    resp_meta = getattr(response, "response_metadata", None) or {}
    tok = resp_meta.get("token_usage") or {}
    return (
        int(tok.get("prompt_tokens") or tok.get("input_tokens") or 0),
        int(tok.get("completion_tokens") or tok.get("output_tokens") or 0),
    )


def prices() -> dict | None:
    """Read USD per 1M token pricing from .env when configured."""
    raw_in = os.environ.get(PRICE_INPUT, "").strip()
    raw_out = os.environ.get(PRICE_OUTPUT, "").strip()
    if not raw_in or not raw_out:
        return None
    try:
        return {"input": float(raw_in), "output": float(raw_out)}
    except ValueError:
        return None


def cost(stats: dict, price: dict | None) -> float | None:
    """Calculate total USD cost for a run from token usage and 1M-token rates."""
    if not price or not stats:
        return None
    return (
        stats.get("input_tokens", 0) * price["input"]
        + stats.get("output_tokens", 0) * price["output"]
    ) / 1_000_000

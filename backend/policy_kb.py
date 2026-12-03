"""Knowledge-base loader and keyword-aware policy retrieval for support drafting."""

import re

from backend import storage

LEGAL_WORDS = ("lawyer", "legal", "sue", "chargeback", "tribunal", "police")
PDPA_SECTION = "Identity verification and PDPA privacy"
KB_FILE = "knowledge_base.md"

SECTIONS_FOR = {
    "shipping": ["Shipping"],
    "refund": ["Refunds and returns"],
    "product_issue": ["Damaged or faulty items", "Refunds and returns"],
    "account": ["Account and password"],
    "legal": ["Legal threats and chargebacks"],
    "other": [],
}


def search_policy(category: str, ticket: str = "", include_pdpa: bool = False) -> str:
    """Return matching sections from backend/data/knowledge_base.md."""
    text = storage.data_path(KB_FILE).read_text(encoding="utf-8")
    sections: dict[str, str] = {}
    for block in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
        title, _, body = block.partition("\n")
        sections[title.strip()] = body.strip()

    wanted = list(SECTIONS_FOR.get(category, []))
    if any(word in (ticket or "").lower() for word in LEGAL_WORDS):
        if "Legal threats and chargebacks" not in wanted:
            wanted.append("Legal threats and chargebacks")
    if include_pdpa and PDPA_SECTION not in wanted:
        wanted.append(PDPA_SECTION)
    return "\n\n".join(
        f"{name}:\n{sections[name]}" for name in wanted if name in sections
    )

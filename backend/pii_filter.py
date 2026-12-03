"""Malaysian PII redaction and reversible order/tracking masking for zero-leak LLM calls."""

import re

PATTERNS = (
    ("email address", "[e-mail]", re.compile(r"[^@\s,;<>()\"]+@[^@\s,;<>()\"]+\.[A-Za-z]{2,}")),
    ("NRIC/MyKad", "[IC number]", re.compile(r"(?<!\d)\d{6}[-\s]?\d{2}[-\s]?\d{4}(?!\d)")),
    ("payment card number", "[card number]", re.compile(r"(?<!\d)(?:\d[-\s]?){12,18}\d(?!\d)")),
    ("phone number", "[phone number]", re.compile(r"(?<![\w-])(?:\+?60|0)[-\s]?\d(?:[-\s]?\d){6,9}(?!\d)")),
    ("passport number", "[passport number]", re.compile(r"\b[A-Z]\d{7,8}\b")),
    ("long number", "[long number]", re.compile(r"(?<!\d)\d{9,}(?!\d)")),
)

WORD = r"[A-Z][a-zA-Z'’-]*"
TITLE = r"(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Encik|En|Puan|Pn|Cik|Tuan|Dato'|Dato|Datuk|Datin|Haji|Hajah)"
LINKED_NAME = re.compile(
    rf"\b(?:{WORD}\s+){{1,3}}(?:bin|binti|bte|bt|a/l|a/p|A/L|A/P)\s+{WORD}(?:\s+{WORD}){{0,2}}"
)
INTRODUCED_NAME = re.compile(
    r"(?i)\b(my name is|my name's|name\s*:|nama saya(?:\s+(?:ialah|adalah))?|saya bernama|nama\s*:)(\s*)"
    r"(?:(?!(?:and|but|where|my|i|dan|tapi|di|mana|pesanan|order)\b)[^\W\d_][\w'’/-]*(?:[ \t]+(?=\w))?){1,5}"
)
TITLED_NAME = re.compile(rf"\b({TITLE}\.?\s+){WORD}(?:\s+{WORD}){{0,3}}")
I_AM_NAME = re.compile(
    rf"\b((?:I am|I'm|I’m)\s+)(?!(?:Not|Still|Waiting|Very|So|The|From|In|At)\b){WORD}(?:\s+{WORD}){{0,3}}"
)
THIS_IS_NAME = re.compile(rf"\b([Tt]his is\s+){WORD}(?:\s+{WORD}){{1,3}}")

PLACE = r"(?:jalan|jln|lorong|lrg|persiaran|lebuhraya|lebuh|taman|tmn|pangsapuri|kondominium|residensi)"
ANY_PLACE = rf"(?:{PLACE}|kampung|kg|bandar|desa|seksyen|apartment|apartmen|blok|block|unit)"
STATES = (
    r"(?:Kuala Lumpur|Selangor|Pulau Pinang|Penang|Johor Bahru|Johor|Perak|Kedah|Kelantan|Terengganu|Pahang|"
    r"Melaka|Malacca|Negeri Sembilan|Perlis|Sabah|Sarawak|Putrajaya|Labuan|Petaling Jaya|Shah Alam|"
    r"Subang Jaya|Ipoh|George Town)"
)
POSTCODE = r"(?<![\w-])(?<!RM )\d{5},?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}"
ADDRESSES = (
    re.compile(
        rf"(?i:(?<![\w-])(?:no\.?\s*)?\d+[a-z]?(?:[-/]\d+[a-z]?)*\s*,?\s*\b{PLACE}\b\.?\s+[\w/'-]+)"
        r"(?:\s+[A-Z0-9][\w/'-]*){0,4}"
    ),
    re.compile(rf"\b(?i:{ANY_PLACE})\b(?:\.?\s+(?!(?:Is|Was|Of)\b)[A-Z0-9][\w/'-]*){{1,5}}"),
    re.compile(
        r"(?<![\w-])\d+[A-Za-z]?,?\s+(?:[A-Z][a-z]+\s+){1,3}(?:Road|Street|Avenue|Lane|Drive|Close|Crescent)\b"
    ),
    re.compile(POSTCODE),
)
AFTER_ADDRESS = re.compile(rf"\[address\](?:\s*,\s*(?:\[address\]|{STATES}))+")

ORDER_NUMBER = re.compile(r"\b[A-Z]{2}-\d{3,10}\b", re.IGNORECASE)
TRACKING_NUMBER = re.compile(r"\b[A-Z]{3,}-?\d{4,}[A-Z]*\b", re.IGNORECASE)
CODE = re.compile(r"\b(ORDER|TRACKING)_(\d+)\b", re.IGNORECASE)


def names_of(orders: list[dict], extra_names: list[str] | None = None) -> set[str]:
    """Collect customer full names and name parts (>=3 chars) from verified user orders."""
    found: set[str] = set()
    candidates = [order.get("customer_name", "") for order in orders] + list(extra_names or [])
    for raw in candidates:
        name = (raw or "").strip()
        if not name:
            continue
        found.update(part for part in [name, *name.split()] if len(part) >= 3)
    return found


def redact_pii(text: str, known=()) -> tuple[str, list[str]]:
    """Mask personal data (IC, card, phone, email, passport, names, addresses) and report kinds."""
    cleaned = text or ""
    detected: list[str] = []

    def _mark(kind: str) -> None:
        if kind not in detected:
            detected.append(kind)

    for kind, label, pattern in PATTERNS:
        if pattern.search(cleaned):
            cleaned = pattern.sub(label, cleaned)
            _mark(kind)

    for value in sorted(known, key=len, reverse=True):
        pat = re.compile(rf"(?i)(?<!\w){re.escape(value)}(?!\w)")
        if pat.search(cleaned):
            cleaned = pat.sub("[name]", cleaned)
            _mark("personal name")

    for pat in (LINKED_NAME,):
        if pat.search(cleaned):
            cleaned = pat.sub("[name]", cleaned)
            _mark("personal name")

    if INTRODUCED_NAME.search(cleaned):
        cleaned = INTRODUCED_NAME.sub(
            lambda found: f"{found.group(1)}{found.group(2)}[name]", cleaned
        )
        _mark("personal name")

    for pat in (TITLED_NAME, I_AM_NAME, THIS_IS_NAME):
        if pat.search(cleaned):
            cleaned = pat.sub(r"\1[name]", cleaned)
            _mark("personal name")

    for pat in ADDRESSES:
        if pat.search(cleaned):
            cleaned = pat.sub("[address]", cleaned)
            _mark("home address")

    cleaned = AFTER_ADDRESS.sub("[address]", cleaned)
    return cleaned, detected


def redact(text: str, known=()) -> str:
    """Mask all sensitive personal data and return only the scrubbed text."""
    cleaned, _ = redact_pii(text, known=known)
    return cleaned


def hide_numbers(text: str, orders: list[dict]) -> str:
    """Replace owned order/tracking IDs with ORDER_n / TRACKING_n placeholders and mask foreign IDs."""
    cleaned = text or ""
    for position, order in enumerate(orders, 1):
        for field, label in (("order_id", "ORDER"), ("tracking", "TRACKING")):
            if order.get(field):
                cleaned = re.sub(
                    re.escape(order[field]),
                    f"{label}_{position}",
                    cleaned,
                    flags=re.IGNORECASE,
                )
    return TRACKING_NUMBER.sub(
        "[tracking number]", ORDER_NUMBER.sub("[order number]", cleaned)
    )


def show_numbers(text: str, orders: list[dict]) -> str:
    """Restore ORDER_n and TRACKING_n placeholders in the final customer reply."""

    def real(found: re.Match) -> str:
        position = int(found.group(2)) - 1
        field = "order_id" if found.group(1).upper() == "ORDER" else "tracking"
        if 0 <= position < len(orders) and orders[position].get(field):
            return orders[position][field]
        return found.group()

    return CODE.sub(real, text or "")


def sanitize_for_llm(
    text: str, orders: list[dict], customer_name: str = ""
) -> tuple[str, list[str]]:
    """Apply full PII redaction plus order/tracking masking before any prompt leaves the app."""
    known = names_of(orders, extra_names=[customer_name] if customer_name else None)
    scrubbed, detected = redact_pii(text, known=known)
    return hide_numbers(scrubbed, orders), detected

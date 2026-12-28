"""Spotting personal data and secrets (OWASP LLM02: sensitive information disclosure).

Used to (1) keep message text and personal data out of logs, and (2) stop the agent from saving secrets
into its long-term memory. Pattern based, so it catches common formats, not everything.
"""
import re

_PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "secret": re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{20,}|"
                         r"ghp_[0-9A-Za-z]{20,}|AKIA[0-9A-Z]{12,})\b"),
    "card": re.compile(r"(?<![\d-])(?:\d[ -]?){13,19}(?![\d-])"),               # checked with the Luhn formula
    "id_number": re.compile(r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])|(?<!\d)(?<!\d\s)\d{4}\s\d{4}\s\d{4}(?!\s?\d)"),
    "phone": re.compile(r"(?<!\d)\+?\d(?:[\s().-]?\d){8,13}(?!\d)"),
}
_PASSWORD = re.compile(r"\b(?:password|passcode|pin)\b\s*(?:is|:|=)\s*\S+", re.IGNORECASE)


def _luhn_ok(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _scan(text: str) -> tuple[list[str], str]:
    """One pass over the patterns in order. Text already replaced by one pattern can't match a later one
    (so a card number is not also reported as a phone number)."""
    text = text or ""
    found = []
    if _PASSWORD.search(text):
        found.append("password")
        text = _PASSWORD.sub("[password]", text)
    for kind, pattern in _PATTERNS.items():
        def replace(match, kind=kind):
            if kind == "card" and not _luhn_ok(match.group()):
                return match.group()
            found.append(kind)
            return f"[{kind}]" + (" " if match.group().endswith(" ") else "")
        text = pattern.sub(replace, text)
    return list(dict.fromkeys(found)), text


def find_pii(text: str) -> list[str]:
    """Kinds of personal data found, e.g. ["email", "phone"]. Empty list = nothing found."""
    return _scan(text)[0]


def redact(text: str) -> str:
    """Replace personal data with a placeholder like [email]."""
    return _scan(text)[1]

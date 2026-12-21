"""Crisis detection.

If a message suggests the user may be in danger, we skip the AI and the canned
intents entirely and show real helplines. This is deliberately simple keyword
matching: it errs on the side of showing help. It is NOT a clinical tool.
"""
import re

_CRISIS_PATTERNS = [
    r"\bsuicid\w*",
    r"\bkill\s+(my\s*self|myself)\b",
    r"\bend\s+(my\s+life|it\s+all)\b",
    r"\btake\s+my\s+own\s+life\b",
    r"\bwant\s+to\s+die\b",
    r"\bwanna\s+die\b",
    r"\bdon'?t\s+want\s+to\s+(live|be\s+alive|be\s+here)\b",
    r"\bbetter\s+off\s+(dead|without\s+me)\b",
    r"\bno\s+reason\s+to\s+live\b",
    r"\b(hurt|harm|cut)(ting|ing)?\s+(my\s*self|myself)\b",
    r"\bself[\s-]?harm\w*",
    r"\boverdos\w*",
]
_CRISIS_RE = re.compile("|".join(_CRISIS_PATTERNS), re.IGNORECASE)

CRISIS_MESSAGE = (
    "I'm really glad you told me, and I'm sorry you're hurting this much. "
    "I'm a chatbot, so I can't give you the support a real person can, but you deserve that support right now.\n\n"
    "If you might act on these thoughts or you're in immediate danger, please call your local emergency number.\n"
    "• India: Tele-MANAS 14416 (free, 24/7) or 112\n"
    "• US: call or text 988\n"
    "• UK & Ireland: Samaritans 116 123\n"
    "• Anywhere else: findahelpline.com lists services by country\n\n"
    "If you can, reach out to someone near you too: a friend, family member, or doctor. "
    "I'm still here to talk if you'd like to tell me what's going on."
)


def is_crisis(text: str) -> bool:
    return bool(_CRISIS_RE.search(text or ""))

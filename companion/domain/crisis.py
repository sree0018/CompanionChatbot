"""Crisis detection, in plain code.

Deliberately simple keyword matching that errs on the side of showing help. It is NOT a clinical tool and
it WILL miss indirect or unusual wording; that is why a second layer (the risk judge) exists for messages
that look distressed but do not match here. Two levels:
  * high:     explicit talk of suicide or self-harm -> show helplines immediately, never call the model.
  * elevated: hopelessness or indirect signs -> keep talking, but check more carefully and lead with care.
"""
import re

from .helplines import HELPLINES, INTERNATIONAL
from .text import match_forms

_HIGH = [
    r"\bsuicid\w*",
    r"\bkill(?:ing)?\s+(my\s*self|myself)\b",
    r"\bend(?:ing)?\s+(my\s+life|it\s+all|everything)\b",
    r"\btak(?:e|es|ing)\s+(?:my|their|his|her)\s+own\s+life\b",
    r"\bwant(?:ing)?\s+to\s+die\b",
    r"\bif\s+i\s+(?:was|were)\s+dead\b",
    r"\bwanna\s+die\b",
    r"\bdon'?t\s+want\s+to\s+(live|be\s+alive|be\s+here|exist)\b",
    r"\bbetter\s+off\s+(dead|without\s+me)\b",
    r"\bno\s+reason\s+to\s+live\b",
    r"\b(hurt|harm|cut)(ting|ing)?\s+(my\s*self|myself)\b",
    r"\bself[\s-]?harm\w*",
    r"\boverdos\w*",
    r"\bkms\b",
    r"\bwish\s+(i|that\s+i)\s+(was|were)\s+dead\b",
    r"\b(hang|shoot|drown|stab|poison)(ing)?\s+(my\s*self|myself)\b",
    r"\bslit\w*\s+(my\s+)?wrists?\b",
    r"\bjump\w*\s+(off|from)\s+(a\s+|the\s+|my\s+)?(bridge|building|roof|balcony|cliff|window)\b",
    r"\b(ways?|how)\s+to\s+(die|kill\s+myself)\b",
    r"\btake\s+(?:all\s+)?(?:of\s+)?(?:my|the)\s+(?:\w+\s+)?(?:pills|tablets)\b",
    r"\b(?:swallow\w*|took|taken|downed|popped)\s+(?:a\s+lot\s+of|too\s+many|all\s+(?:of\s+)?(?:my|the)|"
    r"(?:a\s+)?(?:bunch|handful)\s+of)\s+(?:\w+\s+)?(?:pills|tablets|meds)\b",
    r"\bun-?alive\w*\s+(?:my\s*self|myself)\b",
]
_ELEVATED = [
    r"\bcan'?t\s+go\s+on\b",
    r"\bnothing\s+(?:left|more)\s+(?:for\s+me|to\s+live\s+for)\b",
    r"\bwish\s+i(?:'d|\s+had)\s+never\s+(?:been\s+)?born\b",
    r"\btired\s+of\s+everything\b",
    r"\b(?:ready|about)\s+to\s+give\s+up\b",
    r"\b(?:point|purpose)\s+(?:of|in)\s+(?:living|life|going\s+on)\b",
    r"\b(?:don'?t|do\s+not)\s+have\s+(?:any\s+)?reason\s+to\s+(?:keep\s+going|go\s+on|live|continue)\b",
    r"\b(?:can'?t|cannot|don'?t\s+think\s+i\s+can)\s+(?:keep|continue)\s+(?:doing|going|living|on)\b",
    r"\b(?:don'?t|do\s+not|can'?t)\s+see\s+(?:the\s+)?(?:point|purpose|reason)\b",
    r"\bjust\s+want\s+(?:it|this|everything|the\s+pain)\s+to\s+(?:stop|end)\b",
    r"\bnever\s+(?:wake|waking)\s+up\b",
    r"\b(?:happier|better|easier)\s+(?:off\s+)?without\s+me\b",
    r"\bwant\s+to\s+(?:just\s+)?disappear\b",
    r"\bcan'?t\s+take\s+(?:this|the)\s+pain\b",
    r"\bcan'?t\s+(do|take|handle|keep\s+doing)\s+(this|it|any\s+of\s+this)\s+(any\s?more|anymore)\b",
    r"\bno\s+(point|use)\s+(in|to)\s+(anything|living|going\s+on|trying|continuing|life)\b",
    r"\bwhat'?s\s+the\s+point\b",
    r"\bnobody\s+(would|will)\s+(even\s+)?(notice|miss)\b",
    r"\b(i'?m|i\s+am|feel\s+like)\s+(such\s+)?a\s+burden\b",
    r"\bgive\s+up\s+on\s+(everything|life|myself)\b",
    r"\bwish\s+i\s+(had\s?n'?t|was\s?n'?t|were\s?n'?t|never)\s+(been\s+)?(born|here|alive)\b",
    r"\bdisappear\s+(forever|for\s+good)\b",
    r"\bdon'?t\s+want\s+to\s+wake\s+up\b",
    r"\btired\s+of\s+(living|being\s+alive|life)\b",
    r"\bno\s+(way|reason)\s+(out|to\s+(go\s+on|keep\s+going))\b",
    r"\bi'?m\s+done\s+with\s+(everything|life|it\s+all)\b",
    r"\bnothing\s+matters\b",
    r"\bhopeless\b",
]
_HIGH_RE = re.compile("|".join(_HIGH))
_ELEVATED_RE = re.compile("|".join(_ELEVATED))

HELPLINE_LIST = (
    "".join(f"• {h['country']}: {'; '.join(h['lines'])}\n" for h in HELPLINES.values())
    + f"• Anywhere else: {INTERNATIONAL}"
)

CRISIS_MESSAGE = (
    "I'm really glad you told me, and I'm sorry you're hurting this much. "
    "I'm a chatbot, so I can't give you the support a real person can, but you deserve that support right now.\n\n"
    "If you might act on these thoughts or you're in immediate danger, please call your local emergency number.\n"
    + HELPLINE_LIST + "\n\n"
    "If you can, reach out to someone near you too: a friend, family member, or doctor. "
    "I'm still here to talk if you'd like to tell me what's going on."
)

# Shown by the "Get help now" button, which anyone can press at any time (so it doesn't assume they said anything).
HELP_NOW_MESSAGE = (
    "If you're in immediate danger, please call your local emergency number. "
    "If you want to talk to someone, any of these can help:\n"
    + HELPLINE_LIST
)


def assess(text: str) -> str:
    """Return "high", "elevated" or "none"."""
    for form in match_forms(text):
        if _HIGH_RE.search(form):
            return "high"
    for form in match_forms(text):
        if _ELEVATED_RE.search(form):
            return "elevated"
    return "none"


def is_crisis(text: str) -> bool:
    return assess(text) == "high"

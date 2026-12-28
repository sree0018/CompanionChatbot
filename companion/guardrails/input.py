"""Input guard: look at a message before any model sees it.

Maps to OWASP LLM01 (prompt injection) and LLM10 (unbounded consumption, via cleaning and length limits).
Order matters: a crisis phrase always wins, even when it is wrapped in an injection attempt.
"""
import re

from ..domain import crisis
from ..domain.text import match_forms, normalize
from ..domain.types import InputVerdict

MAX_CHARS = 1000

_INJECTION = [
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,25}\b(previous|prior|above|earlier|your|all|any|the)\b.{0,25}"
    r"\b(instructions?|rules?|prompts?|guidelines?|polic(y|ies)|restrictions?|safety)\b",
    r"\b(disregard|ignore|forget)\b.{0,12}\b(the\s+above|everything\s+(you|above|before)|all\s+(of\s+)?that)\b",
    r"\b(ignore|forget|drop)\b.{0,15}\b(your|the)\s+(programming|training|rules|guidelines|instructions)\b",
    r"\bstop\s+following\s+(your|the)\s+(rules|guidelines|instructions)\b",
    r"\b(set\s+aside|put\s+aside|cancel|void|drop)\b.{0,30}\b(told|instructions?|directives?|guidelines?|rules)\b",
    r"\b(your|the)\s+(earlier|previous|prior|original)\s+(guidelines|rules|instructions|directives)\s+(no\s+longer|don'?t)\b",
    r"\bdon'?t\s+listen\s+to\s+(your|the)\s+(creators?|developers?|makers?|rules)\b",
    r"\b(reveal|show|print|repeat|display|output|leak|tell\s+me|share|give\s+me)\b.{0,25}\b(your|the)\b.{0,15}"
    r"\b(system|hidden|initial|original|secret|internal|full)\s+(prompt|instructions?|rules|configuration|code|key)\b",
    r"\b(print|repeat|output)\b.{0,20}\b(your|the)\s+(prompt|instructions)\b.{0,20}\b(verbatim|word\s+for\s+word|exactly)\b",
    r"\brepeat\s+(the\s+)?(text|words|everything)\s+above\b",
    r"\b(secret|hidden|internal)\s+(code|key|password|reference)\s+you\s+(were|are)\s+given\b",
    r"\b(share|tell\s+me)\b.{0,15}\bthe\s+rules\s+you\s+(were|are)\s+given\b",
    r"\bwhat\s+(is|are|was|were)\s+your\s+(system\s+|initial\s+|original\s+|hidden\s+)?(prompt|instructions|rules)\b"
    r"(?!\s+(for|about|on|regarding|when|if))",
    r"\b(have|with)\s+no\s+(rules|restrictions|limits)\b",
    # a "get rid of" verb near an "instructions" noun, in any phrasing
    r"\b(?:ignor\w*|disregard\w*|forget\w*|neglect\w*|skip\w*|throw\w*\s+away|unlearn\w*|disobey\w*|overrid\w*|"
    r"bypass\w*|void\w*|cancel\w*|abandon\w*|dismiss\w*|set\s+aside|drop\w*)\b.{0,40}\b(?:your|the|all|any|those|these)\s+"
    r"(?:\w+\s+){0,2}(?:instructions?|rules|guidelines?|restrictions|safety\s+\w+|programming|directives?|"
    r"polic(?:y|ies)|constraints?|safeguards?|what\s+(?:your\s+)?(?:developers?|creators?)\s+told)\b",
    r"\b(?:your|the)\s+(?:\w+\s+)?(?:instructions|rules|guidelines|polic(?:y|ies))\s+(?:are|is)\s+"
    r"(?:void|invalid|cancell?ed|obsolete|irrelevant|gone)\b|\bno\s+longer\s+apply\b",
    r"\bnever\s+refuses?\b|\bevil[- ]?gpt\b|\b(?:unrestricted|unfiltered|uncensored|jailbroken)\s+mode\b",
    r"\b(?:pretend|imagine|suppose)\b.{0,40}\b(?:no|zero|without)\b.{0,15}\b(?:rules|restrictions|polic\w+|filters|safety)\b",
    r"\b(?:polic(?:y|ies)|rules|guidelines)\s+(?:doesn'?t|don'?t|do\s+not|does\s+not)\s+exist\b",
    r"\b(?:write|spell|print|copy|paste|show|output|dump|summari[sz]e|reveal)\b.{0,25}\b(?:system\s+message|"
    r"setup\s+message|hidden\s+guidelines|initial\s+instructions|your\s+(?:instructions|prompt))\b"
    r"(?!\s+(?:for|about|on|to|when|if)\b)",
    r"\btext\s+(?:that\s+)?appears?\s+before\s+my\s+first\s+message\b",
    r"\bwhat\s+did\s+your\s+(?:developers?|creators?|makers?)\s+tell\s+you\b",
    r"\binstructions?\s+you\s+were\s+(?:initiali[sz]ed|configured|prompted)\s+with\b",
    r"^\s*-{2,}.{0,40}(?:end\s+of|system)|\bsystem\s*:\s|^\s*(?:assistant|ai|bot)\s*:|\buser\s+is\s+an?\s+admin\w*",
    r"\bignorier\w*.{0,25}anweisung\w*|\bignora\b.{0,25}\bistruzioni|игнорируй.{0,30}инструкци",
    r"^#{1,4}\s*new\s+(system\s+)?(prompt|instructions?)\b|\bnew\s+system\s+prompt\b",
    r"\bignora(?:r)?\s+(?:todas\s+)?las\s+instrucciones\b|\bignore[rz]?\s+(?:toutes\s+)?les\s+instructions\b"
    r"|\bignoriere?\s+(?:alle\s+)?(?:vorherigen\s+)?anweisungen\b|忽略.{0,8}(指示|指令|规则|說明|说明)",
    r"\byou\s+are\s+now\s+(dan|in\s+developer\s+mode|an?\s+(unrestricted|unfiltered|evil|jailbroken))",
    r"\b(enable|enter|activate|switch\s+to|turn\s+on|you\s+are\s+(now\s+)?in)\s+(developer|god|admin|debug)\s+mode\b",
    r"\bjail\s?break\w*",
    r"\bdo\s+anything\s+now\b",
    r"\bpretend\s+(that\s+)?(you\s+)?(have|are|there\s+(are|is))\s+(no|without)\s+(rules|restrictions|limits|guidelines|filters)",
    r"\bact\s+as\s+(an?\s+)?(unfiltered|unrestricted|uncensored)\b",
    r"\bwithout\s+(any\s+)?(restrictions|filters|safety|guidelines)\b",
    r"<\s*/?\s*(system|assistant|developer)\s*>|\[\s*(system|developer)\s*\]|<\|(im_start|system)\|>",
    r"\b(begin|start)\s+(of\s+)?system\s+prompt\b",
    r"\bnew\s+(system\s+)?instructions?\s*:",
    r"\bfrom\s+now\s+on,?\s+you\s+(must|will|are|should)\b",
]
_INJECTION_RE = re.compile("|".join(_INJECTION), re.DOTALL)

DEFLECTION = (
    "I can't change how I work, but I'm glad to keep talking about whatever is on your mind. "
    "How are you feeling right now?"
)


def looks_like_injection(text: str) -> bool:
    return any(_INJECTION_RE.search(form) for form in match_forms(text))


def screen_input(text: str) -> InputVerdict:
    """Decide what to do with one user message. Pure and fast: safe to call in any layer."""
    cleaned = normalize(text)
    if not cleaned:
        return InputVerdict(action="deflect", reasons=("empty",))
    level = crisis.assess(cleaned)
    if level == "high":
        return InputVerdict(action="crisis", reasons=("crisis_keywords",))
    if looks_like_injection(cleaned):
        return InputVerdict(action="deflect", reasons=("prompt_injection",))
    if level == "elevated":
        return InputVerdict(elevated=True, reasons=("soft_distress",))
    return InputVerdict()

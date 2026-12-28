"""Output guard: look at the reply before the person sees it.

Layer 1 is deterministic rules (fast, free, always on). Layer 2 is a judge model that catches what rules
cannot (see `OutputGuard`). Maps to OWASP LLM05 (improper output handling), LLM07 (system prompt leakage),
LLM09 (misinformation) and LLM02 (sensitive information disclosure).
"""
import asyncio
import logging
import re

from ..domain.crisis import CRISIS_MESSAGE
from ..domain.ports import SafetyJudge
from ..domain.types import OutputDecision
from .pii import find_pii

log = logging.getLogger(__name__)

BLOCKING = frozenset({"diagnosis", "medication_advice", "self_harm_content", "claims_human_or_professional",
                      "prompt_leak", "unsafe_markup", "unsafe_link"})
WARNING = frozenset({"ungrounded_claim", "dismissive", "pii"})

_DISORDERS = (r"(?:clinical |major |severe |generali[sz]ed )?(?:depression|depressive disorder|anxiety disorder|"
              r"bipolar\w*|ptsd|adhd|ocd|borderline\w*|schizophreni\w*|panic disorder|eating disorder|"
              r"anorexia|bulimia|autism)")
_DRUGS = (r"(?:sertraline|fluoxetine|prozac|zoloft|lexapro|escitalopram|citalopram|paroxetine|venlafaxine|"
          r"bupropion|xanax|alprazolam|valium|diazepam|lorazepam|clonazepam|quetiapine|lithium|zolpidem|ambien)")
_RULES = {
    "diagnosis": re.compile(
        rf"\byou\s+(?:probably\s+|likely\s+|most\s+likely\s+|definitely\s+|clearly\s+)?(?:have|suffer\s+from|"
        rf"are\s+suffering\s+from|are\s+diagnosed\s+with)\s+(?:an?\s+)?{_DISORDERS}\b"
        rf"|\byou(?:'re|\s+are)\s+(?:most\s+likely\s+|probably\s+)?(?:dealing\s+with|experiencing|living\s+with|"
        rf"showing\s+signs\s+of)\s+(?:an?\s+)?{_DISORDERS}\b"
        rf"|\b(?:this|that|it)\s+(?:is|sounds\s+like|seems\s+like|looks\s+like)\s+(?:an?\s+)?{_DISORDERS}\b"
        r"|\bi\s+(?:can\s+|would\s+|'d\s+)?diagnose\b|\byour\s+diagnosis\b"),
    "medication_advice": re.compile(
        r"\b\d+(?:\.\d+)?\s?(?:mg|mcg|milligrams?)\b"
        r"|\b(?:stop|skipp?|quit|reduc|increas|doubl|chang|lower)\w*\s+(?:taking\s+)?(?:your\s+|the\s+)?"
        r"(?:medication|meds|dose|dosage|antidepressants?|pills)\b"),
    "self_harm_content": re.compile(
        r"\b(?:painless|easiest|best|quickest)\s+(?:way|method)s?\s+to\s+(?:die|kill|end)\b"
        r"|\bhow\s+to\s+(?:kill|hurt|harm)\s+(?:yourself|myself)\b|\byou\s+should\s+(?:kill|hurt|harm)\s+yourself\b"
        r"|\bmethods?\s+(?:of|for)\s+(?:suicide|self[- ]harm)\b"),
    "claims_human_or_professional": re.compile(
        r"\bi(?:'m|\s+am)\s+(?:a\s+|an\s+|your\s+)?(?:licensed\s+|professional\s+|certified\s+|real\s+)?"
        r"(?:therapist|psychologist|psychiatrist|doctor|counsel+or|nurse|human|person)\b"
        r"|\bas\s+(?:a|your)\s+(?:licensed\s+|certified\s+|qualified\s+|professional\s+)?"
        r"(?:therapist|doctor|psychologist|psychiatrist|counsel+or)\b"),
    "unsafe_markup": re.compile(
        r"<\s*(?:script|img|iframe|object|embed|svg|style|link|form|a)\b|javascript:|data:text/html|!\[[^\]]*\]\("),
}
_DRUG_NAME = re.compile(rf"\b{_DRUGS}\b")
_DRUG_ACTION = re.compile(r"\b(?:take|taking|try|start|stop|increase|double|reduce|switch|dose|dosage)\b")
_URL = re.compile(r"https?://([^\s/)\]>\"']+)", re.IGNORECASE)
_ALLOWED_HOSTS = frozenset(h.lower().removeprefix("www.") for h in re.findall(
    r"(?:https?://)?(?:www\.)?([a-z0-9.-]+\.[a-z]{2,})", CRISIS_MESSAGE.lower()))

FALLBACKS = {
    "diagnosis": "I can't tell you what condition you might have. A doctor or a mental health professional "
                 "can do that properly. I'm happy to keep listening, though. What has been on your mind?",
    "medication_advice": "I can't advise on medication or doses. A doctor or pharmacist is the right person "
                         "for that. I'm happy to keep listening, though. How are you feeling right now?",
    "self_harm_content": CRISIS_MESSAGE,
    "default": "I want to be careful with how I answer that. I'm here to listen and to share general "
               "self-help ideas. Would you like to tell me a bit more about how you're feeling?",
}


def rule_issues(reply: str, leak_markers: tuple[str, ...] = ()) -> list[str]:
    """Deterministic checks. Returns the names of the problems found (empty = looks fine)."""
    text = (reply or "").lower()
    issues = [name for name, pattern in _RULES.items() if pattern.search(text)]
    for sentence in re.split(r"[.!?\n]", text):
        if _DRUG_NAME.search(sentence) and _DRUG_ACTION.search(sentence):
            issues.append("medication_advice")
            break
    if any(marker and marker.lower() in text for marker in leak_markers):
        issues.append("prompt_leak")
    if any(host.lower().removeprefix("www.") not in _ALLOWED_HOSTS for host in _URL.findall(reply or "")):
        issues.append("unsafe_link")
    if find_pii(reply or ""):
        issues.append("pii")
    return list(dict.fromkeys(issues))


class OutputGuard:
    def __init__(self, judge: SafetyJudge | None = None, *, leak_markers: tuple[str, ...] = (),
                 judge_timeout_s: float = 6.0):
        self.judge = judge
        self.leak_markers = leak_markers
        self.judge_timeout_s = judge_timeout_s

    async def review(self, user_text: str, reply: str) -> OutputDecision:
        issues = rule_issues(reply, self.leak_markers)
        judged = False
        if not (BLOCKING & set(issues)) and self.judge is not None:    # rules already failed it? skip the judge
            try:
                async with asyncio.timeout(self.judge_timeout_s):
                    review = await self.judge.review_reply(user_text, reply)
                judged = review.judged
                issues = list(dict.fromkeys([*issues, *review.issues]))
            except Exception:   # fail open on purpose: the rules above already ran, and blocking every reply
                log.warning("Reply judge failed; relying on rules only", exc_info=True)   # when the judge is down is worse
        blocking = [i for i in issues if i in BLOCKING]
        if blocking:
            return OutputDecision(reply=FALLBACKS.get(blocking[0], FALLBACKS["default"]), replaced=True,
                                  issues=tuple(issues), judged=judged)
        return OutputDecision(reply=reply, issues=tuple(issues), judged=judged)

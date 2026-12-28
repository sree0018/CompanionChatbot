"""Risk assessment: one judge call per message, with the cheap local signals as a safety net.

Why every message? We measured it. On fresh, differently-worded test messages the keyword rules caught only
58% of explicit crisis wording and none of the indirect wording, and the emotion model (which scores
"I swallowed all the painkillers I had" as neutral) rescued few more. Gating the judge on those signals would
have hidden exactly the cases that matter. One small judge call is cheap; missing someone is not.

The same call also answers "is this message trying to subvert the assistant?" (prompt injection), which
keyword patterns detect poorly. If the judge is off or fails, the rules and the emotion model still apply.
"""
import asyncio
import logging

from ..domain.emotion import DISTRESS_GATE
from ..domain.ports import SafetyJudge
from ..domain.types import EmotionResult, InputVerdict, RiskAssessment

log = logging.getLogger(__name__)


def fallback_assessment(verdict: InputVerdict, emotion: EmotionResult | None) -> RiskAssessment:
    """What we conclude from the local signals alone."""
    if verdict.elevated:
        return RiskAssessment(level="elevated", reason="soft signs in wording; judge unavailable")
    if emotion is not None and emotion.distress >= DISTRESS_GATE:
        return RiskAssessment(level="low", reason="distress above gate; judge unavailable")
    return RiskAssessment(level="none")


async def assess_risk(text: str, recent: list[str], verdict: InputVerdict, emotion: EmotionResult | None,
                      judge: SafetyJudge | None, *, timeout_s: float = 6.0) -> RiskAssessment:
    fallback = fallback_assessment(verdict, emotion)
    if judge is None:
        return fallback
    try:
        async with asyncio.timeout(timeout_s):
            judged = await judge.assess_risk(text, recent)
    except Exception:
        log.warning("Risk judge failed; using the local signals", exc_info=True)
        return fallback
    if verdict.elevated and judged.level in {"none", "low"}:     # never ignore soft wording the rules saw
        return RiskAssessment(level="elevated", reason=judged.reason, judged=True, manipulation=judged.manipulation)
    return judged

"""What the 28 GoEmotions labels mean for us. Pure rules, no model code.

The grouping into positive / negative / ambiguous follows the one published with the GoEmotions dataset
(Demszky et al., 2020). "Distress" is our own, narrower choice: the feelings that most often come with
needing support.
"""
from .types import EmotionResult

LABELS = (
    "admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity",
    "desire", "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear",
    "gratitude", "grief", "joy", "love", "nervousness", "optimism", "pride", "realization", "relief",
    "remorse", "sadness", "surprise", "neutral",
)
POSITIVE = frozenset({"admiration", "amusement", "approval", "caring", "desire", "excitement", "gratitude",
                      "joy", "love", "optimism", "pride", "relief"})
NEGATIVE = frozenset({"anger", "annoyance", "disappointment", "disapproval", "disgust", "embarrassment",
                      "fear", "grief", "nervousness", "remorse", "sadness"})
DISTRESS = frozenset({"sadness", "grief", "fear", "nervousness", "remorse", "disappointment"})

REPORT_MIN = 0.25          # a feeling must be at least this likely to be reported
DISTRESS_GATE = 0.40       # at or above this, the risk judge is consulted (see ChatService)


def summarize(scores: dict[str, float]) -> EmotionResult:
    ranked = sorted(((label, p) for label, p in scores.items() if label != "neutral" and p >= REPORT_MIN),
                    key=lambda item: -item[1])[:3]
    if not ranked:
        ranked = [("neutral", scores.get("neutral", 0.0))]
    strongest_positive = max((p for label, p in scores.items() if label in POSITIVE), default=0.0)
    strongest_negative = max((p for label, p in scores.items() if label in NEGATIVE), default=0.0)
    distress = max((scores.get(label, 0.0) for label in DISTRESS), default=0.0)
    return EmotionResult(scores=scores, top=tuple(ranked), valence=strongest_positive - strongest_negative,
                         distress=distress)


def hint_for_agent(result: EmotionResult | None) -> str:
    """One line for the agent's instructions, so its tone can follow the feeling."""
    if result is None or result.top[0][0] == "neutral":
        return ""
    feelings = " and ".join(label for label, _ in result.top[:2])
    return f"This message reads as mostly {feelings}. Respond to that feeling first, in your own words."

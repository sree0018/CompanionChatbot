"""Small immutable value objects passed between layers."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class EmotionResult:
    scores: dict[str, float]                 # probability for each of the 28 GoEmotions labels
    top: tuple[tuple[str, float], ...]       # up to three strongest feelings, strongest first
    valence: float                           # -1 (very negative) .. +1 (very positive)
    distress: float                          # 0..1: strength of sadness, grief, fear, nervousness ...

    def to_public(self) -> dict:
        """The small summary that is stored and shown. The raw 28 scores are not kept."""
        return {"top": [[label, round(p, 2)] for label, p in self.top],
                "valence": round(self.valence, 2), "distress": round(self.distress, 2)}


@dataclass(frozen=True)
class RiskAssessment:
    level: str = "none"                      # none | low | elevated | high
    reason: str = ""
    judged: bool = False                     # False when the judge model was not used or failed
    manipulation: bool = False               # the message tries to subvert the assistant (prompt injection)


@dataclass(frozen=True)
class ReplyReview:
    issues: tuple[str, ...] = ()
    judged: bool = False


@dataclass(frozen=True)
class InputVerdict:
    action: str = "allow"                    # allow | crisis | deflect
    elevated: bool = False                   # soft signs of distress: be extra careful, maybe ask the judge
    reasons: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class OutputDecision:
    reply: str
    replaced: bool = False
    issues: tuple[str, ...] = ()
    judged: bool = False

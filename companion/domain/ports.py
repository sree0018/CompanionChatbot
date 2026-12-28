"""Ports: the interfaces the inner layers need from the outside world.

The core logic is written against these Protocols, never against Gemini or ONNX directly. Real
implementations live in `companion/adapters/`; tests plug in simple fakes. (This is the "ports and
adapters" or "hexagonal" idea: dependencies point inwards, so any outside piece can be swapped.)
"""
from typing import Protocol

from .types import EmotionResult, ReplyReview, RiskAssessment


class EmotionAnalyzer(Protocol):
    def analyze(self, text: str) -> EmotionResult: ...


class SafetyJudge(Protocol):
    async def assess_risk(self, user_text: str, recent: list[str]) -> RiskAssessment: ...

    async def review_reply(self, user_text: str, reply: str) -> ReplyReview: ...

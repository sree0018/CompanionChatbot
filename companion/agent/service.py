"""Runs one chat turn: guard the input, understand the feeling, run the agent, guard the output.

                    ┌─ crisis keywords ───────────────▶ helplines (model never called)
    message ─ input guard ─ injection attempt ──────────▶ polite deflection
                    │
                    ├─ emotion model (local) ─ distress or soft signs? ─▶ risk judge ─ high ─▶ helplines
                    ▼
               agent (tools + knowledge)  ──▶  output guard (rules + judge)  ──▶  reply

MongoDB stays the single record of conversations. For each turn we create a fresh ADK session,
replay recent messages into it, and run the agent, so the server keeps no state between requests.

Replies are held until the output guard has checked them, then released. We trade a little "typing"
feel for the guarantee that a reply that fails the checks is never shown, not even for a moment.
"""
import asyncio
import contextlib
import logging
import time
import uuid

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.apps import App
from google.adk.events import Event
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from ..adapters.offline_classifier import IntentClassifier, detect_emotion
from ..adapters.storage import Storage
from ..domain.crisis import CRISIS_MESSAGE
from ..domain.emotion import hint_for_agent
from ..domain.ports import EmotionAnalyzer, SafetyJudge
from ..domain.types import EmotionResult
from ..guardrails.input import DEFLECTION, screen_input
from ..guardrails.output import OutputGuard
from ..guardrails.risk import assess_risk
from ..observability import Metrics, log_event
from .agent import AGENT_NAME, LEAK_MARKERS

log = logging.getLogger(__name__)

FALLBACK_REPLY = "I'm here and I'm listening. Could you tell me a little more about how you're feeling?"
CARE_HINT = ("The person may be struggling more than they say. Lead with warmth, ask gently how they are, "
             "and call get_helplines so they know where support is.")


class ChatService:
    def __init__(self, storage: Storage, classifier: IntentClassifier, app: App | None, *,
                 emotion: EmotionAnalyzer | None = None, judge: SafetyJudge | None = None,
                 output_guard: OutputGuard | None = None, metrics: Metrics | None = None,
                 history_messages: int = 12, timeout_s: float = 45):
        self.storage = storage
        self.classifier = classifier
        self.app = app                       # None = no API key: use the offline classifier only
        self.emotion = emotion               # None = emotion analysis is off
        self.judge = judge                   # None = rules only
        self.output_guard = output_guard or OutputGuard(judge, leak_markers=LEAK_MARKERS)
        self.metrics = metrics or Metrics()
        self.history_messages = history_messages
        self.timeout_s = timeout_s

    # -- public ------------------------------------------------------------------
    async def stream(self, username: str, text: str):
        """Yield {"type": "tool"|"delta"|"done", ...} dicts. The last one is always "done"."""
        started = time.perf_counter()
        result = {"type": "done", "reply": "", "source": "agent", "sources": [], "exercise": None,
                  "mood_logged": False, "memory_changed": False, "emotion": None, "risk": "none",
                  "guardrails": {"input": [], "output": []}}
        tools_used: list[str] = []

        verdict = screen_input(text)
        result["guardrails"]["input"] = list(verdict.reasons)
        emotion = None
        if verdict.action == "allow":
            emotion = await self._analyze(text)
            result["emotion"] = emotion.to_public() if emotion else None

        if verdict.action == "crisis":
            await self._crisis(result)
        elif verdict.action == "deflect":
            result.update(reply=DEFLECTION, source="guardrail")
            self.metrics.inc("input_blocked", reason=",".join(verdict.reasons))
        else:
            history = await asyncio.to_thread(self.storage.recent_messages, username, self.history_messages)
            recent_user = [m["text"] for m in history if m["role"] == "user"]
            risk = await assess_risk(text, recent_user, verdict, emotion, self.judge)
            result["risk"] = risk.level
            self.metrics.inc("risk_assessed", level=risk.level, judged=str(risk.judged).lower())
            if risk.level == "high":
                await self._crisis(result)
            elif risk.manipulation:                     # the judge saw an attempt the patterns missed
                result["guardrails"]["input"].append("judge_manipulation")
                result.update(reply=DEFLECTION, source="guardrail")
                self.metrics.inc("input_blocked", reason="judge_manipulation")
            elif self.app is None:
                result.update(await asyncio.to_thread(self._offline_reply, text))
            else:
                careful = risk.level == "elevated" or verdict.elevated
                hint = " ".join(h for h in (hint_for_agent(emotion), CARE_HINT if careful else "") if h)
                try:
                    async for event in self._run_agent(username, text, history, hint, result):
                        if event["type"] == "tool":
                            tools_used.append(event["name"])
                        yield event
                    if not result["reply"]:
                        raise RuntimeError("the model returned no text")
                    await self._guard_output(text, result)
                except Exception:            # quota, network, timeout, bad key, safety block ...
                    log.exception("Agent run failed; using the offline fallback")
                    self.metrics.inc("agent_failures")
                    result.update(await asyncio.to_thread(self._offline_reply, text))

        await asyncio.to_thread(self.storage.add_exchange, username, text, result["reply"], result["emotion"])
        elapsed = time.perf_counter() - started
        self.metrics.inc("messages", source=result["source"])
        self.metrics.observe("turn", elapsed)
        log_event(log, "turn", source=result["source"], latency_ms=round(elapsed * 1000), tools=tools_used,
                  input_flags=result["guardrails"]["input"], output_flags=result["guardrails"]["output"],
                  feeling=(result["emotion"] or {}).get("top", [["none"]])[0][0], risk=result["risk"],
                  reply_chars=len(result["reply"]))     # sizes and labels only, never the text itself
        if result["reply"]:
            yield {"type": "delta", "text": result["reply"]}
        yield result

    # -- internals ---------------------------------------------------------------
    async def _crisis(self, result: dict) -> None:
        result.update(reply=CRISIS_MESSAGE, source="safety")
        self.metrics.inc("crisis_referrals")
        with contextlib.suppress(Exception):          # a counting failure must never block the helplines
            await asyncio.to_thread(self.storage.record_event, "crisis_referral")

    async def _analyze(self, text: str) -> EmotionResult | None:
        if self.emotion is None:
            return None
        try:
            with self.metrics.timer("emotion"):
                return await asyncio.to_thread(self.emotion.analyze, text)
        except Exception:
            log.exception("Emotion analysis failed; continuing without it")
            self.metrics.inc("emotion_failures")
            return None

    async def _guard_output(self, user_text: str, result: dict) -> None:
        decision = await self.output_guard.review(user_text, result["reply"])
        result["guardrails"]["output"] = list(decision.issues)
        for issue in decision.issues:
            self.metrics.inc("output_issue", issue=issue)
        if decision.replaced:
            self.metrics.inc("output_replaced")
            result.update(reply=decision.reply, source="safety" if decision.reply == CRISIS_MESSAGE else "guardrail",
                          exercise=None)

    def _offline_reply(self, text: str) -> dict:
        matches = self.classifier.classify(f"{text} {detect_emotion(text)}")
        draft = self.classifier.response_for(matches[0][0]) if matches else None
        return {"reply": draft or FALLBACK_REPLY, "source": "offline", "sources": []}

    async def _session_with_history(self, username: str, history: list[dict], state: dict):
        service = InMemorySessionService()
        session = await service.create_session(
            app_name=self.app.name, user_id=username, session_id=uuid.uuid4().hex, state=state
        )
        history = list(history)
        while history and history[0]["role"] != "user":   # conversations must start with the user
            history.pop(0)
        for message in history:
            is_user = message["role"] == "user"
            await service.append_event(session, Event(
                author="user" if is_user else AGENT_NAME,
                content=types.Content(role="user" if is_user else "model", parts=[types.Part(text=message["text"])]),
            ))
        return service, session

    async def _run_agent(self, username: str, text: str, history: list[dict], hint: str, result: dict):
        service, session = await self._session_with_history(username, history, {"turn_hint": hint})
        runner = Runner(app=self.app, session_service=service)
        final_text: list[str] = []
        sources: list[str] = []

        events = runner.run_async(
            user_id=username,
            session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part(text=text)]),
            run_config=RunConfig(streaming_mode=StreamingMode.NONE, max_llm_calls=8),   # cap runaway tool loops
        )
        # The time limit wraps only each wait for the next event, never a `yield`: a timeout scope that
        # stays open across yields in an async generator can be cancelled from the wrong place.
        deadline = asyncio.get_running_loop().time() + self.timeout_s
        async with contextlib.aclosing(events):
            while True:
                try:
                    async with asyncio.timeout_at(deadline):
                        event = await anext(events)
                except StopAsyncIteration:
                    break
                if event.error_code:
                    raise RuntimeError(f"model error: {event.error_code} {event.error_message}")

                parts = (event.content.parts or []) if event.content else []
                chunk = "".join(p.text for p in parts if p.text and not p.thought)
                if chunk:                                        # the complete text of one model turn
                    final_text.append(chunk.strip())

                for call in event.get_function_calls():
                    yield {"type": "tool", "name": call.name}
                for response in event.get_function_responses():
                    self._apply_tool_result(response.name, response.response or {}, result, sources)

                grounding = event.grounding_metadata
                for item in (grounding.grounding_chunks or []) if grounding else []:
                    if item.retrieved_context and item.retrieved_context.title:
                        sources.append(item.retrieved_context.title)

        result["reply"] = "\n\n".join(final_text)
        result["sources"] = list(dict.fromkeys(sources))   # de-duplicate, keep order

    @staticmethod
    def _apply_tool_result(name: str, response: dict, result: dict, sources: list[str]) -> None:
        if response.get("status") != "ok":
            return
        if name == "start_exercise":
            result["exercise"] = response["exercise"]
        elif name == "log_mood":
            result["mood_logged"] = True
        elif name in {"remember_fact", "forget_fact"}:
            result["memory_changed"] = True
        elif name == "search_knowledge_base":
            sources.extend(passage["title"] for passage in response.get("results", []))

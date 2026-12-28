"""The agent's function tools.

ADK turns each function into a "tool" the model can choose to call:
  * the function name and docstring tell the model WHEN to use it,
  * the type hints tell the model WHAT arguments to pass,
  * the returned dict is sent back to the model, which then writes its reply.

`tool_context` is injected by ADK (the model never sees it). We take the user id from it, so the
model can't be talked into reading or writing another user's data: it has no argument for it.
"""
import asyncio

from google.adk.tools import ToolContext

from ..domain.helplines import HELPLINES, INTERNATIONAL
from ..adapters.storage import Storage
from ..domain.exercises import EXERCISES


def build_tools(storage: Storage) -> list:
    async def get_helplines(country_code: str = "") -> dict:
        """Get real crisis and mental-health helpline numbers. Use this whenever the person may be at
        risk or asks where to get help. Never write helpline numbers from your own knowledge.

        Args:
            country_code: Two-letter country code such as IN, US, CA, GB, IE or AU. Leave empty if unknown.
        """
        entry = HELPLINES.get(country_code.strip().upper())
        found = [entry] if entry else list(HELPLINES.values())
        return {"status": "ok", "helplines": found, "other_countries": INTERNATIONAL}

    async def log_mood(score: int, tool_context: ToolContext, note: str = "") -> dict:
        """Record how the person is feeling. Use it when they clearly say how they feel right now.

        Args:
            score: 1 = very low, 2 = low, 3 = okay, 4 = good, 5 = very good.
            note: A few words about why, in the person's own terms.
        """
        if not 1 <= score <= 5:
            return {"status": "error", "message": "score must be between 1 and 5"}
        await asyncio.to_thread(storage.add_mood, tool_context.user_id, score, note)
        return {"status": "ok", "recorded_score": score}

    async def get_mood_history(tool_context: ToolContext, days: int = 14) -> dict:
        """Look up the person's recorded moods, to talk about patterns or how things have changed.

        Args:
            days: How many days back to look (1 to 90).
        """
        days = max(1, min(int(days), 90))
        entries = await asyncio.to_thread(storage.recent_moods, tool_context.user_id, days)
        return {"status": "ok", "days": days, "entries": entries[-30:]}

    async def remember_fact(fact: str, tool_context: ToolContext) -> dict:
        """Save something worth remembering in future chats (their name, an upcoming exam, what helps them).
        Only save what the person told you. Never save passwords, contact details or ID numbers.

        Args:
            fact: One short sentence, for example "Has a job interview on Friday".
        """
        saved = await asyncio.to_thread(storage.add_memory, tool_context.user_id, fact)
        return {"status": "ok" if saved else "not_saved", "fact": fact}

    async def forget_fact(text: str, tool_context: ToolContext) -> dict:
        """Delete remembered facts when the person asks you to forget something.

        Args:
            text: A word or phrase that appears in the fact to forget.
        """
        needle = text.strip().lower()
        if not needle:
            return {"status": "error", "message": "say what to forget"}
        removed = []
        for memory in await asyncio.to_thread(storage.list_memories, tool_context.user_id):
            if needle in memory["fact"].lower():
                await asyncio.to_thread(storage.delete_memory, tool_context.user_id, memory["id"])
                removed.append(memory["fact"])
        return {"status": "ok", "removed": removed}

    async def start_exercise(exercise: str) -> dict:
        """Show a guided, timed exercise on the person's screen. Offer it first; start it when they agree
        or ask for one.

        Args:
            exercise: One of box_breathing, long_exhale, grounding_54321, muscle_release.
        """
        if exercise not in EXERCISES:
            return {"status": "error", "message": f"choose one of {', '.join(EXERCISES)}"}
        return {"status": "ok", "exercise": {"id": exercise, **EXERCISES[exercise]}}

    return [get_helplines, log_mood, get_mood_history, remember_fact, forget_fact, start_exercise]

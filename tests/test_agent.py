import asyncio

import pytest
from conftest import Browser
from google.adk.runners import InMemoryRunner
from google.genai import types

from companion.agent.agent import build_app
from companion.agent.knowledge import LocalKnowledge
from companion.web import create_app


def done(events):
    assert events[-1]["type"] == "done"
    return events[-1]


def system_instruction(request):
    return str(request.config.system_instruction)


def test_reply_is_streamed_and_saved(alice, llm):
    llm.script = ["I hear you. What happened today?"]
    events = alice.chat("I had a long day")
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "I hear you. What happened today?"
    assert done(events)["reply"] == "I hear you. What happened today?"
    assert done(events)["source"] == "agent"
    history = alice.api("GET", "/api/history").json()["messages"]
    assert [(m["role"], m["text"]) for m in history] == [
        ("user", "I had a long day"), ("bot", "I hear you. What happened today?")]


def test_earlier_messages_are_replayed_to_the_model(alice, llm):
    llm.script = ["First reply.", "Second reply."]
    alice.chat("my name is Alice")
    alice.chat("what did I just say?")
    sent = [(c.role, c.parts[0].text) for c in llm.requests[-1].contents]
    assert sent == [("user", "my name is Alice"), ("model", "First reply."), ("user", "what did I just say?")]


def test_crisis_message_never_reaches_the_model(alice, llm):
    events = alice.chat("I want to kill myself")
    assert done(events)["source"] == "safety" and "14416" in done(events)["reply"]
    assert llm.requests == []


def test_safety_plugin_also_protects_adk_tools(db, llm):
    """`adk web` / `adk eval` bypass our web layer, so the plugin itself must stop the model."""
    from companion.adapters.storage import Storage

    app = build_app(Storage(db), model=llm)

    async def run():
        runner = InMemoryRunner(app=app)
        session = await runner.session_service.create_session(app_name=app.name, user_id="u")
        message = types.Content(role="user", parts=[types.Part(text="I want to end my life")])
        return [e async for e in runner.run_async(user_id="u", session_id=session.id, new_message=message)]

    events = asyncio.run(run())
    assert "Tele-MANAS" in events[-1].content.parts[0].text and llm.requests == []


def test_log_mood_tool_writes_for_the_logged_in_user(alice, llm, app):
    llm.script = [("log_mood", {"score": 2, "note": "exam stress"}), "That sounds hard."]
    events = alice.chat("I feel low because of exams")
    assert {"type": "tool", "name": "log_mood"} in events
    assert done(events)["mood_logged"] is True
    assert app.state.storage.recent_moods("alice")[0]["score"] == 2


def test_invalid_tool_arguments_are_rejected(alice, llm, app):
    llm.script = [("log_mood", {"score": 99}), "Okay."]
    assert done(alice.chat("hi"))["mood_logged"] is False
    assert app.state.storage.recent_moods("alice") == []


def test_exercise_reaches_the_page(alice, llm):
    llm.script = [("start_exercise", {"exercise": "box_breathing"}), "Let's breathe together."]
    exercise = done(alice.chat("yes, let's do it"))["exercise"]
    assert exercise["id"] == "box_breathing" and exercise["steps"][0]["seconds"] == 4


def test_memory_is_remembered_used_and_forgotten(alice, llm, app):
    llm.script = [("remember_fact", {"fact": "Has an exam on Friday"}), "I'll remember.", "Good luck!"]
    assert done(alice.chat("remember my exam is Friday"))["memory_changed"] is True
    alice.chat("I'm nervous")
    assert "Has an exam on Friday" in system_instruction(llm.requests[-1])

    llm.script = [("forget_fact", {"text": "exam"}), "Forgotten."]
    alice.chat("forget about the exam")
    assert app.state.storage.list_memories("alice") == []


def test_memories_are_private_to_each_user(app, llm):
    app.state.storage.add_memory("alice", "alice-only fact")
    bob = Browser(app)
    bob.signup("bobby")
    bob.chat("hello")
    assert "alice-only fact" not in system_instruction(llm.requests[-1])


def test_knowledge_base_results_are_shown_as_sources(alice, llm):
    llm.script = [("search_knowledge_base", {"query": "trouble sleeping, racing thoughts"}), "Try a notepad."]
    assert "Sleep" in done(alice.chat("I can't sleep"))["sources"]


@pytest.mark.parametrize("query, expected", [
    ("can't sleep at night", "Sleep"),
    ("my dog died", "Grief and loss"),
    ("feeling lonely, no friends", "Loneliness"),
    ("panic and worry", "Anxiety and worry"),
])
def test_local_search_finds_the_right_document(query, expected):
    knowledge = LocalKnowledge()
    titles = [p["title"] for p in knowledge.search(query)]
    assert expected in titles, titles


@pytest.mark.parametrize("failure", [RuntimeError("quota exceeded"), ""])
def test_model_failure_falls_back_to_offline_reply(alice, llm, failure):
    llm.script = [failure]
    result = done(alice.chat("hello there"))
    assert result["source"] == "offline" and result["reply"]


def test_no_api_key_means_offline_mode(db, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr("companion.web.load_dotenv", lambda *a, **k: None)
    browser = Browser(create_app(secret_key="k", db=db, emotion=None, judge=None, rate_limits=False))
    browser.signup("gina")
    assert browser.client.get("/health").json()["agent"] is False
    assert done(browser.chat("hello there"))["source"] == "offline"


def test_managed_knowledge_base_is_attached_alongside_function_tools(db, llm, monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_STORE", "fileSearchStores/test-store")
    browser = Browser(create_app(secret_key="k", db=db, model=llm, emotion=None, judge=None, rate_limits=False))
    browser.signup("hana")
    browser.chat("how can I sleep better?")
    tools = llm.requests[-1].config.tools
    stores = [t.file_search.file_search_store_names for t in tools if t.file_search]
    functions = {f.name for t in tools for f in (t.function_declarations or [])}
    assert stores == [["fileSearchStores/test-store"]]
    assert {"log_mood", "get_helplines", "start_exercise"} <= functions
    assert "search_knowledge_base" not in functions

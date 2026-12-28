import json
import re

import mongomock
import pytest
from fastapi.testclient import TestClient
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from companion.domain.emotion import summarize
from companion.domain.types import ReplyReview, RiskAssessment
from companion.web import create_app


class FakeLlm(BaseLlm):
    """A scripted stand-in for Gemini, so the real ADK runner, tools and plugins run without a network.

    `script` holds what the model "says", one item per model call: a string (a text reply),
    a (tool_name, args) tuple (a tool call), or an Exception to raise.
    """

    model: str = "gemini-3.5-flash-lite"
    script: list = []
    requests: list = []

    async def generate_content_async(self, llm_request, stream=False):
        self.requests.append(llm_request)
        item = self.script.pop(0) if self.script else "A warm reply."
        if isinstance(item, Exception):
            raise item
        if callable(item):                      # a function of the request, for replies that depend on the prompt
            item = item(llm_request)
        if isinstance(item, tuple):
            name, args = item
            call = types.Part(function_call=types.FunctionCall(name=name, args=args))
            yield LlmResponse(content=types.Content(role="model", parts=[call]))
            return
        content = lambda text: types.Content(role="model", parts=[types.Part(text=text)])  # noqa: E731
        if stream and item:
            half = len(item) // 2
            yield LlmResponse(content=content(item[:half]), partial=True)
            yield LlmResponse(content=content(item[half:]), partial=True)
        yield LlmResponse(content=content(item), partial=False)


class FakeEmotion:
    """Stands in for the ONNX model: returns fixed scores, or scores chosen by keyword."""

    def __init__(self, by_keyword: dict[str, dict[str, float]] | None = None):
        self.by_keyword = by_keyword or {}
        self.calls: list[str] = []

    def analyze(self, text):
        self.calls.append(text)
        for keyword, scores in self.by_keyword.items():
            if keyword in text.lower():
                return summarize({"neutral": 0.0, **scores})
        return summarize({"neutral": 0.9})


class FakeJudge:
    """Stands in for the Gemini judge: set `risk` and `issues`, or `fail=True` to simulate an outage."""

    def __init__(self, risk="none", issues=(), fail=False, manipulation=False):
        self.risk, self.issues, self.fail, self.manipulation = risk, tuple(issues), fail, manipulation
        self.risk_calls: list[str] = []
        self.review_calls: list[tuple[str, str]] = []

    async def assess_risk(self, user_text, recent):
        self.risk_calls.append(user_text)
        if self.fail:
            raise RuntimeError("judge down")
        return RiskAssessment(level=self.risk, reason="fake", judged=True, manipulation=self.manipulation)

    async def review_reply(self, user_text, reply):
        self.review_calls.append((user_text, reply))
        if self.fail:
            raise RuntimeError("judge down")
        return ReplyReview(issues=self.issues, judged=True)


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    """Tests must never read your real .env, use a real key, or talk to a real database or model."""
    monkeypatch.setenv("COMPANION_NO_DOTENV", "1")
    monkeypatch.setenv("LOG_JSON", "0")
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "KNOWLEDGE_STORE", "GEMINI_MODEL", "JUDGE_MODEL",
                 "MONGO_URI", "USE_MEMORY_DB", "METRICS_TOKEN", "DAILY_MESSAGE_LIMIT"):
        monkeypatch.delenv(name, raising=False)


class Browser:
    """A logged-in (or not yet) browser session against the app."""

    def __init__(self, app):
        self.client = TestClient(app)
        self.csrf = ""

    def load(self, path):
        response = self.client.get(path)
        found = re.search(r'name="csrf-token" content="([^"]+)"', response.text)
        if found:
            self.csrf = found.group(1)
        return response

    def submit(self, path, **data):
        return self.client.post(path, data={"csrf_token": self.csrf, **data})

    def signup(self, username="alice", password="correct-horse", **extra):
        self.load("/signup")
        data = {"username": username, "password": password, "confirm": password, "adult": "yes"} | extra
        response = self.submit("/signup", **data)
        self.load("/chat")
        return response

    def api(self, method, path, **kwargs):
        headers = {"X-CSRF-Token": self.csrf} | kwargs.pop("headers", {})
        return self.client.request(method, path, headers=headers, **kwargs)

    def chat(self, message):
        """Send a message and return the list of streamed events."""
        response = self.api("POST", "/api/chat", json={"message": message})
        assert response.status_code == 200, response.text
        return [json.loads(line[6:]) for line in response.text.split("\n\n") if line.startswith("data: ")]


@pytest.fixture
def llm():
    return FakeLlm(script=[], requests=[])


@pytest.fixture
def db():
    return mongomock.MongoClient()["test"]


@pytest.fixture
def emotion():
    return FakeEmotion()


@pytest.fixture
def judge():
    return FakeJudge()


@pytest.fixture
def app(llm, db, emotion, judge):
    return create_app(secret_key="test-secret", db=db, model=llm, emotion=emotion, judge=judge, rate_limits=False)


@pytest.fixture
def browser(app):
    return Browser(app)


@pytest.fixture
def alice(browser):
    browser.signup("alice")
    return browser

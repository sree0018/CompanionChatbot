import mongomock
import pytest

from companion import create_app, limiter


class FakeResponder:
    """Stands in for Gemini so tests never touch the network."""
    enabled = True

    def __init__(self, reply="A warm AI reply."):
        self._reply = reply
        self.calls = []

    def reply(self, text, emotion, draft, history):
        self.calls.append({"text": text, "emotion": emotion, "draft": draft, "history": history})
        return self._reply


@pytest.fixture
def responder():
    return FakeResponder()


@pytest.fixture
def app(responder):
    app = create_app(
        {"TESTING": True, "SECRET_KEY": "test-secret", "RATELIMIT_ENABLED": False},
        db=mongomock.MongoClient()["test"],
        responder=responder,
    )
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client):
    """Load a page so the session has a CSRF token, and return it."""
    client.get("/login")
    with client.session_transaction() as s:
        return s["csrf"]


@pytest.fixture
def logged_in(client):
    token = csrf(client)
    client.post("/signup", data={"username": "alice", "password": "correct-horse", "confirm": "correct-horse", "csrf_token": token})
    client.get("/chat")  # the browser follows the redirect; this issues a fresh CSRF token
    with client.session_transaction() as s:
        token = s["csrf"]
    return client, token

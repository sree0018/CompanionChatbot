from conftest import Browser, FakeLlm

from companion.web import create_app


def test_health(browser):
    assert browser.client.get("/health").json() == {"status": "ok", "agent": True, "knowledge": "local",
                                                    "emotion": True, "judge": True}


def test_pages_render_with_security_headers(browser):
    for path in ("/", "/login", "/signup"):
        response = browser.client.get(path)
        assert response.status_code == 200
        assert "default-src 'self'" in response.headers["content-security-policy"]


def test_interactive_api_docs_are_off(browser):
    assert browser.client.get("/docs").status_code == 404


def test_api_requires_login(browser):
    for method, path in [("GET", "/api/history"), ("GET", "/api/moods"), ("GET", "/api/memories"),
                         ("POST", "/api/chat")]:
        assert browser.client.request(method, path, json={"message": "hi"}).status_code == 401


def test_signup_hashes_password(browser, app):
    response = browser.signup("Bob", "longenough1")
    assert response.url.path == "/chat"
    user = app.state.storage.users.find_one({"username": "bob"})
    assert "password" not in user and user["password_hash"].startswith(("scrypt:", "pbkdf2:"))


def test_signup_validation_and_age_gate(browser):
    assert browser.signup("carol", "short").status_code == 400
    assert browser.signup("carol", confirm="different-1").status_code == 400
    assert browser.signup("a b").status_code == 400
    response = browser.signup("carol", adult="")
    assert response.status_code == 400 and "18 or older" in response.text


def test_duplicate_username(app):
    assert Browser(app).signup("dave").status_code == 200
    assert Browser(app).signup("dave").status_code == 400


def test_login(app):
    Browser(app).signup("erin", "longenough1")
    browser = Browser(app)
    browser.load("/login")
    assert browser.submit("/login", username="erin", password="wrong-password").status_code == 401
    assert browser.submit("/login", username="erin", password="longenough1").url.path == "/chat"


def test_legacy_plaintext_account_is_upgraded(browser, app):
    users = app.state.storage.users
    users.insert_one({"username": "Namitha", "password": "old-plain-pw"})  # shape written by the first app
    browser.load("/login")
    assert browser.submit("/login", username="Namitha", password="old-plain-pw").url.path == "/chat"
    doc = users.find_one({"username": "Namitha"})
    assert "password" not in doc and "password_hash" in doc


def test_csrf_is_enforced(alice):
    assert alice.client.post("/api/chat", json={"message": "hi"}).status_code == 400
    assert alice.client.post("/logout", data={}).status_code == 400
    assert alice.client.delete("/api/memories").status_code == 400


def test_chat_input_validation(alice):
    for body in ({"message": "   "}, {"message": 123}, {}, {"message": "x" * 1001}):
        assert alice.api("POST", "/api/chat", json=body).status_code == 400
    assert alice.api("POST", "/api/chat", content=b"not json").status_code == 400
    assert alice.api("POST", "/api/chat", json={"message": "x" * 20_000}).status_code == 413


def test_moods(alice):
    assert alice.api("POST", "/api/moods", json={"score": 4, "note": "slept well"}).status_code == 200
    for bad in (0, 6, "3", True, None):
        assert alice.api("POST", "/api/moods", json={"score": bad}).status_code == 400
    moods = alice.api("GET", "/api/moods").json()["moods"]
    assert [(m["score"], m["note"]) for m in moods] == [(4, "slept well")]


def test_users_cannot_see_or_delete_each_others_data(app):
    alice, bob = Browser(app), Browser(app)
    alice.signup("alice")
    bob.signup("bobby")
    storage = app.state.storage
    storage.add_memory("alice", "alice's secret")
    storage.add_mood("alice", 1, "private")
    storage.add_exchange("alice", "private message", "reply")
    memory_id = storage.list_memories("alice")[0]["id"]

    assert bob.api("GET", "/api/memories").json()["memories"] == []
    assert bob.api("GET", "/api/moods").json()["moods"] == []
    assert bob.api("GET", "/api/history").json()["messages"] == []
    assert bob.api("DELETE", f"/api/memories/{memory_id}").status_code == 404
    assert alice.api("DELETE", f"/api/memories/{memory_id}").status_code == 200
    assert storage.list_memories("alice") == []


def test_chat_rate_limit(db):
    browser = Browser(create_app(secret_key="k", db=db, model=FakeLlm(script=[], requests=[]), emotion=None, judge=None))
    browser.signup("frank")
    codes = [browser.api("POST", "/api/chat", json={"message": "hi"}).status_code for _ in range(22)]
    assert codes[0] == 200 and codes[-1] == 429

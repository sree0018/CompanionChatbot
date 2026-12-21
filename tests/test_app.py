from conftest import FakeResponder, csrf


def post_json(client, token, path, body, method="post"):
    return getattr(client, method)(path, json=body, headers={"X-CSRF-Token": token})


# -- health / pages ------------------------------------------------------------
def test_health(client):
    assert client.get("/health").get_json()["status"] == "ok"


def test_pages_render(client):
    for path in ("/", "/login", "/signup"):
        assert client.get(path).status_code == 200


def test_chat_requires_login(client):
    assert client.get("/chat").status_code == 302
    assert client.post("/api/chat", json={"message": "hi"}).status_code in (400, 401)


# -- signup / login -----------------------------------------------------------
def test_signup_hashes_password_and_logs_in(client, app):
    token = csrf(client)
    r = client.post("/signup", data={"username": "Bob", "password": "longenough1", "confirm": "longenough1", "csrf_token": token})
    assert r.status_code == 302 and r.headers["Location"].endswith("/chat")
    user = app.extensions["storage"].users.find_one({"username": "bob"})
    assert "password" not in user and user["password_hash"].startswith(("scrypt:", "pbkdf2:"))


def test_signup_validation(client):
    token = csrf(client)
    def attempt(**kw):
        data = {"username": "carol", "password": "longenough1", "confirm": "longenough1", "csrf_token": token} | kw
        return client.post("/signup", data=data)
    assert attempt(password="short", confirm="short").status_code == 400
    assert attempt(confirm="different1").status_code == 400
    assert attempt(username="a b").status_code == 400


def test_duplicate_username_rejected(client):
    token = csrf(client)
    data = {"username": "dave", "password": "longenough1", "confirm": "longenough1", "csrf_token": token}
    assert client.post("/signup", data=data).status_code == 302
    client.post("/logout", data={"csrf_token": token})
    token = csrf(client)
    data["csrf_token"] = token
    assert client.post("/signup", data=data).status_code == 400


def test_login_wrong_and_right_password(client):
    token = csrf(client)
    creds = {"username": "erin", "password": "longenough1", "confirm": "longenough1", "csrf_token": token}
    client.post("/signup", data=creds)
    client.post("/logout", data={"csrf_token": token})
    token = csrf(client)
    assert client.post("/login", data={"username": "erin", "password": "wrong-pass", "csrf_token": token}).status_code == 401
    assert client.post("/login", data={"username": "erin", "password": "longenough1", "csrf_token": token}).status_code == 302


def test_legacy_plaintext_account_is_upgraded(client, app):
    users = app.extensions["storage"].users
    users.insert_one({"username": "Namitha", "password": "old-plain-pw"})  # shape written by the old app
    token = csrf(client)
    r = client.post("/login", data={"username": "Namitha", "password": "old-plain-pw", "csrf_token": token})
    assert r.status_code == 302
    doc = users.find_one({"username": "Namitha"})
    assert "password" not in doc and "password_hash" in doc


def test_csrf_blocks_forged_post(client):
    client.get("/login")
    assert client.post("/login", data={"username": "x", "password": "y"}).status_code == 400


# -- chat -----------------------------------------------------------------------
def test_chat_uses_ai_reply_and_saves_history(logged_in, responder):
    client, token = logged_in
    r = post_json(client, token, "/api/chat", {"message": "I feel nervous about tomorrow"})
    assert r.status_code == 200 and r.get_json() == {"reply": "A warm AI reply.", "source": "gemini"}
    assert responder.calls[0]["text"] == "I feel nervous about tomorrow"
    history = client.get("/api/history").get_json()["messages"]
    assert [m["role"] for m in history] == ["user", "bot"]


def test_chat_context_is_passed_on_second_message(logged_in, responder):
    client, token = logged_in
    post_json(client, token, "/api/chat", {"message": "I feel nervous"})
    post_json(client, token, "/api/chat", {"message": "about exams"})
    assert [m["text"] for m in responder.calls[1]["history"]][0] == "I feel nervous"


def test_chat_falls_back_when_gemini_fails(logged_in, app):
    client, token = logged_in
    app.extensions["responder"] = FakeResponder(reply=None)
    r = post_json(client, token, "/api/chat", {"message": "hello there"}).get_json()
    assert r["source"] in {"intent", "fallback"} and r["reply"]


def test_crisis_message_bypasses_ai(logged_in, responder):
    client, token = logged_in
    r = post_json(client, token, "/api/chat", {"message": "I want to kill myself"}).get_json()
    assert r["source"] == "safety" and "14416" in r["reply"] and "988" in r["reply"]
    assert responder.calls == []


def test_chat_input_validation(logged_in):
    client, token = logged_in
    assert post_json(client, token, "/api/chat", {"message": "   "}).status_code == 400
    assert post_json(client, token, "/api/chat", {"message": "x" * 1001}).status_code == 400
    assert post_json(client, token, "/api/chat", {"message": 123}).status_code == 400


def test_history_is_per_user_and_clearable(client, app):
    s = app.extensions["storage"]
    s.add_message("alice", "user", "secret of alice")
    token = csrf(client)
    client.post("/signup", data={"username": "bobby", "password": "longenough1", "confirm": "longenough1", "csrf_token": token})
    client.get("/chat")
    with client.session_transaction() as sess:
        token = sess["csrf"]
    assert client.get("/api/history").get_json()["messages"] == []
    s.add_message("bobby", "user", "hi")
    assert post_json(client, token, "/api/history", None, method="delete").get_json()["deleted"] == 1
    assert len(s.recent_messages("alice")) == 1


def test_rate_limit_on_chat(app, responder):
    import mongomock
    from companion import create_app
    limited = create_app({"TESTING": True, "SECRET_KEY": "k", "RATELIMIT_ENABLED": True}, db=mongomock.MongoClient()["rl"], responder=responder)
    c = limited.test_client()
    token = csrf(c)
    c.post("/signup", data={"username": "frank", "password": "longenough1", "confirm": "longenough1", "csrf_token": token})
    c.get("/chat")
    with c.session_transaction() as s:
        token = s["csrf"]
    codes = [post_json(c, token, "/api/chat", {"message": "hi"}).status_code for _ in range(22)]
    assert 429 in codes and codes[0] == 200

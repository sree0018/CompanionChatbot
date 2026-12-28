"""The web app: pages (login, signup, chat) and a small JSON/streaming API."""
import hmac
import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from fastapi import Body, Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from limits import parse as parse_rate
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from starlette.middleware.sessions import SessionMiddleware

from .adapters.gemini_judge import GeminiJudge
from .adapters.onnx_emotion import OnnxEmotionAnalyzer
from .agent.agent import DEFAULT_MODEL, LEAK_MARKERS, build_app
from .agent.service import ChatService
from .config import DATA_DIR, ROOT, api_key_present, connect_db, env_bool
from .domain.crisis import CRISIS_MESSAGE, HELP_NOW_MESSAGE
from .domain.helplines import HELPLINES, INTERNATIONAL
from .guardrails.output import OutputGuard
from .observability import Metrics, configure_logging, request_id
from .adapters.offline_classifier import IntentClassifier
from .adapters.storage import MAX_MESSAGE_LEN, MIN_PASSWORD_LEN, USERNAME_RE, Storage, UsernameTaken

log = logging.getLogger(__name__)
MAX_BODY_BYTES = 16 * 1024
SECURITY_HEADERS = [
    (b"content-security-policy", b"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
]


class GuardMiddleware:
    """Plain ASGI middleware (so it doesn't buffer streaming replies): size limit + security headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = uuid.uuid4().hex[:12]                  # one id per request, in every log line and a response header
        request_id.set(rid)
        length = dict(scope["headers"]).get(b"content-length", b"0")
        if not length.isdigit() or int(length) > MAX_BODY_BYTES:
            return await JSONResponse({"error": "Request too large."}, status_code=413)(scope, receive, send)

        path = scope["path"]
        cache = self.cache_policy(path)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                extra = [*SECURITY_HEADERS, (b"x-request-id", rid.encode())]
                if cache and message["status"] == 200:
                    extra.append((b"cache-control", cache))
                message["headers"] = [*message["headers"], *extra]
            await send(message)

        await self.app(scope, receive, send_with_headers)

    @staticmethod
    def cache_policy(path: str) -> bytes | None:
        """Vendored libraries are pinned by version, so browsers may keep them a year. Our own CSS, JS and icons
        are re-checked on every visit (a tiny "304 not modified" when unchanged), so edits show up at once."""
        if path.startswith("/static/vendor/"):
            return b"public, max-age=31536000, immutable"
        if path.startswith("/static/"):
            return b"no-cache"
        return None


def create_app(*, secret_key: str | None = None, db=None, model=None, classifier=None, emotion="auto",
               judge="auto", rate_limits: bool = True) -> FastAPI:
    """Build the app (the "composition root": the one place where real parts are chosen and connected).
    The keyword arguments exist so tests can inject fakes. emotion/judge: "auto", None (off) or an object."""
    if not env_bool("COMPANION_NO_DOTENV"):           # tests set this so they never read your real .env
        load_dotenv(ROOT / ".env")
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"), as_json=env_bool("LOG_JSON", True))

    secret_key = secret_key or os.environ.get("SECRET_KEY")
    if not secret_key:
        raise RuntimeError(
            "SECRET_KEY is not set. Generate one with:\n"
            '  python -c "import secrets; print(secrets.token_hex(32))"\n'
            "and put it in your .env file."
        )

    storage = Storage(db if db is not None else connect_db())
    knowledge_store = os.environ.get("KNOWLEDGE_STORE") or None
    metrics = Metrics()
    canary = secrets.token_hex(6)                     # hidden in the prompt; if it shows up in a reply, the prompt leaked
    agent_app = None
    if model is not None or api_key_present():
        agent_app = build_app(storage, model=model or os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL,
                              knowledge_store=knowledge_store, canary=canary)
    else:
        log.warning("GEMINI_API_KEY not set: the agent is off and replies come from the offline classifier")

    if emotion == "auto":
        try:
            emotion = OnnxEmotionAnalyzer.load_if_present(DATA_DIR / "emotion")
        except Exception:
            log.exception("Emotion model could not be loaded; emotion analysis is off")
            emotion = None
        if emotion is None:
            log.warning("Emotion model not found (run scripts/download_emotion_model.py); emotion analysis is off")
    if judge == "auto":
        judge = GeminiJudge(os.environ.get("JUDGE_MODEL") or DEFAULT_MODEL) \
            if api_key_present() and env_bool("JUDGE_ENABLED", True) else None
    chat_service = ChatService(
        storage, classifier or IntentClassifier(DATA_DIR), agent_app, emotion=emotion, judge=judge, metrics=metrics,
        output_guard=OutputGuard(judge, leak_markers=(canary, *LEAK_MARKERS)),
    )
    daily_limit = int(os.environ.get("DAILY_MESSAGE_LIMIT", "300"))
    metrics_token = os.environ.get("METRICS_TOKEN", "")

    # The interactive API docs are switched off: this is a public site, not a developer API.
    app = FastAPI(title="Companion", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        SessionMiddleware, secret_key=secret_key, same_site="lax", max_age=7 * 24 * 3600,
        https_only=env_bool("SESSION_COOKIE_SECURE"),   # set true once you have HTTPS
    )
    app.add_middleware(GuardMiddleware)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    app.state.storage = storage
    app.state.chat = chat_service
    app.state.metrics = metrics

    templates = Jinja2Templates(directory=ROOT / "templates")
    limiter = MovingWindowRateLimiter(MemoryStorage())

    # -- helpers ---------------------------------------------------------------
    def csrf_token(request: Request) -> str:
        if "csrf" not in request.session:
            request.session["csrf"] = secrets.token_hex(16)
        return request.session["csrf"]

    def check_csrf(request: Request, sent: str) -> None:
        expected = request.session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
            raise HTTPException(400, "Your session expired. Please reload the page and try again.")

    def limit(rate: str, *key: str) -> None:
        if rate_limits and not limiter.hit(parse_rate(rate), *key):
            raise HTTPException(429, "Too many requests. Please wait a moment.")

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def page(request: Request, name: str, status: int = 200, **context) -> HTMLResponse:
        context["csrf_token"] = csrf_token(request)
        return templates.TemplateResponse(request, name, context, status_code=status)

    def current_user(request: Request) -> str:
        username = request.session.get("username")
        if not username:
            raise HTTPException(401, "Please log in again.")
        return username

    def user_write(request: Request) -> str:
        """For API calls that change something: must be logged in AND carry the CSRF token."""
        username = current_user(request)
        check_csrf(request, request.headers.get("x-csrf-token", ""))
        return username

    def log_in(request: Request, username: str) -> RedirectResponse:
        request.session.clear()               # a fresh session on login prevents session fixation
        request.session["username"] = username
        return RedirectResponse("/chat", status_code=303)

    @app.exception_handler(HTTPException)
    async def on_http_error(request: Request, exc: HTTPException):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
        return page(request, "message.html", exc.status_code, title="Oops", message=exc.detail)

    # -- pages -----------------------------------------------------------------
    @app.get("/")
    def home(request: Request):
        if request.session.get("username"):
            return RedirectResponse("/chat", status_code=303)
        return page(request, "index.html")

    @app.get("/signup")
    def signup_page(request: Request):
        return page(request, "signup.html", username="", error=None)

    @app.post("/signup")
    def signup(request: Request, username: str = Form(""), password: str = Form(""), confirm: str = Form(""),
               adult: str = Form(""), csrf_token: str = Form("")):
        check_csrf(request, csrf_token)
        limit("10/hour", "signup", client_ip(request))
        username = storage.normalize_username(username)
        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 characters: letters, numbers, dot, dash or underscore."
        elif len(password) < MIN_PASSWORD_LEN:
            error = f"Password must be at least {MIN_PASSWORD_LEN} characters."
        elif password != confirm:
            error = "Passwords don't match."
        elif adult != "yes":
            error = "You need to be 18 or older to use Companion."   # required by the Gemini API terms
        if not error:
            try:
                storage.create_user(username, password)
            except UsernameTaken:
                error = "That username is taken. Please choose another."
        if error:
            return page(request, "signup.html", 400, username=username, error=error)
        return log_in(request, username)

    @app.get("/login")
    def login_page(request: Request):
        return page(request, "login.html", error=None)

    @app.post("/login")
    def login(request: Request, username: str = Form(""), password: str = Form(""), csrf_token: str = Form("")):
        check_csrf(request, csrf_token)
        limit("10/minute", "login", client_ip(request))
        stored = storage.verify_user(username, password)
        if not stored:
            return page(request, "login.html", 401, error="Invalid username or password.")
        return log_in(request, stored)

    @app.post("/logout")
    def logout(request: Request, csrf_token: str = Form("")):
        check_csrf(request, csrf_token)
        request.session.clear()
        return RedirectResponse("/", status_code=303)

    @app.get("/chat")
    def chat_page(request: Request):
        if not request.session.get("username"):
            return RedirectResponse("/login", status_code=303)
        return page(request, "chat.html", username=request.session["username"], help_message=HELP_NOW_MESSAGE)

    # -- API: chat ----------------------------------------------------------------
    @app.post("/api/chat")
    async def chat(request: Request, username: str = Depends(user_write)):
        limit("20/minute", "chat", username)
        try:
            payload = await request.json()
            text = payload["message"].strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(400, "Please type a message.")
        if not text:
            raise HTTPException(400, "Please type a message.")
        if len(text) > MAX_MESSAGE_LEN:
            raise HTTPException(400, f"Messages can be at most {MAX_MESSAGE_LEN} characters.")
        since = datetime.now(timezone.utc) - timedelta(days=1)       # a daily cap bounds cost (OWASP LLM10)
        if await run_in_threadpool(storage.count_user_messages_since, username, since) >= daily_limit:
            metrics.inc("daily_limit_hits")
            raise HTTPException(429, "You've reached today's message limit. Please come back tomorrow.")

        async def events():
            # Server-Sent Events: each message is a line "data: {...}" followed by a blank line.
            async for event in chat_service.stream(username, text):
                yield f"data: {json.dumps(event)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/history")
    def history(username: str = Depends(current_user)):
        return {"messages": storage.recent_messages(username, limit=50)}

    @app.delete("/api/history")
    def clear_history(username: str = Depends(user_write)):
        return {"deleted": storage.clear_messages(username)}

    # -- API: moods and memories ----------------------------------------------------
    @app.get("/api/moods")
    def moods(username: str = Depends(current_user)):
        return {"moods": storage.recent_moods(username, days=30)}

    @app.post("/api/moods")
    def add_mood(username: str = Depends(user_write), payload: dict = Body(...)):
        limit("20/minute", "mood", username)
        score, note = payload.get("score"), payload.get("note", "")
        if type(score) is not int or not 1 <= score <= 5 or not isinstance(note, str):
            raise HTTPException(400, "Mood score must be a whole number from 1 to 5.")
        storage.add_mood(username, score, note)
        return {"ok": True}

    @app.get("/api/memories")
    def memories(username: str = Depends(current_user)):
        return {"memories": storage.list_memories(username)}

    @app.delete("/api/memories")
    def clear_memories(username: str = Depends(user_write)):
        return {"deleted": storage.clear_memories(username)}

    @app.delete("/api/memories/{memory_id}")
    def delete_memory(memory_id: str, username: str = Depends(user_write)):
        if not storage.delete_memory(username, memory_id):
            raise HTTPException(404, "No such memory.")
        return {"deleted": 1}

    @app.get("/api/insights")
    def insights(username: str = Depends(current_user)):
        """Feelings over time, from the emotion model (separate from the moods people record themselves)."""
        return {"enabled": chat_service.emotion is not None, "days": storage.emotion_timeline(username, days=14)}

    @app.get("/safety")
    def safety_page(request: Request):
        return page(request, "safety.html", helplines=list(HELPLINES.values()), international=INTERNATIONAL,
                    crisis_message=CRISIS_MESSAGE)

    @app.get("/health")
    def health():
        """Used by Docker's health check, uptime monitors and you."""
        return {"status": "ok", "agent": agent_app is not None,
                "knowledge": "file_search" if knowledge_store else "local",
                "emotion": chat_service.emotion is not None, "judge": judge is not None}

    @app.get("/metrics")
    def metrics_endpoint(request: Request):
        """Counters in Prometheus format. Off unless METRICS_TOKEN is set; then needs `Authorization: Bearer ...`."""
        sent = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not metrics_token or not hmac.compare_digest(sent.encode(), metrics_token.encode()):
            raise HTTPException(404, "Not found.")
        return PlainTextResponse(metrics.render())

    return app

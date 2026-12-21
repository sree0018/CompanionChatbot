"""HTTP routes: pages (login/signup/chat) and a small JSON API."""
import hmac
import secrets
from functools import wraps

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from . import limiter
from .nlp import detect_emotion
from .safety import CRISIS_MESSAGE, is_crisis
from .storage import MAX_MESSAGE_LEN, MIN_PASSWORD_LEN, USERNAME_RE, UsernameTaken

bp = Blueprint("main", __name__)

FALLBACK_REPLY = "I'm here and I'm listening. Could you tell me a little more about how you're feeling?"


# -- helpers -----------------------------------------------------------------
def _storage():
    return current_app.extensions["storage"]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "username" not in session:
            if request.path.startswith("/api/"):
                return jsonify(error="Please log in again."), 401
            return redirect(url_for("main.login"))
        return view(*args, **kwargs)

    return wrapped


def _csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


@bp.app_context_processor
def _inject_csrf():
    return {"csrf_token": _csrf_token}


@bp.before_request
def _check_csrf():
    """Block cross-site form posts: every state-changing request must carry our per-session token."""
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not hmac.compare_digest(sent, session.get("csrf", "")):
            abort(400, description="Your session expired. Please reload the page and try again.")


@bp.errorhandler(400)
@bp.errorhandler(413)
def _bad_request(err):
    if request.path.startswith("/api/"):
        return jsonify(error=getattr(err, "description", "Bad request")), err.code
    return render_template("message.html", title="Oops", message=err.description), err.code


@bp.app_errorhandler(429)
def _too_many(_err):
    if request.path.startswith("/api/"):
        return jsonify(error="You're sending messages too quickly. Please wait a moment."), 429
    return render_template("message.html", title="Slow down", message="Too many attempts. Please wait a minute."), 429


def _chat_key():
    return session.get("username") or request.remote_addr


# -- pages ---------------------------------------------------------------------
@bp.get("/")
def home():
    if "username" in session:
        return redirect(url_for("main.chat_page"))
    return render_template("index.html")


@bp.route("/signup", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def signup():
    if request.method == "POST":
        username = _storage().normalize_username(request.form.get("username", ""))
        password = request.form.get("password", "")
        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 characters: letters, numbers, dot, dash or underscore."
        elif len(password) < MIN_PASSWORD_LEN:
            error = f"Password must be at least {MIN_PASSWORD_LEN} characters."
        elif password != request.form.get("confirm", ""):
            error = "Passwords don't match."
        if not error:
            try:
                _storage().create_user(username, password)
            except UsernameTaken:
                error = "That username is taken. Please choose another."
        if error:
            flash(error)
            return render_template("signup.html", username=username), 400
        session.clear()
        session["username"] = username
        session.permanent = True
        return redirect(url_for("main.chat_page"))
    return render_template("signup.html", username="")


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        username = _storage().verify_user(request.form.get("username", ""), request.form.get("password", ""))
        if username:
            session.clear()  # new session on login prevents session fixation
            session["username"] = username
            session.permanent = True
            return redirect(url_for("main.chat_page"))
        flash("Invalid username or password.")
        return render_template("login.html"), 401
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.home"))


@bp.get("/chat")
@login_required
def chat_page():
    return render_template("chat.html", username=session["username"])


# -- JSON API -------------------------------------------------------------------
@bp.get("/api/history")
@login_required
def history():
    return jsonify(messages=_storage().recent_messages(session["username"], limit=50))


@bp.delete("/api/history")
@login_required
def clear_history():
    return jsonify(deleted=_storage().clear_messages(session["username"]))


@bp.post("/api/chat")
@login_required
@limiter.limit("20 per minute", key_func=_chat_key)
def chat():
    payload = request.get_json(silent=True) or {}
    text = payload.get("message")
    if not isinstance(text, str) or not text.strip():
        return jsonify(error="Please type a message."), 400
    text = text.strip()
    if len(text) > MAX_MESSAGE_LEN:
        return jsonify(error=f"Messages can be at most {MAX_MESSAGE_LEN} characters."), 400

    username = session["username"]
    storage = _storage()
    context = storage.recent_messages(username, limit=current_app.config["HISTORY_CONTEXT_MESSAGES"])

    if is_crisis(text):
        reply, source = CRISIS_MESSAGE, "safety"
    else:
        classifier = current_app.extensions["classifier"]
        emotion = detect_emotion(text)
        matches = classifier.classify(f"{text} {emotion}")
        draft = classifier.response_for(matches[0][0]) if matches else None

        # Gemini needs the conversation to start with a user turn.
        while context and context[0]["role"] != "user":
            context.pop(0)
        ai_reply = current_app.extensions["responder"].reply(text, emotion, draft, context)

        if ai_reply:
            reply, source = ai_reply, "gemini"
        elif draft:
            reply, source = draft, "intent"
        else:
            reply, source = FALLBACK_REPLY, "fallback"

    storage.add_exchange(username, text, reply)
    return jsonify(reply=reply, source=source)


@bp.get("/health")
@limiter.exempt
def health():
    """Used by uptime checks and by you, to confirm the server is alive."""
    return jsonify(status="ok", gemini=current_app.extensions["responder"].enabled)

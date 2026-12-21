"""Companion chatbot: Flask application factory."""
import logging
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix

from .llm import GeminiResponder
from .nlp import IntentClassifier
from .storage import Storage

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

limiter = Limiter(key_func=get_remote_address, storage_uri="memory://")


def _env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _connect_db():
    """Return a pymongo Database. USE_MEMORY_DB=1 gives a throw-away in-memory one for local demos."""
    if _env_bool("USE_MEMORY_DB"):
        import mongomock  # dev-only dependency

        logging.getLogger(__name__).warning("Using in-memory database: data is lost on restart")
        return mongomock.MongoClient()["companion"]

    uri = os.environ.get("MONGO_URI")
    if not uri:
        raise RuntimeError("MONGO_URI is not set. Copy .env.example to .env and fill it in (or set USE_MEMORY_DB=1).")
    import pymongo

    client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=5000)
    # If the URI has a database name (/users in the old app) use it, so existing accounts keep working.
    return client.get_default_database(default="companion")


def create_app(test_config: dict | None = None, *, db=None, classifier=None, responder=None) -> Flask:
    load_dotenv(ROOT / ".env")
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))

    app = Flask(__name__, template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))

    secret = os.environ.get("SECRET_KEY")
    if not secret and not test_config:
        raise RuntimeError(
            "SECRET_KEY is not set. Generate one with:\n"
            '  python -c "import secrets; print(secrets.token_hex(32))"\n'
            "and put it in your .env file."
        )
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=_env_bool("SESSION_COOKIE_SECURE"),  # set true once you have HTTPS
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        MAX_CONTENT_LENGTH=16 * 1024,  # no legitimate request here is bigger than this
        RATELIMIT_ENABLED=True,
        HISTORY_CONTEXT_MESSAGES=10,
    )
    if test_config:
        app.config.update(test_config)

    # Behind Nginx every request appears to come from 127.0.0.1; trust one proxy hop for the real IP.
    if _env_bool("BEHIND_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.extensions["storage"] = Storage(db if db is not None else _connect_db())
    app.extensions["classifier"] = classifier or IntentClassifier(DATA_DIR)
    app.extensions["responder"] = responder or GeminiResponder(
        api_key=os.environ.get("GEMINI_API_KEY"),
        model=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
    )
    if not app.extensions["responder"].enabled:
        app.logger.warning("GEMINI_API_KEY not set: replies will use the built-in intent responses only")

    limiter.init_app(app)

    from .routes import bp

    app.register_blueprint(bp)
    return app

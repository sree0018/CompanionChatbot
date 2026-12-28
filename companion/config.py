"""Settings come from environment variables (loaded from .env in development)."""
import logging
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def api_key_present() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def connect_db(*, allow_memory_fallback: bool = False):
    """Return a pymongo Database. USE_MEMORY_DB=1 gives a throw-away in-memory one for local demos."""
    uri = os.environ.get("MONGO_URI")
    if env_bool("USE_MEMORY_DB") or (allow_memory_fallback and not uri):
        import mongomock  # dev-only dependency

        logging.getLogger(__name__).warning("Using in-memory database: data is lost on restart")
        return mongomock.MongoClient()["companion"]
    if not uri:
        raise RuntimeError("MONGO_URI is not set. Copy .env.example to .env and fill it in (or set USE_MEMORY_DB=1).")
    import pymongo

    client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=5000)
    # If the URI names a database (/users in the old app) use it, so existing accounts keep working.
    return client.get_default_database(default="companion")

"""Entry point for ADK's developer tools (development only, never expose these to the internet):

    adk web agents                      # chat UI with a trace of every model and tool call
    adk run agents/companion_agent      # chat in the terminal
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from companion.agent.agent import DEFAULT_MODEL, build_app  # noqa: E402
from companion.config import connect_db  # noqa: E402
from companion.adapters.storage import Storage  # noqa: E402

app = build_app(
    Storage(connect_db(allow_memory_fallback=True)),
    model=os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL,
    knowledge_store=os.environ.get("KNOWLEDGE_STORE") or None,
)
root_agent = app.root_agent

"""The knowledge base: documents the agent answers from (this pattern is called RAG,
Retrieval-Augmented Generation: retrieve relevant text first, then generate the answer using it).

Two interchangeable backends:
  * Gemini File Search (managed): Google stores, chunks, embeds and searches your documents.
    Used when KNOWLEDGE_STORE is set (create it with scripts/build_knowledge_base.py).
  * Local keyword search: a tiny stand-in over the same files, so development and tests
    work with no API key. It matches words, not meaning.
"""
import math
import re
from collections import Counter
from pathlib import Path

from google.adk.tools.base_tool import BaseTool
from google.genai import types

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
_STOPWORDS = set("a an and are as at be but by can do for from have how i im in is it me my of on or so "
                 "that the this to was what when with you your feel feeling".split())


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", text.lower()) if w not in _STOPWORDS and len(w) > 2]


class LocalKnowledge:
    def __init__(self, folder: Path = KNOWLEDGE_DIR):
        self.passages: list[dict] = []
        for path in sorted(folder.glob("*.md")):
            title = path.stem.replace("_", " ").capitalize()
            for block in re.split(r"(?m)^## ", path.read_text()):
                block = block.strip()
                if len(block) > 40:
                    self.passages.append({"title": title, "text": block})
        self._counts = [Counter(_words(p["title"] + " " + p["text"])) for p in self.passages]
        seen = Counter(w for counts in self._counts for w in counts)
        self._idf = {w: math.log(1 + len(self.passages) / n) for w, n in seen.items()}

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        terms = _words(query)
        scored = []
        for passage, counts in zip(self.passages, self._counts):
            score = sum(self._idf.get(t, 0) * min(counts[t], 3) for t in terms)
            if score > 0:
                scored.append((score, passage))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [passage for _, passage in scored[:top_k]]


def local_search_tool(knowledge: LocalKnowledge):
    async def search_knowledge_base(query: str) -> dict:
        """Search the self-help knowledge base. Use it before suggesting coping techniques or
        explaining things like anxiety, stress, sleep, low mood or loneliness.

        Args:
            query: What to look for, in a few words.
        """
        return {"status": "ok", "results": knowledge.search(query)}

    return search_knowledge_base


class FileSearchKnowledgeTool(BaseTool):
    """Attaches Gemini's server-side File Search to a request. Nothing runs on our side: the model
    searches the store itself. Combining it with our function tools needs a Gemini 3+ model."""

    def __init__(self, store_name: str, top_k: int = 4):
        super().__init__(name="file_search_knowledge", description="Managed knowledge base search")
        self.store_name = store_name
        self.top_k = top_k

    async def process_llm_request(self, *, tool_context, llm_request) -> None:
        llm_request.config = llm_request.config or types.GenerateContentConfig()
        llm_request.config.tools = llm_request.config.tools or []
        llm_request.config.tools.append(
            types.Tool(file_search=types.FileSearch(file_search_store_names=[self.store_name], top_k=self.top_k))
        )

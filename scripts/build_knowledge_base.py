"""Upload the files in knowledge/ to a Gemini File Search store (the managed knowledge base).

    python scripts/build_knowledge_base.py

Needs GEMINI_API_KEY in .env. Prints the KNOWLEDGE_STORE line to add to .env. Run it again after
changing documents: it creates a fresh store. Old stores are listed so you can delete them in
AI Studio, or pass --delete-old to have this script remove earlier stores with the same name.
Supported files include .md, .txt, .pdf and .docx.
"""
import argparse
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai

ROOT = Path(__file__).resolve().parent.parent
STORE_NAME = "companion-knowledge"
SUFFIXES = {".md", ".txt", ".pdf", ".docx"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delete-old", action="store_true", help=f"delete earlier '{STORE_NAME}' stores")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    files = sorted(p for p in (ROOT / "knowledge").iterdir() if p.suffix.lower() in SUFFIXES)
    if not files:
        sys.exit("No documents found in knowledge/")

    client = genai.Client()  # reads GEMINI_API_KEY
    old = [s.name for s in client.file_search_stores.list() if s.display_name == STORE_NAME]

    store = client.file_search_stores.create(
        config={"display_name": STORE_NAME, "embedding_model": "models/gemini-embedding-2"}
    )
    for path in files:
        print(f"uploading {path.name} ...", flush=True)
        operation = client.file_search_stores.upload_to_file_search_store(
            file=str(path), file_search_store_name=store.name,
            config={"display_name": path.stem.replace("_", " ").capitalize()},  # shown to users as the source
        )
        deadline = time.monotonic() + 300
        while not operation.done:
            if time.monotonic() > deadline:
                sys.exit(f"Timed out while indexing {path.name}")
            time.sleep(3)
            operation = client.operations.get(operation)
        if operation.error:
            sys.exit(f"Indexing {path.name} failed: {operation.error}")

    print(f"\nDone: {len(files)} documents. Add this line to .env (and to the server's .env):")
    print(f"KNOWLEDGE_STORE={store.name}")
    for name in old:
        if args.delete_old:
            client.file_search_stores.delete(name=name, config={"force": True})
            print(f"deleted old store {name}")
        else:
            print(f"older store still exists: {name}")


if __name__ == "__main__":
    main()

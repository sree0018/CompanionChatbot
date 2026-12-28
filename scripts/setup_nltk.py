"""Download the NLTK language data the classifier needs (tokenizer + lemmatizer).

Run once after installing requirements, and once on every new server:
    python scripts/setup_nltk.py
"""
import nltk

for package in ("punkt_tab", "wordnet"):
    ok = nltk.download(package, quiet=True)
    print(f"{package}: {'ok' if ok else 'FAILED'}")

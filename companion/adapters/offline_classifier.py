"""Intent classifier: text -> intent tag -> canned reply.

The trained network is a tiny feed-forward model (bag-of-words in, 345 intent
probabilities out). We run it with numpy so the server does not need TensorFlow.
"""
import json
import random
from pathlib import Path

import numpy as np
from nltk.stem import WordNetLemmatizer
from nltk.tokenize import word_tokenize
from textblob import TextBlob

# Below this probability we treat the classifier as "not sure".
CONFIDENCE_THRESHOLD = 0.15


def detect_emotion(text: str) -> str:
    """Very rough sentiment label from TextBlob polarity (kept from the original app)."""
    polarity = TextBlob(text).sentiment.polarity
    if polarity > 0:
        return "Happy"
    if polarity < 0:
        return "Sad"
    return "Neutral"


class IntentClassifier:
    def __init__(self, data_dir: str | Path):
        data_dir = Path(data_dir)
        self.words: list[str] = json.loads((data_dir / "words.json").read_text())
        self.classes: list[str] = json.loads((data_dir / "classes.json").read_text())
        self._word_index = {w: i for i, w in enumerate(self.words)}

        weights = np.load(data_dir / "model_weights.npz")
        n_layers = len([k for k in weights.files if k.startswith("w")])
        self._layers = [(weights[f"w{i}"], weights[f"b{i}"]) for i in range(n_layers)]

        self._responses = self._load_responses(data_dir / "intents.json")
        self._lemmatizer = WordNetLemmatizer()

    @staticmethod
    def _load_responses(path: Path) -> dict[str, list[str]]:
        """tag -> responses. Some tags appear more than once in intents.json; merge them."""
        merged: dict[str, list[str]] = {}
        for intent in json.loads(path.read_text())["intents"]:
            merged.setdefault(intent["tag"], []).extend(intent["responses"])
        return merged

    # -- text -> vector ------------------------------------------------------
    def _bag_of_words(self, sentence: str) -> np.ndarray:
        bag = np.zeros(len(self.words), dtype=np.float32)
        for token in word_tokenize(sentence):
            idx = self._word_index.get(self._lemmatizer.lemmatize(token.lower()))
            if idx is not None:
                bag[idx] = 1.0
        return bag

    # -- the network ---------------------------------------------------------
    def _predict(self, x: np.ndarray) -> np.ndarray:
        for w, b in self._layers[:-1]:
            x = np.maximum(x @ w + b, 0.0)  # Dense + ReLU
        w, b = self._layers[-1]
        logits = x @ w + b
        exp = np.exp(logits - logits.max())  # softmax (shifted for numerical stability)
        return exp / exp.sum()

    # -- public API ----------------------------------------------------------
    def classify(self, text: str) -> list[tuple[str, float]]:
        """Return [(tag, probability), ...] above the threshold, best first."""
        probs = self._predict(self._bag_of_words(text))
        hits = [(self.classes[i], float(p)) for i, p in enumerate(probs) if p > CONFIDENCE_THRESHOLD]
        return sorted(hits, key=lambda h: h[1], reverse=True)

    def response_for(self, tag: str) -> str | None:
        options = self._responses.get(tag)
        return random.choice(options) if options else None

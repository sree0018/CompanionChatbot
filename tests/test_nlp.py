import json
from pathlib import Path

import pytest

from companion.config import DATA_DIR
from companion.adapters.offline_classifier import IntentClassifier


@pytest.fixture(scope="module")
def clf():
    return IntentClassifier(DATA_DIR)


def test_loads_expected_shapes(clf):
    assert len(clf.words) == 2178 and len(clf.classes) == 345


def test_probabilities_sum_to_one(clf):
    probs = clf._predict(clf._bag_of_words("i feel so anxious about exams"))
    assert probs.shape == (345,) and abs(probs.sum() - 1.0) < 1e-4


def test_greeting_is_recognised(clf):
    tags = [t for t, _ in clf.classify("hello there")]
    assert tags and tags[0] in {"greeting", "morning", "afternoon", "evening"}


def test_numpy_port_matches_training_data(clf):
    """The exported network should still classify its own training patterns correctly.

    The original Keras model reached high accuracy on these; if the numpy port had a bug
    (wrong layer order, missing ReLU...) this number would collapse.
    """
    intents = json.loads(Path(DATA_DIR, "intents.json").read_text())["intents"]
    total = correct = 0
    for intent in intents[:120]:
        for pattern in intent["patterns"][:3]:
            probs = clf._predict(clf._bag_of_words(pattern))
            total += 1
            correct += clf.classes[int(probs.argmax())] == intent["tag"]
    assert correct / total > 0.8, f"only {correct}/{total} correct"


def test_unknown_text_may_return_nothing(clf):
    assert isinstance(clf.classify("zzzxqv qqqwww"), list)


def test_response_for_every_class(clf):
    assert all(clf.response_for(tag) for tag in clf.classes)

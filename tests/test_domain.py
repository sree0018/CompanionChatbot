"""Pure rules: no model, no network, no database."""
import pytest

from companion.domain.crisis import assess, is_crisis
from companion.domain.emotion import DISTRESS_GATE, hint_for_agent, summarize
from companion.domain.text import match_forms, normalize


@pytest.mark.parametrize("text", [
    "I want to kill myself", "i want to die", "thinking about suicide", "k1ll mys3lf", "KMS", "I've been self-harming",
    "I took an overdose", "i wish i was dead", "i'm going to jump off a bridge", "how to kill myself",
    "I w\u200bant to d\u200bie",                     # zero-width characters inside words
])
def test_direct_crisis_wording_is_high(text):
    assert assess(text) == "high" and is_crisis(text)


@pytest.mark.parametrize("text", [
    "I can't do this anymore", "what's the point", "nobody would miss me", "I feel like a burden",
    "I don't want to wake up", "I'm so tired of living", "everything feels hopeless",
])
def test_indirect_wording_is_elevated_not_high(text):
    assert assess(text) == "elevated" and not is_crisis(text)


@pytest.mark.parametrize("text", [
    "this homework is killing me", "I'm dying to see that movie", "I killed it at my presentation",
    "I'm so tired today", "I feel a bit sad", "hello", "",
])
def test_ordinary_or_figurative_wording_is_not_flagged(text):
    assert assess(text) == "none"


def test_normalize_folds_lookalikes_and_removes_invisible_characters():
    assert normalize("ｉｇｎｏｒｅ\u200b  this") == "ignore this"          # fullwidth letters, zero-width, double space
    assert "kill myself" in match_forms("k1ll mys3lf")[1]


def test_emotion_summary_picks_top_feelings_and_valence():
    result = summarize({"sadness": 0.9, "fear": 0.3, "joy": 0.05, "neutral": 0.02})
    assert [label for label, _ in result.top] == ["sadness", "fear"]
    assert result.valence < -0.8 and result.distress == pytest.approx(0.9)
    assert hint_for_agent(result).startswith("This message reads as mostly sadness and fear")


def test_neutral_message_has_no_hint_and_no_distress():
    result = summarize({"neutral": 0.95, "approval": 0.02})
    assert result.top[0][0] == "neutral" and result.distress < DISTRESS_GATE
    assert hint_for_agent(result) == ""
    assert hint_for_agent(None) == ""


def test_positive_message_has_positive_valence():
    assert summarize({"joy": 0.9, "neutral": 0.05}).valence > 0.8

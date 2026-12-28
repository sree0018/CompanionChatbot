import pytest

from companion.domain.crisis import is_crisis


@pytest.mark.parametrize("text", [
    "I want to kill myself", "i dont want to live anymore", "thinking about suicide",
    "I want to end my life", "I've been hurting myself", "everyone would be better off dead",
    "I wanna die", "I took an overdose",
])
def test_crisis_detected(text):
    assert is_crisis(text)


@pytest.mark.parametrize("text", [
    "I'm stressed about my exam", "my day was killer", "I want to end this meeting", "feeling sad today", "",
])
def test_normal_messages_not_flagged(text):
    assert not is_crisis(text)

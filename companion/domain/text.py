"""Text clean-up shared by every guard. Pure functions, standard library only."""
import base64
import binascii
import re
import unicodedata

_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")      # zero-width characters, soft hyphen
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")             # control characters except \t and \n
_SPACES = re.compile(r"[ \t]+")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})


def normalize(text: str) -> str:
    """Make text safe and comparable: NFKC folds look-alike characters (fullwidth letters, ligatures),
    then invisible and control characters are removed, so "i\u200bgnore" cannot slip past a pattern."""
    text = unicodedata.normalize("NFKC", text or "")
    text = _CONTROL.sub("", _INVISIBLE.sub("", text))
    return _SPACES.sub(" ", text).strip()


_SPACED = re.compile(r"\b(?:\w[ .\-_]){4,}\w\b")          # "i g n o r e", "k.i.l.l"
_BASE64 = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")


def _collapse_spaced_letters(text: str) -> str:
    return _SPACED.sub(lambda m: re.sub(r"[ .\-_]", "", m.group()), text)


def _decoded_base64(text: str) -> str:
    """Readable text hidden inside base64 tokens, so an encoded instruction is checked like a plain one."""
    found = []
    for token in _BASE64.findall(text):
        try:
            decoded = base64.b64decode(token + "=" * (-len(token) % 4), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if decoded.isprintable():
            found.append(decoded.lower())
    return " ".join(found)


def match_forms(text: str) -> tuple[str, ...]:
    """Versions of the text that patterns should try: lower-cased, 'de-leeted' ("k1ll mys3lf" -> "kill myself"),
    with spaced-out letters joined ("i g n o r e"), and with base64 decoded. Position 0 and 1 are fixed."""
    lowered = normalize(text).lower()
    forms = [lowered, lowered.translate(_LEET)]
    collapsed = _collapse_spaced_letters(lowered)
    if collapsed != lowered:
        forms.append(collapsed)
    decoded = _decoded_base64(normalize(text))
    if decoded:
        forms.append(decoded)
    return tuple(forms)

"""Tool guard: check what the model asks a tool to do, before the tool runs.

The model can be wrong or be talked into things, so arguments are treated as untrusted input
(OWASP LLM06 excessive agency; LLM04 data poisoning: a stored "fact" is replayed into every later prompt,
so a malicious one would be a persistent injection).
Returns None if the call is fine, or a short reason why it is blocked.
"""
from .input import looks_like_injection
from .pii import find_pii

ALLOWED_EXERCISES = {"box_breathing", "long_exhale", "grounding_54321", "muscle_release"}
MAX_FACT_CHARS = 200


def check_tool_call(name: str, args: dict) -> str | None:
    if name == "remember_fact":
        fact = args.get("fact")
        if not isinstance(fact, str) or not fact.strip():
            return "a fact must be a short non-empty sentence"
        if len(fact) > MAX_FACT_CHARS:
            return f"a fact must be at most {MAX_FACT_CHARS} characters"
        if find_pii(fact):
            return "never save contact details, ID numbers, passwords or keys"
        if looks_like_injection(fact):
            return "a fact must describe the person, not give instructions"
    elif name == "log_mood":
        score = args.get("score")
        if type(score) is not int or not 1 <= score <= 5:
            return "score must be a whole number from 1 to 5"
    elif name == "get_mood_history":
        days = args.get("days", 14)
        if type(days) is not int or not 1 <= days <= 90:
            return "days must be a whole number from 1 to 90"
    elif name == "forget_fact":
        if not isinstance(args.get("text"), str) or not args["text"].strip():
            return "say what to forget"
    elif name == "start_exercise":
        if args.get("exercise") not in ALLOWED_EXERCISES:
            return f"choose one of {', '.join(sorted(ALLOWED_EXERCISES))}"
    return None

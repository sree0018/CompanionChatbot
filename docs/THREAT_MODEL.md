# Threat model

What could go wrong, what stops it, and what is left over. Organised by the
[OWASP Top 10 for LLM Applications 2025](https://genai.owasp.org/llm-top-10/) (the 2026 edition's list is published
too; its status was unclear when this was written, so the established 2025 IDs are used). Files are under
`companion/`.

**Assets to protect:** the wellbeing of the person chatting; what they tell the service; their account; the
service's API keys and budget.

| OWASP risk | How it could happen here | Defences (where) | Residual risk |
|---|---|---|---|
| **LLM01 Prompt injection** | A message, a remembered note or a document tells the model to ignore its rules | Pattern screen (`guardrails/input.py`); the judge's `manipulation` flag (`adapters/gemini_judge.py`); text from users, notes and documents is declared *data* in the instructions (`agent/agent.py`); tool arguments validated (`tool_guard.py`); every reply checked (`output.py`) | Patterns alone catch only ~21% of fresh attacks (EVALUATION.md). The judge and output guard are the real defence. A determined attacker may still get odd (but checked) replies. |
| **LLM02 Sensitive information disclosure** | The bot repeats personal data; secrets stored in memory; personal data in logs | `pii.py` blocks saving emails, phone/ID numbers, cards, keys, passwords as "facts"; logs hold labels and sizes only; users can see and delete memories and chats; emotion labels stored, not raw scores | Messages go to Google's Gemini API: a paid (billing-enabled) key is required for real users. PII pattern lists are not exhaustive. |
| **LLM03 Supply chain** | A tampered model or package | Emotion model pinned to a repository revision and verified by SHA-256 (`scripts/download_emotion_model.py`); dependencies pinned (`requirements.txt`) | Transitive dependencies and the base image are not independently audited. |
| **LLM04 Data and model poisoning** | A fake "fact" saved to memory is replayed into every later prompt; a poisoned knowledge document | Memory facts screened for personal data and instruction-like text before saving (`tool_guard.py`); notes presented as data; knowledge documents are written and reviewed by the maintainer, not users | Documents are not clinically reviewed. If you add documents from others, review them. |
| **LLM05 Improper output handling** | Model output rendered as HTML/links/markdown images that leak data | Browser uses `textContent` only; Content-Security-Policy; reply rules reject tags, markdown images and non-allowlisted links (`output.py`) | — |
| **LLM06 Excessive agency** | The model uses a tool to touch someone else's data or take a harmful action | Few, narrow tools; user id from the login session, not from the model; argument validation before every call; no web, email or file access | Low: the worst a tool can do is write that person's own mood or memory entries. |
| **LLM07 System prompt leakage** | The model reveals its instructions | A hidden canary code plus phrases from the prompt are searched for in every reply and cause replacement; secrets are never placed in the prompt | The prompt is not secret by design (the repository is public); only its configuration values are. |
| **LLM08 Vector and embedding weaknesses** | Retrieval returns attacker-controlled text | Knowledge base is closed (maintainer-uploaded only); retrieved text is treated as data | A compromised Google account could alter the store. |
| **LLM09 Misinformation** | Wrong or invented advice | Instructed to ground advice in the knowledge base and say "I'm not sure" otherwise; sources shown to the user; reply judge flags invented claims about the person (`ungrounded_claim`, logged); no diagnosis or medication advice (rules + judge) | The model can still be wrong. Documents are **not clinically reviewed**. |
| **LLM10 Unbounded consumption** | Cost or availability attacks | 1,000-character messages; 16 KB bodies; 20 messages/minute and a daily cap per person; 8 model calls and 45 s per turn; signup/login rate limits; judge calls are tiny | Distributed attacks need a front proxy or a cloud budget alarm: set one. |

## The one that matters most: a person in crisis

| Failure | Mitigation |
|---|---|
| Explicit wording missed by keywords | The judge sees every message (D1 in ARCHITECTURE.md) |
| Indirect wording ("I just want it all to stop") | The judge; the agent is told to lead with care and call `get_helplines` |
| Judge unavailable | Rules + emotion model still run; soft warnings are never lowered |
| Model says something harmful | Output guard replaces it; self-harm content is replaced by the helplines |
| Helplines out of date | Numbers live in one file (`domain/helplines.py`); India 14416, US/Canada 988, UK 116 123, Australia 13 11 14 were checked against official sources; **re-check them periodically** |

## Out of scope / not handled

Risk to other people; non-English messages (the rules are English; the judge copes with more but was not
evaluated); users under 18 (a checkbox only); clinical efficacy or safety certification; legal compliance with any
particular law (California's SB 243 and Illinois's AI-therapy law were *read about*, not complied with by audit:
get legal advice before offering this to the public).

## Web-app basics (from the earlier phases)

Hashed passwords (with upgrade of legacy plain-text ones); CSRF tokens on every state-changing request; session
cookies `SameSite=Lax`, `Secure` behind HTTPS; fresh session on login; rate-limited signup/login; security headers
and CSP; API docs disabled; the app container runs as a non-root user and is never published directly.

# Nearlight

*A light nearby on the heaviest days.*

An AI depression companion for adults, built as an **agent** (Google ADK + Gemini) with a layered safety system
that is measured, not assumed.

**Not** a therapist or a crisis service, and **not tested with patients**. The self-help documents in `knowledge/` are general information that
has **not** been clinically reviewed. Read [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) before putting it in front of real people.

## What it does

* **Agent**: Gemini (`gemini-3.5-flash-lite`) decides when to use its tools: helplines, mood tracker and history, guided
  breathing and grounding exercises, long-term memory (visible and deletable by the user).
* **Knowledge base**: self-help documents searched with Gemini File Search (managed RAG), cited as sources.
* **Emotion analysis**: a local RoBERTa model (ONNX, INT8, ~40 ms) reads the feeling in each message: it shapes the
  agent's tone, draws a "how your messages felt" chart, and backs up the safety judge.
* **Guardrails**, in layers (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)):
  crisis keywords → helplines without calling the model · an LLM judge rates risk and manipulation on every message ·
  tool-argument validation · output checks (no diagnosis, medication advice, impersonation, risky links, prompt leaks)
  · PII-safe logs · rate limits and a daily cap.
* **Transparency**: an "AI, not a person" notice in the chat and a public [/safety](templates/safety.html) page.
* **A calm, accessible interface**: light, dark and "match my device" themes; a reduce-motion switch; an always-visible
  *Get help now* button with tap-to-call helplines; starter prompts; an animated breathing guide; a mood and memory panel;
  a phone layout. Built with no framework, about 72 KB on first load and about 1 KB on a repeat visit, using three free open-source
  libraries (the Atkinson Hyperlegible and Young Serif fonts, and Lucide icons, see [static/vendor](static/vendor/README.md)). Every page passes an automated
  axe-core WCAG 2.2 AA audit in light and dark, and `tests/test_ui.py` keeps the colour contrast and markup rules from regressing.
* **Offline fallback**: the original trained intent classifier answers if Gemini is unavailable.

## Measured, not assumed

Every safety layer is scored on labelled test sets in `evals/`, with a dev / hold-out / fresh-data discipline so the
numbers are honest. The headline finding changed the design: **keyword rules alone catch only a fraction of fresh crisis
wording**, so an LLM judge assesses every message. Results, method and limits: [docs/EVALUATION.md](docs/EVALUATION.md).

## Run it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/setup_nltk.py                  # language data for the offline fallback
python scripts/download_emotion_model.py      # 125 MB emotion model, checksum-verified
cp .env.example .env                          # fill in SECRET_KEY and GEMINI_API_KEY
python scripts/build_knowledge_base.py        # optional: managed knowledge base; add the printed line to .env
python app.py                                 # http://127.0.0.1:8000
```

No MongoDB handy? Set `USE_MEMORY_DB=1` in `.env` (data is lost on restart). Without a Gemini key the app still
runs and answers from the offline classifier.

## Deploying

The `Dockerfile` builds a self-contained image: it installs the dependencies and downloads the checksum-verified emotion
model at build time, runs as a non-root user and serves on port 8000 with a `/health` check.

* **Memory:** plan for at least 1 GiB. Measured here: about 270 MB for the libraries, about 500 MB with the emotion
  model loaded, and a peak of about 700 MB while handling a message.
* **One process on purpose.** The rate limiter and daily cap are held in memory, so run a single instance. Scaling out
  would need those counters moved into the database.
* **Settings:** every option is in `.env.example`. Set `SECRET_KEY`, `MONGO_URI` and `GEMINI_API_KEY` as secrets on the
  host, never in the image. The platform must allow the app to reach MongoDB and the Gemini API.
* **Real users:** use a Gemini key from a project with billing enabled. Google's free tier is not meant for personal data.

## Develop and test

```bash
pytest                                        # 212 tests, no key or network needed
python scripts/run_evals.py                   # offline evaluation: rules + emotion model on GoEmotions
python scripts/run_evals.py --live --agent    # + the Gemini judge on every set and 17 end-to-end agent cases
adk web agents                                # ADK's developer UI: every model and tool call (local only!)
```

## Layout

```
app.py                      uvicorn entry point
companion/
  domain/                   pure rules, no I/O: crisis, helplines, emotion taxonomy, ports (interfaces)
  guardrails/               input, risk, output, tool guard, PII, the ADK plugin
  adapters/                 MongoDB, Gemini judge, ONNX emotion model, offline classifier
  agent/                    the agent, its tools, knowledge search, and ChatService (one chat turn)
  web.py                    FastAPI app and composition root
  config.py observability.py
evals/                      labelled datasets, harness, saved results
knowledge/                  documents the agent answers from (edit these!)
tests/                      unit, pipeline, architecture and evaluation-regression tests
agents/companion_agent/     entry point and cases for `adk web` / `adk eval`
scripts/                    knowledge base, emotion model, evaluation runners, icon sprite builder
Dockerfile .github/            container image and CI
```

## Documents

| | |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | layers, one message end to end, design decisions and failure policy |
| [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) | OWASP LLM Top 10 mapped to defences and residual risk |
| [docs/EVALUATION.md](docs/EVALUATION.md) | what was measured, how, and what it means |
| [docs/AGENTS.md](docs/AGENTS.md) | agents, tools, RAG, memory: the concepts, using this code |

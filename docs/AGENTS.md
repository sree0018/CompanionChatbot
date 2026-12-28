# How the Nearlight agent works

A lesson in modern AI agents, using this project's own code.

## 1. Chatbot vs agent

A plain chatbot is one step: *message in, text out*. An **agent** runs a loop:

```
message ──▶ model thinks ──▶ needs a tool? ──yes──▶ run the tool ──▶ give the result back to the model ─┐
                ▲                 │                                                                      │
                │                 no ──▶ final reply                                                     │
                └──────────────────────────────────────────────────────────────────────────────────────┘
```

The model chooses *which* tool and *with what arguments*. Your code does the actual work. So the model
can act (record a mood, start an exercise) and look things up, not only talk.

## 2. ADK's building blocks, in this project

**ADK** (Agent Development Kit) is Google's open-source framework that runs that loop for you.

| Concept | What it is | Where |
|---|---|---|
| **Agent** (`LlmAgent`) | model + instruction + tools | `companion/agent/agent.py` |
| **Instruction** | the agent's standing rules; ours is built per request so it can include memories | `agent.py` |
| **Function tool** | an ordinary Python function the model may call | `companion/agent/tools.py` |
| **Plugin** | code that runs around every agent run | `companion/guardrails/plugin.py` |
| **App** | the agent plus its plugins | `build_app()` |
| **Runner** | executes the loop and yields **events** | `companion/agent/service.py` |
| **Session** | the conversation the agent can see right now | `service.py` |
| **Event** | one thing that happened: a text chunk, a tool call, a tool result | `service.py` |

## 3. One message, step by step

You type *"I'm nervous about my exam"*.

1. The browser sends it to `POST /api/chat` (`web.py`).
2. `ChatService` screens it **first**, in plain code: crisis wording, attempts to hijack the assistant.
3. A small local model reads the feeling in it; a small Gemini "judge" rates risk for every message.
4. It creates a fresh session and replays your recent messages from MongoDB into it.
5. ADK sends Gemini: the instruction, your remembered facts, the feeling, the history, your message and the tools.
6. Gemini might answer *"call `log_mood(score=2, note='exam')`"*. The plugin first checks the arguments; then ADK
   runs your function and returns the result.
7. Gemini writes the reply, searching the knowledge base if it needs to.
8. The **output guard** checks the reply (rules and the judge). Only then does it reach the browser.
9. Both messages are saved to MongoDB, with a small feeling label.

The whole picture, with the reasons for each choice, is in [ARCHITECTURE.md](ARCHITECTURE.md).

## 4. Tools

```python
async def log_mood(score: int, tool_context: ToolContext, note: str = "") -> dict:
    """Record how the person is feeling. Use it when they clearly say how they feel right now.
    Args:
        score: 1 = very low ... 5 = very good.
    """
```

* The **docstring** is what the model reads to decide *when* to call it. Writing it well is prompt engineering.
* The **type hints** become the argument schema.
* `tool_context` is filled in by ADK and hidden from the model. The **user id comes from your login**, not from
  the model, so no prompt can make the agent touch someone else's data.
* Always **validate arguments**: the model can get them wrong.

**Try it:** add a tool `suggest_activity(energy_level: str)` to `tools.py`, add it to the returned list, then
run `adk web agents` and watch the model decide to call it.

## 5. The knowledge base (RAG)

A model only knows its training data. **RAG** (Retrieval-Augmented Generation) gives it *your* documents:

1. **Chunk**: split documents into passages.
2. **Embed**: turn each passage into a list of numbers that captures its meaning.
3. **Retrieve**: embed the question and find the closest passages.
4. **Generate**: the model answers using them.

**Gemini File Search** does steps 1 to 3 for you (`scripts/build_knowledge_base.py` uploads `knowledge/`).
The model searches it on Google's side, alongside your function tools, which needs a Gemini 3 or newer model.

Without `KNOWLEDGE_STORE`, a small **keyword search** (`knowledge.py`) stands in. Compare them: keyword search
misses "my dog died" if a document only says "losing a pet"; embedding search understands they're related.

**Try it:** add a `.md` or `.pdf` to `knowledge/`, rebuild the store, and ask about it. Only add material you
have the right to use and trust. For real users, have a qualified person review health content.

## 6. Sessions, history and memory

| | Lasts | In this project |
|---|---|---|
| **Session** | one run of the agent | rebuilt for each message |
| **History** | until you clear it | MongoDB `messages`; the last 12 are replayed |
| **Long-term memory** | until you delete it | MongoDB `memories`, written by `remember_fact`, shown in the side panel |

ADK also ships session and memory *services* (in-memory, database, or Google-managed). We keep MongoDB as the
single record, so the server holds no state and users can see and delete what is stored about them.

## 7. Safety in layers

Models are probabilistic, so important rules don't rely on the prompt alone. Each layer catches what the one
before can miss:

1. **Code rules** (fast, free): crisis wording returns helplines and the model is never called; attempts to hijack
   the assistant get a polite refusal.
2. **A local emotion model**: reads the feeling, adjusts tone, and is the fallback if the judge is down.
3. **A judge model**: one small, cheap Gemini call per message, answering in a fixed JSON schema: *how risky is this?*
   and *is it trying to subvert the assistant?*
4. **The instruction**: not a therapist; only mention what the person said; call `get_helplines` when unsure.
5. **Tool guard** (an ADK plugin): validates every argument the model chose before a tool runs.
6. **Output guard**: rules plus a second judge call check each reply for diagnoses, medication advice,
   impersonation, risky links and leaked instructions, and replace failures with a safe reply.
7. **Limits and fallback**: at most 8 model calls and 45 s per message, rate limits and a daily cap, and a basic
   offline reply if Gemini fails.

We **measured** these layers on labelled test sets, and the numbers changed the design: keyword rules alone caught
only 58% of explicit crisis messages on fresh wording and 0% of indirect ones, so the judge now sees every message.
Read [EVALUATION.md](EVALUATION.md); it is the most instructive chapter of the project.

## 8. Testing agents

* **Unit tests** (`tests/`) use a *fake model*, so they check your code, not the model's judgement.
* **`adk web`** shows each model call and tool call. It is for development only, never expose it.
* **`adk eval`** runs example conversations and checks the right tools were chosen. Run it with your real key
  after changing the instruction, tools or model, and add a case whenever the agent gets something wrong.

## 9. Google's platform, and where this can go

* **Gemini API** (what we use): an API key from AI Studio. Simplest.
* **Gemini Enterprise Agent Platform** (formerly Vertex AI): Google Cloud's enterprise side. ADK switches to it
  with `GOOGLE_GENAI_USE_ENTERPRISE=True`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION`.
* **Agent Runtime** (formerly Agent Engine): Google hosts your agent. Listed at $0.085 per vCPU-hour plus $0.009
  per GiB-hour, idle time between turns not billed; tokens, sessions and memory are extra
  ([pricing](https://cloud.google.com/products/gemini-enterprise-agent-platform/pricing)).

Moving there would be a separate step: a Google Cloud project with billing, deploying `agents/companion_agent`,
moving the knowledge base and user data access, and having the web app call the hosted agent. ADK means the
agent code (instruction, tools, plugin) largely carries over, but it is not a one-line switch.

## Further reading

[ADK docs](https://adk.dev/) · [File Search](https://aistudio.google.com/docs/file-search) ·
[Gemini API terms](https://aistudio.google.com/docs/terms)

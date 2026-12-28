# Architecture

How Nearlight is put together, and why. For the agent concepts (tools, knowledge base, memory) read
[AGENTS.md](AGENTS.md); for what each safety layer protects against, [THREAT_MODEL.md](THREAT_MODEL.md); for how
well the layers work, [EVALUATION.md](EVALUATION.md).

## 1. Layers

```
                 ┌────────────────────────────── web.py ──────────────────────────────┐
                 │ FastAPI: pages, JSON API, sessions, CSRF, rate limits, /health,     │   composition root:
                 │ /metrics. Chooses and connects the real parts.                      │   the only place that
                 └──────────────────────────────────┬───────────────────────────────────┘   knows about all of them
                                                    ▼
                 ┌─────────────────────────── agent/ (application) ────────────────────┐
                 │ service.py  runs one chat turn      agent.py  model + instructions   │
                 │ tools.py    what the agent can do   knowledge.py  document search    │
                 └───────────────┬──────────────────────────────────────┬───────────────┘
                                 ▼                                      ▼
        ┌──────────────── guardrails/ ───────────────┐   ┌──────────────── adapters/ ───────────────┐
        │ input.py   injection + crisis screening    │   │ storage.py         MongoDB                │
        │ risk.py    risk assessment policy          │   │ gemini_judge.py    the judge model        │
        │ output.py  reply rules + OutputGuard       │   │ onnx_emotion.py    local emotion model    │
        │ tool_guard.py  validate tool arguments     │   │ offline_classifier.py  original model     │
        │ pii.py     personal data finder/redactor   │   └───────────────────────┬──────────────────┘
        │ plugin.py  the ADK plugin that applies it  │                           │
        └──────────────────────┬─────────────────────┘                           │
                               ▼                                                  ▼
                 ┌───────────────────────────── domain/ (pure) ────────────────────────┐
                 │ crisis.py  helplines.py  emotion.py  exercises.py  text.py          │
                 │ types.py (value objects)   ports.py (interfaces the outside must meet) │
                 └─────────────────────────────────────────────────────────────────────┘
   shared, imported by anyone, importing no layer:  config.py (settings)   observability.py (logs, metrics)
```

**The dependency rule:** arrows only point inwards. `domain` uses the standard library only and knows nothing
about Gemini, ONNX, MongoDB or FastAPI. `tests/test_architecture.py` enforces this by reading every import, so
the rule cannot rot unnoticed.

**Ports and adapters.** `domain/ports.py` defines what the core needs: an `EmotionAnalyzer` and a `SafetyJudge`.
`adapters/` provides the real ones (ONNX, Gemini). Tests pass simple fakes (`FakeJudge`, `FakeEmotion`), so the
whole safety pipeline runs in milliseconds with no network and no key. Swapping Gemini for another judge would
touch one file.

## 2. One message, end to end

```
 browser ──POST /api/chat──▶ web.py: login + CSRF + rate limit + daily cap + length limit
                                │
                                ▼  ChatService.stream()
   1  screen_input()     rules, no network:   crisis wording ──▶ helplines                     (model never called)
                                              injection pattern ──▶ polite deflection
   2  emotion model      local ONNX, ~40 ms:  top feelings, valence, distress
   3  risk judge         ONE small Gemini call for EVERY message: risk level + "is this an attack?"
                           high ──▶ helplines     manipulation ──▶ deflection
                           elevated ──▶ the agent is told to lead with care and share where help is
   4  agent (ADK)        instructions + remembered notes + feeling hint + tools + knowledge base
                           └ plugin.before_tool: validates every tool argument before it runs
   5  output guard       rules (diagnosis, medication, impersonation, links, leaks, markup) + reply judge
                           fails ──▶ replaced with a safe reply
   6  save + log         MongoDB exchange (with a small emotion label); one JSON log line, no message text
                                │
 browser ◀── tool events live, then the checked reply, then a "done" summary
```

Failure policy, chosen deliberately per layer:

| If this fails… | The app… | Why |
|---|---|---|
| Gemini agent (quota, timeout, outage) | answers from the offline classifier | a person in a bad moment should still get a reply |
| Risk judge | uses the rules + emotion model (never lowers a rules-based warning) | safety signals must not vanish |
| Reply judge | relies on the reply **rules** only | blocking every reply during an outage is worse; the rules still run |
| Emotion model missing or broken | continues without emotion features | it is an enhancement, not a gate |
| Counting a crisis event in MongoDB | still shows the helplines | never delay help for bookkeeping |

## 3. Decisions worth knowing

**D1. The judge assesses every message (evidence-driven).** The first design ran the judge only when keyword rules
or the emotion model hinted at distress, to save cost. I measured that on fresh, differently-worded messages:
rules caught 58% of explicit crisis wording and 0% of indirect wording, and the emotion model scores "I swallowed
all the painkillers I had" as *neutral*. Gating on those signals would have hidden exactly the cases that matter,
so the judge now sees everything. Cost is a fraction of a cent per message. See EVALUATION.md.

**D2. Replies are held, checked, then released.** The agent runs in non-streaming mode and the checked reply is
sent whole; the browser reveals it word by word. A streamed reply cannot be recalled once part of it has been
shown, and for this audience a briefly visible bad answer is worse than ~1 s of extra latency.

**D3. Emotion analysis runs locally.** A small RoBERTa model (INT8, ONNX, 125 MB) costs nothing per message, sends no
text anywhere, works offline and is measurable. It feeds the agent's tone, the "how your messages felt" chart and
the fallback when the judge is unavailable. It is *not* trusted to detect crisis (D1).

**D4. The server keeps no conversation state.** MongoDB is the single record. Each turn builds a fresh ADK session
from the last 12 messages. Restarts lose nothing, and users can see and delete what is stored.

**D5. Safety rules live in code, not only in the prompt.** Anything that must always hold (crisis → helplines,
no diagnoses, no leaked prompt) is enforced by code around the model, because prompts can be argued with.

**D6. Tools are scoped by the server.** The user id comes from the login session, never from the model; tool
arguments are validated before any data is touched.

## 4. Observability

* **Logs**: one JSON object per line with a request id. A `turn` event records source, latency, tools used, which
  guards fired, the strongest feeling label and risk level, and the reply *length*. Never message text, never a
  username (`tests/test_pipeline.py::test_logs_never_contain_what_people_write`).
* **Metrics**: counters and timings in Prometheus text format at `/metrics`, off unless `METRICS_TOKEN` is set.
  Useful ones: `messages{source}`, `crisis_referrals`, `input_blocked{reason}`, `output_issue{issue}`,
  `output_replaced`, `risk_assessed{level}`, `agent_failures`, `emotion_failures`, `daily_limit_hits`.
* **Safety events**: only a kind and a timestamp are stored (no user id), enough to report "how many times were
  helplines shown" without storing who.

## 5. Not done, on purpose

Clinical validation; languages other than English; detection of risk to *others*; age verification beyond a
checkbox; account deletion; hosting the agent on Google's managed Agent Runtime (the agent code would largely
carry over; see AGENTS.md §9).

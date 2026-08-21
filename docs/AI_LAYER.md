# The CrowdShield AI layer

*Phase 6 — copilot, multilingual broadcast, incident normalisation,
after-action report. Companion to PRD §8, and to
[`INTERVENTIONS.md`](INTERVENTIONS.md), whose engine the copilot drives.*

> **Read §9 before believing anything else in this document.** The layer runs
> on either of two providers. The OpenRouter transport has been exercised
> against the live API as far as authentication; the Anthropic path has never
> made a live call, because no Anthropic credentials exist in the environment
> this was built in. §9 says exactly which claims that does and does not
> undermine.

---

## 1. What it is

Four capabilities, one integration, and one rule that shapes all of them:
**the AI proposes; a named human executes.** There is no code path in this
repository by which a model opens a gate, dispatches a marshal, or says
anything to a crowd.

| Capability | PRD | What it does |
|---|---|---|
| Command copilot | §8.1 | Six tools over live state; answers with numbers it fetched, proposes actions it cannot take |
| Multilingual broadcast | §8.2 | Eight languages, three channels, panic-avoidance as a prompt requirement |
| Incident normalisation | §8.3 | Free text in any language → a dedup key that collapses reports into one corroborated incident |
| After-action report | §8.4 | The document a district administration is left with, including whether the predictions were right |

---

## 2. Providers

    AIProvider                        app/ai/provider.py
    ├── AnthropicProvider             app/ai/anthropic_provider.py
    └── OpenRouterProvider            app/ai/openrouter_provider.py

Selected from the environment; no credential is ever read from a file in this
repository.

```sh
# A free model — no subscription needed
export AI_PROVIDER=openrouter
export OPENROUTER_API_KEY=sk-or-v1-...
export OPENROUTER_MODEL=nvidia/nemotron-3-super-120b-a12b:free  # optional; the default

# Or Anthropic
export AI_PROVIDER=anthropic
export ANTHROPIC_API_KEY=sk-ant-...
```

`AI_PROVIDER` unset picks whichever has credentials, preferring Anthropic on a
tie. If neither does, `GET /v1/ai/status` names *both* variables rather than
only the one it happened to try — "no credentials" is more useful when it says
which two things it looked for.

|  | Anthropic | OpenRouter |
|---|---|---|
| Default model | `claude-opus-5` | `nvidia/nemotron-3-super-120b-a12b:free` |
| Transport | `anthropic` SDK, tool runner | `httpx`, OpenAI-compatible REST |
| Effort | `output_config.effort`, five levels | `reasoning_effort`, clamped to three |
| Prompt caching | `cache_control: ephemeral` on the venue brief | none (a free model has nothing to save) |
| Tool loop | SDK tool runner | explicit, in `stream_turn` |
| Cost | paid | free |

**What is identical:** the six tools, their schemas, the proposal gate, the
`TurnEvent` stream the dashboard consumes, the SSE wire format, and every
degradation path. `copilot.py`, `broadcast.py`, `reports.py` and `main.py` did
not change when the second provider was added, and neither did any tool
contract.

Within a provider it is one model everywhere, with cost controlled per call
site by effort — `high` for the copilot and the report, `low` for a
translation into a fixed structure — rather than by dropping to a weaker model
for the cheap work.

---

## 3. Choosing an OpenRouter model

Verified against OpenRouter's live catalogue rather than assumed:

- **`openai/gpt-oss-120b:free` does not exist.** The 120B GPT-OSS is
  paid-only. The only free GPT-OSS variant is the 20B.
- **`nvidia/nemotron-3-super-120b-a12b:free`** — the default here. Free
  120B-scale, and `supported_parameters` includes `tools`, `tool_choice`,
  `response_format` and `structured_outputs`: exactly the three capabilities
  this layer needs. This is the model §7's live verification was run against.
- **`openai/gpt-oss-20b:free`** — the smaller free fallback, 131k context and
  the same declared capabilities. It was the default until live testing found
  it unreliable at the copilot's proposal path: it would *describe* a marshal
  deployment in prose instead of calling `dispatch_marshals`, which leaves an
  operator with an opinion rather than a request they can approve. It is one
  environment variable away if a smaller, faster model is wanted.

Eight free models currently declare all three capabilities. **Declaring them
and honouring them are different things**, and this was measured rather than
assumed (2026-08-20, one live call per cell):

| Free model | Copilot tool loop | Strict structured output |
|---|---|---|
| `nvidia/nemotron-3-super-120b-a12b:free` | **works** — real tool calls, real proposals | **fails** — emits a stray `{`, then pads with blank lines until it hits the token cap (`finish_reason: length`) |
| `openai/gpt-oss-20b:free` | calls tools, but tends to *describe* a proposal instead of calling the tool that makes one | unreliable — honoured the small `NormalisedReport` schema (inside a ```json fence), ignored `BroadcastDraft` entirely and returned Markdown prose |
| `dots-studio/dots-3-note-preview:free` | **fails** — upstream returns `400` on the streaming tool-call request | **works** — clean, schema-conformant JSON |
| `z-ai/glm-5.2:free`, `google/gemma-4-26b-a4b-it:free` | not measured — free-tier rate limit | not measured |

The consequence, stated plainly: **no free model tested does both jobs.** The
default is chosen for the copilot, because that is the layer with tools and
the one PRD §8.1 builds the approval gate around. What that costs is
`POST /v1/broadcast/draft`, which answers 503 with a reason on a free key;
multilingual broadcast generation needs an Anthropic key to be demonstrated.
Incident normalisation is unaffected in kind — it falls back to the heuristic
clusterer by design and says `normalised_by: "heuristic"` when it does.

This is a model-quality ceiling, not a code path. The provider re-validates
whatever arrives, unwraps a decorated envelope (`_json_object`), and
distinguishes a truncated reply from a wrong one; a model that cannot produce
the object still fails, and fails legibly.

Re-run on 2026-08-21, three live calls to the same free model: two answered
503 *"hit its output cap before finishing its BroadcastDraft"* — the documented
failure — and one got a `BroadcastDraft` through the schema whose `languages`
map was `{"en": "en", "hi": "hi", …}`: every key present, every value the key,
with the model's own deliberation ("Wait need proper Kannada. Let's craft:")
left inside two of the strings. `review_draft` flagged the missing keys and
nothing else, because a filled map of the wrong thing is not a missing map.
It now also flags a translation that is empty or that is merely its own
language code, which is the cheap half of the check; the half that cannot be
automated here — whether eight translations are *good* — is still §10's
limitation.

To re-check the catalogue:

```sh
curl -s https://openrouter.ai/api/v1/models | python3 -c '
import json,sys
for m in json.load(sys.stdin)["data"]:
    p, sp = m.get("pricing", {}), set(m.get("supported_parameters") or [])
    free = float(p.get("prompt",1) or 0)==0 and float(p.get("completion",1) or 0)==0
    if free and {"tools","structured_outputs"} <= sp:
        print(m["id"], m.get("context_length"))'
```

A model that lacks tool calling will not work: the copilot has no path to live
state without it, and under this system prompt a model with no tools has
nothing it is permitted to say.

---

## 4. One seam

`app/ai/client.py` selects a provider and forwards to it; the providers are the
only modules that touch a vendor API. The copilot, broadcast generation,
normalisation and the report depend on a three-method surface —
`stream_turn`, `parse`, `stream_text` — and nothing else.

That is not tidiness, and adding OpenRouter is the proof: it required a new
provider, a provider-neutral `ToolSpec`, and config. It required no change to
`copilot.py`, `broadcast.py`, `reports.py`, `main.py`, the dashboard's SSE
handling, or any of the six tool contracts.

It is also what makes the layer testable without a network. `tests/conftest.py`'s
`FakeAI` stands in for the whole seam; `tests/test_ai_providers.py` goes one
level lower and drives the *real* OpenRouter parser, tool loop and error
handling through an `httpx.MockTransport`, so the transport is covered too.

### Tools are described once

`app/ai/tools.py` has no vendor import. Each tool is a `ToolSpec` — a name, a
description, plain JSON Schema, and an async handler — which each provider
renders into its own wire shape (`input_schema` for Anthropic, a
`{"type": "function"}` wrapper for OpenAI-compatible APIs).

The schemas are written out rather than derived from the handler signatures,
because the tool surface handed to a model is a contract and a contract should
be readable in one place. The Anthropic provider still hands the SDK the
underlying function, so the SDK derives its own schema — and a test pins the
two together, because a provider being told something different from the other
one is exactly the bug this design could otherwise hide.

### Caching, and why the brief is boring on purpose

`app/ai/brief.py` builds the system prompt: the venue's zones, passages and
gates, the CRS model and its six drivers, the eight intervention types, and
the rules the copilot works under. It is several thousand tokens, identical on
every call, and carries `cache_control: ephemeral`.

Prompt caching is a **prefix** match. One changed character anywhere in that
text invalidates the cache for every call after it — no error, no log line,
just full price. So the brief has no timestamp, no live state, no unsorted
iteration, and nothing derived from the current tick; the tool list is
ordered, because tools render *before* the system prompt; and the volatile
part of each request (which zone is on screen, what the clock reads) goes in a
second system block *after* the breakpoint.

There is a second reason the brief carries no measurements: a number in the
cached prefix is a number the copilot could quote without having fetched it.

---

## 5. The copilot (PRD §8.1)

### Six tools, two kinds

| Tool | Kind | |
|---|---|---|
| `get_zone_state` | read | fused metrics, level, TTC, driver decomposition, which lanes are reporting |
| `get_venue_summary` | read | every zone ranked by CRS, open alerts, interventions taken |
| `query_history` | read | a zone's recent curve — "was it already climbing at 18:40?" |
| `run_counterfactual` | read | scores an action set on a private copy of the twin; changes nothing |
| `draft_broadcast` | **proposal** | composes an announcement and returns it unsent |
| `dispatch_marshals` | **proposal** | stages a task and returns it undispatched |

**The approval gate is inside the tool.** PRD §8.1 suggests implementing it in
the tool runner's per-turn hooks. Putting it in the tool function is stronger:
there is then no code path in which the effect exists to be intercepted, and
no hook to forget to register. A proposal tool returns a `CopilotProposal`
carrying the `endpoint` and `payload` of the request an operator's Approve
click will send — so the proposal is not a *description* of an action taken
somewhere else, it **is** the action, unsent.

### The visible trace

PRD §17 lists "copilot hallucinates metrics" as risk R6. The mitigation is two
things, and only one of them is a prompt.

The prompt rule is absolute: *never state a number you have not fetched with a
tool*, and the venue brief contains no measurements for it to lean on. The
other half is that the fetching is **rendered**. Every `get_zone_state` and
`run_counterfactual` appears in the panel as it happens, with its arguments
and a one-line receipt of what came back. An audience watching
`get_zone_state(zone_id=Z05)` appear before "the East Corridor is at 76" is
watching the model read real state. That trace is a trust feature, which is
why it is styled rather than logged.

### Voice

Browser-native both directions (PRD §8.1, task 6.5): `SpeechRecognition` in,
`speechSynthesis` out. No infrastructure, no cost, and no audio leaves the
browser — which also means there is no consent question about recording a
control room. **Push-to-talk, never open-mic**: a room where people are
shouting about a crowd incident will transcribe the shouting. Firefox does not
implement `SpeechRecognition`; `voiceSupport()` reports each direction
separately so a browser that cannot listen still offers spoken replies.

### Streaming

`POST /v1/copilot/message` is Server-Sent Events — `text`, `thinking`,
`tool_use`, `tool_result`, `proposal`, `done`, `error`. It is a POST because
the turn carries a message and a conversation history, which means
`EventSource` (GET-only) is unusable and the dashboard reads the body off
`fetch` with its own framer (`src/lib/sse.ts`).

The Messages API is stateless, so the client owns the thread and sends it
back. It is sanitised before it reaches a prompt — two roles, string content,
bounded length, and a leading assistant turn dropped. A control-room browser
is not much of a threat model, but a conversation log is still the wrong thing
to pass through unchecked.

---

## 6. Multilingual broadcast (PRD §8.2)

The problem statement asks, verbatim, *"what announcements should be made to
reduce panic?"* — so the wording rules are the feature, not decoration around
a translation call.

An announcement during a crowd incident is one of the few sentences that can
injure people: name the danger and you have told forty thousand of them to
move at once, in a direction nobody chose. Three constraints, in the prompt
and checked afterwards by `review_draft()`:

1. **No alarming vocabulary below `urgent`** — "stampede", "crush", "danger",
   "emergency" are not calming words made vivid, they are instructions to run.
2. **Always a specific action and a specific direction.** "Please be careful"
   moves nobody. "Move toward the Assembly Ground gate on your left" does.
3. **Landmarks, never zone codes; sentences under twelve words.** The audience
   is standing in a crowd hearing this over a bad speaker in their second
   language.

Output is a validated object, not prose to parse: eight languages across three
channels — announcement, SMS/IVR under 160 characters, and a PA script tuned
for reading aloud — is exactly the shape that fails silently when you regex it
out of a paragraph.

`review_draft()` catches a missing language, an over-length SMS, and alarming
wording in the English at a severity that does not justify it. What it cannot
check is whether the eight translations are *good* — see §10.

### Two endpoints, not one

PRD §11.3 lists a single `POST /v1/broadcast` that "generates and sends". PRD
§8.2 requires every generated broadcast to be operator-approved **before**
send. Those cannot both be one call, so:

- `POST /v1/broadcast/draft` generates and sends nothing.
- `POST /v1/broadcast` takes the approved *content* — including any edit the
  operator made to it — and sends that.

Both halves are written to the ledger, so the record reads "drafted, then
approved by this person", not "a broadcast happened". The composer keeps the
English editable for the same reason: whatever is approved is exactly what
goes out.

---

## 7. Incidents (PRD §8.3)

Citizen reports arrive as free text, in eight languages, from people who are
frightened and typing one-handed. Twelve of them saying "barricade broke near
the prasad counter" are **one** incident with corroboration count twelve.

Collapsing them needs a *dedup key* — a stable slug for what is being
reported, across languages and phrasings. Claude produces it, along with a
corrected category (a citizen who taps "other" because they are in a hurry
should not defeat the clustering) and a severity.

**There is a baseline, and it is labelled.** With no credentials,
`heuristic()` derives a key from zone plus self-selected category. That still
collapses "six people tapped *crowd surge* in the East Corridor" into one
incident with a count of six — which is why filing a report never depends on
a key being configured. What it cannot do is notice that "fence is down" and
"बैरिकेड टूट गया" are the same event. Every incident carries `normalised_by`,
and the Incidents view prints it, because *AI-clustered* and *grouped by
dropdown* are different claims to make in a demo.

### A corroborated cluster becomes a sensor

PRD §8.3 says the corroboration count "is itself a strong signal" and "gets
weighted into CRS as a manual-modality observation". It does: a cluster past
the threshold emits an `Observation(modality="manual", source_id="reports")`
every tick while it is fresh, through the same door every other lane uses. The
risk board shows `reports` as a source alongside `cam-east-corridor` and
`mesh`.

It carries **only a jostle fraction** — no density, no count, no velocity. A
crowd cannot report its own density in persons per square metre, and deriving
one from a headcount of complaints would be inventing a measurement. What
people *can* report is being packed in and unable to move, which is J, a
first-class CRS factor with weight 0.8. The fraction scales with corroboration
to a full-scale point of twelve reports — PRD §8.3's own worked example.

Only `crowd_surge` reports produce one. A barricade report is at least as
important, but what it describes is a passage state the twin models directly;
mapping it onto jostle would be putting a number where an observation does not
exist.

| Constant | Value | Why |
|---|---|---|
| `min_reports_for_signal` | 3 | one person saying it is tight is not a measurement |
| `reports_for_full_jostle` | 12 | PRD §8.3's worked example |
| `confidence` / `coverage` | 0.5 / 0.35 | weighted well below a calibrated camera or the twin |
| `cluster_window_minutes` | 10 | after which a report is a new event, not more of the old one |

---

## 8. After-action report (PRD §8.4)

`GET /v1/reports/after-action/{incident_id}`, streamed as Markdown. The
subject is an **alert id** — operationally, "an incident" is one zone's
escalation, with a beginning, a set of drivers, the decisions taken about it
and an end — or the literal `event` for the whole scenario, which is what
§8.4's content list actually describes.

The record is assembled server-side and handed to the model whole, rather than
fetched by it with tools. A report is not a conversation: it has to be
reproducible from a fixed set of figures, and every number in it must be one
the system measured. The prompt forbids computing new ones, forbids
congratulation, and requires the predicted-versus-actual section to say
plainly where the model was wrong and by how much — which it can, because
every approved intervention already carries both curves.

---

## 9. What is verified, and what is not

This matters more than anything else in this document.

**Verified against the live OpenRouter API**, with a real key, against
`nvidia/nemotron-3-super-120b-a12b:free`:

- A rejected key comes back through the whole stack as a 503 naming
  `OPENROUTER_API_KEY` rather than a 500.
- A **successful copilot turn**, end to end. One operator message — *"Send 6
  marshals to zone Z05. Do not execute anything. Prepare the intervention
  proposal for my approval"* — against the darshan-surge scenario at t = 25
  min, produced three real `200`s to
  `https://openrouter.ai/api/v1/chat/completions` and a two-tool turn:
  `dispatch_marshals` and `get_zone_state`.
- **The tool loop is real.** `get_zone_state(Z05)` returned the backend's
  numbers to the digit — CRS `40.35047866624658`, density
  `1.8984830012667724`, counterflow `0.35`, forecast `79.19503598976345` —
  and the model's answer quoted those, not invented ones.
- **The proposal gate holds against a real model.** `dispatch_marshals`
  produced a proposal carrying `endpoint: /v1/tasks` and a payload that
  validates against `TaskCreate`, which is `extra="forbid"` — it is the
  literal request an Approve click sends. `GET /v1/tasks` was byte-identical
  either side of the turn, the access log shows no `POST` to `/v1/tasks`,
  `/v1/interventions/apply` or `/v1/broadcast`, and the ledger shows
  `copilot_proposed` by `copilot` with no `task_dispatched`.
- **SSE order**, live: `tool_use → tool_result → proposal → tool_use →
  tool_result → text → done`.

**Also verified live, and it failed:** the structured-output path. Free
models declare `structured_outputs` and do not reliably honour it — §3 has the
measured matrix. What this established is that the *handling* is right:
`POST /v1/broadcast/draft` answers 503 with a reason rather than a 500 or a
half-built draft, `POST /v1/incidents` falls back to the heuristic clusterer
and labels itself `normalised_by: "heuristic"`, and neither failure touches
anything else on the screen. Two hardening fixes came out of it — envelope
unwrapping and a truncation-specific error — both with tests. A third came out
of re-running it on 2026-08-21 (§3): a draft can satisfy the schema and still
contain no announcements, so `review_draft` now flags a translation that is
empty or that is only its own language code.

Structured output has still never *succeeded* against Anthropic, which is the
provider it was written for.

**Verified, by the test suite, with no network:** the brief's byte-stability
and its contents; availability detection and every degradation path; the cache
breakpoint's position; per-call-site effort; all six tool schemas; that read
tools read and proposal tools return proposals and produce no effect; history
sanitisation; the SSE encoding, including lifting a proposal into its own
event; the broadcast prompt's rules and every check in `review_draft`;
normalisation's fallback on both an unavailable layer and a raised error; the
clustering, corroboration, severity ratchet, window expiry and the manual
observation's contents; and every endpoint's behaviour with no credentials.
The browser-side SSE parser is verified against a stream deliberately split
mid-token.

Also verified with no network, at the provider level: provider selection from
`AI_PROVIDER`, the `OPENROUTER_MODEL` override, that a missing key opens no
socket, the streaming parser against split argument fragments and keep-alive
comments, two tools in one turn, the OpenAI-shaped tool-result round trip, the
iteration cap, strict structured output and its local re-validation, every
HTTP failure code, an error arriving as a 200, a mid-stream error frame, an
unreachable host, a tool that raises, malformed tool arguments, a call to a
tool that does not exist — and, twice over, that the proposal gate and the
deterministic safety path are unmoved by any of it.

**Not verified:** the Anthropic SDK call shapes in
`app/ai/anthropic_provider.py` — the tool-runner loop, `messages.parse` with
`output_format`, and `messages.stream` — have never executed against the
Anthropic API, because no Anthropic credentials are configured in the
environment this was built in. They are written against the
SDK's documented surface, and the shapes were checked against the installed
package by introspection (`tool_runner` exists on the async client and yields
a stream per turn; `parse` takes `output_format` and `output_config` as
separate parameters, which PRD §8.2's sketch gets wrong for Python). That is a
real check and it is not the same as a passing request.

**What that means in practice.** The OpenRouter path has now met a real
model and survived it. The Anthropic path has not, and a first run there may
still hit something introspection could not catch — an argument name, an event
shape, a `stop_reason` path. Neither path can silently produce wrong numbers,
because the copilot cannot state a metric it did not fetch and every fetch is
rendered; and neither can silently act, because nothing in the layer can act.
To run it:

```sh
export AI_PROVIDER=openrouter
export OPENROUTER_API_KEY=sk-or-v1-...  # free tier is enough for the default model
uvicorn app.main:app --port 8000
curl localhost:8000/v1/ai/status        # available: true, provider: openrouter
```

`GET /v1/ai/status` is the single place to check what is and is not
configured, and the portal reads it — the header shows **AI off**, the copilot
panel and the Reports view say which variable to set, and everything else on
the screen is unaffected.

---

## 10. Known limitations

1. **Nobody has checked the eight translations.** `review_draft()` catches a
   missing language, an over-length SMS and alarming English. It cannot tell
   whether the Odia is idiomatic or whether the Tamil says what the English
   says. For a real deployment that is a native-speaker review, once, per
   phrasing template — not a per-announcement model call.
2. **Reports feeding CRS is gameable.** Twelve people with phones can raise a
   zone's jostle fraction. The weighting (confidence 0.5, coverage 0.35) keeps
   it a minority voice against a camera and the twin, and the threshold keeps
   one person out entirely — but it is an input from an untrusted population
   and it is not rate-limited per device. Rotating ephemeral IDs (PRD §5.5)
   make per-device limiting genuinely hard, which is the correct trade and
   also a real hole.
3. **Clustering is per (zone, dedup key)** and does not merge across adjacent
   zones. A barricade on a boundary gets reported from both sides and becomes
   two incidents.
4. **The copilot's history is client-owned.** A dashboard that lost its state
   loses the thread; two operators on two browsers have two conversations. The
   Messages API is stateless and this is the simplest correct answer, but it
   is not a shared control-room log.
5. **No per-turn cost control.** `effort` is set per call site and
   `max_iterations` bounds the tool loop, but nothing caps spend across a
   session. PRD's ~$25 budget assumption is not enforced by code.
6. **Voice input is English-tuned** (`en-IN`). The broadcast output is
   multilingual; asking the copilot a question in Hindi is not something this
   has been set up for.
7. **A free model is a smaller model, and measurably so.** No free model
   tested does both of this layer's jobs — §3 has the matrix. The default is
   chosen for the copilot, which costs live broadcast generation on a free
   key. A free model also follows the panic-avoidance rules less reliably than
   `claude-opus-5`, and its eight-language output deserves more scepticism
   than §10.1's caveat already asks for. The architecture is unchanged either
   way — what changes is how often the answer is good. Swapping back is one
   environment variable.
8. **Free endpoints are rate-limited and can queue.** The client allows two
   minutes per request for that reason. A rate limit surfaces as a 503 saying
   so; it does not retry, because a copilot answer an operator has stopped
   waiting for is not worth a second call.

---

## References

- Anthropic Messages API — tool runner, structured outputs, prompt caching,
  adaptive thinking, `output_config.effort`.
- PRD §8 (the AI layer), §11.3 (API surface), §17 R6 (hallucinated metrics).

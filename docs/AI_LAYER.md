# The CrowdShield AI layer

*Phase 6 — copilot, multilingual broadcast, incident normalisation,
after-action report. Companion to PRD §8, and to
[`INTERVENTIONS.md`](INTERVENTIONS.md), whose engine the copilot drives.*

> **Read §7 before believing anything else in this document.** The AI layer is
> written against the documented Anthropic SDK surface and is fully exercised
> by the test suite through a fake client. It has **not** been run against the
> live API, because no credentials are configured in the environment it was
> built in. §7 says exactly which claims that does and does not undermine.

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

Everything is `claude-opus-5` with adaptive thinking. Cost is controlled with
`output_config.effort` per call site — `high` for the copilot and the report,
`low` for a translation into a fixed structure — rather than by dropping to a
weaker model for the cheap work. All of it lives in `config.yaml`.

---

## 2. One seam

`app/ai/client.py` is the only module that imports the SDK. The copilot,
broadcast generation, normalisation and the report depend on a three-method
surface — `stream_turn`, `parse`, `stream_text` — and nothing else.

That is not tidiness. It is what makes the rest of the layer testable without
a network: `tests/conftest.py`'s `FakeAI` is forty lines, and behind it the
prompts, the tool wiring, the proposal gate, the clustering, the SSE protocol
and every endpoint are covered by the suite. It also means the surface that
*cannot* be covered that way is one small file, which is a much more useful
thing to say than "the AI layer is tested".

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

## 3. The copilot (PRD §8.1)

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

## 4. Multilingual broadcast (PRD §8.2)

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
check is whether the eight translations are *good* — see §8.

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

## 5. Incidents (PRD §8.3)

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

## 6. After-action report (PRD §8.4)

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

## 7. What is verified, and what is not

This matters more than anything else in this document.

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

**Not verified:** the SDK call shapes in `app/ai/client.py` — the tool-runner
loop, `messages.parse` with `output_format`, and `messages.stream` — have
never executed against the Anthropic API, because no credentials are
configured in the environment this was built in. They are written against the
SDK's documented surface, and the shapes were checked against the installed
package by introspection (`tool_runner` exists on the async client and yields
a stream per turn; `parse` takes `output_format` and `output_config` as
separate parameters, which PRD §8.2's sketch gets wrong for Python). That is a
real check and it is not the same as a passing request.

**What that means in practice.** The first run against a live key may hit
something this could not catch — an argument name, an event shape, a
`stop_reason` path. It will not silently produce wrong numbers, because the
copilot cannot state a metric it did not fetch and every fetch is rendered;
and it cannot silently act, because nothing in the layer can act. To try it:

```sh
export ANTHROPIC_API_KEY=sk-ant-...     # or: ant auth login
uvicorn app.main:app --port 8000
curl localhost:8000/v1/ai/status        # available: true
```

`GET /v1/ai/status` is the single place to check what is and is not
configured, and the portal reads it — the header shows **AI off**, the copilot
panel and the Reports view say which variable to set, and everything else on
the screen is unaffected.

---

## 8. Known limitations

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

---

## References

- Anthropic Messages API — tool runner, structured outputs, prompt caching,
  adaptive thinking, `output_config.effort`.
- PRD §8 (the AI layer), §11.3 (API surface), §17 R6 (hallucinated metrics).

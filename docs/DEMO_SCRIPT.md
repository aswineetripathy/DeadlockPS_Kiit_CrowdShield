# CrowdShield — Demo video script

> Deliverable 8.6. PRD §14's script, turned into something recordable: every
> beat has the command that produces it and the number that will actually be on
> screen.
>
> **Record against a local build, not a deployed one** (PRD §17 R5). Network
> flakiness during a take costs more than any deployment convenience saves.
> Record in segments — `/v1/sim/control` can put the venue back at any moment
> exactly, so a fluffed line costs one `seek`, not one replay. Budget about
> 2.5 s of real time per simulated minute for that seek (§1), and run it
> between takes rather than on camera.

Target length **~3:00**. Every number below was read off a live server while
writing this document; if yours differ, the sim is at a different `t`.

---

## 1. Before you press record

```sh
# 1. Backend — 0.0.0.0, or the phone cannot reach it
cd apps/api && .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2. Portal
cd apps/dashboard && npm run dev            # http://localhost:5173

# 3. Phone (optional but worth it — the video is better with a real device)
cd apps/mobile && npx expo start
```

Checklist:

- [ ] `curl -s localhost:8000/healthz` → `{"ok":true,"venue":"mela-ground"}`
- [ ] `curl -s localhost:8000/v1/ai/status` → `available: true` **if** you want
      the copilot beat. Without a key everything else still records; skip §2.5
      or use the pre-recorded take (see §4)
- [ ] Portal open, browser zoom 100%, dev tools closed
- [ ] Phone on the same network, on the Home tab, `Settings → Simulate your
      zone → Z05` so the device is inside the venue
- [ ] Screen recorder at 1080p or better, system audio **off** (narrate
      separately — a clean voice track re-records in seconds; a fluffed live
      one costs the whole take)
- [ ] `curl -X POST localhost:8000/v1/sim/control -d '{"action":"reset"}' -H 'content-type: application/json'`

**The one command you will use all day.** Put the venue at any moment:

```sh
seek() { curl -s -X POST localhost:8000/v1/sim/control \
  -H 'content-type: application/json' -d "{\"action\":\"seek\",\"t_min\":$1}" >/dev/null; }
```

**Seek off camera, and wait for it.** A seek replays every tick from zero
through all three sensing lanes, which is what makes the moment it lands on
identical to a live run — and it costs about **2.5 s per simulated minute**:
`seek 18` ≈ 42 s, `seek 21.5` ≈ 53 s, `seek 30` ≈ 80 s. The portal stays live
throughout and the transport bar reads `seeking…`; it is not frozen, it is
working. Start the seek, let it finish, *then* roll. Budget for it between
takes rather than discovering it mid-shot.

**Expect the last digit to move between takes.** Occupancy and the CTM are
deterministic, so "8,865 people inside" is the same every run. The scored
numbers are not quite: the phone-mesh swarm samples which handsets report,
the synthetic camera jitters its blobs, and the differential-privacy noise on
published counts is — by design — a fresh Laplace draw each time. A CRS
quoted below as 5.8 may read 6.0 on your take. That is the privacy layer
working, not a broken run; do not re-record chasing an exact match, and
narrate the level ("all green", "eighty-plus") rather than the decimal.

---

## 2. The script, shot by shot

### 2.1 · 0:00–0:12 — The problem

**Visual.** Headlines: 120+ stampede deaths in India in 2024, 110+ in 2025.
Hold on the numbers.

> "Every year India loses hundreds of lives to crowd stampedes. Not because
> nobody was watching — but because watching is not predicting."

*No system on screen yet. Do not open with a dashboard; open with why it
matters.*

---

### 2.2 · 0:12–0:30 — The twin, calm

**Command.** `seek 18`

**Visual.** The portal. Venue map, fourteen zones, every one green. Pan slowly
once across the map, then settle.

**On screen right now:** 8,865 people inside, all fourteen zones green, worst
zone Z05 at CRS 5.8.

> "This is CrowdShield. A live digital twin of a festival ground — fourteen
> zones, forty-two thousand people through the gates over the evening, nearly
> nine thousand inside right now. Every one of them safe, at this moment."

*Say "right now" and "at this moment" — the whole product is about what happens
next.*

---

### 2.3 · 0:30–0:48 — Two sensors, no new hardware

**Visual.** Split: the per-zone **source badges** in the portal (`mesh`,
`cam-east-corridor`, `sim`) and the Privacy view showing live k-anonymity
suppression.

> "Two sensors, and neither one is new hardware. Every attendee's phone —
> reporting only which *area* it is in. Never who. Never where exactly. And any
> camera already on site, sending numbers, never images."

**Show, do not assert:** the Privacy view lists which zones are *suppressed*
right now because fewer than five phones are behind them. That is the control
running, not a policy page.

---

### 2.4 · 0:48–1:05 — Density is not the thing

**Command.** `seek 21.5`

**Visual.** Z05 turns orange. Open the zone drill-down. The pressure chart is
climbing while divergence goes negative.

**On screen:** 13,640 people, Z05 at CRS 37.5 and rising.

> "Density at the East Corridor is climbing. But density is not what kills
> people. **This** is —" *(point at the pressure curve)* "— crowd turbulence,
> and compression. The corridor is being squeezed from both ends."

---

### 2.5 · 1:05–1:22 — The alert, and why

**Command.** `seek 30`

**Visual.** The red alert card. The driver decomposition bar. The
"corroborated by" line.

**On screen, exactly:**

```
Z05 · East Corridor        CRS 79.2 · red · basis: forecast
drivers   pressure 44%  density 30%  counterflow 8%  rate 6%  jostle 6%  compression 5%
corroborated by  cam-east-corridor · mesh · sim
```

> "Eight minutes of warning — measured, not claimed. And CrowdShield shows
> exactly *why*: pressure is the largest single driver, bigger than raw density.
> Confirmed independently by camera **and** phone-mesh **and** the twin — which
> is how we avoid crying wolf."

**Be precise about the lead time.** The measured figure is **8.6 minutes**
ahead of the zone's observed Red crossing, from `scripts/replay.py`. Say 8.6,
or say "over eight minutes". Do not round up to ten.

---

### 2.6 · 1:22–1:40 — Ask it

**Visual.** Hold the mic button in the copilot panel.

> *"What's happening at Gate 3 and what should I do?"*

Let the tool-call trace render visibly — `get_zone_state`, then the answer —
then let it speak.

> "The commander just asks. And notice it *shows its working*: every number in
> that answer came from a tool call against live state. It is not allowed to
> state a metric it has not fetched."

**If you have no AI key**, cut this beat entirely and give the 18 seconds to
§2.7. The video is stronger with the copilot and still complete without it.

---

### 2.7 · 1:40–2:00 — The part nobody else has

**Visual.** The recommendation cards in the right rail. Hover ① to overlay the
counterfactual curve on the live forecast chart.

**On screen, exactly** — 23 candidates were simulated on the twin in **306 ms**:

```
① Make East Corridor → Inner Approach one-way outbound
   peak pressure −88%   +10.8 min lead time   5,760 fewer people at risk
```

> "And here is what nobody else does. CrowdShield doesn't just say *act* — it
> simulates **every** available option on the twin and shows you which one
> actually works. Twenty-three of them, in a third of a second. One-way the
> corridor: peak pressure down eighty-eight percent, eleven more minutes,
> fifty-seven hundred fewer people in danger."

*This is the 40% innovation score in one shot. Do not rush it.*

---

### 2.8 · 2:00–2:18 — Approve, and watch the loop close

**Visual.** Click **Approve** on ①. Then cut to the phone.

> "Approved. The twin reconfigures, the forecast re-runs — and in the same
> second, phones get a calm message in their own language with the safest way
> out. Marshals get their assignment."

**On the phone:** the alert arrives, the Safe Route screen draws the line out
of Z05, and the "Why this way" card gives the *reason* the route is not the
shortest. Switch the language to Hindi or Odia on camera — it is one tap in
Settings and it lands hard.

---

### 2.9 · 2:18–2:32 — Risk falls, and the promise is checked

**Visual.** Z05 Red → Orange → Amber. The observed curve tracking the predicted
one on the same chart.

> "Risk falls. And the actual outcome is measured against the prediction — so
> the system is accountable for what it told you."

**Real numbers from `scripts/replay.py --intervene Z05@21.5`:**

```
do nothing, predicted peak CRS   75.9
with the action, predicted        1.8
with the action, observed         3.2
```

---

### 2.10 · 2:32–2:44 — Privacy, and the record

**Visual.** The Privacy view, then the Audit view with `intact ✓`.

> "All of it without knowing a single person's identity. No faces. No tracking.
> No coordinates. Just counts, differential privacy, and a tamper-evident
> record of every decision — automated and human."

**Optional 3-second close-up worth having:** the terminal returning `422` when
a coordinate is posted at the API. It is the shortest possible proof that the
privacy claim is architectural rather than a promise.

---

### 2.11 · 2:44–3:00 — Close

**Visual.** Back to the venue map, calm, mostly green.

> "CrowdShield. Predictive public safety, on the infrastructure every venue in
> India already has. No new cameras. No new hardware. No idea who you are."

---

## 3. Two shots worth adding if you have room

- **The airplane-mode map.** Put the phone in flight mode on camera; the venue
  map still draws, the zone still resolves, the cached route still displays
  under an honest "Saved route — the venue may have changed" banner. It takes
  eight seconds and it is the most quietly impressive thing in the build.
- **`busy-but-safe`.** Two hours of sim time at peak capacity with **zero**
  alerts. "Here is it not crying wolf" is a harder claim to make than "here is
  it firing", and it is the payoff for building two sensing lanes.

---

## 4. Fallbacks (PRD §17 R5, R10)

| If | Then |
|---|---|
| A take fluffs mid-scenario | `seek` back. Do not replay from zero |
| The AI provider is slow or down | Cut §2.6. Everything else is deterministic and local |
| The copilot states a number you cannot verify | **Stop and re-take.** R6: one wrong number on camera costs more than the whole beat is worth |
| The phone drops off the network | The map, the zone and the cached route still work — that *is* a shot (§3) |
| The portal looks busy | Toggle map layers off in the layer group; the risk fill alone reads best on video |

---

## 5. What not to say

- Do **not** say "AI predicts the crush." The prediction is a physical model —
  Helbing pressure, Daganzo CTM, Fruin thresholds — and the AI layer explains
  and drafts. Claiming the model is learned invites a question the build
  deliberately answers "no" to, and the honest answer is a better one.
- Do **not** round 8.6 minutes to 10.
- Do **not** say "42,000 people are here" over a shot showing 8,865. Forty-two
  thousand is the evening's total arrivals; say what the screen says.
- Do **not** claim the counts are benchmarked for accuracy. They are
  calibrated, not benchmarked, and `TECH_CHOICES.md` §5 says so.

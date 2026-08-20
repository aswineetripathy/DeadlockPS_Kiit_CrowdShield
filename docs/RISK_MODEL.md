# The CrowdShield risk model

*Phase 2 — risk engine and alerting. Phase 3 — multi-modal sensing and fusion
added §11. Companion to PRD §6, §5.*

This document covers what the risk engine computes, why each constant is set
where it is, and what the model measurably does on the two scenarios that
matter. Everything here is reproducible:

```sh
cd apps/api
python scripts/replay.py                            # the surge — lead time (sim lane only)
python scripts/replay.py --scenario busy-but-safe   # the control — false alarms (sim lane only)
python scripts/replay.py --trace --zone Z05         # per-minute trace
python scripts/replay.py --multimodal               # + mesh/vision synthetic lanes (Phase 3, §11)
python scripts/replay.py --multimodal --scenario busy-but-safe
```

---

## 1. What the model is for

Crowds do not become lethal because they are large. They become lethal when
**density and compressive flow coincide**, and that state develops over five
to fifteen minutes. A packed but freely flowing crowd at a concert is safe; a
moderately dense crowd being pushed from behind with nowhere to go is minutes
from a crush. A system that thresholds on density cannot tell those two apart,
and will either miss the second or alarm constantly on the first.

So the model's job is not "detect crowds". It is to separate those two states,
and to do it early enough that there is still time to act.

## 2. The per-zone state vector

Recomputed for all 14 zones every 2 s tick (PRD §6.1).

| Symbol | Field | Where it comes from |
|---|---|---|
| ρ | `density` | fused count ÷ zone area |
| ρ̇ | `density_roc` | least-squares slope over a 60 s window |
| v̄ | `velocity` | fused vector |
| σ²ᵥ | `speed_var` | fused — the turbulence proxy |
| ∇·v | `divergence` | fused; negative = compressing |
| κ | `counterflow_ratio` | max(measured, configured) — see §5 |
| J | `jostle_fraction` | mesh `motion_mix["jostling"]` |
| Q | `throughflow` | reported by the lane, or ρ·\|v̄\|·w across the controlling edge |
| P | `pressure` | ρ · σ²ᵥ |

**Every window is a tick count, never a wall-clock duration.** The demo
replays at up to 16×, so a rate of change regressed against `datetime.now()`
would read sixteen times too fast. Because all of them — the 60 s regression,
the 5-minute Holt window, the 60 s de-escalation hold, the 3-tick persistence
gate — are counted in simulator ticks, the risk engine's output is a pure
function of the scenario. Scrubbing to t=24 and playing to t=24 produce
byte-identical state, which is what makes `/v1/sim/control` usable as a demo
control rather than an approximation of one.

## 3. Crowd pressure

Following Helbing, Johansson & Al-Abideen (2007), *Dynamics of crowd
disasters: an empirical study* — the analysis of the 2006 Jamarat disaster
that established crowd turbulence as the mechanism of crowd death:

```
P = ρ · σ²ᵥ        [ persons·m⁻²·(m/s)²  ≡  s⁻² ]
```

Their finding: turbulence sets in around **P ≈ 0.02 s⁻²**, and fatal disasters
occurred in the **0.02–0.05 s⁻²** band. `p_crit = 0.02` is the turbulence-onset
threshold, exposed in `config.yaml`.

σ²ᵥ here is the **local, incoherent** fluctuation of the velocity field —
motion that does not go anywhere — not the population-wide spread of walking
speeds. That distinction is the entire model. Two crowds at 4 p/m²:

| | σ²ᵥ | P | CRS |
|---|---|---|---|
| flowing smoothly | 0.001 | 0.004 | **12** — green |
| blocked, being pushed into | 0.0055 | 0.022 | **68** — orange |

## 4. Crush Risk Score

A transparent weighted logistic over six normalised factors (PRD §6.3):

```
z =  1.6 · norm(ρ / ρ_crit)            # sheer density
   + 2.2 · norm(P / P_crit)            # crowd turbulence      <- dominant
   + 1.8 · norm(max(0, −∇·v) / D₀)     # active compression
   + 1.2 · κ                           # counterflow conflict
   + 1.0 · norm(ρ̇ / R₀)                # rate of deterioration
   + 0.8 · J                           # jostle fraction
   − 4.0                               # bias

CRS = 100 / (1 + e^(−z))
```

`norm()` clamps to [0, 1], so no single runaway input can dominate.

**Every score ships with its decomposition.** `drivers` gives each factor's
share of the positive contribution and sums to 1.0. This is simultaneously the
innovation story (explainable risk), the trust story (an operator can check
the machine's reasoning against what they know about that corridor), and the
ethics story (an automated recommendation that influenced a public-safety
decision can be reviewed afterwards).

**Weights are hand-set from published crowd-safety literature, not learned —
and we say so.** With no labelled stampede dataset available, a learned model
would have been fitted to our own simulator, which is circular: it would
reproduce our assumptions and call the result evidence. Hand-set weights
grounded in citable work are the honest choice, and they have the practical
advantage of being tunable by an operator who knows their venue.

### Risk levels

Fruin's Level of Service bands plus standard crowd-safety practice. **These
are calibration defaults, not physical constants.**

| Level | Density | CRS | Meaning |
|---|---|---|---|
| 🟢 Green | ≤ 2 p/m² | 0–29 | Free movement |
| 🟡 Amber | 2–4 | 30–54 | Dense, movement restricted |
| 🟠 Orange | 4–5 | 55–74 | Movement involuntary, risk onset |
| 🔴 Red | ≥ 5 | 75–89 | Crush conditions |
| ⚫ Critical | ≥ 6 | 90–100 | Progressive crowd collapse likely |

Levels escalate the instant a threshold is crossed and de-escalate only after
the score has sat 8 points below the level's entry threshold for a full 60 s.
That matters more than it looks: when the East Corridor finally jams solid,
ρ̇ and ∇·v both fall to zero because there is no room left to get worse, and
the raw score dips from 79 to 74. Hysteresis is what stops a corridor at
8 p/m² quietly downgrading itself on the board.

## 5. Two state-vector entries need more than one tick's observations

**κ (counterflow)** is `max(measured, configured)`. The measured half arrives
on `Observation.counterflow`: the simulator computes it from its two
sub-populations, vision gets it from the sign of the optical-flow field, mesh
from consecutive-zone transitions. The configured half is counterflow an
operator, a marshal, or a scenario has *declared* on a specific passage —
which no sensor inside the zone can see, and which a Phase-5 `ONE_WAY`
intervention sets back to zero. Taking the worse of the two mirrors the
pessimism rule on TTC.

The configured half is capacity-weighted across the zone's open passages, so
declared counterflow on one approach is diluted while the zone's other routes
are open, and concentrates when they close — which is exactly the crush case.

**Q (throughflow)** is used by the lane that reports it, or reconstructed from
the pedestrian fundamental relation `q = ρ·v·w` across the zone's controlling
edge — the narrowest open outgoing passage, since a zone drains no faster than
its tightest exit.

## 6. Time-To-Critical

`ttc_min` answers exactly one question — **how many minutes until this zone
crosses into Orange** — and both estimators answer that same question. Two run
in parallel and the more pessimistic wins (PRD §6.5).

**Estimator 1 — trend extrapolation.** Holt's linear exponential smoothing on
ρ and P over a 5-minute window, projected forward and evaluated *through the
CRS* rather than against bare thresholds. Divergence is re-derived at each
projected step from continuity, `∇·v = −(dρ/dt)/ρ`, rather than frozen at
today's value: compression is a relative rate, so it is at its most extreme
when a zone is still nearly empty, and holding that transient across a
fifteen-minute projection asserts a crowd compressing at its initial rate long
after it has filled.

**Estimator 2 — twin propagation (the good one).** Take the crowd exactly as
it stands, freeze the current gate and edge configuration, hold current
arrival rates, and step the same Cell Transmission Model that drives the
simulator forward fifteen minutes, scoring every zone at every step. This is
*causal*: it knows a surge at G3 reaches Z05 in four minutes because it knows
the graph, the distances and the capacities.

The forecast knows only the present. Scenario events scheduled in the future
are deliberately not applied — a real operator's system could not see the
barricade collapse coming either, and pretending otherwise would make every
lead time in §8 a lie.

## 7. The alert gate

```
alert_crs = max(observed CRS, forecast peak CRS within the horizon)
fires when  alert_crs ≥ 55  and  TTC ≤ 10 min  and  all three gates pass
```

| Gate | Rule | Why |
|---|---|---|
| **Persistence** | condition holds ≥ 3 consecutive ticks (6 s) | kills single-frame CV glitches and GPS jitter |
| **Corroboration** | ≥ 2 independent modalities present *and* agreeing, or one modality with confidence ≥ 0.85 | a camera artefact and a GPS drift do not correlate; real crowds do. This is the payoff for running more than one sensing lane |
| **Hysteresis** | close only below 55 − 8 CRS, and only after 60 s | alerts that flap are alerts that get switched off |

The same persistence standard applies **inside** the forecast: a projected
score is credited only once it has held for three consecutive projection
steps, implemented as a running minimum. Without it, the relative-compression
term spikes on a nearly empty cell — a handful of arrivals into an empty
corridor is, arithmetically, total compression — and put a single 45-CRS spike
on the forecast of a green zone.

Firing on the forecast is what buys the lead time. By the time a corridor's
*measured* score reaches Orange, the warning is worth a couple of minutes
rather than the ten the product promises. The alert states which side raised
it (`basis`), carries both numbers (`crs_observed`, `crs_forecast`), and — for
a forecast alert — explains the future it is warning about: the decomposition
shown is the one at the *predicted crossing*, not at the calm present.

## 8. Measured behaviour

### `darshan-surge` — 45 min, 42,000 people, barricade collapse at t=21

| | |
|---|---|
| Alerts raised | **1** (Z05, East Corridor) |
| Opened at | **t = 21.23 min** — 13 s after the barricade closed |
| Read | `Z05 · RED · CRS 75.9 (forecast) · risk onset in 5.0 min` |
| Observed CRS at that moment | **18** — still green on the map |
| Drivers | turbulence 42% · density 25% · rate of rise 15% · compression 13% · jostling 4% |
| Lead over observed Orange (risk onset) | **5.1 min** |
| Lead over observed Red (crush conditions) | **8.6 min** |
| Peak observed CRS | 80.8 at t = 38.3 |

Turbulence and compression together account for 55% of the score against
density's 25% — the alert is about the mechanism, not the headcount. A
system whose answer is "there are a lot of people here" has not said anything
a camera wall could not.

### `busy-but-safe` — 120 min, 76,000 people, nothing goes wrong

| | |
|---|---|
| **False alarms** | **0 across the full 2 hours** |
| Inner Approach (Z04) sustained density | ~4.0 p/m² for 90 minutes |
| Its CRS over that period | 12 |
| Highest CRS anywhere in the venue | 14.4 |

4 p/m² is Fruin's Orange band. A threshold-on-density system alarms here,
repeatedly, for an hour and a half, on a crowd that is moving freely the whole
time. That is the number this whole design exists to produce.

### Budget

| Metric | Target (PRD §16) | Measured |
|---|---|---|
| Tick latency — fuse + risk + gate, 14 zones | < 500 ms | mean **2.3 ms**, p95 9.3 ms, max 12.3 ms |
| Twin propagation, 15-min horizon | — | ~13 ms |

## 9. Calibration

Every constant PRD Appendix B lists lives in `config.yaml`, not in code. The
simulator's own sensor-emulation constants are the one exception and are named
and reasoned at the top of `app/sim/engine.py`; Appendix B does not cover them,
because Phase 1 did not have them.

Phase 2 departs from the PRD in three places — one Appendix B constant, one new
model, and one additive change to a frozen contract. Each is stated here rather
than absorbed quietly:

**`divergence_ref`: 0.5 → 0.01 s⁻¹.** 0.5 is the right scale for *per-pixel*
optical-flow divergence, which resolves the compression front directly. What
the twin and every zone-level sensor actually produce is the zone-*averaged*
divergence, which by continuity is −(dρ/dt)/ρ and is one to two orders of
magnitude smaller. At 0.5 the compression term never leaves zero. 0.01 s⁻¹ is
a zone whose occupancy e-folds in 100 s — a severe compression event, and the
right full-scale point for a zone-averaged signal.

**Simulator velocity-fluctuation model (new).** Phase 1 emitted a two-point
mixture variance at full walking speed and flagged, in its own comments, that
the absolute scale was not calibrated against Helbing's `P_crit`. It was not:
an almost empty corridor read P = 0.07, three and a half times the turbulence
threshold. Phase 2 replaces it with three additive components — gait
dispersion in coherent flow, counterflow interpenetration suppressed by lane
formation, and pushing turbulence from unserved demand against a crowd in
contact. The CTM's flow physics is untouched; only what the sensor *reports*
changed. Constants and their reasoning are at the top of `app/sim/engine.py`.

**`Observation` gained two optional fields**, `counterflow` and `throughflow`.
PRD §5.1's literal listing omits them, but §6.1's state vector requires both
and marks their source as fused — they are meant to arrive through this
contract. Every lane can produce them without new sensing. Both are optional
and additive, so no existing producer or consumer changed.

## 10. Known limitations

- **The CTM discharges a cell in a single step.** Zone transit time is not
  modelled, so a through-corridor's steady-state occupancy is understated:
  Z05 carries 13.8 persons/s in free flow while holding only 28 people. This
  does not affect the crush scenario, where the corridor's outlet is closed
  and occupancy is governed by inflow, but it does mean baseline densities in
  transit zones read low. Fixing it is a change to the Phase-1 flow physics
  and is deliberately out of Phase 2's scope.
- **CRS saturates on density at `ρ_crit` = 5 p/m².** A zone at 8 p/m² scores
  the same on that one term as a zone at 5. In practice the pressure and
  jostle terms carry the difference, and hysteresis holds the level — but it
  does mean Critical (≥ 90) is reachable only by a zone that is *still
  actively deteriorating*, not by one that has already jammed solid.
- **Effect sizes are estimates, not measurements** wherever they describe how
  a real crowd responds. They are labelled as such in the UI.
- See §11's own known limitations for what Phase 3 adds and where it still
  falls short — in particular, a `/v1/sim/control` seek deep into a
  multi-modal scenario is measurably slow (§11.4).

## 11. Phase 3 — multi-modal sensing and fusion

Phase 2's corroboration gate (§7) shipped with only one lane in the venue, so
its two-modality clause — "≥2 independent modalities present **and**
agreeing" — was implemented and tested but never actually exercised end to
end; every alert passed on the single-modality fallback instead, confidence
1.0 by construction. Phase 3 puts a second and third lane in the venue
(`app/mesh.py`, `app/vision/`) and this section is what running all three
together actually looks like, including two real bugs the exit gate
surfaced and how they were fixed — stated here rather than left implicit,
the same as §9's departures from the PRD.

### 11.1 Bug: synthetic mesh phones had no memory

`app/sim/mesh_swarm.py` samples a synthetic phone population from the
simulator's own ground truth so Lane A has volume without a real device
fleet (PRD's Phase-3 cut-line rung 3). Its first implementation minted a
**fresh random `ephemeral_id` for every phone on every 2 s simulator tick** —
including phones that were, conceptually, the same person still standing in
the same zone. `app/privacy.py::kanon_gate` and `dp_noise` count *distinct*
ephemeral IDs in a window, so a steady population of N real phones looked
like N × (30 s aggregation window / 2 s tick) ≈ **15x** too many distinct
reporters, and the extrapolated headcount (`dp_count / penetration`) was
inflated by the same factor. Measured on a Z05 with a genuinely steady 484
people: the mesh lane reported a **density of 10.7 p/m²** against a true
0.67 — and because that inflated figure fed straight into
`modalities_agree` (§6, `fusion.py`), mesh and vision could never agree,
so every alert was quietly falling back to the single-modality clause
regardless of how many lanes actually agreed. The fix gives each synthetic
phone a persistent identity — it reports on the real `report_interval_seconds`
cadence and rotates its ID on `id_rotation_minutes`, exactly like the real
client (PRD §5.2) — not a new random ID every tick. Re-measured on the same
steady 484: mesh density **0.67 p/m²**, `modalities_agree: true`.
`tests/test_mesh_swarm.py` has the regression tests.

### 11.2 Bug: `ts` was wall-clock, not simulated time

The deeper issue behind 11.1, and one that reached further: `Pipeline.
process_tick`'s `ts` defaulted to `datetime.now()`. That is correct only
while the tick loop is genuinely pacing itself in real time (`speed=1`);
`scripts/replay.py`, a `/v1/sim/control` seek, and any `speed>1` playback
all advance many ticks with little or no sleep between them, so consecutive
calls' wall-clock `ts` could be microseconds apart while the simulated clock
had advanced a full `tick_seconds`. `VisionWorker` computes floor-plane
velocity as a pixel displacement over `dt`, and a near-zero `dt` inflates it
without bound — the same gap also starves 11.1's fix of the report/rotation
schedule it needs, since a phone's `next_report_at` is only ever reached
once real time actually passes it. Measured before the
fix, replaying `darshan-surge` multi-modally: a near-empty corridor (28
people, 0.03 p/m²) scored pressure up to **25x** the turbulence-onset
threshold from spurious optical-flow noise alone, and the alert gate fired
a **red alert at t=3 min** — sixteen minutes before the scenario's actual
barricade collapse, with *negative* lead time over the zone's own observed
Orange and Red crossings. The fix derives `ts` from the simulator's own
`state.t_min` instead, so consecutive ticks are always exactly
`tick_seconds` apart regardless of how fast the process actually runs
them. This is also what makes `seek()`'s "deterministic fast-forward"
claim true rather than aspirational: before the fix, where a seek landed
depended on how fast the CPU happened to execute the loop.
`tests/test_pipeline.py` covers the regression directly.

### 11.3 Measured behaviour, multi-modal

Same two scenarios as §8, replayed with `--multimodal` — mesh and vision
synthetic lanes live, through the real privacy gate and the real
detection/flow pipeline, not just the simulator.

**`darshan-surge`**

| | |
|---|---|
| Alerts raised | **1** (Z05, East Corridor) — same zone, same count as sim-only |
| Opened at | **t = 21.23 min** — identical to the sim-only measurement (§8) |
| Corroborated by | `cam-east-corridor` + `mesh` + `sim` — all three lanes |
| `modalities_agree` | **true** |
| Drivers | pressure 42% · density 25% · rate 15% · compression 13% · jostle 4% · counterflow 0% |
| Lead over observed Red | **15.8 min** |
| Peak observed CRS | 86.6 at t = 38.4 |

Lead over observed *Orange* comes out much shorter here (well under a
minute) than the sim-only measurement's 5.1 min — mesh and vision add real
sampling and detection noise on top of the simulator's own signal, which
shifts exactly when the zone's *own* fused state first touches the Orange
line. The **alert** still fires at the same moment as sim-only (t = 21.23,
driven by the twin-propagation forecast, §6.5 estimator 2) and still gives
strong warning over Red — sim-only remains the number PRD §16 is measured
against; this is the corroboration lane's own, separate measurement.

**`busy-but-safe`**

| | |
|---|---|
| **False alarms** | **0** across the full 2 hours — with real mesh + vision fusion live, not just the sim lane |
| Highest peak CRS anywhere | 33.7 (Z04, t = 19.9) |

Zero false alarms multi-modally is the number that actually matters for the
"payoff for running two lanes" claim (PRD §6.6) — the sim-only measurement
in §8 could not have caught 11.1 or 11.2, since neither bug touches a
sim-only run at all.

**Tick latency** (fuse + risk + gate, 14 zones — same scope as §8's budget
number, excluding sensing synthesis) stayed at **mean 3.3 ms** on the
2-hour benign run, indistinguishable from sim-only. The cost the two lanes
add lives entirely upstream of that measurement, in generating the
synthetic Observations in the first place — see §11.4.

### 11.4 Vision throughput and corroboration coverage

Two PRD §16 acceptance figures that belong with this section, measured on the
same synthetic camera the pipeline actually runs:

| Metric | Target | Measured |
|---|---|---|
| Vision worker throughput | ≥ 10 FPS, 640 px, CPU | **12.9 FPS** at 640x480 |
| Zones under ≥2-modality corroboration | ≥ 3 | **5** (Z04-Z08 at t=22) |

Only Z05 reports `modalities_agree = true`, and that is correct rather than a
shortfall: agreement is defined between *mesh and vision* (`config.yaml`'s
`fusion.modalities_agree_tolerance`), and Z05 is the only zone with a camera.
The other four are corroborated in the weaker sense the alert gate also
accepts — two independent lanes present — which is why the gate's second arm
exists.

### 11.5 Known limitation: a deep multi-modal seek is slow

`VisionWorker.process_frame`'s dominant cost is `cv2.calcOpticalFlowFarneback`
itself — real dense optical flow on a 640×480 frame, measured at roughly
50 ms — plus the divergence field's per-pixel Jacobian, roughly 15 ms more.
That is comfortably inside budget for live playback at any demo speed (at
`speed=16`, the fastest PRD offers, a tick's real-time budget is 125 ms;
compute finishing late only slows the *achieved* speed multiplier, it does
not block anything). It is not free during a `/v1/sim/control` seek, which
intentionally advances many ticks with no sleep between them: seeking to
t = 22 min (660 ticks) with the one calibrated camera live measured at
**≈ 57 s**. This is still far short of the 21 real minutes PRD §11.3 frames
seeking as an alternative to, and live playback (what a recorded take
actually shows) is unaffected — but it is a real, honest cost of 11.2's
fix, not zero, and worth knowing before scrubbing far into a take on stage.

The portal now says so out loud rather than appearing to hang: a seek in
flight puts a banner above the board — *"Replaying to 21:36 — every tick goes
back through the full pipeline, so the board below is still showing the moment
before the seek"* — and disables the scrubber until it lands. Before that, the
clock jumped instantly and every other number sat at its pre-seek value for
the better part of a minute, which reads as a broken dashboard rather than a
working one doing something expensive.

## References

- Helbing, D., Johansson, A., & Al-Abideen, H. Z. (2007). *Dynamics of crowd
  disasters: an empirical study.* Physical Review E 75, 046109.
- Fruin, J. J. (1971). *Pedestrian Planning and Design.* — Level of Service.
- Daganzo, C. F. (1994). *The cell transmission model.* Transportation
  Research Part B 28(4).

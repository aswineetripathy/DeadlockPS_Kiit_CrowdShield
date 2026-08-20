# The CrowdShield intervention engine

*Phase 5 — counterfactual interventions and risk-weighted routing. Companion
to PRD §7 and §4.4, and to [`RISK_MODEL.md`](RISK_MODEL.md), which covers the
warning this engine responds to.*

Everything here is reproducible:

```sh
cd apps/api
python scripts/replay.py                              # the control: nobody intervenes
python scripts/replay.py --intervene Z05@21.5         # sweep, approve #1, measure
python scripts/replay.py --intervene Z05@21.5 --option 2
python scripts/replay.py --multimodal --intervene Z05@21.5
pytest tests/test_interventions.py tests/test_routing.py -v
```

---

## 1. What the engine is for

A risk engine that predicts a crush and stops there has told an operator that
something terrible is about to happen and left them to guess what to do about
it. That is not a small gap. At 21:23 on the demo scenario the East Corridor
is *still nearly empty* — the warning is a forecast, not an observation — and
the operator's real question is not "how bad is it" but "**which of the
fourteen things I could do actually works, and how much time does it buy me**".

So the engine's job is to answer that question with physics rather than with
doctrine. It enumerates every action the venue's configuration currently
permits, runs each one forward through the same Cell Transmission Model and
the same risk model that produced the warning, and ranks them by what they are
predicted to do.

The single most important property is that **the counterfactual and the
forecast are the same computation.** Both go through `Projector.project()` in
`app/sim/propagate.py`; a candidate action is a `Reconfiguration` handed to
that one function. There is no second projection loop in which "what this
action will do" could quietly stop meaning the same thing as "what will happen
anyway".

---

## 2. The action space

PRD §7.1's eight action types, and what each does to the twin:

| Action | Twin effect | Where |
|---|---|---|
| `OPEN_GATE(g)` | gate → open | a closed non-emergency exit gate |
| `CLOSE_GATE(g)` | gate → closed, inflow → 0 | an open entry gate |
| `METER_GATE(g, rate)` | gate → metered, throughput capped | an open entry gate, at 50% and 25% of its maximum |
| `ONE_WAY(edge, dir)` | edge → one-way, **κ → 0** | an open bidirectional passage |
| `OPEN_EMERGENCY_EXIT(e)` | gate → open, **and the passages that reach it** | a closed emergency exit |
| `DIVERT(edge)` | edge → open | a passage the venue was *built* closed |
| `DEPLOY_MARSHALS(zone, n)` | incident edges +12% throughput, −20% κ | the zone and its feeders |
| `BROADCAST(zone)` | −10% arrival rate at gates feeding the zone | the zone |

Three of these are worth spelling out, because the obvious implementation of
each is wrong.

**An emergency exit nobody can reach is not a sink.** E3 serves the Assembly
Ground, whose only link to the East Corridor is a passage the venue keeps
closed. Opening the gate alone changes nothing. `OPEN_EMERGENCY_EXIT` opens
the gate *and* the closed passages incident to its zone, because that is what
"open E3" means to the marshal who is sent to do it.

**A blocked crowd does not turn around by itself.** The venue's inbound
routing (`INBOUND_NEXT`) is where people are *trying* to go, and it is
deliberately not a function of the venue's state. People at the back of a
queue keep pushing forward because they cannot see the barricade — that is not
a modelling shortcut, it is the mechanism by which a blocked corridor becomes
a crush rather than a queue. Turning a packed crowd around takes marshals,
announcements and somewhere to send them, which is precisely what an
intervention supplies. So `OPEN_EMERGENCY_EXIT`, `ONE_WAY` and `DIVERT` each
install an **inbound fallback**: a destination used *only* by a population
with no passable primary route left. It is a fallback and not an extra
destination on purpose — anything additive would drain a perfectly healthy
courtyard the moment an exit opened somewhere else, and credit the action for
it.

**A collapsed barricade is not a relief route.** `EdgeState == "closed"`
conflates "shut by design" with "failed thirty seconds ago". An engine reading
state alone recommends re-opening `Z05->Z06` at t=21, which is not an
intervention — it is the barricade un-collapsing. The CTM engine snapshots the
venue's designed configuration at construction, and `CTMEngine.relief_edges`
is the difference: only passages the venue was *built* closed can be opened.

---

## 3. Ranking

PRD §7.2's function, verbatim, with the weights in `config.yaml`:

```
score(action) = 0.45 · Δpeak_pressure_reduction
              + 0.30 · Δtime_to_critical_gained
              + 0.15 · Δpeople_exposed_to_Orange_plus
              − 0.10 · operational_cost(action)
```

Each benefit term is a fraction in [−1, 1] of what there was to gain —
pressure and exposure as a share of the do-nothing projection's own peak, lead
time as a share of the forecast horizon — so options are commensurable across
action types and across venues. Cost is subtracted rather than scaled: an
action's operational price does not get cheaper because the situation is
worse; the benefit terms are what grow.

**Peak pressure and exposure are venue-wide, not zone-local.** This is the
one design decision in the whole engine that most changes what it recommends.
An engine ranked on the zone the operator asked about would enthusiastically
propose closing the corridor's downstream passage: the East Corridor's numbers
improve beautifully once nobody can enter it, and the crush simply relocates
to the Inner Approach. Venue-wide maxima are what make "this action helps"
mean "the venue is safer" rather than "this chart looks better". The zone's own
peak is still reported — an operator asked about Z05 and should see Z05 — but
it is not what the ranking reads.

An option that leaves venue-wide peak pressure *worse* than doing nothing is
not returned at all. It is still available through
`POST /v1/interventions/simulate`, which scores any action set on request.

### Pairs

After the singles are ranked, the top three are combined pairwise and the
whole set is re-ranked together (PRD §7.2). Two actions are not combined if
they would fight over the same gate or passage — "meter Gate 3 to 6/s" plus
"hold entry at Gate 3" is not a combined intervention, it is one of them
silently winning. The collision test is on twin *elements*, not on action
targets, so opening E3 correctly collides with diverting through the passage
that opening E3 unlocks.

### Operational cost

| Action | Cost | Why |
|---|---|---|
| `BROADCAST` | 0.05 | nearly free |
| `OPEN_GATE` | 0.20 | a service gate and a steward |
| `DEPLOY_MARSHALS` | 0.25 | people, and the time to walk there |
| `METER_GATE` | 0.35 | a queue forms outside |
| `DIVERT` | 0.40 | new route, needs signage and stewards |
| `ONE_WAY` | 0.45 | confusing under pressure, needs a line of stewards |
| `OPEN_EMERGENCY_EXIT` | 0.60 | an incident in its own right; hard to reverse |
| `CLOSE_GATE` | 0.70 | turns arrivals away at the door — a public-order decision |

These are judgements about disruption and reversibility, not measurements, and
they live in `config.yaml` so an operator who disagrees can change them
without touching code.

---

## 4. Measured behaviour

`darshan-surge`, sim lane only. The alert opens at **t=21.23** on a forecast,
while the corridor is still green. The sweep runs at **t=21.5**; the operator
approves one option; the scenario runs to t=45.

### The sweep

```
COUNTERFACTUAL SWEEP · Z05 at t=21.50
  23 candidates over a 15 min horizon in 209 ms
  do nothing -> peak CRS 76, critical in 4.7 min, 5,760 exposed

     ACTION                                                    peak P     lead   exposed
  1. Make East Corridor → Inner Approach one-way outbound        -88%   +10.3m    -5,760
  2. Open Emergency Exit — East Corridor Relief                  -91%   +10.3m    -5,760
  3. Make East Corridor → Inner Approach one-way outbound
     Open the East Corridor → Assembly / Overflow Ground passage  -88%   +10.3m    -5,760
```

**209 ms for 23 counterfactuals**, against PRD §16's 3 s budget. One 90-step
projection over 14 zones measures at ~8 ms, so the sweep is sequential: PRD
§7.2 budgeted ~1 s per candidate and suggested parallelism, and at this venue
size that is not needed. A thread pool over pure-Python CTM steps would
contend on the GIL and a process pool would spend more time pickling twins
than stepping them. The API times every sweep (`sweep_ms`) so the claim stays
checkable rather than remembered.

### What actually happened

| Run | Z05 peak CRS after approval | Z04 peak CRS | Z05 reached Orange? |
|---|---|---|---|
| **nobody intervenes** | **80.8** (at t=38.3) | 27.3 | yes, and Red |
| ① one-way outbound | **3.2** (predicted 1.8) | 30.4 | **never** |
| ② open Emergency Exit E3 | **9.0** (predicted 10.5) | **18.1** | **never** |
| ③ ① + open the relief passage | **3.1** (predicted 1.9) | 30.4 | **never** |

The line the whole system exists to produce is in the replay output:

```
  t= 21.23  Z05  red      CRS  75.9 (forecast)
             observed ORANGE : never reached
             observed RED    : never reached
```

An alert fired on a prediction; an operator acted on a ranked counterfactual
eighteen seconds later; the crush the model predicted did not happen. The
alert closes at **t=22.63**, about a minute after approval, once the risk has
sat below the hysteresis band for the full de-escalation hold.

### Prediction accuracy

Every approved intervention accumulates the target zone's observed CRS on the
same clock as its predicted trajectory (`AppliedIntervention.actual`), so the
dashboard can draw one over the other and the after-action report has a number
to quote. On the sim lane the two agree closely — 1.8 predicted against 3.2
observed, 10.5 against 9.0.

Under multi-modal sensing the same approval measures **20.6 observed against
1.8 predicted**, and the gap is real rather than a bug. Two things cause it.
The projection is scored on the simulator's ground truth, while the observed
curve is scored on what the phone mesh and the camera *fused* — differentially
private counts, a saturating detector, a 30 s aggregation window. And the
moment a passage switches to one-way there is a genuine transient: outflow
stops abruptly, so divergence spikes before occupancy has had time to fall.
Neither is a reason to hide the number. The engine promises a direction and a
magnitude, and 20.6 against a do-nothing 75.9 is that promise kept; claiming
better agreement than the sensors can support would not be.

---

## 5. Execution fan-out

One approval, five consequences (PRD §7.4), all in
`InterventionEngine.apply()`:

1. **The twin is reconfigured** — by `apply_actions()`, the same function the
   sweep ran against its scratch twin. There is no "for real this time" path
   in which an approved action could mean something subtly different from the
   action that was ranked.
2. **Marshal tasks are dispatched** — one per action that needs a person on
   the ground, carrying the instruction the operator read, into the zone's
   queue. Assignment to a named marshal is a separate step
   (`POST /v1/marshals/{id}/tasks`); Phase 7 owns the roster.
3. **An affected-zone broadcast is composed.** The record is complete; the
   *content* is one language. PRD §8.2's eight-language generation is Phase 6,
   and composing a fake multilingual payload now would be worse than an honest
   single-language one.
4. **The ledger records it** — actor, actions, predicted deltas, and the ids
   of everything it produced, hash-chained to what came before.
5. **The forecast re-runs against the new configuration on the next tick**,
   which is what closes the alert.

**The scenario cannot un-approve an action.** `darshan-surge` pushes
counterflow onto `Z04->Z05` at t=24. Once an operator has made that passage
one-way, the scripted "people push back against the arriving crowd" event is a
consequence the intervention *prevented*, not a fact it has to survive.
Replaying it anyway would let the script silently undo an approved action and
make every predicted-versus-actual number in the ledger a lie. Approving an
action pins the twin elements it touches (`CTMEngine.pin`), and scenario events
aimed at pinned elements are consumed and skipped.

**Nothing executes without a named human.** `approved_by` is required by the
request schema and never defaulted. There is no autonomous execution path in
this codebase — a deliberate design position (PRD §7.3, §12.1), and the schema
is where it is enforced.

---

## 6. Risk-weighted safe routing

PRD §4.4. A* over the twin graph where the cost of a leg is exposure, not
distance:

```
cost(leg) = length_m / walking_speed
          × (1 + α · CRS_downstream/100)     α = 3.0
          × (1 + β · counterflow_ratio)      β = 1.5
          + γ · queue_delay_estimate         γ = 1.0
```

`queue_delay_estimate` is the from-zone's occupancy divided by the leg's
capacity — the time that zone would take to fully discharge through that
passage. It is a conservative upper bound on your own wait, which is the right
direction of error for a safety router.

**On the heuristic.** The obvious choice, straight-line distance between zone
centroids over walking speed, is *inadmissible* on this twin and silently so:
`length_m` is the length of the passage between two zones, not the separation
of their centroids, and on 14 of the 15 passages it is smaller. An
inadmissible heuristic makes A\* return a route it merely likes, which is not a
property to ship in something that tells people where to walk during a crush.
The heuristic used instead is the free-flow walking time to the goal, from one
Dijkstra pass over the same graph with the risk terms removed. Every
multiplier above is ≥ 1 and the queue term is ≥ 0, so free-flow time lower-
bounds risk-weighted cost leg by leg: the heuristic is admissible *and*
consistent, and the route is provably the safest available. At 15 nodes this
is not a speed optimisation and is not pretending to be — it is what makes the
word "safest" mean something. `test_routing.py` asserts both halves: the
per-leg bound, and agreement with an exhaustive Dijkstra.

Every response carries the **shortest** route alongside the safest one, and a
reason naming the zone the route declined ("Avoiding Assembly / Overflow
Ground — red, CRS 95"). A claim about avoidance that does not show what was
avoided is not checkable.

One property worth knowing before someone reads a route as a bug: the risk
term is a *bounded* multiplier, so at α = 3 no zone can ever cost more than 4×
its own walking time, and a route five times longer stays worse however
dangerous the short one looks. What does overturn a long detour is the
*additive* queue term — which is the right shape, because a twenty-minute wait
at a gate really is twenty minutes.

---

## 7. Where an operator meets it

Two surfaces, and the difference between them is which question is being
asked.

**Command** answers *"what should I do now"*. When an alert opens the server
sweeps and pushes the ranked options over the WebSocket, so the cards are
already on screen by the time an operator has read the alert — and a client
that connects, or scrubs, into a live alert is primed with the same set rather
than shown an empty panel. Each card carries its predicted deltas, the
sentence the projection's own arithmetic produced, and two buttons. **Preview**
draws the counterfactual's CRS curve over the live chart, next to the
do-nothing forecast, so the comparison PRD §7.2 makes numerically is also one
you can see. **Approve** is two-step — one click arms it, the second executes —
because a single click reconfigures a venue and sends people somewhere. After
approval the same chart carries the *promised* curve for the observed one to
be judged against, and the card shows both peaks side by side.

**Twin / What-if** (PRD §9.2) answers *"what would happen if we did X"*, where
X is the planner's idea rather than the engine's. It composes any legal action
set against the venue as it stands and runs the same
`POST /v1/interventions/simulate`, so a plan rehearsed before the event is
scored by exactly the physics that will score it on the night. It is also the
place the venue-wide ranking's reasoning becomes visible: holding the bus
convoy at Gate 3 improves the Inner Approach's own peak CRS from 28 to 18
while raising venue-wide peak pressure 12%, and the panel shows both numbers
rather than the flattering one.

---

## 8. Known limitations

1. **The ranking horizon is fifteen minutes; the scenario is forty-five.**
   This is the sharpest limitation and it is visible in §4's table. Options ①
   and ② score within 0.003 of each other, and the operational-cost term
   breaks the tie in favour of the one-way. Over the full scenario option ②
   is clearly better for the venue — the Inner Approach peaks at 18.1 rather
   than 30.4, because eight thousand people *left* through E3 instead of being
   relocated upstream — but that difference matures outside the window the
   ranking can see. Lengthening the horizon costs linear time and is a config
   change (`simulation.horizon_minutes`); doing it without also re-examining
   what a fifteen-minute-old arrival-rate assumption is worth would be trading
   one error for another.
2. **Effect coefficients for marshals and broadcasts are estimates.** "+12%
   edge throughput" and "−10% arrival rate" come from crowd-management
   practice, not from measurement on this venue. Every surface that shows
   them says so. The other six action types change capacities the twin already
   declares, which is a different epistemic status.
3. **Arrival rates are held flat across the horizon.** The projection holds
   the current rate at every entry gate, so a projection made during a ramp
   under-reads what is coming. This is inherited from the forecaster (PRD §6.5)
   and is the same assumption the alert's own lead time rests on.
4. **The venue is a fixed routing template.** `INBOUND_NEXT`/`OUTBOUND_NEXT`
   describe this venue's linear pilgrimage layout. A different venue needs a
   different table, not just a different graph. Deriving it from the graph is
   the obvious generalisation and is not attempted here.
5. **Pair conflicts are structural, not semantic.** Two actions that touch
   disjoint twin elements are always combinable, even where a human would call
   them contradictory (meter Gate 1 *and* meter Gate 2 to different rates is
   allowed). The counterfactual still scores the combination honestly — the
   physics is not fooled — but the *card* can propose something an operations
   manager would not.
6. **`recipients_est` on a broadcast is occupancy × mesh penetration.** It is
   an estimate of how many people in the affected zones are carrying the app,
   not a delivery count. There is no push transport yet; that is Phase 7.

---

## References

- Daganzo (1994), *The cell transmission model*. Transportation Research B.
- Helbing, Johansson & Al-Abideen (2007), *Dynamics of crowd disasters*.
  Physical Review E 75, 046109.
- Hart, Nilsson & Raphael (1968), *A Formal Basis for the Heuristic
  Determination of Minimum Cost Paths*. IEEE Trans. SSC 4(2).
- Fruin (1971), *Pedestrian Planning and Design* — level-of-service bands.

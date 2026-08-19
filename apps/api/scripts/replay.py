"""
Headless scenario replay and measurement (PRD §6.6, §16).

Runs a scenario end to end through the *same* pipeline the live server runs —
fuse, score, gate — and reports what actually happened: when each alert
opened, how much warning it gave, and how long a tick took. Two numbers here
are claims the pitch makes out loud, so they are measured rather than
asserted:

    lead time        alert opened at vs. the zone's first Orange and first Red
                     crossing on the same run (PRD §16: >= 5 min, target 8-10)
    false positives  alert count on `busy-but-safe` (PRD §6.6: must be zero)

Two sensing modes:

    default          sim lane only — pipeline.process(), Phase 2's exact
                     measured numbers, unperturbed by anything Phase 3 added.
    --multimodal     mesh + vision synthetic lanes also run (PRD §5), through
                     the real privacy gate and the real detection/flow
                     pipeline — pipeline.process_tick(). This is what the
                     Phase 3 exit gate ("Z05 fed by cam-east-corridor AND
                     mesh AND sim") is measured on; it is a separate, later
                     measurement, not a replacement for the sim-only one.

Usage:
    python scripts/replay.py                          # darshan-surge
    python scripts/replay.py --scenario busy-but-safe
    python scripts/replay.py --zone Z05 --trace        # per-minute trace
    python scripts/replay.py --multimodal --trace      # + mesh/vision fusion
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Config  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from app.sim.engine import CTMEngine  # noqa: E402
from app.sim.loader import load_scenario  # noqa: E402
from app.twin import Twin  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
TWIN_PATH = REPO_ROOT / "data" / "venue" / "mela-ground.twin.json"
LEVEL_ORDER = ["green", "amber", "orange", "red", "critical"]


def replay(scenario_name: str, trace_zone: str | None = None, trace: bool = False, multimodal: bool = False) -> int:
    cfg = Config.load()
    if not multimodal:
        cfg = cfg.model_copy(update={"sensing": cfg.sensing.model_copy(update={"synthetic_lanes": False})})
    twin = Twin.load(TWIN_PATH)
    scenario = load_scenario(REPO_ROOT / "data" / "scenarios" / f"{scenario_name}.yaml", twin)
    engine = CTMEngine(twin, scenario, tick_seconds=cfg.simulation.tick_seconds)
    pipeline = Pipeline(twin, engine, cfg)

    n_ticks = int(scenario.duration_min * 60 / cfg.simulation.tick_seconds)
    first_crossing: dict[tuple[str, str], float] = {}
    opened: list[tuple[float, object]] = []
    durations: list[float] = []
    peak_crs: dict[str, tuple[float, float]] = {}

    mode = "multi-modal (sim + mesh + vision)" if multimodal else "sim lane only"
    print(f"\n{scenario.name}  [{mode}]\n  {scenario.duration_min:.0f} min, {n_ticks} ticks, {scenario.population:,} people\n")
    if trace and trace_zone:
        header = f"  {'t':>5} {'rho':>6} {'P/Pc':>6} {'kap':>5} {'roc':>6} {'CRS':>6} {'fcst':>6} {'TTC':>6}  level"
        if multimodal:
            header += "  conf  sources"
        print(header)

    for _ in range(n_ticks):
        ticks = engine.step()
        result = pipeline.process_tick(ticks) if multimodal else pipeline.process(engine.to_observations(ticks))
        durations.append(result.duration_ms)
        t_min = engine.state.t_min

        for z in result.zones:
            best = peak_crs.get(z.zone_id, (0.0, 0.0))
            if z.crs > best[0]:
                peak_crs[z.zone_id] = (z.crs, t_min)
            for level in ("orange", "red", "critical"):
                if (z.zone_id, level) not in first_crossing and LEVEL_ORDER.index(z.level) >= LEVEL_ORDER.index(
                    level
                ):
                    first_crossing[(z.zone_id, level)] = t_min

        for ev in result.alert_events:
            if ev.kind == "updated":
                continue
            # Snapshot: an open Alert is a living object the engine keeps
            # refreshing, and the report is about the moment it fired.
            if ev.kind == "opened":
                opened.append((t_min, ev.alert.model_copy(deep=True)))
            ttc = f"{ev.alert.ttc_min:.1f}" if ev.alert.ttc_min is not None else "-"
            print(
                f"  [{t_min:6.2f}] alert {ev.kind:8} {ev.alert.zone_id} "
                f"{ev.alert.level:8} CRS {ev.alert.crs:5.1f} ({ev.alert.basis}) TTC {ttc}"
            )

        if trace and trace_zone:
            z = next((s for s in result.zones if s.zone_id == trace_zone), None)
            if z and abs(t_min - round(t_min)) < 1e-9:
                ttc = f"{z.ttc_min:6.1f}" if z.ttc_min is not None else "     -"
                line = (
                    f"  {t_min:5.0f} {z.density:6.2f} {z.pressure / cfg.risk.p_crit:6.2f} "
                    f"{z.counterflow_ratio:5.2f} {z.density_roc:6.2f} {z.crs:6.1f} "
                    f"{z.crs_forecast or 0:6.1f} {ttc}  {z.level}"
                )
                if multimodal:
                    line += f"  {z.confidence:4.2f}  {'+'.join(z.sources) or '-'}"
                print(line)

    print(f"\n  alerts opened: {len(opened)}")
    for t_min, alert in opened:
        drivers = "  ".join(f"{k} {v:.0%}" for k, v in sorted(alert.drivers.items(), key=lambda kv: -kv[1]))
        print(f"    t={t_min:6.2f}  {alert.zone_id}  {alert.level:8} CRS {alert.crs:5.1f} ({alert.basis})")
        print(f"               TTC {alert.ttc_min} min · confidence {alert.confidence} · by {alert.corroborated_by}")
        print(f"               drivers: {drivers}")
        for level in ("orange", "red"):
            crossed = first_crossing.get((alert.zone_id, level))
            if crossed is not None:
                print(f"               lead over observed {level.upper():7}: {crossed - t_min:5.2f} min (at t={crossed:.2f})")
            else:
                print(f"               observed {level.upper():7}: never reached")

    print("\n  peak observed CRS")
    for zid, (crs, at) in sorted(peak_crs.items(), key=lambda kv: -kv[1][0])[:5]:
        print(f"    {zid}  {crs:5.1f} at t={at:5.1f}")

    durations.sort()
    print(
        f"\n  tick latency (fuse+risk+gate, 14 zones): "
        f"mean {sum(durations) / len(durations):.2f} ms · p95 {durations[int(len(durations) * 0.95)]:.2f} ms "
        f"· max {durations[-1]:.2f} ms\n"
    )
    return len(opened)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="darshan-surge")
    ap.add_argument("--zone", default="Z05")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--multimodal", action="store_true", help="run mesh + vision synthetic lanes alongside sim (PRD §5)")
    args = ap.parse_args()
    replay(args.scenario, args.zone, args.trace, args.multimodal)

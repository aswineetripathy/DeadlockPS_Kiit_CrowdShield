"""Loads and validates a scenario YAML (PRD §5.4) against the live twin —
every gate and edge a scenario references must actually exist, checked at
load time rather than failing silently mid-simulation."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.schemas import Scenario
from app.twin import Twin


def load_scenario(path: str | Path, twin: Twin) -> Scenario:
    data = yaml.safe_load(Path(path).read_text())
    scenario = Scenario(**data)

    for step in scenario.arrival_profile:
        if step.gate not in twin.gates:
            raise ValueError(f"Scenario '{scenario.name}': unknown gate '{step.gate}' in arrival_profile")

    for ev in scenario.events:
        if ev.edge is not None and ev.edge not in twin.edges:
            raise ValueError(f"Scenario '{scenario.name}': unknown edge '{ev.edge}' in event at t={ev.t_min}")
        if ev.gate is not None and ev.gate not in twin.gates:
            raise ValueError(f"Scenario '{scenario.name}': unknown gate '{ev.gate}' in event at t={ev.t_min}")

    return scenario

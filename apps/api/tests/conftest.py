import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from app.config import Config
from app.pipeline import Pipeline
from app.sim.engine import CTMEngine
from app.sim.loader import load_scenario
from app.twin import Twin

REPO_ROOT = Path(__file__).resolve().parents[3]
TWIN_PATH = REPO_ROOT / "data" / "venue" / "mela-ground.twin.json"
SCENARIO_PATH = REPO_ROOT / "data" / "scenarios" / "darshan-surge.yaml"
BENIGN_SCENARIO_PATH = REPO_ROOT / "data" / "scenarios" / "busy-but-safe.yaml"


@pytest.fixture
def twin() -> Twin:
    return Twin.load(TWIN_PATH)


@pytest.fixture
def cfg() -> Config:
    """The shipped calibration. Tests read the real config.yaml on purpose:
    a risk model that only behaves under test-only constants is not the risk
    model that runs in the demo."""
    return Config.load()


def build_pipeline(scenario_path: Path, multimodal: bool = False) -> tuple[CTMEngine, Pipeline]:
    """A scenario wired to the same tick path the server runs.

    `multimodal=False` (the default) disables the synthetic mesh/vision
    lanes — see `config.yaml`'s `sensing.synthetic_lanes` — so tests whose
    subject is the risk/alert engines' behaviour against the sim lane (the
    overwhelming majority of the suite, including every full-scenario replay
    in test_scenarios.py) run against exactly Phase 2's measured numbers and
    at Phase 2's speed, undisturbed by Phase 3's sensing cost. Tests that
    specifically exercise multi-modal fusion pass `multimodal=True`."""
    config = Config.load()
    if not multimodal:
        config = config.model_copy(update={"sensing": config.sensing.model_copy(update={"synthetic_lanes": False})})
    twin = Twin.load(TWIN_PATH)
    engine = CTMEngine(twin, load_scenario(scenario_path, twin), tick_seconds=config.simulation.tick_seconds)
    return engine, Pipeline(twin, engine, config)

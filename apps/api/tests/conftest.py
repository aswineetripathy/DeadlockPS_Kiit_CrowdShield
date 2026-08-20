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


# ---------------------------------------------------------------------------
# AI layer test double (PRD §8)
#
# `app/ai/client.py` is the only module that touches the Anthropic SDK, and it
# is deliberately narrow so this can replace it: the prompts, the tool wiring,
# the proposal gate, the clustering, the SSE protocol and every endpoint are
# then exercised by the suite with no network and no credentials. What is
# *not* covered by this — the SDK call shapes themselves — is stated plainly
# in docs/AI_LAYER.md rather than implied to be tested.
# ---------------------------------------------------------------------------


class FakeAI:
    """Stands in for `AIClient`. Scripted, and records what it was asked."""

    def __init__(self, *, available: bool = True, events=None, parsed=None, text: str = "", error=None):
        self._available = available
        self._events = events or []
        self._parsed = parsed
        self._text = text
        self._error = error
        self.calls: list[dict] = []

    # -- the AIClient surface ---------------------------------------------

    @property
    def available(self) -> bool:
        return self._available

    @property
    def unavailable_reason(self):
        return None if self._available else "no Anthropic credentials are configured"

    def require(self) -> None:
        if not self._available:
            from app.ai.client import AIUnavailable

            raise AIUnavailable(f"AI layer unavailable: {self.unavailable_reason}")

    async def stream_turn(self, messages, tools, instruction=None):
        self.require()
        self.calls.append({"call": "stream_turn", "messages": messages, "tools": tools, "instruction": instruction})
        if self._error is not None:
            raise self._error
        for event in self._events:
            # A tool event carries the tool name to invoke, so a scripted turn
            # can actually run the tool the copilot would have run.
            if callable(event):
                await event(tools)
                continue
            yield event

    async def parse(self, prompt, schema, site, instruction=None):
        self.require()
        self.calls.append({"call": "parse", "prompt": prompt, "schema": schema, "site": site})
        if self._error is not None:
            raise self._error
        return self._parsed

    async def stream_text(self, prompt, site, instruction=None):
        self.require()
        self.calls.append({"call": "stream_text", "prompt": prompt, "site": site})
        if self._error is not None:
            raise self._error
        for chunk in self._text.split(" "):
            yield chunk + " "

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from app.twin import Twin

REPO_ROOT = Path(__file__).resolve().parents[3]
TWIN_PATH = REPO_ROOT / "data" / "venue" / "mela-ground.twin.json"
SCENARIO_PATH = REPO_ROOT / "data" / "scenarios" / "darshan-surge.yaml"


@pytest.fixture
def twin() -> Twin:
    return Twin.load(TWIN_PATH)

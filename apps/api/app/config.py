"""
Typed loader for `config.yaml` (PRD Appendix B).

Every calibration constant in the system is declared here and read from the
YAML file at the repo root — not hardcoded at the point of use. Two reasons:
operator-tunable calibration is a product requirement (PRD §6.4 calls these
"calibration defaults, not physical constants"), and a typed, `extra="forbid"`
model means a typo in the YAML fails at startup instead of silently falling
back to a default nobody notices.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = REPO_ROOT / "config.yaml"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RiskWeights(_Model):
    """Weights on the CRS logistic's six factors (PRD §6.3). Hand-set from
    published crowd-safety literature, not learned — with no labelled stampede
    dataset a learned model would be fitted to our own simulator, which is
    circular. See docs/RISK_MODEL.md."""

    density: float
    pressure: float
    compression: float
    counterflow: float
    rate: float
    jostle: float


class HoltConfig(_Model):
    alpha: float = Field(gt=0, le=1)
    beta: float = Field(gt=0, le=1)
    window_seconds: float = Field(gt=0)


class RiskConfig(_Model):
    rho_crit: float = Field(gt=0)
    p_crit: float = Field(gt=0)
    divergence_ref: float = Field(gt=0)
    rate_ref: float = Field(gt=0)
    bias: float
    weights: RiskWeights
    density_regression_seconds: float = Field(gt=0)
    holt: HoltConfig


class LevelConfig(_Model):
    """Inclusive CRS upper bound of each level; anything above `red` is
    critical (PRD §6.4)."""

    green: float
    amber: float
    orange: float
    red: float

    def boundaries(self) -> list[float]:
        return [self.green, self.amber, self.orange, self.red]


class AlertingConfig(_Model):
    crs_alert_threshold: float
    ttc_alert_minutes: float
    persistence_ticks: int = Field(ge=1)
    hysteresis_drop: float = Field(ge=0)
    min_deescalate_seconds: float = Field(ge=0)
    single_modality_confidence: float = Field(ge=0, le=1)


class RetentionConfig(_Model):
    raw_hours: int
    series_days: int
    ledger_days: int


class PrivacyConfig(_Model):
    k_anonymity: int
    dp_epsilon: float
    id_rotation_minutes: int
    retention: RetentionConfig


class SensingConfig(_Model):
    synthetic_lanes: bool


class FusionConfig(_Model):
    staleness_tau_seconds: float = Field(gt=0)
    modalities_agree_tolerance: float = Field(gt=0)


class SpeedBucketConfig(_Model):
    stationary: float = Field(ge=0)
    slow: float = Field(gt=0)
    normal: float = Field(gt=0)
    fast: float = Field(gt=0)


class MeshConfig(_Model):
    penetration: float = Field(gt=0, le=1)
    report_interval_seconds: float = Field(gt=0)
    aggregation_window_seconds: float = Field(gt=0)
    confidence: float = Field(ge=0, le=1)
    speed_bucket_ms: SpeedBucketConfig


class FarnebackConfig(_Model):
    pyr_scale: float = Field(gt=0, lt=1)
    levels: int = Field(ge=1)
    winsize: int = Field(ge=1)
    iterations: int = Field(ge=1)
    poly_n: int = Field(ge=1)
    poly_sigma: float = Field(gt=0)


class BlobDetectorConfig(_Model):
    threshold: int = Field(ge=0, le=255)
    person_footprint_m2: float = Field(gt=0)


class VisionConfig(_Model):
    saturation_density_pm2: float = Field(gt=0)
    count_confidence_floor: float = Field(ge=0, le=1)
    flow_confidence: float = Field(ge=0, le=1)
    farneback: FarnebackConfig
    blob_detector: BlobDetectorConfig


class TwinConfig(_Model):
    specific_flow: float = Field(gt=0)
    walking_speed: float = Field(gt=0)


class RoutingConfig(_Model):
    alpha_risk: float
    beta_counterflow: float
    gamma_queue: float


class InterventionWeights(_Model):
    """PRD §7.2's ranking function. The three benefit terms are normalised
    improvements in [0, 1] and `cost` is subtracted, so a score is directly
    comparable across action types."""

    peak_pressure: float
    ttc: float
    exposure: float
    cost: float


class ActionCosts(_Model):
    """Operational cost per action type, 0-1 (PRD §7.1's "operational_cost").
    Keys are the `ActionType` literals in app/schemas.py."""

    OPEN_GATE: float = Field(ge=0, le=1)
    CLOSE_GATE: float = Field(ge=0, le=1)
    METER_GATE: float = Field(ge=0, le=1)
    ONE_WAY: float = Field(ge=0, le=1)
    OPEN_EMERGENCY_EXIT: float = Field(ge=0, le=1)
    DIVERT: float = Field(ge=0, le=1)
    DEPLOY_MARSHALS: float = Field(ge=0, le=1)
    BROADCAST: float = Field(ge=0, le=1)

    def of(self, action_type: str) -> float:
        return float(getattr(self, action_type))


class InterventionsConfig(_Model):
    """Effect coefficients and ranking weights for the counterfactual engine
    (PRD §7.1, §7.2). The effect coefficients are **estimates from crowd-
    management practice, not measurements** — PRD §7.1 requires them to be
    labelled as such wherever they are shown, and app/interventions.py carries
    that label into every action it emits."""

    weights: InterventionWeights
    marshal_throughput_gain: float = Field(ge=0, le=1)
    marshal_counterflow_drop: float = Field(ge=0, le=1)
    marshal_squad_size: int = Field(ge=1)
    broadcast_arrival_drop: float = Field(ge=0, le=1)
    meter_fractions: list[float]
    upstream_hops: int = Field(ge=0)
    top_n: int = Field(ge=1)
    pair_from_top: int = Field(ge=0)
    min_score: float
    cost: ActionCosts


class AIEffort(_Model):
    """`output_config.effort` per call site (PRD §8)."""

    copilot: str
    broadcast: str
    incident: str
    report: str


class AIMaxTokens(_Model):
    copilot: int = Field(gt=0)
    broadcast: int = Field(gt=0)
    incident: int = Field(gt=0)
    report: int = Field(gt=0)


class AIIncidentsConfig(_Model):
    """PRD §8.3 — what a corroborated cluster of citizen reports is worth to
    the risk engine."""

    cluster_window_minutes: float = Field(gt=0)
    min_reports_for_signal: int = Field(ge=1)
    reports_for_full_jostle: int = Field(ge=1)
    confidence: float = Field(ge=0, le=1)
    coverage: float = Field(ge=0, le=1)


class OpenRouterConfig(_Model):
    """Non-secret OpenRouter settings. The key and the model override come
    from the environment (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`); nothing
    here is a credential."""

    model: str
    base_url: str
    referer: str
    title: str
    timeout_seconds: float = Field(gt=0)


class AIConfig(_Model):
    provider: Literal["auto", "anthropic", "openrouter"] = "auto"
    openrouter: OpenRouterConfig
    model: str
    effort: AIEffort
    max_tokens: AIMaxTokens
    copilot_max_iterations: int = Field(ge=1)
    languages: list[str] = Field(min_length=1)
    incidents: AIIncidentsConfig


class SimulationConfig(_Model):
    tick_seconds: float = Field(gt=0)
    horizon_minutes: float = Field(gt=0)
    forecast_tick_seconds: float = Field(gt=0)
    forecast_refresh_ticks: int = Field(ge=1)


class Config(_Model):
    risk: RiskConfig
    levels: LevelConfig
    alerting: AlertingConfig
    privacy: PrivacyConfig
    sensing: SensingConfig
    fusion: FusionConfig
    mesh: MeshConfig
    vision: VisionConfig
    twin: TwinConfig
    routing: RoutingConfig
    interventions: InterventionsConfig
    ai: AIConfig
    simulation: SimulationConfig

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        return cls(**yaml.safe_load(Path(path or CONFIG_PATH).read_text()))


@lru_cache(maxsize=1)
def get_config() -> Config:
    return Config.load()

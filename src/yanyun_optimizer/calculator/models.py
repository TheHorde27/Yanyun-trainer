"""Pure stdlib data structures for deterministic panel and damage evaluation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from yanyun_optimizer.domain.enums import BaselineMode


class EvaluationTier(StrEnum):
    """Honest evidence-graded evaluation tier (never promotes unverified paths to Tier 1)."""

    TIER_1_VERIFIED_DPS = "TIER_1_VERIFIED_DPS"
    TIER_2_STATIC_MODEL = "TIER_2_STATIC_MODEL"
    TIER_3_TRANSPARENT_PROXY = "TIER_3_TRANSPARENT_PROXY"
    DELTA_ONLY_NO_SCORE = "DELTA_ONLY_NO_SCORE"


FIVE_STAT_IDS: frozenset[str] = frozenset({"jin", "agility", "shi", "body", "yu"})

RATE_STAT_ALIASES: dict[str, str] = {
    "precision_rate": "white_precision",
    "white_precision": "white_precision",
    "crit_rate": "white_crit",
    "white_crit": "white_crit",
    "affinity_rate": "white_affinity",
    "white_affinity": "white_affinity",
}

NON_NEGATIVE_BASE_STATS: frozenset[str] = frozenset(
    {
        "min_phys_atk",
        "max_phys_atk",
        "white_precision",
        "white_crit",
        "white_affinity",
        "hp",
        "outer_def",
        "jin",
        "agility",
        "shi",
        "body",
        "yu",
    }
)


@dataclass(frozen=True)
class CombatParameters:
    """Explicit combat & rule parameters; unverified CN 115 params default to None."""

    resistance_r: float | None = None
    boss_phys_res: float = 0.0
    boss_elem_res: float = 0.0
    avoid_graze: float = 0.0
    crit_mult_base: float = 1.50
    affinity_mult_base: float = 1.35
    elem_atk_weight: float = 1.0
    five_stat_coeffs: dict[str, dict[str, float]] | None = None
    set_2pc_bonuses: dict[str, dict[str, float]] = field(default_factory=dict)
    set_4pc_bonuses: dict[str, dict[str, float]] = field(default_factory=dict)
    affix_hard_caps: dict[str, float] | None = None
    chengyin_cap_factor: float | None = None
    transmute_libraries: dict[str, tuple[str, ...]] = field(default_factory=dict)
    empty_pool_reset_policy: str | None = None
    post_chengyin_correction_allowed: bool | None = None
    is_synthetic: bool = False
    provenance_notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class DerivedBaseResult:
    """Outcome of subtracting bound loadout gear from an observed full character panel (AC-009)."""

    ok: bool
    derived_base_panel: dict[str, float]
    gear_contribution: dict[str, float]
    negative_residual_stats: tuple[str, ...] = ()
    fallback_to_delta_only: bool = False
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class EffectivePanel:
    """Aggregated combat panel after single-point white-to-yellow conversion & cap diagnostics."""

    min_phys_atk: float
    max_phys_atk: float
    effective_min_phys_atk: float
    elem_atk: float
    white_precision: float | None
    white_crit: float | None
    white_affinity: float | None
    pre_cap_precision: float | None
    eff_precision: float | None
    eff_crit: float | None
    eff_affinity: float | None
    graze_rate: float | None
    actual_crit_rate: float | None
    normal_rate: float | None
    crit_crowded_out: bool
    crit_mult: float
    affinity_mult: float
    net_phys_pen: float
    phys_pen_mult: float
    net_elem_pen: float
    elem_pen_mult: float
    additive_dmg_mult: float
    dingyin_skill_mult: float
    resistance_r_used: float | None
    five_stats: dict[str, float]
    hp: float
    outer_def: float


@dataclass(frozen=True)
class SnapshotEvaluation:
    """Full deterministic evaluation of a single loadout snapshot."""

    loadout_id: str
    path_id: str
    baseline_mode: BaselineMode
    evaluation_tier: EvaluationTier
    numeric_validation_status: str
    score: float | None
    effective_panel: EffectivePanel | None
    gear_totals: dict[str, float]
    active_equipment_ids: tuple[str, ...]
    set_summary: dict[str, dict[str, int]]
    active_set_bonuses: tuple[str, ...]
    overflow_diagnostics: dict[str, Any]
    computable_capabilities: tuple[str, ...]
    pending_verification_reasons: tuple[str, ...]
    is_synthetic_model: bool = False


@dataclass(frozen=True)
class DeltaComparisonResult:
    """Deterministic comparison between a current loadout and a candidate loadout."""

    current_loadout_id: str
    candidate_loadout_id: str
    stat_deltas: dict[str, float]
    set_changes: dict[str, dict[str, int]]
    score_delta: float | None
    precision_drop_safe: bool | None
    pending_verification_reasons: tuple[str, ...]
    computable_capabilities: tuple[str, ...]

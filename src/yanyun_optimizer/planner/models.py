"""Pure stdlib data structures for state-transition planning and scoped stop-loss."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from yanyun_optimizer.calculator.models import CombatParameters, SnapshotEvaluation
from yanyun_optimizer.domain.ids import utc_now_iso
from yanyun_optimizer.domain.models import (
    ActionCostQuote,
    BaseStatSnapshot,
    Character,
    CultivationSession,
    Equipment,
    Loadout,
    ResourceBalance,
)
from yanyun_optimizer.optimizer.search import LoadoutSearchResult
from yanyun_optimizer.planner.gating import PROBABILITY_DISCLAIMER_ZH, TransmuteAssessment
from yanyun_optimizer.rules.loader import RulePack


class RiskProfile(StrEnum):
    """Deterministic risk rule profile used in absence of official RNG probabilities."""

    CONSERVATIVE = "CONSERVATIVE"
    BALANCED = "BALANCED"
    AGGRESSIVE = "AGGRESSIVE"


class RecommendationKind(StrEnum):
    """Top-level planner recommendation verdict."""

    FREE_LOADOUT_SWAP = "FREE_LOADOUT_SWAP"
    PAID_SINGLE_STEP = "PAID_SINGLE_STEP"
    HOLD_RESOURCES = "HOLD_RESOURCES"
    BLOCKED_NEEDS_VERIFICATION = "BLOCKED_NEEDS_VERIFICATION"


class StopLossStatus(StrEnum):
    """Stop-loss conclusion strictly separated by proof strength."""

    CONTINUE_POSSIBLE = "CONTINUE_POSSIBLE"
    CONDITIONAL_STOP_WARNING = "CONDITIONAL_STOP_WARNING"
    HARD_STOP_LOSS = "HARD_STOP_LOSS"


DEFAULT_HOLD_ROI_THRESHOLDS: dict[RiskProfile, float] = {
    RiskProfile.CONSERVATIVE: 0.50,
    RiskProfile.BALANCED: 0.20,
    RiskProfile.AGGRESSIVE: 0.05,
}

DEFAULT_RESOURCE_WEIGHTS: dict[str, float] = {
    "transmute_stone": 4.0,
    "chuanlv_stone": 3.5,
    "chengyin_stone": 4.0,
    "dingyin_reforge_stone": 2.5,
    "lvzhun_stone": 1.0,
    "miaoyin_stone": 1.0,
    "fodder_equipment": 1.0,
    "tongbao": 0.001,
}

SCARCE_IRREVERSIBLE_RESOURCES: frozenset[str] = frozenset(
    {"transmute_stone", "chuanlv_stone", "chengyin_stone", "dingyin_reforge_stone"}
)


@dataclass(frozen=True)
class FreeSwapSlotChange:
    """Single concrete read-only slot change in a zero-cost loadout swap / set switch."""

    slot_key: str
    current_equipment_id: str | None
    current_equipment_name: str | None
    current_selected_set_id: str | None
    recommended_equipment_id: str
    recommended_equipment_name: str
    recommended_selected_set_id: str | None
    change_kind: str


@dataclass(frozen=True)
class StopLossProofScope:
    """Explicit 5-tuple scope Π required for every stop-loss conclusion."""

    budget_scope: dict[str, int]
    time_or_cooldown_horizon_days: float
    allowed_actions: tuple[str, ...]
    target_loadout_ids: tuple[str, ...]
    comparison_baseline_label: str
    covered_scope: str


@dataclass(frozen=True)
class StopLossVerdict:
    """Stop-loss verdict with explicit empirical vs provable upper-bound comparison."""

    equipment_id: str
    status: StopLossStatus
    proof_scope: StopLossProofScope
    baseline_score: float
    empirical_95_score: float | None
    provable_upper_bound_score: float | None
    unverified_assumptions: tuple[str, ...]
    upper_bound_breakdown: tuple[str, ...]
    explanation: str


@dataclass(frozen=True)
class OutcomeScenario:
    """Single deterministic legal outcome evaluated on the complete new character state."""

    label: str
    rolled_stat_id: str
    rolled_value: float
    new_weighted_score: float
    delta_score: float
    next_step_branch: str


@dataclass(frozen=True)
class ActionCostAllocation:
    """Explicit attribution of stock source, operation tier, and matched session budget entry."""

    resource_code: str
    required_amount: int
    operation_tier_scope: str
    stock_tier_scope: str | None
    matched_budget_tier_scope: str | None
    eligible_fodder_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CandidateActionEvaluation:
    """Evaluation of a single candidate free or paid single-step cultivation action."""

    action_id: str
    action_type: str
    target_equipment_id: str
    target_equipment_name: str
    target_equipment_revision_id: str
    target_slot_index: int | None
    eligible: bool
    blocking_reasons: tuple[str, ...]
    verification_prompts: tuple[str, ...]
    cost_quote_id: str | None = None
    cost_source: str | None = None
    costs: dict[str, int] = field(default_factory=dict)
    cost_allocations: tuple[ActionCostAllocation, ...] = ()
    normalized_cost: float = 0.0
    scarce_stone_cost: int = 0
    representative_delta: float = 0.0
    worst_delta: float = 0.0
    median_delta: float = 0.0
    high_delta: float = 0.0
    roi_score: float = 0.0
    positive_outcome_count: int = 0
    total_legal_outcome_count: int = 0
    affected_loadout_count: int = 0
    scenarios: tuple[OutcomeScenario, ...] = ()
    conditional_branches: tuple[str, ...] = ()
    transmute_assessment: TransmuteAssessment | None = None
    stop_loss_verdict: StopLossVerdict | None = None
    probability_disclaimer: str = PROBABILITY_DISCLAIMER_ZH


@dataclass(frozen=True)
class PlanningState:
    """Complete pure-domain snapshot input to the deterministic state-transition planner."""

    character: Character
    equipments: tuple[Equipment, ...]
    loadouts: tuple[Loadout, ...]
    rule_pack: RulePack
    combat_params: CombatParameters = field(default_factory=CombatParameters)
    target_loadout_ids: tuple[str, ...] = ()
    base_snapshot: BaseStatSnapshot | None = None
    base_snapshots_by_loadout: Mapping[str, BaseStatSnapshot] = field(default_factory=dict)
    resource_balances: tuple[ResourceBalance, ...] = ()
    active_session: CultivationSession | None = None
    cost_quotes: tuple[ActionCostQuote, ...] = ()
    risk_profile: RiskProfile = RiskProfile.BALANCED
    now_iso: str = field(default_factory=utc_now_iso)
    candidate_equipment_ids: tuple[str, ...] | None = None
    candidate_tune_pools: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    reference_roll_values: Mapping[str, float] = field(default_factory=dict)
    transmute_library_id: str | None = None
    horizon_days: float = 0.0
    hold_roi_threshold: float | None = None
    resource_weights: Mapping[str, float] = field(
        default_factory=lambda: dict(DEFAULT_RESOURCE_WEIGHTS)
    )
    exact_combination_limit: int = 50_000
    beam_width: int = 200
    allow_synthetic_demo: bool = False
    fodder_allowed_tiers_by_target_tier: Mapping[str, tuple[int, ...]] | None = None


@dataclass(frozen=True)
class DecisionPlanOutput:
    """Complete single-step recommendation, branches, stop-loss, and verification output."""

    character_id: str
    state_version: int
    session_id: str | None
    evaluated_at: str
    recommendation_kind: RecommendationKind
    baseline_weighted_score: float | None
    baseline_evaluations: dict[str, SnapshotEvaluation]
    primary_action: CandidateActionEvaluation | None
    ranked_actions: tuple[CandidateActionEvaluation, ...]
    blocked_actions: tuple[CandidateActionEvaluation, ...]
    free_loadout_optimization: LoadoutSearchResult | None
    free_swap_delta: float | None
    eligible_material_ids: tuple[str, ...]
    remaining_effective_budgets: dict[str, int]
    hold_comparison: dict[str, Any]
    stop_loss_verdicts: tuple[StopLossVerdict, ...]
    pending_verification_reasons: tuple[str, ...]
    summary_lines: tuple[str, ...]
    is_synthetic_model: bool = False
    free_swap_changes: tuple[FreeSwapSlotChange, ...] = ()
    resource_budget_breakdown: dict[str, dict[str, Any]] = field(default_factory=dict)

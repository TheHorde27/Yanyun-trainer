"""Pure Python stdlib domain entities and value objects for Yanyun Optimizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from yanyun_optimizer.domain.enums import (
    AffixPositionKind,
    BaselineMode,
    CooldownEvidence,
    CostQuoteSource,
    FeedbackActionType,
    LifecycleStatus,
    LoadoutSlotKey,
    PlanStatus,
    Rarity,
    SceneType,
    SessionAttributionMode,
    SessionStatus,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
)
from yanyun_optimizer.domain.ids import new_uuid7, utc_now_iso


@dataclass(frozen=True)
class Character:
    """Persistent player character profile and monotonic state version."""

    character_id: str
    name: str
    server: str = "CN"
    game_version: str = "2.9.5B"
    rule_tier: int = 115
    season_phase: str = "S2-南吕相和"
    active_loadout_id: str | None = None
    state_version: int = 1
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class EquipmentAffix:
    """Single affix line on an equipment item."""

    position_kind: AffixPositionKind
    slot_index: int
    stat_id: str
    value: float
    unit: str = "flat"
    is_transmuted: bool = False
    is_recommended: bool = False


@dataclass(frozen=True)
class TransmuteRecord:
    """Historical record of a single transmutation action on an equipment item."""

    record_id: str
    operation_type: str
    library_id: str
    slot_index: int
    previous_stat_id: str | None
    rolled_stat_id: str
    rolled_value: float
    kept: bool
    occurred_at: str


@dataclass(frozen=True)
class VaultStatEntry:
    """Stored transmutation vault stat for origin_tier >= 110 gear."""

    stat_id: str
    value: float
    unit: str = "flat"
    stored_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class PreviewPoolSnapshot:
    """Player-verified in-game transmutation preview candidate pool bound to a revision."""

    library_id: str
    candidate_stat_ids: tuple[str, ...]
    equipment_revision_id: str
    captured_at: str


@dataclass(frozen=True)
class Equipment:
    """Unique physical equipment entity (never duplicated across loadouts)."""

    equipment_id: str
    character_id: str
    slot_type: SlotType
    rarity: Rarity
    name: str
    current_tier: int
    revision_id: str = field(default_factory=new_uuid7)
    weapon_subtype: str | None = None
    craft_score: int = 0
    origin_tier: int | None = None
    is_chengyin: bool = False
    initial_set_id: str | None = None
    unlocked_set_ids: tuple[str, ...] = ()
    affixes: tuple[EquipmentAffix, ...] = ()
    tuned_count: int = 0
    is_fully_tuned: bool = False
    transmute_status: TransmuteStatus = TransmuteStatus.UNKNOWN
    transmute_history_completeness: TransmuteHistoryCompleteness = (
        TransmuteHistoryCompleteness.PARTIAL_OR_UNKNOWN
    )
    transmuted_slot_index: int | None = None
    transmute_history: tuple[TransmuteRecord, ...] = ()
    historical_transmuted_stats: frozenset[str] = field(default_factory=frozenset)
    in_game_preview_pool: PreviewPoolSnapshot | None = None
    historical_transmute_vault: tuple[VaultStatEntry, ...] = ()
    last_transmute_at: str | None = None
    cooldown_evidence: CooldownEvidence = CooldownEvidence.UNKNOWN
    cooldown_confirmed_at: str | None = None
    last_reset_at: str | None = None
    reset_cooldown_evidence: CooldownEvidence = CooldownEvidence.UNKNOWN
    reset_count: int = 0
    dingyin_reforge_count: int = 0
    lifecycle_status: LifecycleStatus = LifecycleStatus.IN_INVENTORY
    is_locked: bool = False
    is_protected: bool = False
    graduated_for_paths: tuple[str, ...] = ()
    reserved_for_paths: tuple[str, ...] = ()
    auto_high_potential_paths: tuple[str, ...] = ()
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def __post_init__(self) -> None:
        # Ensure initial_set_id is always present in unlocked_set_ids (RULE-021)
        if self.initial_set_id is not None and self.initial_set_id not in self.unlocked_set_ids:
            object.__setattr__(
                self,
                "unlocked_set_ids",
                (self.initial_set_id, *self.unlocked_set_ids),
            )


@dataclass(frozen=True)
class LoadoutSlot:
    """Single slot reference inside a loadout, carrying loadout-level selected_set_id."""

    loadout_id: str
    slot_key: LoadoutSlotKey
    equipment_id: str
    selected_set_id: str | None = None


@dataclass(frozen=True)
class Loadout:
    """Character build loadout referencing unique equipment entities."""

    loadout_id: str
    character_id: str
    name: str
    path_id: str
    martial_art_main_id: str
    martial_art_sub_id: str
    sub_build_id: str | None = None
    scene: SceneType = SceneType.PVE_RAID
    role_priority: int = 1
    priority_weight: float = 1.0
    inner_ways: tuple[dict[str, Any], ...] = ()
    bow_set_type: str | None = None
    pinned_slots: tuple[LoadoutSlotKey, ...] = ()
    slots: tuple[LoadoutSlot, ...] = ()
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class BaseStatSnapshot:
    """Character baseline stat snapshot supporting DERIVED_BASE / PARTIAL_BASELINE / DELTA_ONLY."""

    snapshot_id: str
    character_id: str
    mode: BaselineMode
    bound_loadout_id: str | None = None
    observed_panel: dict[str, float] = field(default_factory=dict)
    derived_base_panel: dict[str, float] = field(default_factory=dict)
    captured_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class ResourceBalance:
    """Inventory stock and global safety floor for a single resource."""

    character_id: str
    resource_code: str
    tier_scope: str
    quantity: int
    safety_floor: int = 0
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class SessionBudgetCap:
    """Per-resource budget cap and cumulative actual spend inside a CultivationSession."""

    session_id: str
    resource_code: str
    tier_scope: str
    initial_budget: int
    spent_in_session: int = 0

    @property
    def remaining_budget(self) -> int:
        return max(0, self.initial_budget - self.spent_in_session)

    @property
    def overspent_amount(self) -> int:
        return max(0, self.spent_in_session - self.initial_budget)


@dataclass(frozen=True)
class CultivationSession:
    """Persistent cultivation planning round owning per-resource remaining budgets."""

    session_id: str
    character_id: str
    status: SessionStatus = SessionStatus.ACTIVE
    goal_summary: str = ""
    budget_caps: tuple[SessionBudgetCap, ...] = ()
    created_at: str = field(default_factory=utc_now_iso)
    closed_at: str | None = None
    closed_reason: str | None = None

    def get_cap(self, resource_code: str, tier_scope: str) -> SessionBudgetCap | None:
        for cap in self.budget_caps:
            if cap.resource_code == resource_code and cap.tier_scope == tier_scope:
                return cap
        return None


@dataclass(frozen=True)
class ActionCostQuote:
    """Traceable single-step cost quote.

    PLAYER_CONFIRMED_IN_GAME_QUOTE MUST bind to exact equipment_id and
    applicable_equipment_revision_id (AC-053).
    """

    quote_id: str
    character_id: str
    source: CostQuoteSource
    server: str
    game_version: str
    current_tier: int
    rarity: Rarity
    slot_type: SlotType
    target_slot_index: int | None
    operation_type: FeedbackActionType
    costs: dict[str, int]
    equipment_id: str | None = None
    applicable_equipment_revision_id: str | None = None
    rule_id: str | None = None
    captured_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class DecisionPlanRecord:
    """Stored recommendation snapshot invalidated whenever state_version advances."""

    plan_id: str
    character_id: str
    session_id: str | None
    loadout_id: str | None
    state_version: int
    status: PlanStatus = PlanStatus.ACTIVE
    summary: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    def effective_status(self, current_state_version: int) -> PlanStatus:
        if self.status == PlanStatus.ACTIVE and self.state_version < current_state_version:
            return PlanStatus.STALE
        return self.status


@dataclass(frozen=True)
class EquipmentRevision:
    """Immutable historical snapshot of an equipment revision."""

    revision_id: str
    equipment_id: str
    character_id: str
    previous_revision_id: str | None
    reason: str
    snapshot_payload: dict[str, Any]
    created_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class AuditEvent:
    """Append-only local audit log entry."""

    event_id: str
    character_id: str
    event_type: str
    payload: dict[str, Any]
    created_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class ResourceSpendItem:
    """Single resource consumed during an actual in-game action.

    `tier_scope` identifies the real inventory stock bucket deducted; optional
    `budget_tier_scope` explicitly binds the target session budget entry (e.g. spending
    `lvzhun_stone@ALL` stock while charging `lvzhun_stone@115` session budget).
    """

    resource_code: str
    tier_scope: str
    amount: int
    budget_tier_scope: str | None = None


@dataclass(frozen=True)
class EquipmentMutation:
    """Explicit state update applied to a target equipment inside a feedback transaction."""

    equipment_id: str
    expected_equipment_revision_id: str | None = None
    new_affixes: tuple[EquipmentAffix, ...] | None = None
    append_affixes: tuple[EquipmentAffix, ...] = ()
    tuned_count: int | None = None
    is_fully_tuned: bool | None = None
    current_tier: int | None = None
    is_chengyin: bool | None = None
    add_unlocked_set_ids: tuple[str, ...] = ()
    transmute_status: TransmuteStatus | None = None
    transmute_history_completeness: TransmuteHistoryCompleteness | None = None
    transmuted_slot_index: int | None = None
    append_transmute_record: TransmuteRecord | None = None
    add_historical_transmuted_stats: tuple[str, ...] = ()
    last_transmute_at: str | None = None
    cooldown_evidence: CooldownEvidence | None = None
    last_reset_at: str | None = None
    reset_cooldown_evidence: CooldownEvidence | None = None
    increment_reset_count: int = 0
    increment_dingyin_reforge_count: int = 0
    clear_preview_pool: bool = True


@dataclass(frozen=True)
class ConsumedEquipmentRecord:
    """Equipment consumed as fodder/material or dismantled in-game."""

    equipment_id: str
    target_lifecycle: LifecycleStatus
    force_record_protected_consumption: bool = False
    budget_tier_scope: str | None = None


@dataclass(frozen=True)
class ActionFeedbackRequest:
    """Atomic, idempotent execution feedback recording what actually happened in-game."""

    idempotency_key: str
    character_id: str
    action_type: FeedbackActionType
    attribution_mode: SessionAttributionMode = SessionAttributionMode.EXPLICIT_SESSION
    target_session_id: str | None = None
    plan_id: str | None = None
    target_equipment_mutation: EquipmentMutation | None = None
    consumed_equipments: tuple[ConsumedEquipmentRecord, ...] = ()
    resource_spends: tuple[ResourceSpendItem, ...] = ()
    notes: str = ""
    occurred_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class ActionFeedbackReceipt:
    """Cached deterministic receipt returned on initial commit and idempotent replays."""

    feedback_id: str
    idempotency_key: str
    character_id: str
    recorded_session_id: str | None
    attribution_mode: SessionAttributionMode
    new_state_version: int
    updated_equipment_id: str | None = None
    new_equipment_revision_id: str | None = None
    consumed_equipment_ids: tuple[str, ...] = ()
    detached_loadout_refs: tuple[dict[str, str], ...] = ()
    overspent_warnings: tuple[str, ...] = ()
    invalidated_plan_ids: tuple[str, ...] = ()
    recorded_at: str = field(default_factory=utc_now_iso)
    replayed: bool = False

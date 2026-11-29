"""Pydantic v2 HTTP request/response schemas for local FastAPI server (127.0.0.1)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class CharacterCreateRequest(BaseModel):
    character_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    server: str = "CN"
    game_version: str = "2.9.5B"
    rule_tier: int = 115
    season_phase: str = "S2-南吕相和"


class CharacterPatchRequest(BaseModel):
    name: str | None = None
    server: str | None = None
    game_version: str | None = None
    rule_tier: int | None = None
    season_phase: str | None = None
    active_loadout_id: str | None = None


class BaseSnapshotPutRequest(BaseModel):
    mode: str = "DERIVED_BASE"
    bound_loadout_id: str | None = None
    observed_panel: dict[str, float] = Field(default_factory=dict)
    derived_base_panel: dict[str, float] = Field(default_factory=dict)


class AffixInput(BaseModel):
    position_kind: str = "TUNED"
    slot_index: int = 0
    stat_id: str
    value: float
    unit: str = "flat"
    is_transmuted: bool = False
    is_recommended: bool = False


class PreviewPoolInput(BaseModel):
    library_id: str
    candidate_stat_ids: list[str]
    equipment_revision_id: str | None = None
    captured_at: str | None = None


class EquipmentInput(BaseModel):
    equipment_id: str | None = None
    slot_type: str
    weapon_subtype: str | None = None
    rarity: str = "gold"
    name: str = Field(min_length=1, max_length=160)
    craft_score: int = 0
    origin_tier: int | None = None
    current_tier: int = 115
    is_chengyin: bool = False
    initial_set_id: str | None = None
    unlocked_set_ids: list[str] = Field(default_factory=list)
    affixes: list[AffixInput] = Field(default_factory=list)
    tuned_count: int = 0
    is_fully_tuned: bool = False
    transmute_status: str = "UNKNOWN"
    transmute_history_completeness: str = "PARTIAL_OR_UNKNOWN"
    transmuted_slot_index: int | None = None
    historical_transmuted_stats: list[str] = Field(default_factory=list)
    in_game_preview_pool: PreviewPoolInput | None = None
    last_transmute_at: str | None = None
    cooldown_evidence: str = "UNKNOWN"
    is_locked: bool = False
    is_protected: bool = False
    graduated_for_paths: list[str] = Field(default_factory=list)
    reserved_for_paths: list[str] = Field(default_factory=list)


class EquipmentPatchRequest(BaseModel):
    name: str | None = None
    origin_tier: int | None = None
    current_tier: int | None = None
    is_chengyin: bool | None = None
    initial_set_id: str | None = None
    unlocked_set_ids: list[str] | None = None
    affixes: list[AffixInput] | None = None
    tuned_count: int | None = None
    is_fully_tuned: bool | None = None
    transmute_status: str | None = None
    transmute_history_completeness: str | None = None
    transmuted_slot_index: int | None = None
    historical_transmuted_stats: list[str] | None = None
    in_game_preview_pool: PreviewPoolInput | None = None
    last_transmute_at: str | None = None
    cooldown_evidence: str | None = None
    is_locked: bool | None = None
    is_protected: bool | None = None
    graduated_for_paths: list[str] | None = None
    reserved_for_paths: list[str] | None = None


class MatchCandidatesRequest(BaseModel):
    draft: EquipmentInput


class ConfirmImportRequest(BaseModel):
    resolution_action: str
    equipment: EquipmentInput | None = None
    target_equipment_id: str | None = None
    raw_ocr_draft: dict[str, Any] | None = None
    notes: str = ""


class LoadoutSlotInput(BaseModel):
    slot_key: str
    equipment_id: str
    selected_set_id: str | None = None


class LoadoutUpsertRequest(BaseModel):
    loadout_id: str | None = None
    name: str
    path_id: str
    martial_art_main_id: str
    martial_art_sub_id: str
    sub_build_id: str | None = None
    scene: str = "PVE_RAID"
    role_priority: int = 1
    priority_weight: float = 1.0
    pinned_slots: list[str] = Field(default_factory=list)
    slots: list[LoadoutSlotInput] = Field(default_factory=list)
    set_active: bool = False


class ActiveLoadoutPutRequest(BaseModel):
    loadout_id: str | None = None


class ResourceBalancePutRequest(BaseModel):
    resource_code: str
    tier_scope: str = "115"
    quantity: int = Field(ge=0)
    safety_floor: int = Field(default=0, ge=0)


class BudgetCapInput(BaseModel):
    resource_code: str
    tier_scope: str = "115"
    initial_budget: int = Field(ge=0)


class SessionOpenRequest(BaseModel):
    session_id: str | None = None
    goal_summary: str = ""
    budget_caps: list[BudgetCapInput] = Field(default_factory=list)
    close_existing_reason: str | None = None


class SessionBudgetAdjustRequest(BaseModel):
    resource_code: str
    tier_scope: str = "115"
    new_initial_budget: int = Field(ge=0)
    reason: str = "USER_ADJUSTED_BUDGET"


class SessionCloseRequest(BaseModel):
    reason: str = "USER_CLOSED"


class CostQuoteCreateRequest(BaseModel):
    quote_id: str | None = None
    equipment_id: str
    operation_type: str = "TUNE_NEXT_SLOT"
    target_slot_index: int | None = None
    costs: dict[str, int]


class PlanRequest(BaseModel):
    risk_profile: str = "BALANCED"
    horizon_days: float = 0.0
    now_iso: str | None = None
    target_loadout_ids: list[str] = Field(default_factory=list)
    candidate_equipment_ids: list[str] | None = None
    synthetic_demo_profile: str | None = None
    fodder_allowed_tiers_by_target_tier: dict[str, list[int]] | None = None
    persist_plan: bool = True


class EquipmentMutationInput(BaseModel):
    equipment_id: str
    expected_equipment_revision_id: str | None = None
    new_affixes: list[AffixInput] | None = None
    append_affixes: list[AffixInput] = Field(default_factory=list)
    tuned_count: int | None = None
    is_fully_tuned: bool | None = None
    current_tier: int | None = None
    is_chengyin: bool | None = None
    add_unlocked_set_ids: list[str] = Field(default_factory=list)
    transmute_status: str | None = None
    transmute_history_completeness: str | None = None
    transmuted_slot_index: int | None = None
    last_transmute_at: str | None = None
    cooldown_evidence: str | None = None


class ConsumedEquipmentInput(BaseModel):
    equipment_id: str
    target_lifecycle: str = "CONSUMED_AS_MATERIAL"
    force_record_protected_consumption: bool = False
    budget_tier_scope: str | None = None


class ResourceSpendInput(BaseModel):
    resource_code: str
    tier_scope: str
    amount: int = Field(ge=0)
    budget_tier_scope: str | None = None


class FeedbackSubmitRequest(BaseModel):
    idempotency_key: str
    action_type: str
    attribution_mode: str = "EXPLICIT_SESSION"
    target_session_id: str | None = None
    plan_id: str | None = None
    target_equipment_mutation: EquipmentMutationInput | None = None
    consumed_equipments: list[ConsumedEquipmentInput] = Field(default_factory=list)
    resource_spends: list[ResourceSpendInput] = Field(default_factory=list)
    notes: str = ""
    occurred_at: str | None = None


class BackupRestoreRequest(BaseModel):
    backup: dict[str, Any]
    acknowledge_local_only: bool = False


class DemoLoadRequest(BaseModel):
    reset: bool = False

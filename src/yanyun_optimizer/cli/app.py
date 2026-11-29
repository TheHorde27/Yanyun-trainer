"""Local manual-entry CLI bridging SQLite persistence with pure core calculation/planning.

Core domain/calculator/optimizer/planner packages remain 100% isolated from SQLite; only
this thin CLI adapter composes them for local first-try manual workflows and synthetic demos.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from yanyun_optimizer.adapters.sqlite import SqliteCharacterRepository
from yanyun_optimizer.calculator.models import CombatParameters
from yanyun_optimizer.domain import (
    ActionCostQuote,
    ActionFeedbackRequest,
    AffixPositionKind,
    BaselineMode,
    BaseStatSnapshot,
    Character,
    ConsumedEquipmentRecord,
    CooldownEvidence,
    CostQuoteSource,
    DecisionPlanRecord,
    DomainError,
    Equipment,
    EquipmentAffix,
    EquipmentMutation,
    FeedbackActionType,
    LifecycleStatus,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    PreviewPoolSnapshot,
    Rarity,
    ResourceBalance,
    ResourceSpendItem,
    SceneType,
    SessionAttributionMode,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
    new_uuid7,
    utc_now_iso,
)
from yanyun_optimizer.planner import (
    DecisionPlanOutput,
    PlanningState,
    RiskProfile,
    generate_single_step_plan,
)
from yanyun_optimizer.rules import load_rule_pack

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RULES_DIR = REPO_ROOT / "rules"
SYNTHETIC_EXAMPLES: dict[str, Path] = {
    "hengdao": REPO_ROOT / "examples" / "synthetic" / "hengdao_manual_entry.json",
    "huiyi": REPO_ROOT / "examples" / "synthetic" / "huiyi_mingjin_manual_entry.json",
}


def _parse_affix_dict(raw: Mapping[str, Any]) -> EquipmentAffix:
    return EquipmentAffix(
        position_kind=AffixPositionKind(str(raw["position_kind"])),
        slot_index=int(raw["slot_index"]),
        stat_id=str(raw["stat_id"]),
        value=float(raw["value"]),
        unit=str(raw.get("unit", "flat")),
        is_transmuted=bool(raw.get("is_transmuted", False)),
        is_recommended=bool(raw.get("is_recommended", False)),
    )


def _parse_combat_params(raw: Mapping[str, Any] | None) -> CombatParameters:
    if not raw:
        return CombatParameters()
    return CombatParameters(
        resistance_r=(
            float(raw["resistance_r"]) if raw.get("resistance_r") is not None else None
        ),
        boss_phys_res=float(raw.get("boss_phys_res", 0.0)),
        boss_elem_res=float(raw.get("boss_elem_res", 0.0)),
        avoid_graze=float(raw.get("avoid_graze", 0.0)),
        crit_mult_base=float(raw.get("crit_mult_base", 1.50)),
        affinity_mult_base=float(raw.get("affinity_mult_base", 1.35)),
        elem_atk_weight=float(raw.get("elem_atk_weight", 1.0)),
        five_stat_coeffs=(
            {
                str(k): {str(tk): float(tv) for tk, tv in v.items()}
                for k, v in raw["five_stat_coeffs"].items()
            }
            if raw.get("five_stat_coeffs") is not None
            else None
        ),
        set_2pc_bonuses={
            str(k): {str(tk): float(tv) for tk, tv in v.items()}
            for k, v in raw.get("set_2pc_bonuses", {}).items()
        },
        set_4pc_bonuses={
            str(k): {str(tk): float(tv) for tk, tv in v.items()}
            for k, v in raw.get("set_4pc_bonuses", {}).items()
        },
        affix_hard_caps=(
            {str(k): float(v) for k, v in raw["affix_hard_caps"].items()}
            if raw.get("affix_hard_caps") is not None
            else None
        ),
        chengyin_cap_factor=(
            float(raw["chengyin_cap_factor"])
            if raw.get("chengyin_cap_factor") is not None
            else None
        ),
        transmute_libraries={
            str(k): tuple(str(s) for s in v)
            for k, v in raw.get("transmute_libraries", {}).items()
        },
        empty_pool_reset_policy=(
            str(raw["empty_pool_reset_policy"])
            if raw.get("empty_pool_reset_policy") is not None
            else None
        ),
        post_chengyin_correction_allowed=(
            bool(raw["post_chengyin_correction_allowed"])
            if raw.get("post_chengyin_correction_allowed") is not None
            else None
        ),
        is_synthetic=bool(raw.get("is_synthetic", False)),
        provenance_notes=tuple(str(x) for x in raw.get("provenance_notes", ())),
    )


def init_workspace_from_json(
    input_path: Path,
    db_path: Path,
    *,
    _on_stage_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Atomically initialize a new character archive from JSON into local SQLite.

    Refuses with `CHARACTER_ALREADY_EXISTS` (zero side effects) if the character already exists,
    and rolls back all tables on any mid-write failure.
    """
    doc: dict[str, Any] = json.loads(input_path.read_text(encoding="utf-8"))
    char_raw = doc["character"]
    char_id = str(char_raw.get("character_id") or new_uuid7())
    char = Character(
        character_id=char_id,
        name=str(char_raw["name"]),
        server=str(char_raw.get("server", "CN")),
        game_version=str(char_raw.get("game_version", "2.9.5B")),
        rule_tier=int(char_raw.get("rule_tier", 115)),
        season_phase=str(char_raw.get("season_phase", "S2-南吕相和")),
    )

    equipments: list[Equipment] = []
    eq_by_key: dict[str, Equipment] = {}
    for eq_raw in doc.get("equipments", []):
        eq_id = str(eq_raw.get("equipment_id") or new_uuid7())
        rev_id = str(eq_raw.get("revision_id") or new_uuid7())
        preview_raw = eq_raw.get("in_game_preview_pool")
        preview = (
            PreviewPoolSnapshot(
                library_id=str(preview_raw["library_id"]),
                candidate_stat_ids=tuple(str(s) for s in preview_raw["candidate_stat_ids"]),
                equipment_revision_id=rev_id,
                captured_at=str(preview_raw.get("captured_at") or utc_now_iso()),
            )
            if isinstance(preview_raw, Mapping)
            else None
        )
        eq = Equipment(
            equipment_id=eq_id,
            character_id=char.character_id,
            revision_id=rev_id,
            slot_type=SlotType(str(eq_raw["slot_type"])),
            weapon_subtype=eq_raw.get("weapon_subtype"),
            rarity=Rarity(str(eq_raw.get("rarity", "gold"))),
            name=str(eq_raw["name"]),
            craft_score=int(eq_raw.get("craft_score", 0)),
            origin_tier=(
                int(eq_raw["origin_tier"]) if eq_raw.get("origin_tier") is not None else None
            ),
            current_tier=int(eq_raw.get("current_tier", char.rule_tier)),
            is_chengyin=bool(eq_raw.get("is_chengyin", False)),
            initial_set_id=eq_raw.get("initial_set_id"),
            unlocked_set_ids=tuple(str(s) for s in eq_raw.get("unlocked_set_ids", ())),
            affixes=tuple(_parse_affix_dict(a) for a in eq_raw.get("affixes", ())),
            tuned_count=int(eq_raw.get("tuned_count", 0)),
            is_fully_tuned=bool(eq_raw.get("is_fully_tuned", False)),
            transmute_status=TransmuteStatus(str(eq_raw.get("transmute_status", "UNKNOWN"))),
            transmute_history_completeness=TransmuteHistoryCompleteness(
                str(eq_raw.get("transmute_history_completeness", "PARTIAL_OR_UNKNOWN"))
            ),
            transmuted_slot_index=(
                int(eq_raw["transmuted_slot_index"])
                if eq_raw.get("transmuted_slot_index") is not None
                else None
            ),
            historical_transmuted_stats=frozenset(
                str(s) for s in eq_raw.get("historical_transmuted_stats", ())
            ),
            in_game_preview_pool=preview,
            last_transmute_at=eq_raw.get("last_transmute_at"),
            cooldown_evidence=CooldownEvidence(str(eq_raw.get("cooldown_evidence", "UNKNOWN"))),
            is_locked=bool(eq_raw.get("is_locked", False)),
            is_protected=bool(eq_raw.get("is_protected", False)),
            graduated_for_paths=tuple(str(p) for p in eq_raw.get("graduated_for_paths", ())),
            reserved_for_paths=tuple(str(p) for p in eq_raw.get("reserved_for_paths", ())),
        )
        equipments.append(eq)
        eq_by_key[eq.equipment_id] = eq

    active_loadout_id: str | None = doc.get("active_loadout_id")
    loadouts: list[Loadout] = []
    for ld_raw in doc.get("loadouts", []):
        ld_id = str(ld_raw["loadout_id"])
        slots = tuple(
            LoadoutSlot(
                loadout_id=ld_id,
                slot_key=LoadoutSlotKey(str(s["slot_key"])),
                equipment_id=str(s["equipment_id"]),
                selected_set_id=s.get("selected_set_id"),
            )
            for s in ld_raw.get("slots", ())
        )
        loadouts.append(
            Loadout(
                loadout_id=ld_id,
                character_id=char.character_id,
                name=str(ld_raw["name"]),
                path_id=str(ld_raw["path_id"]),
                sub_build_id=ld_raw.get("sub_build_id"),
                martial_art_main_id=str(ld_raw["martial_art_main_id"]),
                martial_art_sub_id=str(ld_raw["martial_art_sub_id"]),
                scene=SceneType(str(ld_raw.get("scene", "PVE_RAID"))),
                role_priority=int(ld_raw.get("role_priority", 1)),
                priority_weight=float(ld_raw.get("priority_weight", 1.0)),
                pinned_slots=tuple(LoadoutSlotKey(str(k)) for k in ld_raw.get("pinned_slots", ())),
                slots=slots,
            )
        )
        if active_loadout_id is None:
            active_loadout_id = ld_id

    snap_raw = doc.get("base_snapshot")
    base_snapshot: BaseStatSnapshot | None = None
    if isinstance(snap_raw, Mapping):
        base_snapshot = BaseStatSnapshot(
            snapshot_id=str(snap_raw.get("snapshot_id") or new_uuid7()),
            character_id=char.character_id,
            mode=BaselineMode(str(snap_raw["mode"])),
            bound_loadout_id=snap_raw.get("bound_loadout_id", active_loadout_id),
            observed_panel={
                str(k): float(v) for k, v in snap_raw.get("observed_panel", {}).items()
            },
            derived_base_panel={
                str(k): float(v) for k, v in snap_raw.get("derived_base_panel", {}).items()
            },
        )

    balances = [
        ResourceBalance(
            character_id=char.character_id,
            resource_code=str(bal_raw["resource_code"]),
            tier_scope=str(bal_raw.get("tier_scope", str(char.rule_tier))),
            quantity=int(bal_raw["quantity"]),
            safety_floor=int(bal_raw.get("safety_floor", 0)),
        )
        for bal_raw in doc.get("resource_balances", [])
    ]

    session_id: str | None = None
    session_goal = ""
    session_caps: list[tuple[str, str, int]] = []
    sess_raw = doc.get("session")
    if isinstance(sess_raw, Mapping):
        session_id = str(sess_raw["session_id"]) if sess_raw.get("session_id") else new_uuid7()
        session_goal = str(sess_raw.get("goal_summary", ""))
        session_caps = [
            (
                str(c["resource_code"]),
                str(c.get("tier_scope", str(char.rule_tier))),
                int(c["initial_budget"]),
            )
            for c in sess_raw.get("budget_caps", ())
        ]

    quotes: list[ActionCostQuote] = []
    for q_raw in doc.get("cost_quotes", []):
        eq_id_q = q_raw.get("equipment_id")
        eq_ref = eq_by_key.get(str(eq_id_q)) if eq_id_q is not None else None
        q_source = CostQuoteSource(str(q_raw.get("source", "PLAYER_CONFIRMED_IN_GAME_QUOTE")))
        quotes.append(
            ActionCostQuote(
                quote_id=str(q_raw.get("quote_id") or new_uuid7()),
                character_id=char.character_id,
                source=q_source,
                equipment_id=str(eq_id_q) if eq_id_q is not None else None,
                applicable_equipment_revision_id=(
                    eq_ref.revision_id
                    if eq_ref is not None
                    and q_source == CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE
                    else q_raw.get("applicable_equipment_revision_id")
                ),
                rule_id=q_raw.get("rule_id"),
                server=str(q_raw.get("server", char.server)),
                game_version=str(q_raw.get("game_version", char.game_version)),
                current_tier=int(
                    q_raw.get("current_tier", eq_ref.current_tier if eq_ref else char.rule_tier)
                ),
                rarity=Rarity(str(q_raw.get("rarity", eq_ref.rarity.value if eq_ref else "gold"))),
                slot_type=SlotType(
                    str(q_raw.get("slot_type", eq_ref.slot_type.value if eq_ref else "head"))
                ),
                target_slot_index=(
                    int(q_raw["target_slot_index"])
                    if q_raw.get("target_slot_index") is not None
                    else None
                ),
                operation_type=FeedbackActionType(str(q_raw["operation_type"])),
                costs={str(k): int(v) for k, v in q_raw["costs"].items()},
            )
        )

    repo = SqliteCharacterRepository(db_path)
    init_res = repo.initialize_character_workspace(
        character=char,
        equipments=equipments,
        loadouts=loadouts,
        active_loadout_id=active_loadout_id,
        base_snapshot=base_snapshot,
        resource_balances=balances,
        session_id=session_id,
        session_goal_summary=session_goal,
        session_budget_caps=session_caps,
        cost_quotes=quotes,
        _on_stage_hook=_on_stage_hook,
    )
    return {
        "synthetic": bool(doc.get("synthetic", False)),
        "db_path": str(db_path),
        **init_res,
    }


def run_plan_for_character(
    *,
    db_path: Path,
    character_id: str,
    rules_dir: Path = DEFAULT_RULES_DIR,
    params_path: Path | None = None,
    risk_profile: RiskProfile = RiskProfile.BALANCED,
    horizon_days: float = 0.0,
    now_iso: str | None = None,
    persist_plan: bool = True,
    allow_synthetic_demo: bool = False,
) -> tuple[DecisionPlanOutput, DecisionPlanRecord | None]:
    """Load persisted state from SQLite, run pure deterministic planner, and persist plan record."""
    repo = SqliteCharacterRepository(db_path)
    char = repo.get_character(character_id)
    if char is None:
        raise ValueError(f"Character '{character_id}' not found in {db_path}")

    rule_pack = load_rule_pack(rules_dir, server=char.server, game_version=char.game_version)

    params_doc: dict[str, Any] = {}
    if params_path is not None:
        params_doc = json.loads(params_path.read_text(encoding="utf-8"))
    combat_params = _parse_combat_params(params_doc.get("combat_params"))

    if allow_synthetic_demo and not (
        params_doc.get("synthetic") is True and combat_params.is_synthetic is True
    ):
        raise DomainError(
            code="SYNTHETIC_DEMO_REQUIRES_SYNTHETIC_FIXTURE",
            message=(
                "--synthetic-demo requires an explicitly marked synthetic fixture "
                "(both top-level synthetic=true and combat_params.is_synthetic=true)."
            ),
        )

    tune_pools = {
        str(k): tuple(str(s) for s in v)
        for k, v in params_doc.get("candidate_tune_pools", {}).items()
    }
    ref_rolls = {str(k): float(v) for k, v in params_doc.get("reference_roll_values", {}).items()}
    cand_ids_raw = params_doc.get("candidate_equipment_ids")
    cand_ids = tuple(str(x) for x in cand_ids_raw) if cand_ids_raw is not None else None
    target_ld_raw = params_doc.get("target_loadout_ids")
    target_ld_ids = tuple(str(x) for x in target_ld_raw) if target_ld_raw is not None else ()
    hold_thresh = (
        float(params_doc["hold_roi_threshold"])
        if params_doc.get("hold_roi_threshold") is not None
        else None
    )
    fodder_rules_raw = params_doc.get("fodder_allowed_tiers_by_target_tier")
    fodder_allowed_tiers = (
        {str(k): tuple(int(t) for t in v) for k, v in fodder_rules_raw.items()}
        if isinstance(fodder_rules_raw, Mapping)
        else None
    )

    state = PlanningState(
        character=char,
        equipments=repo.list_equipments(character_id),
        loadouts=repo.list_loadouts(character_id),
        rule_pack=rule_pack,
        combat_params=combat_params,
        target_loadout_ids=target_ld_ids,
        base_snapshot=repo.get_latest_base_stat_snapshot(character_id),
        resource_balances=repo.list_resource_balances(character_id),
        active_session=repo.get_active_session(character_id),
        cost_quotes=repo.list_cost_quotes(character_id),
        risk_profile=risk_profile,
        now_iso=now_iso or utc_now_iso(),
        candidate_equipment_ids=cand_ids,
        candidate_tune_pools=tune_pools,
        reference_roll_values=ref_rolls,
        transmute_library_id=params_doc.get("transmute_library_id"),
        horizon_days=horizon_days,
        hold_roi_threshold=hold_thresh,
        allow_synthetic_demo=allow_synthetic_demo,
        fodder_allowed_tiers_by_target_tier=fodder_allowed_tiers,
    )
    output = generate_single_step_plan(state)

    plan_rec: DecisionPlanRecord | None = None
    if persist_plan:
        plan_rec = repo.save_decision_plan(
            DecisionPlanRecord(
                plan_id=new_uuid7(),
                character_id=char.character_id,
                session_id=output.session_id,
                loadout_id=char.active_loadout_id,
                state_version=char.state_version,
                summary=" | ".join(output.summary_lines[:2]),
            )
        )
    return output, plan_rec


def _format_plan_text(output: DecisionPlanOutput, plan_rec: DecisionPlanRecord | None) -> str:
    lines: list[str] = []
    if output.is_synthetic_model:
        lines.append(
            "=== [SYNTHETIC 合成参数演示 — 真实国服 115 阶样本状态: PENDING_REAL_DATA_CAPTURE] ==="
        )
    else:
        lines.append("=== Yanyun Optimizer 本地确定性单步规划报告 ===")
    lines.append(
        f"角色ID: {output.character_id} | state_version: {output.state_version} | "
        f"会话ID: {output.session_id} | 计划ID: {plan_rec.plan_id if plan_rec else '-'}"
    )
    lines.append(f"剩余有效可用预算: {output.remaining_effective_budgets}")
    lines.append(f"推荐结论: {output.recommendation_kind.value}")
    if output.baseline_weighted_score is not None:
        lines.append(f"当前完整配装加权评分: {output.baseline_weighted_score:.2f}")
    lines.append("")
    lines.extend(output.summary_lines)
    if output.primary_action is not None:
        lines.append("")
        lines.append("【合法情景展开】")
        for sc in output.primary_action.scenarios:
            lines.append(
                f"  - {sc.label}: 新评分={sc.new_weighted_score:.2f} "
                f"(Δ={sc.delta_score:+.2f}) -> {sc.next_step_branch}"
            )
        lines.append(f"  * {output.primary_action.probability_disclaimer}")
    if output.blocked_actions:
        lines.append("")
        lines.append("【被暂停/待核对的候选动作】")
        for blk in output.blocked_actions:
            lines.append(
                f"  - {blk.target_equipment_name} ({blk.action_type}): "
                f"{', '.join(blk.blocking_reasons)}"
            )
            for pr in blk.verification_prompts:
                lines.append(f"      提示: {pr}")
    if output.pending_verification_reasons:
        lines.append("")
        lines.append(f"【待核对前提】{', '.join(output.pending_verification_reasons)}")
    return "\n".join(lines)


def _parse_affix_arg(raw: str, default_slot_index: int) -> EquipmentAffix:
    parts = raw.split(":")
    if len(parts) < 2:
        raise ValueError(f"Expected affix as stat_id:value[:unit[:slot_index]], got {raw!r}")
    stat_id = parts[0]
    value = float(parts[1])
    unit = parts[2] if len(parts) >= 3 and parts[2] else "flat"
    slot_idx = int(parts[3]) if len(parts) >= 4 and parts[3] else default_slot_index
    return EquipmentAffix(
        position_kind=AffixPositionKind.TUNED,
        slot_index=slot_idx,
        stat_id=stat_id,
        value=value,
        unit=unit,
    )


def _parse_spend_arg(raw: str) -> ResourceSpendItem:
    parts = raw.split(":")
    if len(parts) == 3:
        return ResourceSpendItem(
            resource_code=parts[0],
            tier_scope=parts[1],
            amount=int(parts[2]),
        )
    if len(parts) == 4 and parts[3]:
        return ResourceSpendItem(
            resource_code=parts[0],
            tier_scope=parts[1],
            amount=int(parts[2]),
            budget_tier_scope=parts[3],
        )
    raise ValueError(
        "Expected spend as resource_code:stock_tier_scope:amount[:budget_tier_scope], "
        f"got {raw!r}"
    )


def _parse_consume_fodder_arg(raw: str) -> ConsumedEquipmentRecord:
    parts = raw.split(":")
    if len(parts) == 1 and parts[0]:
        return ConsumedEquipmentRecord(
            equipment_id=parts[0],
            target_lifecycle=LifecycleStatus.CONSUMED_AS_MATERIAL,
        )
    if len(parts) == 2 and parts[0] and parts[1]:
        return ConsumedEquipmentRecord(
            equipment_id=parts[0],
            target_lifecycle=LifecycleStatus.CONSUMED_AS_MATERIAL,
            budget_tier_scope=parts[1],
        )
    raise ValueError(f"Expected consume-fodder as equipment_id[:budget_tier_scope], got {raw!r}")


def _parse_cost_arg(raw: str) -> tuple[str, int]:
    parts = raw.split(":")
    if len(parts) != 2:
        raise ValueError(f"Expected cost as resource_code:amount, got {raw!r}")
    return parts[0], int(parts[1])


def run_demo_loop(
    example_name: str,
    db_path: Path,
    *,
    rules_dir: Path = DEFAULT_RULES_DIR,
) -> dict[str, Any]:
    """Run an end-to-end synthetic closed loop (init -> plan P1 -> feedback -> re-plan P2)."""
    example_path = SYNTHETIC_EXAMPLES[example_name]
    doc: dict[str, Any] = json.loads(example_path.read_text(encoding="utf-8"))

    init_info = init_workspace_from_json(example_path, db_path)
    char_id = str(init_info["character_id"])
    session_id = init_info["session_id"]

    plan1_out, plan1_rec = run_plan_for_character(
        db_path=db_path,
        character_id=char_id,
        rules_dir=rules_dir,
        params_path=example_path,
        now_iso="2026-11-29T01:00:00+00:00",
        allow_synthetic_demo=True,
    )
    assert plan1_rec is not None

    demo_fb = doc["demo_feedback"]
    repo = SqliteCharacterRepository(db_path)
    target_eq_id = str(demo_fb["equipment_id"])
    target_eq = repo.get_equipment(target_eq_id)
    assert target_eq is not None
    added_affix = _parse_affix_dict(demo_fb["added_affix"])
    new_tuned = int(demo_fb["tuned_count"])
    spends = tuple(
        ResourceSpendItem(
            str(s["resource_code"]),
            str(s["tier_scope"]),
            int(s["amount"]),
            budget_tier_scope=(
                str(s["budget_tier_scope"]) if s.get("budget_tier_scope") is not None else None
            ),
        )
        for s in demo_fb.get("resource_spends", ())
    )
    receipt = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key=str(demo_fb["idempotency_key"]),
            character_id=char_id,
            action_type=FeedbackActionType(str(demo_fb["action_type"])),
            target_session_id=str(session_id) if session_id else None,
            plan_id=plan1_rec.plan_id,
            target_equipment_mutation=EquipmentMutation(
                equipment_id=target_eq_id,
                expected_equipment_revision_id=target_eq.revision_id,
                append_affixes=(added_affix,),
                tuned_count=new_tuned,
                is_fully_tuned=(new_tuned >= 4),
            ),
            resource_spends=spends,
            notes=str(demo_fb.get("notes", "Synthetic demo feedback")),
            occurred_at="2026-11-29T01:05:00+00:00",
        )
    )

    plans_after_fb = {p.plan_id: p for p in repo.list_decision_plans(char_id)}
    plan1_status_after = plans_after_fb[plan1_rec.plan_id].status.value

    plan2_out, plan2_rec = run_plan_for_character(
        db_path=db_path,
        character_id=char_id,
        rules_dir=rules_dir,
        params_path=example_path,
        now_iso="2026-11-29T01:10:00+00:00",
        allow_synthetic_demo=True,
    )
    assert plan2_rec is not None

    sess_after = repo.get_active_session(char_id)
    return {
        "example": example_name,
        "synthetic": True,
        "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
        "character_id": char_id,
        "plan1": {
            "plan_id": plan1_rec.plan_id,
            "state_version": plan1_out.state_version,
            "recommendation_kind": plan1_out.recommendation_kind.value,
            "primary_equipment_id": (
                plan1_out.primary_action.target_equipment_id if plan1_out.primary_action else None
            ),
            "remaining_effective_budgets": plan1_out.remaining_effective_budgets,
            "free_swap_changes": [asdict(c) for c in plan1_out.free_swap_changes],
            "summary_lines": list(plan1_out.summary_lines),
        },
        "feedback": {
            "feedback_id": receipt.feedback_id,
            "updated_equipment_id": receipt.updated_equipment_id,
            "old_revision_id": target_eq.revision_id,
            "new_revision_id": receipt.new_equipment_revision_id,
            "new_state_version": receipt.new_state_version,
            "invalidated_plan_ids": list(receipt.invalidated_plan_ids),
            "plan1_status_after_feedback": plan1_status_after,
            "session_caps_after": (
                [
                    {
                        "resource_code": c.resource_code,
                        "tier_scope": c.tier_scope,
                        "initial_budget": c.initial_budget,
                        "spent_in_session": c.spent_in_session,
                        "remaining_budget": c.remaining_budget,
                    }
                    for c in sess_after.budget_caps
                ]
                if sess_after is not None
                else []
            ),
        },
        "plan2": {
            "plan_id": plan2_rec.plan_id,
            "state_version": plan2_out.state_version,
            "recommendation_kind": plan2_out.recommendation_kind.value,
            "primary_equipment_id": (
                plan2_out.primary_action.target_equipment_id if plan2_out.primary_action else None
            ),
            "remaining_effective_budgets": plan2_out.remaining_effective_budgets,
            "free_swap_changes": [asdict(c) for c in plan2_out.free_swap_changes],
            "blocked_actions": [
                {
                    "equipment_id": b.target_equipment_id,
                    "action_type": b.action_type,
                    "blocking_reasons": list(b.blocking_reasons),
                }
                for b in plan2_out.blocked_actions
            ],
            "summary_lines": list(plan2_out.summary_lines),
        },
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yanyun-cli",
        description="Yanyun Optimizer Sprint 1.3 本地手动录入与确定性单步规划 CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="从本地 JSON 手录文件原子初始化新角色档案")
    p_init.add_argument("--input", required=True, type=Path)
    p_init.add_argument("--db", required=True, type=Path)
    p_init.add_argument("--json", action="store_true", dest="as_json")

    p_plan = sub.add_parser("plan", help="基于最新状态、有效报价与本轮剩余预算生成单步规划")
    p_plan.add_argument("--db", required=True, type=Path)
    p_plan.add_argument("--character-id", required=True)
    p_plan.add_argument("--rules-dir", type=Path, default=DEFAULT_RULES_DIR)
    p_plan.add_argument("--params", type=Path, default=None)
    p_plan.add_argument(
        "--risk",
        choices=["conservative", "balanced", "aggressive"],
        default="balanced",
    )
    p_plan.add_argument("--horizon-days", type=float, default=0.0)
    p_plan.add_argument("--now", default=None)
    p_plan.add_argument(
        "--synthetic-demo",
        action="store_true",
        dest="synthetic_demo",
        help="显式启用合成演示模式（仅允许加载明确标注 synthetic=true 的合成夹具）",
    )
    p_plan.add_argument("--json", action="store_true", dest="as_json")

    p_fb = sub.add_parser("feedback", help="原子幂等回填游戏内实际操作结果与真实材料消耗")
    p_fb.add_argument("--db", required=True, type=Path)
    p_fb.add_argument("--character-id", required=True)
    p_fb.add_argument("--idempotency-key", required=True)
    p_fb.add_argument("--action-type", required=True)
    p_fb.add_argument("--equipment-id", default=None)
    p_fb.add_argument("--expected-revision", default=None)
    p_fb.add_argument("--add-affix", action="append", default=[])
    p_fb.add_argument("--tuned-count", type=int, default=None)
    p_fb.add_argument("--is-fully-tuned", action="store_true")
    p_fb.add_argument("--spend", action="append", default=[])
    p_fb.add_argument("--consume-fodder", action="append", default=[])
    p_fb.add_argument("--session-id", default=None)
    p_fb.add_argument("--out-of-session", action="store_true")
    p_fb.add_argument("--occurred-at", default=None)
    p_fb.add_argument("--notes", default="")
    p_fb.add_argument("--json", action="store_true", dest="as_json")

    p_quote = sub.add_parser("add-quote", help="为指定装备当前修订录入玩家游戏内单步成本报价")
    p_quote.add_argument("--db", required=True, type=Path)
    p_quote.add_argument("--character-id", required=True)
    p_quote.add_argument("--equipment-id", required=True)
    p_quote.add_argument("--operation", required=True)
    p_quote.add_argument("--slot-index", type=int, default=None)
    p_quote.add_argument("--cost", action="append", required=True)
    p_quote.add_argument("--json", action="store_true", dest="as_json")

    p_status = sub.add_parser("status", help="查看当前角色状态版本、修订、本轮预算与计划状态")
    p_status.add_argument("--db", required=True, type=Path)
    p_status.add_argument("--character-id", required=True)
    p_status.add_argument("--json", action="store_true", dest="as_json")

    p_demo = sub.add_parser("demo-loop", help="运行横刀/会意合成示例端到端单步规划与反馈闭环")
    p_demo.add_argument("--example", choices=["hengdao", "huiyi"], required=True)
    p_demo.add_argument("--db", required=True, type=Path)
    p_demo.add_argument("--rules-dir", type=Path, default=DEFAULT_RULES_DIR)
    p_demo.add_argument("--json", action="store_true", dest="as_json")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        return _dispatch(args)
    except DomainError as exc:
        print(f"ERROR [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "init":
        info = init_workspace_from_json(args.input, args.db)
        if args.as_json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(
                f"已初始化本地档案: character_id={info['character_id']} "
                f"({info['character_name']})"
            )
            print(f"state_version={info['state_version']} | session_id={info['session_id']}")
            print(f"装备修订: {info['equipment_revisions']}")
        return 0

    if args.command == "plan":
        risk = RiskProfile(args.risk.upper())
        out, rec = run_plan_for_character(
            db_path=args.db,
            character_id=args.character_id,
            rules_dir=args.rules_dir,
            params_path=args.params,
            risk_profile=risk,
            horizon_days=args.horizon_days,
            now_iso=args.now,
            allow_synthetic_demo=bool(args.synthetic_demo),
        )
        if args.as_json:
            payload = {
                "plan_id": rec.plan_id if rec else None,
                "character_id": out.character_id,
                "state_version": out.state_version,
                "session_id": out.session_id,
                "recommendation_kind": out.recommendation_kind.value,
                "baseline_weighted_score": out.baseline_weighted_score,
                "primary_action": asdict(out.primary_action) if out.primary_action else None,
                "blocked_actions": [asdict(b) for b in out.blocked_actions],
                "free_swap_read_only": True,
                "free_swap_delta": out.free_swap_delta,
                "free_swap_optimality_guarantee": (
                    out.free_loadout_optimization.optimality_guarantee.value
                    if out.free_loadout_optimization is not None
                    else None
                ),
                "free_swap_changes": [asdict(c) for c in out.free_swap_changes],
                "remaining_effective_budgets": out.remaining_effective_budgets,
                "resource_budget_breakdown": out.resource_budget_breakdown,
                "hold_comparison": out.hold_comparison,
                "pending_verification_reasons": list(out.pending_verification_reasons),
                "summary_lines": list(out.summary_lines),
                "is_synthetic_model": out.is_synthetic_model,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(_format_plan_text(out, rec))
        return 0

    if args.command == "feedback":
        repo = SqliteCharacterRepository(args.db)
        mut: EquipmentMutation | None = None
        enforce_rev: str | None = args.expected_revision
        if args.equipment_id is not None:
            eq = repo.get_equipment(args.equipment_id)
            if eq is None:
                print(f"ERROR: equipment '{args.equipment_id}' not found.", file=sys.stderr)
                return 1
            if enforce_rev is None:
                enforce_rev = eq.revision_id
            # Build stable user-submitted affix delta purely from CLI args (never from eq.affixes!)
            parsed_affixes = tuple(_parse_affix_arg(raw_af, 0) for raw_af in args.add_affix)
            mut = EquipmentMutation(
                equipment_id=args.equipment_id,
                expected_equipment_revision_id=args.expected_revision,
                append_affixes=parsed_affixes,
                tuned_count=args.tuned_count,
                is_fully_tuned=True if args.is_fully_tuned else None,
            )
        spends = tuple(_parse_spend_arg(s) for s in args.spend)
        consumed_fodders = tuple(_parse_consume_fodder_arg(fid) for fid in args.consume_fodder)
        attr_mode = (
            SessionAttributionMode.OUT_OF_SESSION_BACKFILL
            if args.out_of_session
            else SessionAttributionMode.EXPLICIT_SESSION
        )
        receipt = repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key=args.idempotency_key,
                character_id=args.character_id,
                action_type=FeedbackActionType(args.action_type),
                attribution_mode=attr_mode,
                target_session_id=args.session_id,
                target_equipment_mutation=mut,
                consumed_equipments=consumed_fodders,
                resource_spends=spends,
                notes=args.notes,
                occurred_at=args.occurred_at or utc_now_iso(),
            ),
            enforce_expected_revision_id=enforce_rev,
        )
        if args.as_json:
            print(json.dumps(asdict(receipt), ensure_ascii=False, indent=2))
        else:
            print(
                f"反馈已提交: feedback_id={receipt.feedback_id} | replayed={receipt.replayed} | "
                f"new_state_version={receipt.new_state_version}"
            )
            print(f"装备新修订: {receipt.new_equipment_revision_id}")
            print(f"已失效旧计划(STALE): {list(receipt.invalidated_plan_ids)}")
        return 0

    if args.command == "add-quote":
        repo = SqliteCharacterRepository(args.db)
        char = repo.get_character(args.character_id)
        eq = repo.get_equipment(args.equipment_id)
        if char is None or eq is None:
            print("ERROR: character or equipment not found.", file=sys.stderr)
            return 1
        costs = dict(_parse_cost_arg(c) for c in args.cost)
        quote = repo.save_cost_quote(
            ActionCostQuote(
                quote_id=new_uuid7(),
                character_id=char.character_id,
                source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
                equipment_id=eq.equipment_id,
                applicable_equipment_revision_id=eq.revision_id,
                server=char.server,
                game_version=char.game_version,
                current_tier=eq.current_tier,
                rarity=eq.rarity,
                slot_type=eq.slot_type,
                target_slot_index=args.slot_index,
                operation_type=FeedbackActionType(args.operation),
                costs=costs,
            )
        )
        if args.as_json:
            print(json.dumps(asdict(quote), ensure_ascii=False, indent=2))
        else:
            print(
                f"已录入玩家单步报价: quote_id={quote.quote_id} | "
                f"equipment={eq.equipment_id}@{eq.revision_id} | costs={costs}"
            )
        return 0

    if args.command == "status":
        repo = SqliteCharacterRepository(args.db)
        char = repo.get_character(args.character_id)
        if char is None:
            print(f"ERROR: character '{args.character_id}' not found.", file=sys.stderr)
            return 1
        sess = repo.get_active_session(args.character_id)
        payload = {
            "character": asdict(char),
            "equipments": [
                {
                    "equipment_id": e.equipment_id,
                    "name": e.name,
                    "revision_id": e.revision_id,
                    "tuned_count": e.tuned_count,
                    "lifecycle_status": e.lifecycle_status.value,
                    "graduated_for_paths": list(e.graduated_for_paths),
                }
                for e in repo.list_equipments(args.character_id)
            ],
            "balances": [asdict(b) for b in repo.list_resource_balances(args.character_id)],
            "active_session": (
                {
                    "session_id": sess.session_id,
                    "caps": [
                        {
                            "resource_code": c.resource_code,
                            "tier_scope": c.tier_scope,
                            "initial_budget": c.initial_budget,
                            "spent_in_session": c.spent_in_session,
                            "remaining_budget": c.remaining_budget,
                        }
                        for c in sess.budget_caps
                    ],
                }
                if sess is not None
                else None
            ),
            "plans": [
                {
                    "plan_id": p.plan_id,
                    "state_version": p.state_version,
                    "status": p.status.value,
                    "summary": p.summary,
                }
                for p in repo.list_decision_plans(args.character_id)
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "demo-loop":
        result = run_demo_loop(args.example, args.db, rules_dir=args.rules_dir)
        if args.as_json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(
                f"=== [SYNTHETIC DEMO: {args.example}] 真实样本状态: PENDING_REAL_DATA_CAPTURE ==="
            )
            print(
                f"[Plan P1] id={result['plan1']['plan_id']} ver={result['plan1']['state_version']} "
                f"kind={result['plan1']['recommendation_kind']} "
                f"target={result['plan1']['primary_equipment_id']} "
                f"budget={result['plan1']['remaining_effective_budgets']}"
            )
            for line in result["plan1"]["summary_lines"]:
                print(f"  {line}")
            fb = result["feedback"]
            print(
                f"\n[Feedback] id={fb['feedback_id']} rev={fb['old_revision_id']} -> "
                f"{fb['new_revision_id']} | new_ver={fb['new_state_version']} | "
                f"P1状态={fb['plan1_status_after_feedback']} | session={fb['session_caps_after']}"
            )
            print(
                f"\n[Plan P2] id={result['plan2']['plan_id']} "
                f"ver={result['plan2']['state_version']} "
                f"kind={result['plan2']['recommendation_kind']} "
                f"target={result['plan2']['primary_equipment_id']} "
                f"budget={result['plan2']['remaining_effective_budgets']}"
            )
            for line in result["plan2"]["summary_lines"]:
                print(f"  {line}")
        return 0

    return 1

"""Pure stdlib full state-transition single-step resource planner (AC-017~023, AC-047~053)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from statistics import median
from typing import Any

from yanyun_optimizer.calculator.models import FIVE_STAT_IDS, SnapshotEvaluation
from yanyun_optimizer.calculator.snapshot import evaluate_loadout_snapshot
from yanyun_optimizer.domain.enums import (
    SET_BEARING_SLOT_TYPES,
    SLOT_TYPE_BY_LOADOUT_KEY,
    AffixPositionKind,
    FeedbackActionType,
    LifecycleStatus,
    LoadoutSlotKey,
    Rarity,
    SlotType,
    TransmuteStatus,
)
from yanyun_optimizer.domain.models import (
    BaseStatSnapshot,
    CultivationSession,
    Equipment,
    EquipmentAffix,
    Loadout,
    LoadoutSlot,
    ResourceBalance,
    SessionBudgetCap,
)
from yanyun_optimizer.domain.policies import (
    effective_available_resource,
    is_eligible_material_candidate,
)
from yanyun_optimizer.optimizer.search import (
    LoadoutSearchRequest,
    LoadoutSearchResult,
    optimize_loadout,
)
from yanyun_optimizer.planner.gating import (
    PROBABILITY_DISCLAIMER_ZH,
    assess_transmutation,
    resolve_action_cost_quote,
)
from yanyun_optimizer.planner.models import (
    DEFAULT_HOLD_ROI_THRESHOLDS,
    SCARCE_IRREVERSIBLE_RESOURCES,
    CandidateActionEvaluation,
    DecisionPlanOutput,
    OutcomeScenario,
    PlanningState,
    RecommendationKind,
    RiskProfile,
    StopLossProofScope,
    StopLossVerdict,
)
from yanyun_optimizer.planner.stop_loss import (
    evaluate_transmute_correction_stop_loss,
    evaluate_tuning_stop_loss,
)

PERCENT_UNIT_STATS: frozenset[str] = frozenset(
    {
        "precision_rate",
        "white_precision",
        "crit_rate",
        "white_crit",
        "affinity_rate",
        "white_affinity",
        "direct_crit_rate",
        "direct_affinity_rate",
        "crit_dmg_bonus",
        "affinity_dmg_bonus",
        "all_martial_dmg",
        "weapon_dmg",
        "boss_dmg",
        "all_mystic_dmg_bonus",
        "general_dmg",
        "dingyin_skill_mult",
    }
)


def _max_tuned_slots(equipment: Equipment) -> int:
    if equipment.rarity == Rarity.GOLD:
        return 4
    if equipment.rarity == Rarity.PURPLE:
        return 3
    return 2


def _affix_unit(stat_id: str) -> str:
    return "ratio" if stat_id in PERCENT_UNIT_STATS else "flat"


def _resolve_effective_budgets(
    balances: Sequence[ResourceBalance],
    active_session: CultivationSession | None,
) -> dict[str, int]:
    """Compute effective available budget per resource key (code@tier) using Sprint 1.2 contract."""
    bal_map = {(b.resource_code, b.tier_scope): b for b in balances}
    all_keys = set(bal_map.keys())
    if active_session is not None:
        for cap in active_session.budget_caps:
            all_keys.add((cap.resource_code, cap.tier_scope))

    effective: dict[str, int] = {}
    for code, tier in sorted(all_keys):
        bal = bal_map.get((code, tier))
        budget_cap = active_session.get_cap(code, tier) if active_session is not None else None
        if bal is None:
            effective[f"{code}@{tier}"] = 0
        else:
            effective[f"{code}@{tier}"] = effective_available_resource(bal, budget_cap)
    return effective


def _check_action_affordability(
    costs: Mapping[str, int],
    *,
    tier_scope: str,
    balances: Sequence[ResourceBalance],
    active_session: CultivationSession | None,
    eligible_material_ids: Sequence[str],
    target_equipment_id: str,
) -> tuple[bool, tuple[str, ...]]:
    """Enforce stock, safety_floor, active session remaining_budget, and fodder exclusivity."""
    bal_map = {(b.resource_code, b.tier_scope): b for b in balances}
    blocking: list[str] = []

    for code, required in sorted(costs.items()):
        if required <= 0:
            continue
        if code == "fodder_equipment":
            available_fodder = [eid for eid in eligible_material_ids if eid != target_equipment_id]
            if len(available_fodder) < required:
                blocking.append("BLOCKED_INSUFFICIENT_ELIGIBLE_FODDER")
            continue

        # Look up tier-specific first, then 'ALL'
        key_scope = tier_scope
        bal = bal_map.get((code, tier_scope))
        if bal is None and (code, "ALL") in bal_map:
            bal = bal_map[(code, "ALL")]
            key_scope = "ALL"

        cap: SessionBudgetCap | None = None
        if active_session is not None:
            cap = active_session.get_cap(code, key_scope) or active_session.get_cap(code, "ALL")

        if cap is not None and cap.remaining_budget < required:
            blocking.append(f"BLOCKED_SESSION_BUDGET_EXHAUSTED:{code}")
            continue

        stock_avail = max(0, bal.quantity - bal.safety_floor) if bal is not None else 0
        if stock_avail < required:
            blocking.append(f"BLOCKED_SAFETY_FLOOR_OR_STOCK:{code}")
            continue

        if bal is not None and effective_available_resource(bal, cap) < required:
            blocking.append(f"BLOCKED_BUDGET_CONSTRAINT:{code}")

    return len(blocking) == 0, tuple(blocking)


def _snapshot_for_loadout(state: PlanningState, loadout: Loadout) -> BaseStatSnapshot | None:
    if loadout.loadout_id in state.base_snapshots_by_loadout:
        return state.base_snapshots_by_loadout[loadout.loadout_id]
    return state.base_snapshot


def _best_loadout_score_with_candidate(
    loadout: Loadout,
    equipments_by_id: Mapping[str, Equipment],
    candidate_eq: Equipment,
    *,
    state: PlanningState,
    bound_loadout: Loadout,
) -> float | None:
    """Evaluate complete loadout score after considering equipping `candidate_eq` in its slot.

    Allows free switching across `candidate_eq.unlocked_set_ids` and keeps current item if better.
    """
    base_snap = _snapshot_for_loadout(state, loadout)
    base_eval = evaluate_loadout_snapshot(
        loadout,
        equipments_by_id,
        rule_pack=state.rule_pack,
        base_snapshot=base_snap,
        bound_loadout=bound_loadout,
        combat_params=state.combat_params,
    )
    if base_eval.score is None:
        return None
    best_score = base_eval.score

    # Find legal slot keys for candidate_eq in this loadout
    main_w, sub_w = state.rule_pack.get_weapon_pair_for_loadout(loadout)
    matching_keys: list[LoadoutSlotKey] = []
    for sk, stype in SLOT_TYPE_BY_LOADOUT_KEY.items():
        if stype != candidate_eq.slot_type:
            continue
        if sk == LoadoutSlotKey.MAIN_WEAPON and candidate_eq.weapon_subtype != main_w:
            continue
        if sk == LoadoutSlotKey.SUB_WEAPON and candidate_eq.weapon_subtype != sub_w:
            continue
        matching_keys.append(sk)

    pinned = set(loadout.pinned_slots)
    existing_by_key = {s.slot_key: s for s in loadout.slots}
    eq_map_new = dict(equipments_by_id)
    eq_map_new[candidate_eq.equipment_id] = candidate_eq

    for sk in matching_keys:
        if sk in pinned and (
            sk not in existing_by_key
            or existing_by_key[sk].equipment_id != candidate_eq.equipment_id
        ):
            continue
        # Ensure anti-reuse if candidate_eq is already in a different slot of the same loadout
        other_eq_ids = {
            s.equipment_id for s in loadout.slots if s.slot_key != sk
        }
        if candidate_eq.equipment_id in other_eq_ids:
            continue

        set_choices: tuple[str | None, ...] = (
            candidate_eq.unlocked_set_ids
            if candidate_eq.slot_type in SET_BEARING_SLOT_TYPES and candidate_eq.unlocked_set_ids
            else (None,)
        )
        for sel_set in set_choices:
            new_slots = [s for s in loadout.slots if s.slot_key != sk]
            new_slots.append(
                LoadoutSlot(
                    loadout_id=loadout.loadout_id,
                    slot_key=sk,
                    equipment_id=candidate_eq.equipment_id,
                    selected_set_id=sel_set,
                )
            )
            trial_ld = replace(loadout, slots=tuple(new_slots))
            ev = evaluate_loadout_snapshot(
                trial_ld,
                eq_map_new,
                rule_pack=state.rule_pack,
                base_snapshot=base_snap,
                bound_loadout=bound_loadout,
                combat_params=state.combat_params,
            )
            if ev.score is not None and ev.score > best_score:
                best_score = ev.score

    return best_score


def _weighted_multi_loadout_score(
    target_loadouts: Sequence[Loadout],
    equipments_by_id: Mapping[str, Equipment],
    candidate_eq: Equipment,
    *,
    state: PlanningState,
    bound_loadouts_by_id: Mapping[str, Loadout],
) -> tuple[float | None, int]:
    """Compute multi-loadout weighted score and count of loadouts strictly improved."""
    total_weighted = 0.0
    improved_count = 0
    for ld in target_loadouts:
        bound_ld = bound_loadouts_by_id[ld.loadout_id]
        base_ev = evaluate_loadout_snapshot(
            ld,
            equipments_by_id,
            rule_pack=state.rule_pack,
            base_snapshot=_snapshot_for_loadout(state, ld),
            bound_loadout=bound_ld,
            combat_params=state.combat_params,
        )
        new_score = _best_loadout_score_with_candidate(
            ld,
            equipments_by_id,
            candidate_eq,
            state=state,
            bound_loadout=bound_ld,
        )
        if base_ev.score is None or new_score is None:
            return None, 0
        total_weighted += ld.priority_weight * new_score
        if new_score > base_ev.score + 1e-6:
            improved_count += 1
    return total_weighted, improved_count


def _reference_roll_value(
    stat_id: str,
    *,
    equipment: Equipment,
    state: PlanningState,
) -> float | None:
    if stat_id in state.reference_roll_values:
        return float(state.reference_roll_values[stat_id])
    if state.combat_params.affix_hard_caps and stat_id in state.combat_params.affix_hard_caps:
        cap = float(state.combat_params.affix_hard_caps[stat_id])
        if equipment.is_chengyin and state.combat_params.chengyin_cap_factor is not None:
            cap *= state.combat_params.chengyin_cap_factor
        return cap * 0.85
    return None


def _normalized_cost_and_scarce(
    costs: Mapping[str, int],
    resource_weights: Mapping[str, float],
) -> tuple[float, int]:
    norm = 0.0
    scarce = 0
    for code, amt in costs.items():
        if amt <= 0:
            continue
        weight = float(resource_weights.get(code, 1.0))
        norm += weight * float(amt)
        if code in SCARCE_IRREVERSIBLE_RESOURCES:
            scarce += int(amt)
    return max(norm, 1e-6) if costs else 0.0, scarce


def _representative_delta(deltas: Sequence[float], risk_profile: RiskProfile) -> float:
    if not deltas:
        return 0.0
    ordered = sorted(deltas)
    if risk_profile == RiskProfile.CONSERVATIVE:
        return ordered[0]
    if risk_profile == RiskProfile.AGGRESSIVE:
        return ordered[-1]
    return float(median(ordered))


def _action_sort_key(action: CandidateActionEvaluation) -> tuple[Any, ...]:
    """Exact 5-step deterministic tie-breaker from calculation-and-optimization.md §3.3.3."""
    is_paid = 0 if action.normalized_cost <= 1e-9 else 1
    return (
        -round(action.roi_score, 6),
        is_paid,
        action.scarce_stone_cost,
        -action.affected_loadout_count,
        -round(action.worst_delta, 6),
        action.action_type,
        action.target_equipment_id,
        action.target_slot_index if action.target_slot_index is not None else -1,
    )


def _select_target_loadouts(state: PlanningState) -> tuple[Loadout, ...]:
    loadouts_by_id = {ld.loadout_id: ld for ld in state.loadouts}
    if state.target_loadout_ids:
        return tuple(
            loadouts_by_id[lid] for lid in state.target_loadout_ids if lid in loadouts_by_id
        )
    if (
        state.character.active_loadout_id is not None
        and state.character.active_loadout_id in loadouts_by_id
    ):
        return (loadouts_by_id[state.character.active_loadout_id],)
    return tuple(state.loadouts[:1])


def _benchmark_equipment_for_slot(
    equipment: Equipment,
    target_loadout: Loadout,
    equipments_by_id: Mapping[str, Equipment],
) -> tuple[str, Equipment | None]:
    """Identify slot benchmark prioritizing persisted graduated piece, then active worn piece."""
    for eq in sorted(equipments_by_id.values(), key=lambda item: item.equipment_id):
        if (
            eq.lifecycle_status == LifecycleStatus.IN_INVENTORY
            and eq.slot_type == equipment.slot_type
            and (
                equipment.slot_type != SlotType.WEAPON
                or eq.weapon_subtype == equipment.weapon_subtype
            )
            and target_loadout.path_id in eq.graduated_for_paths
        ):
            return f"已毕业基准件:{eq.name}({eq.equipment_id})", eq
    for slot in target_loadout.slots:
        if SLOT_TYPE_BY_LOADOUT_KEY[slot.slot_key] == equipment.slot_type:
            worn_eq = equipments_by_id.get(slot.equipment_id)
            if worn_eq is not None:
                return f"当前穿戴件:{worn_eq.name}({worn_eq.equipment_id})", worn_eq
    return "当前配装基准", None


def _build_conditional_branches(
    action_label: str,
    scenarios: Sequence[OutcomeScenario],
    *,
    alternative_label: str,
) -> tuple[str, ...]:
    positives = [s for s in scenarios if s.delta_score > 1e-6]
    non_positives = [s for s in scenarios if s.delta_score <= 1e-6]
    branches: list[str] = []
    if positives:
        pos_names = "、".join(s.rolled_stat_id for s in positives[:4])
        best_p = max(positives, key=lambda s: s.delta_score)
        branches.append(
            f"【继续/达标分支】若实际出 {pos_names}（最高 {best_p.delta_score:+.2f}）："
            "录入实际结果后将在完整新状态与剩余预算上重算下一步，禁止提前锁定第 2 步消耗。"
        )
    if non_positives:
        neg_names = "、".join(s.rolled_stat_id for s in non_positives[:4])
        branches.append(
            f"【止损/转向分支】若实际歪出 {neg_names}（收益 <= 0）："
            f"录入结果后复核止损判定，建议暂停继续投入本件并转向 {alternative_label}。"
        )
    if not branches:
        branches.append(f"执行 {action_label} 后请录入实际词条结果以在最新完整状态上重算。")
    return tuple(branches)


def generate_single_step_plan(state: PlanningState) -> DecisionPlanOutput:
    """Run full state-transition deterministic single-step planning (Sprint 1.3 core).

    - Reuses Sprint 1.2 material protection, stock/safety_floor, active session remaining budget,
      and entity/revision-bound cost quotes.
    - Evaluates EVERY random outcome on the COMPLETE new loadout state (prevents duplicate
      gap-closing investments such as AC-017).
    - Commits ONLY 1 random step with conditional branches and HOLD comparison.
    - Always preserves free loadout optimization, stat diffs, and material protection even when
      paid actions are blocked by missing cost, baseline, cooldown, or transmutation history.
    """
    equipments_by_id = {eq.equipment_id: eq for eq in state.equipments}
    target_loadouts = _select_target_loadouts(state)
    bound_loadouts_by_id = {ld.loadout_id: ld for ld in state.loadouts}

    # 1. Material eligibility (unified 8-rule contract from Sprint 1.2)
    refs_by_eq: dict[str, list[str]] = {}
    for ld in state.loadouts:
        for slot in ld.slots:
            refs_by_eq.setdefault(slot.equipment_id, []).append(ld.loadout_id)

    eligible_materials = tuple(
        eq.equipment_id
        for eq in sorted(state.equipments, key=lambda item: item.equipment_id)
        if is_eligible_material_candidate(eq, refs_by_eq.get(eq.equipment_id, ()))
    )

    # 2. Joint remaining effective budgets
    remaining_budgets = _resolve_effective_budgets(state.resource_balances, state.active_session)

    # 3. Baseline snapshot evaluation across all target loadouts
    baseline_evals: dict[str, SnapshotEvaluation] = {}
    pending_reasons: list[str] = []
    baseline_weighted: float | None = 0.0
    for ld in target_loadouts:
        ev = evaluate_loadout_snapshot(
            ld,
            equipments_by_id,
            rule_pack=state.rule_pack,
            base_snapshot=_snapshot_for_loadout(state, ld),
            bound_loadout=ld,
            combat_params=state.combat_params,
        )
        baseline_evals[ld.loadout_id] = ev
        pending_reasons.extend(ev.pending_verification_reasons)
        if ev.score is None:
            baseline_weighted = None
        elif baseline_weighted is not None:
            baseline_weighted += ld.priority_weight * ev.score

    # 4. Zero-cost free loadout & unlocked-set optimization on primary target loadout
    free_opt: LoadoutSearchResult | None = None
    free_swap_delta: float | None = None
    if target_loadouts:
        primary_ld = target_loadouts[0]
        primary_base_ev = baseline_evals[primary_ld.loadout_id]
        free_opt = optimize_loadout(
            LoadoutSearchRequest(
                base_loadout=primary_ld,
                equipments=state.equipments,
                rule_pack=state.rule_pack,
                base_snapshot=_snapshot_for_loadout(state, primary_ld),
                bound_loadout=primary_ld,
                combat_params=state.combat_params,
                exact_combination_limit=state.exact_combination_limit,
                beam_width=state.beam_width,
            )
        )
        if (
            primary_base_ev.score is not None
            and free_opt.evaluation.score is not None
        ):
            free_swap_delta = free_opt.evaluation.score - primary_base_ev.score

    # 5. Enumerate & gate candidate single-step paid actions
    target_path_ids = tuple(ld.path_id for ld in target_loadouts)
    candidate_ids = (
        set(state.candidate_equipment_ids)
        if state.candidate_equipment_ids is not None
        else {
            eq.equipment_id
            for eq in state.equipments
            if eq.lifecycle_status == LifecycleStatus.IN_INVENTORY
            and eq.slot_type not in {SlotType.BOW, SlotType.THUMB_RING}
            and not (
                target_path_ids
                and all(pid in eq.graduated_for_paths for pid in target_path_ids)
            )
        }
    )
    candidate_equipments = [
        eq
        for eq in sorted(state.equipments, key=lambda item: item.equipment_id)
        if eq.equipment_id in candidate_ids and eq.lifecycle_status == LifecycleStatus.IN_INVENTORY
    ]

    eligible_actions: list[CandidateActionEvaluation] = []
    blocked_actions: list[CandidateActionEvaluation] = []
    stop_loss_verdicts: list[StopLossVerdict] = []

    primary_ld_ref = target_loadouts[0] if target_loadouts else None
    default_lib_id = state.transmute_library_id
    if default_lib_id is None and primary_ld_ref is not None:
        tendency = state.rule_pack.get_transmute_tendency(primary_ld_ref)
        default_lib_id = f"{tendency}_6"

    for eq in candidate_equipments:
        max_tuned = _max_tuned_slots(eq)
        tier_scope = str(eq.current_tier)

        # ---- A. TUNE_NEXT_SLOT if not yet fully tuned ----
        if not eq.is_fully_tuned and eq.tuned_count < max_tuned:
            next_slot = eq.tuned_count + 1
            act_id = f"TUNE:{eq.equipment_id}:slot{next_slot}"
            blocking: list[str] = []
            prompts: list[str] = []

            # Baseline sufficiency gate (AC-048)
            if baseline_weighted is None:
                blocking.append("BLOCKED_MISSING_BASELINE_PANEL")
                prompts.append(
                    "当前处于 DELTA_ONLY（缺少角色基准面板），已暂停依赖三率上限的付费调律；"
                    "请补录完整面板或「角色详情」局部实测基准。"
                )

            # Single-step cost quote gate (AC-047, AC-053)
            q_res = resolve_action_cost_quote(
                state.cost_quotes,
                eq,
                server=state.character.server,
                game_version=state.character.game_version,
                operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_slot_index=next_slot,
            )
            if not q_res.ok and q_res.blocking_code is not None:
                blocking.append(q_res.blocking_code)
                if q_res.verification_prompt:
                    prompts.append(q_res.verification_prompt)

            costs = dict(q_res.quote.costs) if q_res.quote is not None else {}
            if q_res.ok:
                afford_ok, afford_blocks = _check_action_affordability(
                    costs,
                    tier_scope=tier_scope,
                    balances=state.resource_balances,
                    active_session=state.active_session,
                    eligible_material_ids=eligible_materials,
                    target_equipment_id=eq.equipment_id,
                )
                if not afford_ok:
                    blocking.extend(afford_blocks)
                    prompts.append("当前库存安全保留线或本轮剩余预算不足，已停止推荐消耗该材料。")

            # Candidate tune stat pool for this slot (excluding already-tuned stats per RULE-008)
            existing_tuned = {
                a.stat_id for a in eq.affixes if a.position_kind == AffixPositionKind.TUNED
            }
            raw_pool = state.candidate_tune_pools.get(
                eq.slot_type.value,
                state.candidate_tune_pools.get("default", ()),
            )
            legal_pool = tuple(s for s in raw_pool if s not in existing_tuned)

            # AC-040: If pool is purely five-stat driven and RULE-016 five_stat_coeffs is None
            if (
                legal_pool
                and state.combat_params.five_stat_coeffs is None
                and all(s in FIVE_STAT_IDS for s in legal_pool)
            ):
                blocking.append("BLOCKED_MISSING_FIVE_STAT_COEFFICIENTS_RULE_016")
                prompts.append(
                    "国服 115 阶五维换算系数为 UNKNOWN（RULE-016），"
                    "暂停仅由五维差异驱动的付费建议。"
                )

            if not legal_pool and not blocking:
                blocking.append("BLOCKED_MISSING_TUNE_CANDIDATE_POOL")
                prompts.append("缺少该部位合法调律词条候选池定义。")

            # Compute scoped stop-loss verdict when baseline & pool available
            sl_verdict: StopLossVerdict | None = None
            if baseline_weighted is not None and primary_ld_ref is not None and legal_pool:
                bm_label, bm_eq = _benchmark_equipment_for_slot(
                    eq, primary_ld_ref, equipments_by_id
                )

                def _score_eq_for_sl(trial_eq: Equipment) -> float:
                    val, _ = _weighted_multi_loadout_score(
                        target_loadouts,
                        equipments_by_id,
                        trial_eq,
                        state=state,
                        bound_loadouts_by_id=bound_loadouts_by_id,
                    )
                    return val if val is not None else 0.0

                sl_baseline = baseline_weighted
                if bm_eq is not None and primary_ld_ref.path_id in bm_eq.graduated_for_paths:
                    sl_baseline = max(sl_baseline, _score_eq_for_sl(bm_eq))

                scope = StopLossProofScope(
                    budget_scope=dict(remaining_budgets),
                    time_or_cooldown_horizon_days=state.horizon_days,
                    allowed_actions=("TUNE_NEXT_SLOT",),
                    target_loadout_ids=tuple(ld.loadout_id for ld in target_loadouts),
                    comparison_baseline_label=bm_label,
                    covered_scope=f"remaining_{max_tuned - eq.tuned_count}_tune_slots_only",
                )

                sl_verdict = evaluate_tuning_stop_loss(
                    eq,
                    candidate_stat_pool=legal_pool,
                    baseline_score=sl_baseline,
                    score_equipment_fn=_score_eq_for_sl,
                    proof_scope=scope,
                    combat_params=state.combat_params,
                    search_exact_coverage=True,
                )
                stop_loss_verdicts.append(sl_verdict)

            if blocking:
                blocked_actions.append(
                    CandidateActionEvaluation(
                        action_id=act_id,
                        action_type=FeedbackActionType.TUNE_NEXT_SLOT.value,
                        target_equipment_id=eq.equipment_id,
                        target_equipment_name=eq.name,
                        target_equipment_revision_id=eq.revision_id,
                        target_slot_index=next_slot,
                        eligible=False,
                        blocking_reasons=tuple(dict.fromkeys(blocking)),
                        verification_prompts=tuple(dict.fromkeys(prompts)),
                        cost_quote_id=q_res.quote.quote_id if q_res.quote else None,
                        cost_source=q_res.quote.source.value if q_res.quote else None,
                        costs=costs,
                        stop_loss_verdict=sl_verdict,
                    )
                )
            else:
                assert baseline_weighted is not None
                scenarios: list[OutcomeScenario] = []
                max_affected_loadouts = 0
                for stat_id in legal_pool:
                    roll_val = _reference_roll_value(stat_id, equipment=eq, state=state)
                    if roll_val is None:
                        continue
                    trial_affixes = (
                        *eq.affixes,
                        EquipmentAffix(
                            position_kind=AffixPositionKind.TUNED,
                            slot_index=next_slot,
                            stat_id=stat_id,
                            value=roll_val,
                            unit=_affix_unit(stat_id),
                        ),
                    )
                    trial_eq = replace(
                        eq,
                        affixes=trial_affixes,
                        tuned_count=next_slot,
                        is_fully_tuned=(next_slot >= max_tuned),
                    )
                    new_w_score, affected = _weighted_multi_loadout_score(
                        target_loadouts,
                        equipments_by_id,
                        trial_eq,
                        state=state,
                        bound_loadouts_by_id=bound_loadouts_by_id,
                    )
                    if new_w_score is None:
                        continue
                    delta = new_w_score - baseline_weighted
                    max_affected_loadouts = max(max_affected_loadouts, affected)
                    branch = (
                        "出此词条有正提升：录回实际数值后在新状态与剩余预算上重算下一步"
                        if delta > 1e-6
                        else "出此词条无提升（或已达上限溢出）：录入后建议止损或转投其他候选件"
                    )
                    scenarios.append(
                        OutcomeScenario(
                            label=f"第{next_slot}槽出 {stat_id} ({roll_val:g})",
                            rolled_stat_id=stat_id,
                            rolled_value=roll_val,
                            new_weighted_score=new_w_score,
                            delta_score=delta,
                            next_step_branch=branch,
                        )
                    )

                if not scenarios:
                    blocked_actions.append(
                        CandidateActionEvaluation(
                            action_id=act_id,
                            action_type=FeedbackActionType.TUNE_NEXT_SLOT.value,
                            target_equipment_id=eq.equipment_id,
                            target_equipment_name=eq.name,
                            target_equipment_revision_id=eq.revision_id,
                            target_slot_index=next_slot,
                            eligible=False,
                            blocking_reasons=("BLOCKED_MISSING_REFERENCE_ROLL_VALUES",),
                            verification_prompts=(
                                "缺少词条参考数值范围（RULE-006 待实测），无法展开情景。",
                            ),
                            stop_loss_verdict=sl_verdict,
                        )
                    )
                else:
                    deltas = [s.delta_score for s in scenarios]
                    rep_delta = _representative_delta(deltas, state.risk_profile)
                    norm_cost, scarce = _normalized_cost_and_scarce(costs, state.resource_weights)
                    roi = rep_delta / norm_cost if norm_cost > 0 else rep_delta
                    pos_cnt = sum(1 for d in deltas if d > 1e-6)
                    eligible_actions.append(
                        CandidateActionEvaluation(
                            action_id=act_id,
                            action_type=FeedbackActionType.TUNE_NEXT_SLOT.value,
                            target_equipment_id=eq.equipment_id,
                            target_equipment_name=eq.name,
                            target_equipment_revision_id=eq.revision_id,
                            target_slot_index=next_slot,
                            eligible=True,
                            blocking_reasons=(),
                            verification_prompts=(),
                            cost_quote_id=q_res.quote.quote_id if q_res.quote else None,
                            cost_source=q_res.quote.source.value if q_res.quote else None,
                            costs=costs,
                            normalized_cost=norm_cost,
                            scarce_stone_cost=scarce,
                            representative_delta=rep_delta,
                            worst_delta=min(deltas),
                            median_delta=float(median(deltas)),
                            high_delta=max(deltas),
                            roi_score=roi,
                            positive_outcome_count=pos_cnt,
                            total_legal_outcome_count=len(scenarios),
                            affected_loadout_count=max_affected_loadouts,
                            scenarios=tuple(scenarios),
                            conditional_branches=_build_conditional_branches(
                                f"{eq.name} 第{next_slot}槽调律",
                                scenarios,
                                alternative_label="其他候选装备或保留资源 HOLD",
                            ),
                            stop_loss_verdict=sl_verdict,
                            probability_disclaimer=PROBABILITY_DISCLAIMER_ZH,
                        )
                    )

        # ---- B. Transmutation actions (when fully tuned or chengyin / already transmuted) ----
        if eq.is_fully_tuned or eq.transmute_status == TransmuteStatus.TRANSMUTED:
            tr_slot: int | None
            if eq.is_chengyin:
                tr_op = FeedbackActionType.POST_CHENGYIN_TRANSMUTE
                tr_slot = eq.transmuted_slot_index or 4
            elif eq.transmute_status == TransmuteStatus.TRANSMUTED:
                tr_op = FeedbackActionType.TRANSMUTE_CORRECTION
                tr_slot = eq.transmuted_slot_index
            else:
                tr_op = FeedbackActionType.FIRST_TRANSMUTE
                tr_slot = 4

            lib_id = (
                eq.in_game_preview_pool.library_id
                if eq.in_game_preview_pool is not None
                else (default_lib_id or "crit_6")
            )
            tr_assessment = assess_transmutation(
                eq,
                operation_type=tr_op,
                library_id=lib_id,
                target_slot_index=tr_slot,
                rule_pack=state.rule_pack,
                combat_params=state.combat_params,
                now_iso=state.now_iso,
            )
            act_id = f"{tr_op.value}:{eq.equipment_id}:slot{tr_slot}"
            blocking = list(tr_assessment.blocking_reasons)
            prompts = list(tr_assessment.verification_prompts)

            if baseline_weighted is None:
                blocking.append("BLOCKED_MISSING_BASELINE_PANEL")
                prompts.append("缺少角色基准面板，暂停依赖三率上限的转律付费推荐。")

            q_res = resolve_action_cost_quote(
                state.cost_quotes,
                eq,
                server=state.character.server,
                game_version=state.character.game_version,
                operation_type=tr_op,
                target_slot_index=tr_slot,
            )
            if not q_res.ok and q_res.blocking_code is not None:
                blocking.append(q_res.blocking_code)
                if q_res.verification_prompt:
                    prompts.append(q_res.verification_prompt)

            costs = dict(q_res.quote.costs) if q_res.quote is not None else {}
            if q_res.ok:
                afford_ok, afford_blocks = _check_action_affordability(
                    costs,
                    tier_scope=tier_scope,
                    balances=state.resource_balances,
                    active_session=state.active_session,
                    eligible_material_ids=eligible_materials,
                    target_equipment_id=eq.equipment_id,
                )
                if not afford_ok:
                    blocking.extend(afford_blocks)
                    prompts.append("转律石安全保留线或本轮剩余预算不足，已停止推荐转律。")

            if (
                tr_assessment.eligible
                and state.combat_params.five_stat_coeffs is None
                and all(s in FIVE_STAT_IDS for s in tr_assessment.candidate_pool)
            ):
                blocking.append("BLOCKED_MISSING_FIVE_STAT_COEFFICIENTS_RULE_016")
                prompts.append(
                    "国服 115 阶五维换算系数为 UNKNOWN（RULE-016），暂停仅由五维驱动的转律建议。"
                )

            tr_sl_verdict: StopLossVerdict | None = None
            if (
                tr_op == FeedbackActionType.TRANSMUTE_CORRECTION
                and tr_assessment.eligible
                and tr_slot is not None
                and baseline_weighted is not None
                and primary_ld_ref is not None
            ):
                bm_label, bm_eq = _benchmark_equipment_for_slot(
                    eq, primary_ld_ref, equipments_by_id
                )
                stone_budget = remaining_budgets.get(
                    f"transmute_stone@{tier_scope}",
                    remaining_budgets.get("transmute_stone@ALL", 1),
                )
                scope = StopLossProofScope(
                    budget_scope={"transmute_stone": stone_budget},
                    time_or_cooldown_horizon_days=state.horizon_days,
                    allowed_actions=("TRANSMUTE_CORRECTION",),
                    target_loadout_ids=tuple(ld.loadout_id for ld in target_loadouts),
                    comparison_baseline_label=bm_label,
                    covered_scope="transmute_correction_in_horizon",
                )

                def _score_tr_eq(trial_eq: Equipment) -> float:
                    val, _ = _weighted_multi_loadout_score(
                        target_loadouts,
                        equipments_by_id,
                        trial_eq,
                        state=state,
                        bound_loadouts_by_id=bound_loadouts_by_id,
                    )
                    return val if val is not None else 0.0

                tr_sl_baseline = baseline_weighted
                if bm_eq is not None and primary_ld_ref.path_id in bm_eq.graduated_for_paths:
                    tr_sl_baseline = max(tr_sl_baseline, _score_tr_eq(bm_eq))

                tr_sl_verdict = evaluate_transmute_correction_stop_loss(
                    eq,
                    library_id=lib_id,
                    transmuted_slot_index=tr_slot,
                    baseline_score=tr_sl_baseline,
                    score_equipment_fn=_score_tr_eq,
                    proof_scope=scope,
                    rule_pack=state.rule_pack,
                    combat_params=state.combat_params,
                    budget_transmute_stones=max(1, stone_budget),
                )
                stop_loss_verdicts.append(tr_sl_verdict)

            if blocking or not tr_assessment.eligible:
                blocked_actions.append(
                    CandidateActionEvaluation(
                        action_id=act_id,
                        action_type=tr_op.value,
                        target_equipment_id=eq.equipment_id,
                        target_equipment_name=eq.name,
                        target_equipment_revision_id=eq.revision_id,
                        target_slot_index=tr_slot,
                        eligible=False,
                        blocking_reasons=tuple(dict.fromkeys(blocking)),
                        verification_prompts=tuple(dict.fromkeys(prompts)),
                        cost_quote_id=q_res.quote.quote_id if q_res.quote else None,
                        cost_source=q_res.quote.source.value if q_res.quote else None,
                        costs=costs,
                        transmute_assessment=tr_assessment,
                        stop_loss_verdict=tr_sl_verdict,
                    )
                )
            else:
                assert baseline_weighted is not None and tr_slot is not None
                scenarios = []
                max_affected = 0
                for stat_id in tr_assessment.candidate_pool:
                    roll_val = _reference_roll_value(stat_id, equipment=eq, state=state)
                    if roll_val is None:
                        continue
                    kept_affixes = [
                        a
                        for a in eq.affixes
                        if not (
                            a.position_kind == AffixPositionKind.TUNED and a.slot_index == tr_slot
                        )
                    ]
                    kept_affixes.append(
                        EquipmentAffix(
                            position_kind=AffixPositionKind.TUNED,
                            slot_index=tr_slot,
                            stat_id=stat_id,
                            value=roll_val,
                            unit=_affix_unit(stat_id),
                            is_transmuted=True,
                        )
                    )
                    trial_eq = replace(eq, affixes=tuple(kept_affixes))
                    new_w_score, affected = _weighted_multi_loadout_score(
                        target_loadouts,
                        equipments_by_id,
                        trial_eq,
                        state=state,
                        bound_loadouts_by_id=bound_loadouts_by_id,
                    )
                    if new_w_score is None:
                        continue
                    delta = new_w_score - baseline_weighted
                    max_affected = max(max_affected, affected)
                    branch = (
                        "转出目标词条：录入实际结果后重算下一步（禁止提前锁定第 2 颗转律石）"
                        if delta > 1e-6
                        else "转出低收益词条：可选择保留原词条并记录历史，随后按冷却与剩余预算重算"
                    )
                    scenarios.append(
                        OutcomeScenario(
                            label=f"第{tr_slot}槽转出 {stat_id} ({roll_val:g})",
                            rolled_stat_id=stat_id,
                            rolled_value=roll_val,
                            new_weighted_score=new_w_score,
                            delta_score=delta,
                            next_step_branch=branch,
                        )
                    )

                if not scenarios:
                    blocked_actions.append(
                        CandidateActionEvaluation(
                            action_id=act_id,
                            action_type=tr_op.value,
                            target_equipment_id=eq.equipment_id,
                            target_equipment_name=eq.name,
                            target_equipment_revision_id=eq.revision_id,
                            target_slot_index=tr_slot,
                            eligible=False,
                            blocking_reasons=("BLOCKED_MISSING_REFERENCE_ROLL_VALUES",),
                            verification_prompts=("缺少词条参考数值范围，无法量化转律情景收益。",),
                            transmute_assessment=tr_assessment,
                            stop_loss_verdict=tr_sl_verdict,
                        )
                    )
                else:
                    deltas = [s.delta_score for s in scenarios]
                    rep_delta = _representative_delta(deltas, state.risk_profile)
                    norm_cost, scarce = _normalized_cost_and_scarce(costs, state.resource_weights)
                    roi = rep_delta / norm_cost if norm_cost > 0 else rep_delta
                    pos_cnt = sum(1 for d in deltas if d > 1e-6)
                    eligible_actions.append(
                        CandidateActionEvaluation(
                            action_id=act_id,
                            action_type=tr_op.value,
                            target_equipment_id=eq.equipment_id,
                            target_equipment_name=eq.name,
                            target_equipment_revision_id=eq.revision_id,
                            target_slot_index=tr_slot,
                            eligible=True,
                            blocking_reasons=(),
                            verification_prompts=(),
                            cost_quote_id=q_res.quote.quote_id if q_res.quote else None,
                            cost_source=q_res.quote.source.value if q_res.quote else None,
                            costs=costs,
                            normalized_cost=norm_cost,
                            scarce_stone_cost=scarce,
                            representative_delta=rep_delta,
                            worst_delta=min(deltas),
                            median_delta=float(median(deltas)),
                            high_delta=max(deltas),
                            roi_score=roi,
                            positive_outcome_count=pos_cnt,
                            total_legal_outcome_count=len(scenarios),
                            affected_loadout_count=max_affected,
                            scenarios=tuple(scenarios),
                            conditional_branches=_build_conditional_branches(
                                f"{eq.name} {tr_op.value}",
                                scenarios,
                                alternative_label="其他候选装备或保留转律石 HOLD",
                            ),
                            transmute_assessment=tr_assessment,
                            stop_loss_verdict=tr_sl_verdict,
                            probability_disclaimer=PROBABILITY_DISCLAIMER_ZH,
                        )
                    )

    # 6. Rank eligible actions with exact 5-step deterministic tie-breaker
    eligible_actions.sort(key=_action_sort_key)

    hold_threshold = (
        state.hold_roi_threshold
        if state.hold_roi_threshold is not None
        else DEFAULT_HOLD_ROI_THRESHOLDS[state.risk_profile]
    )
    best_paid = eligible_actions[0] if eligible_actions else None
    best_paid_roi = best_paid.roi_score if best_paid is not None else 0.0

    # 7. Final top-level recommendation verdict
    primary_action: CandidateActionEvaluation | None = None
    summary_lines: list[str] = []

    if free_swap_delta is not None and free_swap_delta > 1e-6 and free_opt is not None:
        rec_kind = RecommendationKind.FREE_LOADOUT_SWAP
        summary_lines.append(
            f"【首要建议：零消耗换装/切换已解锁套装】预计提升 {free_swap_delta:+.2f}"
            f"（搜索保证={free_opt.optimality_guarantee.value}，左4={free_opt.set_shape_left} / "
            f"右4={free_opt.set_shape_right}），零材料消耗且完全可逆。"
        )
        hold_cmp = {
            "threshold": hold_threshold,
            "best_paid_roi": best_paid_roi,
            "free_swap_delta": free_swap_delta,
            "decision": "FREE_LOADOUT_SWAP_BEATS_PAID_AND_HOLD",
        }
    elif (
        best_paid is not None
        and best_paid.representative_delta > 1e-6
        and best_paid.roi_score >= hold_threshold
    ):
        rec_kind = RecommendationKind.PAID_SINGLE_STEP
        primary_action = best_paid
        summary_lines.append(
            f"【先养哪件】{best_paid.target_equipment_name}（{best_paid.target_equipment_id}）"
            f" — {best_paid.action_type}（槽位 {best_paid.target_slot_index}，仅承诺当前第 1 步）。"
        )
        summary_lines.append(
            f"【花多少】{best_paid.costs}（来源={best_paid.cost_source}，报价ID={best_paid.cost_quote_id}，"
            f"绑定修订={best_paid.target_equipment_revision_id}）。"
        )
        summary_lines.append(
            f"【情景区间】代表收益({state.risk_profile.value})={best_paid.representative_delta:+.2f}，"
            f"最差={best_paid.worst_delta:+.2f} / 中位={best_paid.median_delta:+.2f} / "
            f"高位={best_paid.high_delta:+.2f}，正收益情景占比 "
            f"{best_paid.positive_outcome_count}/{best_paid.total_legal_outcome_count}"
            "（仅表示集合构成，非概率）。"
        )
        summary_lines.extend(best_paid.conditional_branches)
        if best_paid.stop_loss_verdict is not None:
            summary_lines.append(
                f"【什么时候停】{best_paid.stop_loss_verdict.status.value}："
                f"{best_paid.stop_loss_verdict.explanation}"
            )
        hold_cmp = {
            "threshold": hold_threshold,
            "best_paid_roi": best_paid_roi,
            "margin_over_hold": best_paid_roi - hold_threshold,
            "decision": "PAID_SINGLE_STEP_BEATS_HOLD",
        }
    else:
        if not eligible_actions and blocked_actions and baseline_weighted is None:
            rec_kind = RecommendationKind.BLOCKED_NEEDS_VERIFICATION
        else:
            rec_kind = RecommendationKind.HOLD_RESOURCES
        reason_detail = (
            f"最高合法付费操作单位成本收益 {best_paid_roi:.4f} < {state.risk_profile.value} "
            f"门槛 {hold_threshold:.4f}"
            if best_paid is not None
            else "当前无满足全部成本/预算/资格门禁且具备正收益的付费操作"
        )
        summary_lines.append(
            f"【首要建议：HOLD_RESOURCES（保留资源）】{reason_detail}；零不可逆消耗，建议暂不投入。"
        )
        if blocked_actions:
            block_codes = sorted({code for a in blocked_actions for code in a.blocking_reasons})
            summary_lines.append(
                f"【被暂停/待核对项】共 {len(blocked_actions)} 项"
                f"（{', '.join(block_codes)}）。"
            )
        hold_cmp = {
            "threshold": hold_threshold,
            "best_paid_roi": best_paid_roi,
            "margin_over_hold": best_paid_roi - hold_threshold,
            "decision": "HOLD_RESOURCES_WINS",
            "reason": reason_detail,
        }

    return DecisionPlanOutput(
        character_id=state.character.character_id,
        state_version=state.character.state_version,
        session_id=state.active_session.session_id if state.active_session else None,
        evaluated_at=state.now_iso,
        recommendation_kind=rec_kind,
        baseline_weighted_score=baseline_weighted,
        baseline_evaluations=baseline_evals,
        primary_action=primary_action,
        ranked_actions=tuple(eligible_actions),
        blocked_actions=tuple(blocked_actions),
        free_loadout_optimization=free_opt,
        free_swap_delta=free_swap_delta,
        eligible_material_ids=eligible_materials,
        remaining_effective_budgets=remaining_budgets,
        hold_comparison=hold_cmp,
        stop_loss_verdicts=tuple(stop_loss_verdicts),
        pending_verification_reasons=tuple(dict.fromkeys(pending_reasons)),
        summary_lines=tuple(summary_lines),
        is_synthetic_model=state.combat_params.is_synthetic,
    )

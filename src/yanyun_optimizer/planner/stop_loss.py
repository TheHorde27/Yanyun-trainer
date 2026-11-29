"""Scoped provable hard stop-loss vs conditional stop-loss prover (AC-034~036, AC-050)."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from itertools import combinations

from yanyun_optimizer.calculator.models import CombatParameters
from yanyun_optimizer.domain.enums import AffixPositionKind, Rarity
from yanyun_optimizer.domain.models import Equipment, EquipmentAffix
from yanyun_optimizer.planner.models import (
    StopLossProofScope,
    StopLossStatus,
    StopLossVerdict,
)
from yanyun_optimizer.rules.loader import RulePack


def _max_tuned_slots(equipment: Equipment) -> int:
    if equipment.rarity == Rarity.GOLD:
        return 4
    if equipment.rarity == Rarity.PURPLE:
        return 3
    return 2


def _cap_value_for_stat(
    stat_id: str,
    *,
    equipment: Equipment,
    affix_hard_caps: Mapping[str, float],
    chengyin_cap_factor: float | None,
) -> float | None:
    if stat_id not in affix_hard_caps:
        return None
    cap = float(affix_hard_caps[stat_id])
    if equipment.is_chengyin:
        if chengyin_cap_factor is None:
            return None
        cap *= chengyin_cap_factor
    return cap


def _affix_unit_for_stat(stat_id: str) -> str:
    percent_stats = {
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
    return "ratio" if stat_id in percent_stats else "flat"


def evaluate_tuning_stop_loss(
    equipment: Equipment,
    *,
    candidate_stat_pool: Sequence[str],
    baseline_score: float,
    score_equipment_fn: Callable[[Equipment], float],
    proof_scope: StopLossProofScope,
    combat_params: CombatParameters,
    search_exact_coverage: bool = True,
) -> StopLossVerdict:
    """Evaluate tuning stop-loss strictly separating 95% empirical scenario vs 100% legal bound.

    Enforces AC-034, AC-035, AC-036:
    - Missing verified hard caps or incomplete search coverage -> CONDITIONAL_STOP_WARNING.
    - 95% empirical <= baseline while 100% legal bound > baseline -> CONDITIONAL_STOP_WARNING
      (never HARD_STOP_LOSS, never unfounded probability wording).
    - Verified caps + exact coverage + 100% legal upper bound <= baseline -> HARD_STOP_LOSS.
    """
    unverified: list[str] = []
    if not search_exact_coverage:
        unverified.append("SEARCH_COVERAGE_APPROXIMATE_OR_TRUNCATED")
    if combat_params.affix_hard_caps is None:
        unverified.append("AFFIX_HARD_CAPS_UNVERIFIED_RULE_006")
    if equipment.is_chengyin and combat_params.chengyin_cap_factor is None:
        unverified.append("CHENGYIN_CAP_FACTOR_UNVERIFIED_RULE_007")

    existing_tuned = {
        a.stat_id for a in equipment.affixes if a.position_kind == AffixPositionKind.TUNED
    }
    remaining_slots = max(0, _max_tuned_slots(equipment) - equipment.tuned_count)
    available_stats = tuple(
        dict.fromkeys(s for s in candidate_stat_pool if s not in existing_tuned)
    )

    if combat_params.affix_hard_caps is not None:
        missing_caps = [s for s in available_stats if s not in combat_params.affix_hard_caps]
        if missing_caps:
            unverified.append(f"MISSING_HARD_CAPS_FOR_STATS:{','.join(sorted(missing_caps))}")

    if unverified:
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.CONDITIONAL_STOP_WARNING,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=None,
            provable_upper_bound_score=None,
            unverified_assumptions=tuple(unverified),
            upper_bound_breakdown=(),
            explanation=(
                "缺少独立验证的合法词条硬上限或未覆盖全部可达状态，禁止输出 HARD_STOP_LOSS；"
                f"已降级为条件止损提示（未验证项：{', '.join(unverified)}；"
                f"当前覆盖范围：{proof_scope.covered_scope}）。"
            ),
        )

    assert combat_params.affix_hard_caps is not None
    if remaining_slots == 0:
        cur_score = score_equipment_fn(equipment)
        status = (
            StopLossStatus.HARD_STOP_LOSS
            if cur_score <= baseline_score + 1e-9
            else StopLossStatus.CONTINUE_POSSIBLE
        )
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=status,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=cur_score,
            provable_upper_bound_score=cur_score,
            unverified_assumptions=(),
            upper_bound_breakdown=(f"已满调律当前评分={cur_score:.4f}",),
            explanation=(
                f"在范围「{proof_scope.covered_scope}」内无剩余调律槽位，"
                f"当前评分 {cur_score:.2f} vs 基准 {baseline_score:.2f}。"
            ),
        )

    k = min(remaining_slots, len(available_stats))
    best_95 = float("-inf")
    best_100 = float("-inf")
    best_100_combo: tuple[str, ...] = ()

    start_slot_idx = equipment.tuned_count + 1
    for combo in combinations(available_stats, k):
        affixes_95 = list(equipment.affixes)
        affixes_100 = list(equipment.affixes)
        for offset, stat_id in enumerate(combo):
            cap_val = _cap_value_for_stat(
                stat_id,
                equipment=equipment,
                affix_hard_caps=combat_params.affix_hard_caps,
                chengyin_cap_factor=combat_params.chengyin_cap_factor,
            )
            assert cap_val is not None
            unit = _affix_unit_for_stat(stat_id)
            affixes_95.append(
                EquipmentAffix(
                    position_kind=AffixPositionKind.TUNED,
                    slot_index=start_slot_idx + offset,
                    stat_id=stat_id,
                    value=cap_val * 0.95,
                    unit=unit,
                )
            )
            affixes_100.append(
                EquipmentAffix(
                    position_kind=AffixPositionKind.TUNED,
                    slot_index=start_slot_idx + offset,
                    stat_id=stat_id,
                    value=cap_val,
                    unit=unit,
                )
            )

        eq_95 = replace(
            equipment,
            affixes=tuple(affixes_95),
            tuned_count=equipment.tuned_count + k,
            is_fully_tuned=(equipment.tuned_count + k >= _max_tuned_slots(equipment)),
        )
        eq_100 = replace(
            equipment,
            affixes=tuple(affixes_100),
            tuned_count=equipment.tuned_count + k,
            is_fully_tuned=(equipment.tuned_count + k >= _max_tuned_slots(equipment)),
        )
        s95 = score_equipment_fn(eq_95)
        s100 = score_equipment_fn(eq_100)
        if s95 > best_95:
            best_95 = s95
        if s100 > best_100:
            best_100 = s100
            best_100_combo = combo

    breakdown = (
        f"剩余 {k} 槽精确遍历 {len(list(combinations(available_stats, k)))} 组合；"
        f"95%经验满值情景最高={best_95:.2f}（差值 {best_95 - baseline_score:+.2f}）；"
        f"100%合法上限最高={best_100:.2f}（组合 {list(best_100_combo)}，"
        f"差值 {best_100 - baseline_score:+.2f}）",
    )

    if best_100 <= baseline_score + 1e-9:
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.HARD_STOP_LOSS,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=best_95,
            provable_upper_bound_score=best_100,
            unverified_assumptions=(),
            upper_bound_breakdown=breakdown,
            explanation=(
                f"在显式证明范围「{proof_scope.covered_scope}」内，全部剩余合法组合的"
                f" 100% 合法上界（{best_100:.2f}）均不超过基准（{baseline_score:.2f}），"
                "触发作用域受限 HARD_STOP_LOSS。"
            ),
        )

    if best_95 <= baseline_score + 1e-9:
        # AC-034 counterexample: 95% empirical has no gain, but 100% legal bound CAN exceed!
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.CONDITIONAL_STOP_WARNING,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=best_95,
            provable_upper_bound_score=best_100,
            unverified_assumptions=(),
            upper_bound_breakdown=breakdown,
            explanation=(
                f"95% 经验满值情景为 {best_95:.2f}"
                f"（相对基准 {best_95 - baseline_score:+.2f}，无提升），"
                f"但 100% 合法硬上限可达 {best_100:.2f}"
                f"（相对基准 {best_100 - baseline_score:+.2f}），"
                "仍存在合法反超空间，严禁输出 HARD_STOP_LOSS。"
                "缺少官方词条数值分布数据（RULE-017），无法估计触及合法满值上限的可能性；"
                "按保守/均衡策略建议暂停继续投入或转向更高 ROI 部位，仅在愿意承担落差风险时继续。"
            ),
        )

    return StopLossVerdict(
        equipment_id=equipment.equipment_id,
        status=StopLossStatus.CONTINUE_POSSIBLE,
        proof_scope=proof_scope,
        baseline_score=baseline_score,
        empirical_95_score=best_95,
        provable_upper_bound_score=best_100,
        unverified_assumptions=(),
        upper_bound_breakdown=breakdown,
        explanation=(
            f"在范围「{proof_scope.covered_scope}」内，95% 情景（{best_95:.2f}）与"
            f" 100% 合法上界（{best_100:.2f}）均高于基准（{baseline_score:.2f}），可继续评估投入。"
        ),
    )


def evaluate_transmute_correction_stop_loss(
    equipment: Equipment,
    *,
    library_id: str,
    transmuted_slot_index: int,
    baseline_score: float,
    score_equipment_fn: Callable[[Equipment], float],
    proof_scope: StopLossProofScope,
    rule_pack: RulePack,
    combat_params: CombatParameters,
    budget_transmute_stones: int,
    single_step_only: bool = False,
) -> StopLossVerdict:
    """Evaluate transmutation correction stop-loss across multi-step reachable states (AC-050).

    Never claims item-wide or multi-step HARD_STOP_LOSS from a single-step upper bound when
    budget and cooldown horizon allow additional legal corrections!
    """
    library_stats = combat_params.transmute_libraries.get(library_id, ())
    unverified: list[str] = []
    if not library_stats:
        unverified.append("TRANSMUTE_LIBRARY_UNVERIFIED")
    if combat_params.affix_hard_caps is None:
        unverified.append("AFFIX_HARD_CAPS_UNVERIFIED_RULE_006")
    elif any(s not in combat_params.affix_hard_caps for s in library_stats):
        unverified.append("MISSING_HARD_CAPS_FOR_LIBRARY_STATS")

    cooldown_days = float(rule_pack.transmute_cooldown_days)
    time_allowed_steps = (
        1 + int(proof_scope.time_or_cooldown_horizon_days // cooldown_days)
        if cooldown_days > 0
        else 1
    )
    reachable_steps = max(0, min(budget_transmute_stones, time_allowed_steps))

    if unverified or reachable_steps == 0:
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.CONDITIONAL_STOP_WARNING,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=None,
            provable_upper_bound_score=None,
            unverified_assumptions=tuple(unverified or ["NO_REACHABLE_STEPS_IN_SCOPE"]),
            upper_bound_breakdown=(),
            explanation="缺少已验证词库或合法硬上限，降级为条件止损提示，禁止输出 HARD_STOP_LOSS。",
        )

    assert combat_params.affix_hard_caps is not None
    other_tuned_stats = {
        a.stat_id
        for a in equipment.affixes
        if a.position_kind == AffixPositionKind.TUNED and a.slot_index != transmuted_slot_index
    }
    cur_slot_stat: str | None = None
    for a in equipment.affixes:
        if a.position_kind == AffixPositionKind.TUNED and a.slot_index == transmuted_slot_index:
            cur_slot_stat = a.stat_id
            break
    init_hist = frozenset(
        set(equipment.historical_transmuted_stats)
        | {rec.rolled_stat_id for rec in equipment.transmute_history}
    )

    def _score_with_stat(stat_id: str, factor: float) -> float:
        cap_val = _cap_value_for_stat(
            stat_id,
            equipment=equipment,
            affix_hard_caps=combat_params.affix_hard_caps or {},
            chengyin_cap_factor=combat_params.chengyin_cap_factor,
        )
        assert cap_val is not None
        new_affixes = [
            a
            for a in equipment.affixes
            if not (
                a.position_kind == AffixPositionKind.TUNED
                and a.slot_index == transmuted_slot_index
            )
        ]
        new_affixes.append(
            EquipmentAffix(
                position_kind=AffixPositionKind.TUNED,
                slot_index=transmuted_slot_index,
                stat_id=stat_id,
                value=cap_val * factor,
                unit=_affix_unit_for_stat(stat_id),
                is_transmuted=True,
            )
        )
        eq_trial = replace(equipment, affixes=tuple(new_affixes))
        return score_equipment_fn(eq_trial)

    def _step_candidates(
        slot_stat: str | None, hist: frozenset[str]
    ) -> tuple[tuple[str, ...], frozenset[str]]:
        excluded = set(other_tuned_stats) | set(hist)
        if slot_stat is not None:
            excluded.add(slot_stat)
        pool = tuple(s for s in library_stats if s not in excluded)
        if pool:
            return pool, hist
        if combat_params.empty_pool_reset_policy == "RESET_HISTORY_KEEP_CURRENT":
            reset_excluded = set(other_tuned_stats)
            if slot_stat is not None:
                reset_excluded.add(slot_stat)
            return tuple(s for s in library_stats if s not in reset_excluded), frozenset()
        return (), hist

    # Evaluate Step 1 first
    step1_pool, _ = _step_candidates(cur_slot_stat, init_hist)
    step1_best_95 = max((_score_with_stat(s, 0.95) for s in step1_pool), default=float("-inf"))
    step1_best_100 = max((_score_with_stat(s, 1.0) for s in step1_pool), default=float("-inf"))

    # If scope allows >1 correction, single-step check or UNKNOWN reset CANNOT emit HARD_STOP_LOSS!
    if reachable_steps > 1 and (
        single_step_only or combat_params.empty_pool_reset_policy is None
    ):
        scoped_single = replace(proof_scope, covered_scope="single_next_correction_only")
        reasons = (
            ("MULTI_STEP_SCOPE_NOT_EXPANDED_SINGLE_STEP_ONLY",)
            if single_step_only
            else ("EMPTY_POOL_RESET_BEHAVIOR_UNKNOWN_RULE_009B",)
        )
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.CONDITIONAL_STOP_WARNING,
            proof_scope=scoped_single,
            baseline_score=baseline_score,
            empirical_95_score=step1_best_95 if step1_pool else None,
            provable_upper_bound_score=step1_best_100 if step1_pool else None,
            unverified_assumptions=reasons,
            upper_bound_breakdown=(
                f"仅检查第 1 次转律修正（候选 {list(step1_pool)}，100%上界={step1_best_100:.2f}），"
                f"未覆盖当前预算/时间窗口内允许的共 {reachable_steps} 次修正。",
            ),
            explanation=(
                f"仅证明第 1 次修正上界 {step1_best_100:.2f} vs 基准 {baseline_score:.2f}，"
                f"但当前预算与 {proof_scope.time_or_cooldown_horizon_days:.0f} 天窗口允许最多 "
                f"{reachable_steps} 次修正；禁止输出覆盖整件或本轮范围的 HARD_STOP_LOSS，"
                "已降级为条件止损提示（covered_scope='single_next_correction_only'）。"
            ),
        )

    # Full multi-step BFS across 1..reachable_steps
    queue: deque[tuple[int, str | None, frozenset[str]]] = deque([(0, cur_slot_stat, init_hist)])
    visited: set[tuple[int, str | None, frozenset[str]]] = {(0, cur_slot_stat, init_hist)}
    best_95 = float("-inf")
    best_100 = float("-inf")
    best_stat_found: tuple[int, str] | None = None

    while queue:
        step_idx, slot_stat, hist = queue.popleft()
        if step_idx >= reachable_steps:
            continue
        pool, effective_hist = _step_candidates(slot_stat, hist)
        for rolled in pool:
            s95 = _score_with_stat(rolled, 0.95)
            s100 = _score_with_stat(rolled, 1.0)
            if s95 > best_95:
                best_95 = s95
            if s100 > best_100:
                best_100 = s100
                best_stat_found = (step_idx + 1, rolled)

            # Two legal player choices after rolling: keep rolled (old stat enters history) or
            # discard rolled (rolled enters history, slot stays old stat)
            next_states: list[tuple[str | None, frozenset[str]]] = [
                (slot_stat, effective_hist | {rolled})
            ]
            if slot_stat is not None:
                next_states.append((rolled, effective_hist | {slot_stat}))
            else:
                next_states.append((rolled, effective_hist))
            for nxt_slot, nxt_hist in next_states:
                key = (step_idx + 1, nxt_slot, nxt_hist)
                if key not in visited:
                    visited.add(key)
                    queue.append(key)

    full_scope = replace(
        proof_scope, covered_scope=f"exact_full_{reachable_steps}_correction_steps"
    )
    breakdown = (
        f"完整展开 {reachable_steps} 步转律可达空间（状态数 {len(visited)}）；"
        f"95%情景最高={best_95:.2f}，100%合法上界最高={best_100:.2f}"
        + (f"（第 {best_stat_found[0]} 步可达 {best_stat_found[1]}）" if best_stat_found else ""),
    )

    if best_100 <= baseline_score + 1e-9:
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.HARD_STOP_LOSS,
            proof_scope=full_scope,
            baseline_score=baseline_score,
            empirical_95_score=best_95,
            provable_upper_bound_score=best_100,
            unverified_assumptions=(),
            upper_bound_breakdown=breakdown,
            explanation=(
                f"已完整展开范围内全部 {reachable_steps} 步合法转律修正可达状态，"
                f"100% 合法上界 {best_100:.2f} <= 基准 {baseline_score:.2f}，"
                "输出作用域受限 HARD_STOP_LOSS。"
            ),
        )

    status = (
        StopLossStatus.CONDITIONAL_STOP_WARNING
        if best_95 <= baseline_score + 1e-9
        else StopLossStatus.CONTINUE_POSSIBLE
    )
    return StopLossVerdict(
        equipment_id=equipment.equipment_id,
        status=status,
        proof_scope=full_scope,
        baseline_score=baseline_score,
        empirical_95_score=best_95,
        provable_upper_bound_score=best_100,
        unverified_assumptions=(),
        upper_bound_breakdown=breakdown,
        explanation=(
            f"在 {reachable_steps} 步合法可达范围内存在反超基准的状态"
            f"（100% 合法上界 {best_100:.2f} > 基准 {baseline_score:.2f}），"
            "禁止输出 HARD_STOP_LOSS。"
        ),
    )

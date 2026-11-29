"""Scoped provable hard stop-loss vs conditional stop-loss prover (AC-034~036, AC-050).

Mathematical proof boundary for HARD_STOP_LOSS:
- Evaluating only the 100% cap endpoint proves an upper bound over [0, cap] ONLY when every
  candidate stat is proven monotonically non-decreasing in the scoring function (or when an
  explicit `provable_upper_bound_fn` bounds the entire legal value box).
- Any non-monotonic stat interaction (e.g. `affinity_rate` crowding out higher-multiplier crits,
  or a scoring function peaking at an interior legal roll), unverified caps, incomplete search
  coverage, or missing/non-finite score MUST degrade to `CONDITIONAL_STOP_WARNING`.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Collection, Mapping, Sequence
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

# Stats mathematically proven monotonically non-decreasing in `combat_math.py` expected damage.
# Explicitly EXCLUDES `affinity_rate` / `white_affinity` / `direct_affinity_rate` /
# `skill_affinity_rate` (can decrease damage under crit crowding) and five-stats (may map to
# non-monotonic stats or have unknown conversion coefficients).
PROVABLY_MONOTONIC_COMBAT_MATH_STATS: frozenset[str] = frozenset(
    {
        "max_phys_atk",
        "min_phys_atk",
        "precision_rate",
        "white_precision",
        "crit_rate",
        "white_crit",
        "direct_crit_rate",
        "skill_crit_rate",
        "crit_dmg_bonus",
        "affinity_dmg_bonus",
        "phys_pen",
        "elem_pen",
        "all_martial_dmg",
        "weapon_dmg",
        "boss_dmg",
        "all_mystic_dmg_bonus",
        "general_dmg",
        "dingyin_skill_mult",
        "lieshi_atk",
        "mingjin_atk",
        "qiansi_atk",
        "pozhu_atk",
        "all_elem_atk",
        "wuxiang_atk",
        "min_elem_atk",
        "max_elem_atk",
        "hp",
        "outer_def",
    }
)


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


def _is_valid_score(val: float | None) -> bool:
    return val is not None and math.isfinite(val)


def _degraded_verdict(
    *,
    equipment_id: str,
    proof_scope: StopLossProofScope,
    baseline_score: float,
    empirical_95_score: float | None,
    unverified_assumptions: tuple[str, ...],
    upper_bound_breakdown: tuple[str, ...],
    explanation: str,
) -> StopLossVerdict:
    return StopLossVerdict(
        equipment_id=equipment_id,
        status=StopLossStatus.CONDITIONAL_STOP_WARNING,
        proof_scope=proof_scope,
        baseline_score=baseline_score,
        empirical_95_score=empirical_95_score,
        provable_upper_bound_score=None,
        unverified_assumptions=unverified_assumptions,
        upper_bound_breakdown=upper_bound_breakdown,
        explanation=explanation,
    )


def evaluate_tuning_stop_loss(
    equipment: Equipment,
    *,
    candidate_stat_pool: Sequence[str],
    baseline_score: float,
    score_equipment_fn: Callable[[Equipment], float | None],
    proof_scope: StopLossProofScope,
    combat_params: CombatParameters,
    search_exact_coverage: bool = True,
    caps_verified: bool | None = None,
    chengyin_cap_verified: bool | None = None,
    monotonic_non_decreasing_stats: Collection[str] | None = None,
    provable_upper_bound_fn: (
        Callable[[Equipment, tuple[tuple[str, float, float], ...]], float | None] | None
    ) = None,
) -> StopLossVerdict:
    """Evaluate tuning stop-loss strictly separating 95% empirical scenario vs 100% legal bound.

    Enforces AC-034, AC-035, AC-036 and provable monotonicity:
    - Missing verified hard caps, unverified user overrides, or incomplete search coverage
      -> CONDITIONAL_STOP_WARNING.
    - Missing monotonicity proof over [0, cap] (without `provable_upper_bound_fn`), non-monotonic
      stat interactions, interior-peak counterexample, or None/non-finite score
      -> CONDITIONAL_STOP_WARNING (never HARD_STOP_LOSS).
    - 95% empirical <= baseline while provable legal upper bound > baseline
      -> CONDITIONAL_STOP_WARNING (never unfounded probability wording).
    - Verified caps + exact coverage + proven legal upper bound <= baseline -> HARD_STOP_LOSS.
    """
    eff_caps_verified = combat_params.is_synthetic if caps_verified is None else caps_verified
    eff_cy_verified = (
        combat_params.is_synthetic if chengyin_cap_verified is None else chengyin_cap_verified
    )

    unverified: list[str] = []
    if not search_exact_coverage:
        unverified.append("SEARCH_COVERAGE_APPROXIMATE_OR_TRUNCATED")
    if combat_params.affix_hard_caps is None or not eff_caps_verified:
        unverified.append("AFFIX_HARD_CAPS_UNVERIFIED_RULE_006")
    if equipment.is_chengyin and (
        combat_params.chengyin_cap_factor is None or not eff_cy_verified
    ):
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

    if remaining_slots > 0 and provable_upper_bound_fn is None:
        if monotonic_non_decreasing_stats is None:
            unverified.append("MAX_AFFIX_MONOTONICITY_UNPROVEN")
        else:
            non_mono = sorted(
                s for s in available_stats if s not in monotonic_non_decreasing_stats
            )
            if non_mono:
                unverified.append(f"NON_MONOTONIC_INTERACTION_UNPROVEN:{','.join(non_mono)}")

    if unverified:
        return _degraded_verdict(
            equipment_id=equipment.equipment_id,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=None,
            unverified_assumptions=tuple(dict.fromkeys(unverified)),
            upper_bound_breakdown=(),
            explanation=(
                "缺少独立验证的合法词条硬上限、单调上界证明或未覆盖全部可达状态，"
                "禁止输出 HARD_STOP_LOSS；已降级为条件止损提示"
                f"（未验证项：{', '.join(dict.fromkeys(unverified))}；"
                f"当前覆盖范围：{proof_scope.covered_scope}）。"
            ),
        )

    assert combat_params.affix_hard_caps is not None
    if remaining_slots == 0:
        cur_score = score_equipment_fn(equipment)
        if not _is_valid_score(cur_score):
            return _degraded_verdict(
                equipment_id=equipment.equipment_id,
                proof_scope=proof_scope,
                baseline_score=baseline_score,
                empirical_95_score=None,
                unverified_assumptions=("SCORE_MISSING_OR_UNDEFINED",),
                upper_bound_breakdown=(),
                explanation="当前装备评分缺失或不可计算，禁止输出 HARD_STOP_LOSS。",
            )
        assert cur_score is not None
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

    if not available_stats:
        return _degraded_verdict(
            equipment_id=equipment.equipment_id,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=None,
            unverified_assumptions=("EMPTY_CANDIDATE_STAT_POOL",),
            upper_bound_breakdown=(),
            explanation="缺少剩余槽位合法候选词条池，禁止输出 HARD_STOP_LOSS。",
        )

    k = min(remaining_slots, len(available_stats))
    combos = list(combinations(available_stats, k))
    best_95 = float("-inf")
    best_upper = float("-inf")
    best_upper_combo: tuple[str, ...] = ()

    start_slot_idx = equipment.tuned_count + 1
    for combo in combos:
        caps_for_combo: list[tuple[str, float]] = []
        for stat_id in combo:
            cap_val = _cap_value_for_stat(
                stat_id,
                equipment=equipment,
                affix_hard_caps=combat_params.affix_hard_caps,
                chengyin_cap_factor=combat_params.chengyin_cap_factor,
            )
            assert cap_val is not None
            caps_for_combo.append((stat_id, cap_val))

        def _build_trial(
            factor: float,
            combo_caps: Sequence[tuple[str, float]] = caps_for_combo,
        ) -> Equipment:
            affixes = list(equipment.affixes)
            for offset, (sid, cval) in enumerate(combo_caps):
                affixes.append(
                    EquipmentAffix(
                        position_kind=AffixPositionKind.TUNED,
                        slot_index=start_slot_idx + offset,
                        stat_id=sid,
                        value=cval * factor,
                        unit=_affix_unit_for_stat(sid),
                    )
                )
            return replace(
                equipment,
                affixes=tuple(affixes),
                tuned_count=equipment.tuned_count + k,
                is_fully_tuned=(equipment.tuned_count + k >= _max_tuned_slots(equipment)),
            )

        s95 = score_equipment_fn(_build_trial(0.95))
        s100 = score_equipment_fn(_build_trial(1.0))
        if not _is_valid_score(s95) or not _is_valid_score(s100):
            return _degraded_verdict(
                equipment_id=equipment.equipment_id,
                proof_scope=proof_scope,
                baseline_score=baseline_score,
                empirical_95_score=None,
                unverified_assumptions=("SCORE_MISSING_OR_UNDEFINED",),
                upper_bound_breakdown=(),
                explanation="存在合法词条组合评分缺失或不可计算，禁止输出 HARD_STOP_LOSS。",
            )
        assert s95 is not None and s100 is not None

        if provable_upper_bound_fn is not None:
            interval_spec = tuple((sid, 0.0, cval) for sid, cval in caps_for_combo)
            oracle_ub = provable_upper_bound_fn(equipment, interval_spec)
            if not _is_valid_score(oracle_ub):
                return _degraded_verdict(
                    equipment_id=equipment.equipment_id,
                    proof_scope=proof_scope,
                    baseline_score=baseline_score,
                    empirical_95_score=None,
                    unverified_assumptions=("SCORE_MISSING_OR_UNDEFINED",),
                    upper_bound_breakdown=(),
                    explanation="安全上界函数返回缺失/非法值，禁止输出 HARD_STOP_LOSS。",
                )
            assert oracle_ub is not None
            combo_upper = max(oracle_ub, s95, s100)
        else:
            # Verify monotonicity assumption against interior witness points (0%, 50%, 95%)
            s0 = score_equipment_fn(_build_trial(0.0))
            s50 = score_equipment_fn(_build_trial(0.5))
            if not _is_valid_score(s0) or not _is_valid_score(s50):
                return _degraded_verdict(
                    equipment_id=equipment.equipment_id,
                    proof_scope=proof_scope,
                    baseline_score=baseline_score,
                    empirical_95_score=None,
                    unverified_assumptions=("SCORE_MISSING_OR_UNDEFINED",),
                    upper_bound_breakdown=(),
                    explanation="合法数值区间内存在评分缺失，禁止输出 HARD_STOP_LOSS。",
                )
            assert s0 is not None and s50 is not None
            if max(s0, s50, s95) > s100 + 1e-9:
                return _degraded_verdict(
                    equipment_id=equipment.equipment_id,
                    proof_scope=proof_scope,
                    baseline_score=baseline_score,
                    empirical_95_score=s95,
                    unverified_assumptions=("NON_MONOTONIC_SCORE_COUNTEREXAMPLE_DETECTED",),
                    upper_bound_breakdown=(
                        f"组合 {list(combo)} 在区间中间/较低合法值评分"
                        f"（0%={s0:.2f}, 50%={s50:.2f}, 95%={s95:.2f}）高于满值"
                        f"（100%={s100:.2f}），满值不构成上界。",
                    ),
                    explanation=(
                        f"检测到组合 {list(combo)} 存在非单调评分反例"
                        f"（中间合法值最高 {max(s0, s50, s95):.2f} > 满值 {s100:.2f}），"
                        "满值不可作为上界证明，禁止输出 HARD_STOP_LOSS，已降级为条件止损提示。"
                    ),
                )
            combo_upper = s100

        if s95 > best_95:
            best_95 = s95
        if combo_upper > best_upper:
            best_upper = combo_upper
            best_upper_combo = combo

    breakdown = (
        f"剩余 {k} 槽精确遍历 {len(combos)} 组合；"
        f"95%经验满值情景最高={best_95:.2f}（差值 {best_95 - baseline_score:+.2f}）；"
        f"可证明合法上界最高={best_upper:.2f}（组合 {list(best_upper_combo)}，"
        f"差值 {best_upper - baseline_score:+.2f}）",
    )

    if best_upper <= baseline_score + 1e-9:
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.HARD_STOP_LOSS,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=best_95,
            provable_upper_bound_score=best_upper,
            unverified_assumptions=(),
            upper_bound_breakdown=breakdown,
            explanation=(
                f"在显式证明范围「{proof_scope.covered_scope}」内，全部剩余合法组合的"
                f"可证明合法上界（{best_upper:.2f}）均不超过基准（{baseline_score:.2f}），"
                "触发作用域受限 HARD_STOP_LOSS。"
            ),
        )

    if best_95 <= baseline_score + 1e-9:
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.CONDITIONAL_STOP_WARNING,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=best_95,
            provable_upper_bound_score=best_upper,
            unverified_assumptions=(),
            upper_bound_breakdown=breakdown,
            explanation=(
                f"95% 经验满值情景为 {best_95:.2f}"
                f"（相对基准 {best_95 - baseline_score:+.2f}，无提升），"
                f"但可证明合法上界可达 {best_upper:.2f}"
                f"（相对基准 {best_upper - baseline_score:+.2f}），"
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
        provable_upper_bound_score=best_upper,
        unverified_assumptions=(),
        upper_bound_breakdown=breakdown,
        explanation=(
            f"在范围「{proof_scope.covered_scope}」内，95% 情景（{best_95:.2f}）与"
            f"可证明合法上界（{best_upper:.2f}）均高于基准（{baseline_score:.2f}），可继续评估投入。"
        ),
    )


def evaluate_transmute_correction_stop_loss(
    equipment: Equipment,
    *,
    library_id: str,
    transmuted_slot_index: int,
    baseline_score: float,
    score_equipment_fn: Callable[[Equipment], float | None],
    proof_scope: StopLossProofScope,
    rule_pack: RulePack,
    combat_params: CombatParameters,
    budget_transmute_stones: int,
    single_step_only: bool = False,
    caps_verified: bool | None = None,
    monotonic_non_decreasing_stats: Collection[str] | None = None,
    provable_upper_bound_fn: (
        Callable[[Equipment, tuple[tuple[str, float, float], ...]], float | None] | None
    ) = None,
) -> StopLossVerdict:
    """Evaluate transmutation correction stop-loss across multi-step reachable states (AC-050).

    Never claims item-wide or multi-step HARD_STOP_LOSS from a single-step upper bound when
    budget and cooldown horizon allow additional legal corrections, nor when monotonicity/
    upper-bound proof or score validity is missing!
    """
    eff_caps_verified = combat_params.is_synthetic if caps_verified is None else caps_verified
    library_stats = combat_params.transmute_libraries.get(library_id, ())
    unverified: list[str] = []
    if not library_stats:
        unverified.append("TRANSMUTE_LIBRARY_UNVERIFIED")
    if combat_params.affix_hard_caps is None or not eff_caps_verified:
        unverified.append("AFFIX_HARD_CAPS_UNVERIFIED_RULE_006")
    elif any(s not in combat_params.affix_hard_caps for s in library_stats):
        unverified.append("MISSING_HARD_CAPS_FOR_LIBRARY_STATS")

    if provable_upper_bound_fn is None and library_stats:
        if monotonic_non_decreasing_stats is None:
            unverified.append("MAX_AFFIX_MONOTONICITY_UNPROVEN")
        else:
            non_mono = sorted(
                s for s in library_stats if s not in monotonic_non_decreasing_stats
            )
            if non_mono:
                unverified.append(f"NON_MONOTONIC_INTERACTION_UNPROVEN:{','.join(non_mono)}")

    cooldown_days = float(rule_pack.transmute_cooldown_days)
    time_allowed_steps = (
        1 + int(proof_scope.time_or_cooldown_horizon_days // cooldown_days)
        if cooldown_days > 0
        else 1
    )
    reachable_steps = max(0, min(budget_transmute_stones, time_allowed_steps))

    if unverified or reachable_steps == 0:
        reasons = (
            tuple(dict.fromkeys(unverified))
            if unverified
            else ("NO_REACHABLE_STEPS_IN_SCOPE",)
        )
        return _degraded_verdict(
            equipment_id=equipment.equipment_id,
            proof_scope=proof_scope,
            baseline_score=baseline_score,
            empirical_95_score=None,
            unverified_assumptions=reasons,
            upper_bound_breakdown=(),
            explanation=(
                "缺少已验证词库、合法硬上限或单调上界证明，降级为条件止损提示，"
                f"禁止输出 HARD_STOP_LOSS（未验证项：{', '.join(reasons)}）。"
            ),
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

    def _trial_with_stat(stat_id: str, factor: float) -> tuple[Equipment, float]:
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
        return replace(equipment, affixes=tuple(new_affixes)), cap_val

    def _eval_stat_bounds(
        stat_id: str,
    ) -> tuple[float | None, float | None, str | None]:
        eq_95, cap_val = _trial_with_stat(stat_id, 0.95)
        eq_100, _ = _trial_with_stat(stat_id, 1.0)
        s95 = score_equipment_fn(eq_95)
        s100 = score_equipment_fn(eq_100)
        if not _is_valid_score(s95) or not _is_valid_score(s100):
            return None, None, "SCORE_MISSING_OR_UNDEFINED"
        assert s95 is not None and s100 is not None
        if provable_upper_bound_fn is not None:
            oracle_ub = provable_upper_bound_fn(equipment, ((stat_id, 0.0, cap_val),))
            if not _is_valid_score(oracle_ub):
                return None, None, "SCORE_MISSING_OR_UNDEFINED"
            assert oracle_ub is not None
            return s95, max(oracle_ub, s95, s100), None
        s0 = score_equipment_fn(_trial_with_stat(stat_id, 0.0)[0])
        s50 = score_equipment_fn(_trial_with_stat(stat_id, 0.5)[0])
        if not _is_valid_score(s0) or not _is_valid_score(s50):
            return None, None, "SCORE_MISSING_OR_UNDEFINED"
        assert s0 is not None and s50 is not None
        if max(s0, s50, s95) > s100 + 1e-9:
            return s95, None, "NON_MONOTONIC_SCORE_COUNTEREXAMPLE_DETECTED"
        return s95, s100, None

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
    step1_best_95 = float("-inf")
    step1_best_ub = float("-inf")
    for s in step1_pool:
        s95_val, ub_val, err_code = _eval_stat_bounds(s)
        if err_code is not None:
            return _degraded_verdict(
                equipment_id=equipment.equipment_id,
                proof_scope=proof_scope,
                baseline_score=baseline_score,
                empirical_95_score=s95_val,
                unverified_assumptions=(err_code,),
                upper_bound_breakdown=(),
                explanation=(
                    f"转律候选词条 {s} 触发上界证明失败（{err_code}），"
                    "禁止输出 HARD_STOP_LOSS。"
                ),
            )
        assert s95_val is not None and ub_val is not None
        step1_best_95 = max(step1_best_95, s95_val)
        step1_best_ub = max(step1_best_ub, ub_val)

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
        ub_label = f"{step1_best_ub:.2f}" if step1_pool else "无（当前池空）"
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.CONDITIONAL_STOP_WARNING,
            proof_scope=scoped_single,
            baseline_score=baseline_score,
            empirical_95_score=step1_best_95 if step1_pool else None,
            provable_upper_bound_score=step1_best_ub if step1_pool else None,
            unverified_assumptions=reasons,
            upper_bound_breakdown=(
                f"仅检查第 1 次转律修正（候选 {list(step1_pool)}，100%上界={ub_label}），"
                f"未覆盖当前预算/时间窗口内允许的共 {reachable_steps} 次修正。",
            ),
            explanation=(
                f"仅证明第 1 次修正上界 {ub_label} vs 基准 {baseline_score:.2f}，"
                f"但当前预算与 {proof_scope.time_or_cooldown_horizon_days:.0f} 天窗口允许最多 "
                f"{reachable_steps} 次修正；禁止输出覆盖整件或本轮范围的 HARD_STOP_LOSS，"
                "已降级为条件止损提示（covered_scope='single_next_correction_only'）。"
            ),
        )

    # Full multi-step BFS across 1..reachable_steps
    queue: deque[tuple[int, str | None, frozenset[str]]] = deque([(0, cur_slot_stat, init_hist)])
    visited: set[tuple[int, str | None, frozenset[str]]] = {(0, cur_slot_stat, init_hist)}
    best_95 = float("-inf")
    best_ub = float("-inf")
    best_stat_found: tuple[int, str] | None = None

    while queue:
        step_idx, slot_stat, hist = queue.popleft()
        if step_idx >= reachable_steps:
            continue
        pool, effective_hist = _step_candidates(slot_stat, hist)
        for rolled in pool:
            s95_val, ub_val, err_code = _eval_stat_bounds(rolled)
            if err_code is not None:
                return _degraded_verdict(
                    equipment_id=equipment.equipment_id,
                    proof_scope=proof_scope,
                    baseline_score=baseline_score,
                    empirical_95_score=s95_val,
                    unverified_assumptions=(err_code,),
                    upper_bound_breakdown=(),
                    explanation=(
                        f"转律多步候选 {rolled} 触发上界证明失败（{err_code}），"
                        "禁止输出 HARD_STOP_LOSS。"
                    ),
                )
            assert s95_val is not None and ub_val is not None
            if s95_val > best_95:
                best_95 = s95_val
            if ub_val > best_ub:
                best_ub = ub_val
                best_stat_found = (step_idx + 1, rolled)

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
        f"95%情景最高={best_95:.2f}，可证明合法上界最高={best_ub:.2f}"
        + (f"（第 {best_stat_found[0]} 步可达 {best_stat_found[1]}）" if best_stat_found else ""),
    )

    if best_ub <= baseline_score + 1e-9:
        return StopLossVerdict(
            equipment_id=equipment.equipment_id,
            status=StopLossStatus.HARD_STOP_LOSS,
            proof_scope=full_scope,
            baseline_score=baseline_score,
            empirical_95_score=best_95,
            provable_upper_bound_score=best_ub,
            unverified_assumptions=(),
            upper_bound_breakdown=breakdown,
            explanation=(
                f"已完整展开范围内全部 {reachable_steps} 步合法转律修正可达状态，"
                f"可证明合法上界 {best_ub:.2f} <= 基准 {baseline_score:.2f}，"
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
        provable_upper_bound_score=best_ub,
        unverified_assumptions=(),
        upper_bound_breakdown=breakdown,
        explanation=(
            f"在 {reachable_steps} 步合法可达范围内存在反超基准的状态"
            f"（可证明合法上界 {best_ub:.2f} > 基准 {baseline_score:.2f}），"
            "禁止输出 HARD_STOP_LOSS。"
        ),
    )

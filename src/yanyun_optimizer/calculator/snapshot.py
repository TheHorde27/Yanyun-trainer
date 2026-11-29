"""Complete loadout snapshot aggregation, base derivation, and graded evaluation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from yanyun_optimizer.calculator.combat_math import (
    clamp_multiplier,
    compute_affinity_rate,
    compute_crit_rate,
    compute_expected_damage_score,
    compute_four_outcome_weights,
    compute_penetration_multiplier,
    compute_precision_rates,
    infer_resistance_r_from_precision,
)
from yanyun_optimizer.calculator.models import (
    FIVE_STAT_IDS,
    NON_NEGATIVE_BASE_STATS,
    RATE_STAT_ALIASES,
    CombatParameters,
    DeltaComparisonResult,
    DerivedBaseResult,
    EffectivePanel,
    EvaluationTier,
    SnapshotEvaluation,
)
from yanyun_optimizer.domain.enums import (
    BaselineMode,
    LifecycleStatus,
    LoadoutSlotKey,
    SceneType,
)
from yanyun_optimizer.domain.models import BaseStatSnapshot, Equipment, EquipmentAffix, Loadout
from yanyun_optimizer.rules.loader import RulePack

LEFT_ATTACK_SLOTS: frozenset[LoadoutSlotKey] = frozenset(
    {
        LoadoutSlotKey.MAIN_WEAPON,
        LoadoutSlotKey.SUB_WEAPON,
        LoadoutSlotKey.RING,
        LoadoutSlotKey.PENDANT,
    }
)
RIGHT_ARMOR_SLOTS: frozenset[LoadoutSlotKey] = frozenset(
    {
        LoadoutSlotKey.HEAD,
        LoadoutSlotKey.CHEST,
        LoadoutSlotKey.LEG,
        LoadoutSlotKey.WRIST,
    }
)

DECIMAL_PERCENT_STATS: frozenset[str] = frozenset(
    {
        "precision_rate",
        "white_precision",
        "crit_rate",
        "white_crit",
        "affinity_rate",
        "white_affinity",
        "direct_crit_rate",
        "direct_affinity_rate",
        "skill_crit_rate",
        "skill_affinity_rate",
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


def normalize_affix_stat_and_value(affix: EquipmentAffix) -> tuple[str, float]:
    """Map an affix to its canonical stat key and normalized numeric value."""
    canonical = RATE_STAT_ALIASES.get(affix.stat_id, affix.stat_id)
    val = float(affix.value)
    if affix.unit == "percent" or (
        affix.unit != "ratio" and canonical in DECIMAL_PERCENT_STATS and abs(val) > 1.5
    ):
        val = val / 100.0
    return canonical, val


def _apply_five_stat_conversion(
    totals: dict[str, float],
    five_stat_coeffs: Mapping[str, Mapping[str, float]] | None,
) -> None:
    """Apply explicit five-stat conversion table if verified/provided; never fabricate."""
    if five_stat_coeffs is None:
        return
    for five_stat, coeff_map in five_stat_coeffs.items():
        amount = totals.get(five_stat, 0.0)
        if abs(amount) <= 1e-12:
            continue
        for target_stat, factor in coeff_map.items():
            totals[target_stat] = totals.get(target_stat, 0.0) + amount * factor


def aggregate_loadout_gear_stats(
    loadout: Loadout,
    equipments_by_id: Mapping[str, Equipment],
    combat_params: CombatParameters | None = None,
) -> tuple[dict[str, float], tuple[str, ...], dict[str, dict[str, int]], tuple[str, ...]]:
    """Aggregate ONLY actively equipped IN_INVENTORY slots of `loadout` (AC-003, AC-029).

    Unequipped items (even graduated) never contribute to `gear_totals`.
    """
    totals: dict[str, float] = defaultdict(float)
    active_ids: list[str] = []
    left_sets: dict[str, int] = defaultdict(int)
    right_sets: dict[str, int] = defaultdict(int)
    active_set_bonuses: list[str] = []

    for slot in loadout.slots:
        eq = equipments_by_id.get(slot.equipment_id)
        if eq is None or eq.lifecycle_status != LifecycleStatus.IN_INVENTORY:
            continue
        active_ids.append(eq.equipment_id)
        for affix in eq.affixes:
            stat_key, val = normalize_affix_stat_and_value(affix)
            totals[stat_key] += val

        if slot.selected_set_id is not None and slot.selected_set_id in eq.unlocked_set_ids:
            if slot.slot_key in LEFT_ATTACK_SLOTS:
                left_sets[slot.selected_set_id] += 1
            elif slot.slot_key in RIGHT_ARMOR_SLOTS:
                right_sets[slot.selected_set_id] += 1

    # Apply configured set 2pc / 4pc bonuses (empty in CN 115 unless supplied/verified)
    params = combat_params or CombatParameters()
    for group_label, set_counts in (("left", left_sets), ("right", right_sets)):
        for set_id, count in sorted(set_counts.items()):
            if count >= 2:
                active_set_bonuses.append(f"{group_label}:{set_id}:2pc")
                for stat_k, bonus_v in params.set_2pc_bonuses.get(set_id, {}).items():
                    totals[stat_k] += bonus_v
            if count >= 4:
                active_set_bonuses.append(f"{group_label}:{set_id}:4pc")
                for stat_k, bonus_v in params.set_4pc_bonuses.get(set_id, {}).items():
                    totals[stat_k] += bonus_v

    set_summary = {
        "left": dict(sorted(left_sets.items())),
        "right": dict(sorted(right_sets.items())),
    }
    return dict(totals), tuple(active_ids), set_summary, tuple(active_set_bonuses)


def format_set_shape(set_counts: Mapping[str, int], *, group_size: int = 4) -> str:
    """Describe a 4-slot set group shape such as '4', '2+2', '2+1+1', or '1+1+1+1'."""
    counts = sorted((c for c in set_counts.values() if c > 0), reverse=True)
    assigned = sum(counts)
    if assigned < group_size:
        counts.extend([1] * (group_size - assigned))
    return "+".join(str(c) for c in counts)


def derive_base_panel(
    observed_panel: Mapping[str, float],
    bound_loadout: Loadout,
    equipments_by_id: Mapping[str, Equipment],
    combat_params: CombatParameters | None = None,
) -> DerivedBaseResult:
    """Derive gear-free character base panel by subtracting bound loadout totals (AC-009).

    Prevents double-counting equipped gear and rejects negative residuals with DELTA_ONLY fallback.
    """
    gear_totals, _, _, _ = aggregate_loadout_gear_stats(
        bound_loadout, equipments_by_id, combat_params
    )
    # Include five-stat derived contributions from gear if conversion table is configured
    gear_with_five = dict(gear_totals)
    if combat_params is not None and combat_params.five_stat_coeffs is not None:
        _apply_five_stat_conversion(gear_with_five, combat_params.five_stat_coeffs)

    normalized_observed: dict[str, float] = {}
    for raw_k, raw_v in observed_panel.items():
        canon_k = RATE_STAT_ALIASES.get(raw_k, raw_k)
        normalized_observed[canon_k] = float(raw_v)

    derived: dict[str, float] = {}
    neg_stats: list[str] = []
    all_keys = sorted(set(normalized_observed.keys()) | set(gear_with_five.keys()))
    for key in all_keys:
        if key in {
            "eff_precision",
            "eff_crit",
            "eff_affinity",
            "resistance_r",
            "pre_cap_precision",
        }:
            continue
        obs_v = normalized_observed.get(key, 0.0)
        gear_v = gear_with_five.get(key, 0.0)
        if key in normalized_observed:
            residual = obs_v - gear_v
            derived[key] = residual
            if key in NON_NEGATIVE_BASE_STATS and residual < -1e-6:
                neg_stats.append(key)
        else:
            derived[key] = 0.0

    if neg_stats:
        return DerivedBaseResult(
            ok=False,
            derived_base_panel={},
            gear_contribution=gear_with_five,
            negative_residual_stats=tuple(sorted(neg_stats)),
            fallback_to_delta_only=True,
            warnings=(
                f"Observed panel is smaller than bound loadout gear on stats {sorted(neg_stats)}; "
                "falling back to DELTA_ONLY to avoid corrupted baseline.",
            ),
        )
    return DerivedBaseResult(
        ok=True,
        derived_base_panel=derived,
        gear_contribution=gear_with_five,
        negative_residual_stats=(),
        fallback_to_delta_only=False,
        warnings=(),
    )


def _resolve_evaluation_tier(
    loadout: Loadout,
    rule_pack: RulePack,
    *,
    has_missing_critical_params: bool,
) -> tuple[str, EvaluationTier]:
    """Determine honest evidence-graded EvaluationTier (never promotes to Tier 1)."""
    num_status, tier_cap = rule_pack.get_validation_metadata(loadout)
    if loadout.scene == SceneType.PVP_ZHIGE:
        return num_status, EvaluationTier.TIER_3_TRANSPARENT_PROXY
    if tier_cap == "TIER_2_STATIC" and not has_missing_critical_params:
        return num_status, EvaluationTier.TIER_2_STATIC_MODEL
    return num_status, EvaluationTier.TIER_3_TRANSPARENT_PROXY


def _resolve_resistance_r(
    observed_panel: Mapping[str, float],
    combat_params: CombatParameters,
    white_precision: float | None,
) -> float | None:
    if combat_params.resistance_r is not None:
        return combat_params.resistance_r
    if "resistance_r" in observed_panel:
        return float(observed_panel["resistance_r"])
    if white_precision is not None and "eff_precision" in observed_panel:
        return infer_resistance_r_from_precision(
            white_precision, float(observed_panel["eff_precision"])
        )
    return None


def _compute_elem_attack(totals: Mapping[str, float], attribute_family: str) -> float:
    family_stat = f"{attribute_family}_atk"
    return (
        totals.get(family_stat, 0.0)
        + totals.get("all_elem_atk", 0.0)
        + totals.get("wuxiang_atk", 0.0)
        + 0.5 * (totals.get("min_elem_atk", 0.0) + totals.get("max_elem_atk", 0.0))
    )


def evaluate_loadout_snapshot(
    loadout: Loadout,
    equipments_by_id: Mapping[str, Equipment],
    *,
    rule_pack: RulePack,
    base_snapshot: BaseStatSnapshot | None = None,
    bound_loadout: Loadout | None = None,
    combat_params: CombatParameters | None = None,
) -> SnapshotEvaluation:
    """Evaluate a complete loadout snapshot under DERIVED_BASE, PARTIAL_BASELINE, or DELTA_ONLY.

    - Only actively equipped IN_INVENTORY slots contribute (AC-003).
    - Never double-counts observed panel and equipped gear (AC-009).
    - Clamped 100% effective precision in PARTIAL_BASELINE without pre-cap white value cannot
      prove overflow or safe precision downgrade (AC-052).
    - Missing baseline (DELTA_ONLY) preserves stat diffs, set changes, and protection while
      pausing threshold-dependent scores (AC-048).
    """
    params = combat_params or CombatParameters()
    gear_totals, active_ids, set_summary, active_set_bonuses = aggregate_loadout_gear_stats(
        loadout, equipments_by_id, params
    )
    num_status, _ = rule_pack.get_validation_metadata(loadout)
    pending: list[str] = []
    capabilities: list[str] = [
        "DETERMINISTIC_STAT_DELTAS",
        "SET_ACTIVATION_CHANGES",
        "UNLOCKED_SET_VALIDATION",
        "MATERIAL_PROTECTION_FILTERING",
    ]
    overflow_diag: dict[str, Any] = {}

    if params.five_stat_coeffs is None and any(
        abs(gear_totals.get(s, 0.0)) > 1e-12 for s in FIVE_STAT_IDS
    ):
        pending.append("MISSING_FIVE_STAT_COEFFICIENTS_115")

    if not params.set_4pc_bonuses and any(
        cnt >= 4 for grp in set_summary.values() for cnt in grp.values()
    ):
        pending.append("MISSING_SET_BONUS_NUMBERS_115")

    # 1. DELTA_ONLY mode (no baseline snapshot or explicitly DELTA_ONLY)
    if base_snapshot is None or base_snapshot.mode == BaselineMode.DELTA_ONLY:
        pending.extend(
            [
                "MISSING_BASELINE_PANEL_PRECISION",
                "MISSING_BASELINE_PANEL_CRIT_AFFINITY",
                "MISSING_BASELINE_PANEL_PENETRATION",
            ]
        )
        return SnapshotEvaluation(
            loadout_id=loadout.loadout_id,
            path_id=loadout.path_id,
            baseline_mode=BaselineMode.DELTA_ONLY,
            evaluation_tier=EvaluationTier.DELTA_ONLY_NO_SCORE,
            numeric_validation_status=num_status,
            score=None,
            effective_panel=None,
            gear_totals=gear_totals,
            active_equipment_ids=active_ids,
            set_summary=set_summary,
            active_set_bonuses=active_set_bonuses,
            overflow_diagnostics=overflow_diag,
            computable_capabilities=tuple(dict.fromkeys(capabilities)),
            pending_verification_reasons=tuple(dict.fromkeys(pending)),
            is_synthetic_model=params.is_synthetic,
        )

    # 2. Construct non-double-counted total raw stats for DERIVED_BASE or PARTIAL_BASELINE
    total_stats: dict[str, float] = defaultdict(float)
    obs = {
        RATE_STAT_ALIASES.get(k, k): float(v) for k, v in base_snapshot.observed_panel.items()
    }
    gear_with_five = dict(gear_totals)
    _apply_five_stat_conversion(gear_with_five, params.five_stat_coeffs)

    if base_snapshot.mode == BaselineMode.DERIVED_BASE:
        if base_snapshot.derived_base_panel:
            base_panel = {
                RATE_STAT_ALIASES.get(k, k): float(v)
                for k, v in base_snapshot.derived_base_panel.items()
            }
        else:
            ref_loadout = bound_loadout if bound_loadout is not None else loadout
            derived_res = derive_base_panel(obs, ref_loadout, equipments_by_id, params)
            if not derived_res.ok:
                pending.append("NEGATIVE_BASE_RESIDUAL_FALLBACK_DELTA_ONLY")
                pending.extend(
                    [
                        "MISSING_BASELINE_PANEL_PRECISION",
                        "MISSING_BASELINE_PANEL_CRIT_AFFINITY",
                        "MISSING_BASELINE_PANEL_PENETRATION",
                    ]
                )
                return SnapshotEvaluation(
                    loadout_id=loadout.loadout_id,
                    path_id=loadout.path_id,
                    baseline_mode=BaselineMode.DELTA_ONLY,
                    evaluation_tier=EvaluationTier.DELTA_ONLY_NO_SCORE,
                    numeric_validation_status=num_status,
                    score=None,
                    effective_panel=None,
                    gear_totals=gear_totals,
                    active_equipment_ids=active_ids,
                    set_summary=set_summary,
                    active_set_bonuses=active_set_bonuses,
                    overflow_diagnostics={
                        "negative_residual_stats": list(derived_res.negative_residual_stats)
                    },
                    computable_capabilities=tuple(dict.fromkeys(capabilities)),
                    pending_verification_reasons=tuple(dict.fromkeys(pending)),
                    is_synthetic_model=params.is_synthetic,
                )
            base_panel = derived_res.derived_base_panel

        for k, v in base_panel.items():
            total_stats[k] += v
        for k, v in gear_with_five.items():
            total_stats[k] += v
        capabilities.append("DERIVED_BASE_ANTI_DOUBLE_COUNT")
    else:
        # PARTIAL_BASELINE: apply ONLY delta vs bound_loadout on top of observed partial panel
        ref_loadout = bound_loadout if bound_loadout is not None else loadout
        ref_gear_raw, _, _, _ = aggregate_loadout_gear_stats(ref_loadout, equipments_by_id, params)
        ref_gear = dict(ref_gear_raw)
        _apply_five_stat_conversion(ref_gear, params.five_stat_coeffs)

        for k, v in obs.items():
            total_stats[k] = v
        delta_keys = set(gear_with_five.keys()) | set(ref_gear.keys())
        for k in delta_keys:
            delta_v = gear_with_five.get(k, 0.0) - ref_gear.get(k, 0.0)
            if k in total_stats or abs(delta_v) > 1e-12:
                total_stats[k] = total_stats.get(k, 0.0) + delta_v
        capabilities.append("PARTIAL_BASELINE_DELTA_PROJECTION")

    # 3. Resolve white->yellow conversion & AC-052 clamped effective precision check
    has_white_prec = (
        "white_precision" in obs
        or base_snapshot.mode == BaselineMode.DERIVED_BASE
    )
    white_prec: float | None = total_stats.get("white_precision") if has_white_prec else None
    r_used = _resolve_resistance_r(obs, params, white_prec)

    pre_cap_prec: float | None = None
    eff_prec: float | None = None
    if white_prec is not None and r_used is not None:
        pre_cap_prec, eff_prec = compute_precision_rates(
            white_prec,
            r_used,
            cap=rule_pack.effective_rate_caps.get("precision", 1.0),
        )
        overflow_diag["precision_overflow"] = max(0.0, pre_cap_prec - 1.0)
        overflow_diag["can_prove_precision_overflow"] = True
        overflow_diag["precision_clamped_without_pre_cap"] = False
        capabilities.append("EXACT_PRECISION_CAP_DIAGNOSIS")
    elif "pre_cap_precision" in obs:
        ref_loadout = bound_loadout if bound_loadout is not None else loadout
        ref_gear_raw, _, _, _ = aggregate_loadout_gear_stats(ref_loadout, equipments_by_id, params)
        delta_wp = gear_with_five.get("white_precision", 0.0) - ref_gear_raw.get(
            "white_precision", 0.0
        )
        if abs(delta_wp) > 1e-12 and r_used is None:
            pending.append("MISSING_RESISTANCE_R_CN_115")
            overflow_diag["can_prove_precision_overflow"] = False
        else:
            adj = delta_wp / (1.0 + r_used) if r_used is not None else 0.0
            pre_cap_prec = obs["pre_cap_precision"] + adj
            eff_prec = max(0.0, min(1.0, pre_cap_prec))
            overflow_diag["precision_overflow"] = max(0.0, pre_cap_prec - 1.0)
            overflow_diag["can_prove_precision_overflow"] = True
            overflow_diag["precision_clamped_without_pre_cap"] = False
            capabilities.append("EXACT_PRECISION_CAP_DIAGNOSIS")
    elif "eff_precision" in obs:
        obs_eff_p = obs["eff_precision"]
        ref_ld_p = bound_loadout if bound_loadout is not None else loadout
        ref_gear_p, _, _, _ = aggregate_loadout_gear_stats(ref_ld_p, equipments_by_id, params)
        ref_gear_p_five = dict(ref_gear_p)
        _apply_five_stat_conversion(ref_gear_p_five, params.five_stat_coeffs)
        delta_wp_p = gear_with_five.get("white_precision", 0.0) - ref_gear_p_five.get(
            "white_precision", 0.0
        )
        if obs_eff_p >= 1.0 - 1e-9:
            # AC-052: Clamped 100% display alone CANNOT prove overflow or safe drop!
            overflow_diag["precision_clamped_without_pre_cap"] = True
            overflow_diag["can_prove_precision_overflow"] = False
            pending.append("CLAMPED_EFFECTIVE_PRECISION_CANNOT_PROVE_OVERFLOW")
            # Dropping precision without pre-cap white value leaves effective precision unknown
            eff_prec = None if delta_wp_p < -1e-9 else 1.0
        else:
            overflow_diag["precision_clamped_without_pre_cap"] = False
            overflow_diag["can_prove_precision_overflow"] = False
            if abs(delta_wp_p) > 1e-9 and r_used is not None:
                eff_prec = max(0.0, min(1.0, obs_eff_p + delta_wp_p / (1.0 + r_used)))
            elif abs(delta_wp_p) > 1e-9:
                eff_prec = None
                pending.append("MISSING_RESISTANCE_R_CN_115")
            else:
                eff_prec = max(0.0, min(1.0, obs_eff_p))
                if r_used is None:
                    pending.append("MISSING_RESISTANCE_R_CN_115")
    else:
        pending.append("MISSING_BASELINE_PANEL_PRECISION")
        overflow_diag["can_prove_precision_overflow"] = False

    # Crit & Affinity rates
    white_crit: float | None = (
        total_stats.get("white_crit")
        if ("white_crit" in obs or base_snapshot.mode == BaselineMode.DERIVED_BASE)
        else None
    )
    white_aff: float | None = (
        total_stats.get("white_affinity")
        if ("white_affinity" in obs or base_snapshot.mode == BaselineMode.DERIVED_BASE)
        else None
    )

    eff_crit: float | None = None
    eff_aff: float | None = None
    if white_crit is not None and r_used is not None:
        pre_c, eff_crit = compute_crit_rate(
            white_crit,
            r_used,
            skill_crit=total_stats.get("skill_crit_rate", 0.0),
            direct_crit=total_stats.get("direct_crit_rate", 0.0),
            cap=rule_pack.effective_rate_caps.get("crit", 0.80),
        )
        overflow_diag["crit_overflow"] = max(0.0, pre_c - 0.80)
    elif "eff_crit" in obs:
        eff_crit = obs["eff_crit"]
        if eff_crit >= 0.80 - 1e-9 and white_crit is None:
            pending.append("CLAMPED_EFFECTIVE_CRIT_CANNOT_PROVE_OVERFLOW")
    else:
        pending.append("MISSING_BASELINE_PANEL_CRIT_AFFINITY")

    if white_aff is not None and r_used is not None:
        pre_a, eff_aff = compute_affinity_rate(
            white_aff,
            r_used,
            skill_affinity=total_stats.get("skill_affinity_rate", 0.0),
            direct_affinity=total_stats.get("direct_affinity_rate", 0.0),
            cap=rule_pack.effective_rate_caps.get("affinity", 0.40),
        )
        overflow_diag["affinity_overflow"] = max(0.0, pre_a - 0.40)
    elif "eff_affinity" in obs:
        eff_aff = obs["eff_affinity"]
        if eff_aff >= 0.40 - 1e-9 and white_aff is None:
            pending.append("CLAMPED_EFFECTIVE_AFFINITY_CANNOT_PROVE_OVERFLOW")
    else:
        pending.append("MISSING_BASELINE_PANEL_CRIT_AFFINITY")

    if r_used is None:
        pending.append("MISSING_RESISTANCE_R_CN_115")

    # 4. Physical/Elemental attack, penetration, multipliers & score
    min_atk = total_stats.get("min_phys_atk", 0.0)
    max_atk = total_stats.get("max_phys_atk", 0.0)
    eff_min_atk = min(min_atk, max_atk) if max_atk > 0 else min_atk
    overflow_diag["min_exceeds_max_attack"] = min_atk > max_atk + 1e-9

    family = rule_pack.get_attribute_family_for_loadout(loadout)
    elem_atk = _compute_elem_attack(total_stats, family)

    bounds = rule_pack.multiplier_bounds
    crit_mult = clamp_multiplier(
        params.crit_mult_base + total_stats.get("crit_dmg_bonus", 0.0),
        bounds.get("crit_min", 1.35),
        bounds.get("crit_max", 2.50),
    )
    affinity_mult = clamp_multiplier(
        params.affinity_mult_base + total_stats.get("affinity_dmg_bonus", 0.0),
        bounds.get("affinity_min", 1.20),
        bounds.get("affinity_max", 2.30),
    )

    net_phys_pen = total_stats.get("phys_pen", 0.0) - params.boss_phys_res
    net_elem_pen = total_stats.get("elem_pen", 0.0) - params.boss_elem_res
    phys_pen_mult = compute_penetration_multiplier(net_phys_pen)
    elem_pen_mult = compute_penetration_multiplier(net_elem_pen)

    additive_dmg_mult = (
        1.0
        + total_stats.get("all_martial_dmg", 0.0)
        + total_stats.get("weapon_dmg", 0.0)
        + total_stats.get("boss_dmg", 0.0)
        + total_stats.get("all_mystic_dmg_bonus", 0.0)
        + total_stats.get("general_dmg", 0.0)
    )
    dingyin_skill_mult = 1.0 + total_stats.get("dingyin_skill_mult", 0.0)

    graze_p: float | None = None
    normal_p: float | None = None
    actual_crit_p: float | None = None
    crit_crowded = False
    score: float | None = None

    can_score_combat = (
        eff_prec is not None
        and eff_crit is not None
        and eff_aff is not None
        and (max_atk > 0.0 or elem_atk > 0.0)
    )
    if can_score_combat:
        assert eff_prec is not None and eff_crit is not None and eff_aff is not None
        graze_p, normal_p, actual_crit_p, aff_p, crit_crowded = compute_four_outcome_weights(
            eff_prec, eff_crit, eff_aff, avoid_graze=params.avoid_graze
        )
        overflow_diag["crit_crowded_out"] = crit_crowded
        score = compute_expected_damage_score(
            min_phys_atk=min_atk,
            max_phys_atk=max_atk,
            elem_atk=elem_atk,
            elem_atk_weight=params.elem_atk_weight,
            graze_p=graze_p,
            normal_p=normal_p,
            crit_p=actual_crit_p,
            affinity_p=aff_p,
            crit_mult=crit_mult,
            affinity_mult=affinity_mult,
            phys_pen_mult=phys_pen_mult,
            elem_pen_mult=elem_pen_mult,
            additive_dmg_mult=additive_dmg_mult,
            dingyin_skill_mult=dingyin_skill_mult,
        )
        capabilities.append("EXPECTED_DAMAGE_SCORE_COMPUTED")
    else:
        overflow_diag["crit_crowded_out"] = False

    missing_critical = bool(
        {"MISSING_RESISTANCE_R_CN_115", "MISSING_FIVE_STAT_COEFFICIENTS_115"} & set(pending)
    )
    num_status, eval_tier = _resolve_evaluation_tier(
        loadout, rule_pack, has_missing_critical_params=missing_critical
    )
    if score is None:
        eval_tier = EvaluationTier.DELTA_ONLY_NO_SCORE

    five_stats = {s: total_stats.get(s, 0.0) for s in sorted(FIVE_STAT_IDS)}
    panel = EffectivePanel(
        min_phys_atk=min_atk,
        max_phys_atk=max_atk,
        effective_min_phys_atk=eff_min_atk,
        elem_atk=elem_atk,
        white_precision=white_prec,
        white_crit=white_crit,
        white_affinity=white_aff,
        pre_cap_precision=pre_cap_prec,
        eff_precision=eff_prec,
        eff_crit=eff_crit,
        eff_affinity=eff_aff,
        graze_rate=graze_p,
        actual_crit_rate=actual_crit_p,
        normal_rate=normal_p,
        crit_crowded_out=crit_crowded,
        crit_mult=crit_mult,
        affinity_mult=affinity_mult,
        net_phys_pen=net_phys_pen,
        phys_pen_mult=phys_pen_mult,
        net_elem_pen=net_elem_pen,
        elem_pen_mult=elem_pen_mult,
        additive_dmg_mult=additive_dmg_mult,
        dingyin_skill_mult=dingyin_skill_mult,
        resistance_r_used=r_used,
        five_stats=five_stats,
        hp=total_stats.get("hp", 0.0),
        outer_def=total_stats.get("outer_def", 0.0),
    )

    return SnapshotEvaluation(
        loadout_id=loadout.loadout_id,
        path_id=loadout.path_id,
        baseline_mode=base_snapshot.mode,
        evaluation_tier=eval_tier,
        numeric_validation_status=num_status,
        score=score,
        effective_panel=panel,
        gear_totals=gear_totals,
        active_equipment_ids=active_ids,
        set_summary=set_summary,
        active_set_bonuses=active_set_bonuses,
        overflow_diagnostics=overflow_diag,
        computable_capabilities=tuple(dict.fromkeys(capabilities)),
        pending_verification_reasons=tuple(dict.fromkeys(pending)),
        is_synthetic_model=params.is_synthetic,
    )


def compare_loadouts_delta(
    current_loadout: Loadout,
    candidate_loadout: Loadout,
    equipments_by_id: Mapping[str, Equipment],
    *,
    rule_pack: RulePack,
    base_snapshot: BaseStatSnapshot | None = None,
    combat_params: CombatParameters | None = None,
) -> DeltaComparisonResult:
    """Compare two loadouts, enforcing AC-048 (DELTA_ONLY) and AC-052 (clamped precision)."""
    cur_eval = evaluate_loadout_snapshot(
        current_loadout,
        equipments_by_id,
        rule_pack=rule_pack,
        base_snapshot=base_snapshot,
        bound_loadout=current_loadout,
        combat_params=combat_params,
    )
    cand_eval = evaluate_loadout_snapshot(
        candidate_loadout,
        equipments_by_id,
        rule_pack=rule_pack,
        base_snapshot=base_snapshot,
        bound_loadout=current_loadout,
        combat_params=combat_params,
    )

    all_keys = sorted(set(cur_eval.gear_totals.keys()) | set(cand_eval.gear_totals.keys()))
    stat_deltas: dict[str, float] = {}
    for k in all_keys:
        diff = cand_eval.gear_totals.get(k, 0.0) - cur_eval.gear_totals.get(k, 0.0)
        if abs(diff) > 1e-12:
            stat_deltas[k] = round(diff, 8)

    set_changes: dict[str, dict[str, int]] = {"left": {}, "right": {}}
    for grp in ("left", "right"):
        keys = set(cur_eval.set_summary[grp].keys()) | set(cand_eval.set_summary[grp].keys())
        for sid in sorted(keys):
            diff_c = cand_eval.set_summary[grp].get(sid, 0) - cur_eval.set_summary[grp].get(sid, 0)
            if diff_c != 0:
                set_changes[grp][sid] = diff_c

    pending = list(
        dict.fromkeys(
            (*cur_eval.pending_verification_reasons, *cand_eval.pending_verification_reasons)
        )
    )

    # AC-052 precision drop safety check
    delta_white_prec = stat_deltas.get("white_precision", 0.0)
    precision_drop_safe: bool | None = None
    if delta_white_prec < -1e-9:
        if cur_eval.overflow_diagnostics.get("precision_clamped_without_pre_cap", False):
            precision_drop_safe = None
            if "CLAMPED_EFFECTIVE_PRECISION_CANNOT_PROVE_OVERFLOW" not in pending:
                pending.append("CLAMPED_EFFECTIVE_PRECISION_CANNOT_PROVE_OVERFLOW")
        elif (
            cand_eval.effective_panel is not None
            and cand_eval.effective_panel.pre_cap_precision is not None
            and cur_eval.effective_panel is not None
            and cur_eval.effective_panel.pre_cap_precision is not None
        ):
            precision_drop_safe = cand_eval.effective_panel.pre_cap_precision >= 1.0 - 1e-9
        else:
            precision_drop_safe = None
            if (
                base_snapshot is None or base_snapshot.mode == BaselineMode.DELTA_ONLY
            ) and "MISSING_BASELINE_PANEL_PRECISION" not in pending:
                pending.append("MISSING_BASELINE_PANEL_PRECISION")

    score_delta: float | None = None
    if (
        cur_eval.score is not None
        and cand_eval.score is not None
        and not (
            delta_white_prec < -1e-9
            and cur_eval.overflow_diagnostics.get("precision_clamped_without_pre_cap", False)
        )
    ):
        score_delta = cand_eval.score - cur_eval.score

    return DeltaComparisonResult(
        current_loadout_id=current_loadout.loadout_id,
        candidate_loadout_id=candidate_loadout.loadout_id,
        stat_deltas=stat_deltas,
        set_changes=set_changes,
        score_delta=score_delta,
        precision_drop_safe=precision_drop_safe,
        pending_verification_reasons=tuple(dict.fromkeys(pending)),
        computable_capabilities=cand_eval.computable_capabilities,
    )

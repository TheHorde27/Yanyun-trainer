"""Pure stdlib deterministic combat math kernel (RULE-010 ~ RULE-013).

Formula structure ported from MIT-licensed where-winds-meet-dps
(commit 362db6e9ebcfff523d5e84fa04444374483826f6, src/engine/formula.ts & panel.ts),
explicitly keeping unverified CN 115-tier numeric parameters externalized.
"""

from __future__ import annotations


def compute_precision_rates(
    white_precision: float,
    resistance_r: float,
    *,
    cap: float = 1.0,
) -> tuple[float, float]:
    """Convert white precision to (pre_cap_rate, effective_capped_rate) via RULE-010.

    Formula: pre_cap = (white_precision - 0.65) / (1 + r) + 0.65, effective = min(pre_cap, 1.0).
    """
    pre_cap = (white_precision - 0.65) / (1.0 + resistance_r) + 0.65
    effective = max(0.0, min(cap, pre_cap))
    return pre_cap, effective


def infer_resistance_r_from_precision(
    white_precision: float,
    eff_precision: float,
) -> float | None:
    """Back-solve resistance r from an unclamped in-game (white, effective) precision pair."""
    if eff_precision >= 1.0 - 1e-9 or eff_precision <= 0.65 + 1e-9:
        return None
    if white_precision <= 0.65 + 1e-9:
        return None
    inferred = (white_precision - 0.65) / (eff_precision - 0.65) - 1.0
    if inferred < -0.99:
        return None
    return inferred


def compute_crit_rate(
    white_crit: float,
    resistance_r: float,
    *,
    skill_crit: float = 0.0,
    direct_crit: float = 0.0,
    cap: float = 0.80,
) -> tuple[float, float]:
    """Convert white crit to (pre_cap_yellow, effective_total) via RULE-010."""
    pre_cap_yellow = white_crit / (1.0 + resistance_r) + skill_crit
    capped_yellow = max(0.0, min(cap, pre_cap_yellow))
    return pre_cap_yellow, capped_yellow + direct_crit


def compute_affinity_rate(
    white_affinity: float,
    resistance_r: float,
    *,
    skill_affinity: float = 0.0,
    direct_affinity: float = 0.0,
    cap: float = 0.40,
) -> tuple[float, float]:
    """Convert white affinity to (pre_cap_yellow, effective_total) via RULE-010."""
    pre_cap_yellow = white_affinity / (1.0 + resistance_r) + skill_affinity
    capped_yellow = max(0.0, min(cap, pre_cap_yellow))
    return pre_cap_yellow, capped_yellow + direct_affinity


def compute_four_outcome_weights(
    eff_precision: float,
    eff_crit: float,
    eff_affinity: float,
    *,
    avoid_graze: float = 0.0,
) -> tuple[float, float, float, float, bool]:
    """Compute (graze_p, normal_p, crit_p, affinity_p, crit_crowded_out) via RULE-011.

    Affinity takes precedence over crit; when eff_crit + eff_affinity > 1 (or exceeds
    non-graze/non-affinity budget), crit is crowded out to available remaining budget.
    """
    p_eff = max(0.0, min(1.0, eff_precision))
    aff_p = max(0.0, min(1.0, eff_affinity))
    graze_p = max(0.0, (1.0 - p_eff) * (1.0 - aff_p) * max(0.0, 1.0 - avoid_graze))
    remaining_after_aff_graze = max(0.0, 1.0 - aff_p - graze_p)
    raw_crit = max(0.0, eff_crit)
    crit_crowded = (raw_crit + aff_p > 1.0 + 1e-12) or (
        raw_crit > remaining_after_aff_graze + 1e-12
    )
    crit_p = min(raw_crit, remaining_after_aff_graze)
    normal_p = max(0.0, 1.0 - aff_p - graze_p - crit_p)
    return graze_p, normal_p, crit_p, aff_p, crit_crowded


def compute_penetration_multiplier(net_penetration: float) -> float:
    """Compute piecewise penetration damage multiplier via RULE-012.

    - n > 0:      1 + n / 200
    - -75 <= n <= 0: 1 + n / 100
    - n < -75:    1 - 4|n| / (4|n| + 100)
    """
    if net_penetration > 0.0:
        return 1.0 + net_penetration / 200.0
    if net_penetration >= -75.0:
        return 1.0 + net_penetration / 100.0
    abs_n = abs(net_penetration)
    return 1.0 - (4.0 * abs_n) / (4.0 * abs_n + 100.0)


def clamp_multiplier(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def compute_expected_damage_score(
    *,
    min_phys_atk: float,
    max_phys_atk: float,
    elem_atk: float,
    elem_atk_weight: float,
    graze_p: float,
    normal_p: float,
    crit_p: float,
    affinity_p: float,
    crit_mult: float,
    affinity_mult: float,
    phys_pen_mult: float,
    elem_pen_mult: float,
    additive_dmg_mult: float,
    dingyin_skill_mult: float,
) -> float:
    """Compute deterministic expected damage score across additive & independent zones."""
    eff_min = min(min_phys_atk, max_phys_atk)
    avg_atk = 0.5 * (eff_min + max_phys_atk)

    phys_expected = (
        graze_p * eff_min * 0.5
        + normal_p * avg_atk
        + crit_p * avg_atk * crit_mult
        + affinity_p * max_phys_atk * affinity_mult
    ) * phys_pen_mult

    elem_expected = max(0.0, elem_atk) * elem_atk_weight * (
        graze_p * 0.5 + normal_p + crit_p * crit_mult + affinity_p * affinity_mult
    ) * elem_pen_mult

    return max(0.0, (phys_expected + elem_expected) * additive_dmg_mult * dingyin_skill_mult)

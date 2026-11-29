"""Pure stdlib exact exhaustive and approximate beam loadout combination search."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

from yanyun_optimizer.calculator.models import CombatParameters, SnapshotEvaluation
from yanyun_optimizer.calculator.snapshot import (
    evaluate_loadout_snapshot,
    format_set_shape,
    normalize_affix_stat_and_value,
)
from yanyun_optimizer.domain.enums import (
    SET_BEARING_SLOT_TYPES,
    SLOT_TYPE_BY_LOADOUT_KEY,
    LifecycleStatus,
    LoadoutSlotKey,
)
from yanyun_optimizer.domain.models import BaseStatSnapshot, Equipment, Loadout, LoadoutSlot
from yanyun_optimizer.rules.loader import RulePack

SLOT_SEARCH_ORDER: tuple[LoadoutSlotKey, ...] = (
    LoadoutSlotKey.MAIN_WEAPON,
    LoadoutSlotKey.SUB_WEAPON,
    LoadoutSlotKey.RING,
    LoadoutSlotKey.PENDANT,
    LoadoutSlotKey.HEAD,
    LoadoutSlotKey.CHEST,
    LoadoutSlotKey.LEG,
    LoadoutSlotKey.WRIST,
    LoadoutSlotKey.BOW,
    LoadoutSlotKey.THUMB_RING,
)

# Non-monotonic or interacting dimensions that MUST be strictly equal for lossless Pareto pruning
NON_MONOTONIC_PRUNE_EQ_STATS: frozenset[str] = frozenset(
    {
        "white_affinity",
        "direct_affinity_rate",
        "skill_affinity_rate",
        "min_phys_atk",
        "jin",
        "agility",
        "shi",
        "body",
        "yu",
    }
)

MONOTONIC_POSITIVE_STATS: frozenset[str] = frozenset(
    {
        "max_phys_atk",
        "white_precision",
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


class OptimalityGuarantee(StrEnum):
    """Explicit optimality guarantee; beam search MUST always be marked APPROXIMATE."""

    EXACT = "EXACT"
    APPROXIMATE = "APPROXIMATE"


@dataclass(frozen=True)
class LoadoutSearchRequest:
    """Inputs for exact exhaustive or approximate beam loadout combination search."""

    base_loadout: Loadout
    equipments: Sequence[Equipment]
    rule_pack: RulePack
    base_snapshot: BaseStatSnapshot | None = None
    bound_loadout: Loadout | None = None
    combat_params: CombatParameters = field(default_factory=CombatParameters)
    pinned_slots: tuple[LoadoutSlotKey, ...] | None = None
    pin_equipment_only_slots: tuple[LoadoutSlotKey, ...] = ()
    min_stat_constraints: Mapping[str, float] = field(default_factory=dict)
    exact_combination_limit: int = 50_000
    beam_width: int = 200
    enable_pareto_pruning: bool = True
    top_k: int = 5


@dataclass(frozen=True)
class LoadoutSearchResult:
    """Deterministic loadout optimization result with explicit EXACT / APPROXIMATE tag."""

    optimality_guarantee: OptimalityGuarantee
    best_loadout: Loadout
    evaluation: SnapshotEvaluation
    total_combinations_estimate: int
    evaluated_combinations: int
    pareto_pruning_applied: bool
    pareto_pruning_disabled_reason: str | None
    set_shape_left: str
    set_shape_right: str
    top_candidates: tuple[tuple[Loadout, SnapshotEvaluation], ...]
    constraints_satisfied: bool = True


@dataclass(frozen=True)
class _SlotChoice:
    slot_key: LoadoutSlotKey
    equipment_id: str | None
    selected_set_id: str | None


def _item_stat_vector(equipment: Equipment) -> dict[str, float]:
    vec: dict[str, float] = {}
    for affix in equipment.affixes:
        k, v = normalize_affix_stat_and_value(affix)
        vec[k] = vec.get(k, 0.0) + v
    return vec


def _strictly_dominates(a_eq: Equipment, b_eq: Equipment) -> bool:
    """Return True iff `a_eq` losslessly dominates `b_eq` under strict non-monotonic equality.

    Protects AC-032: if two items differ on any interacting/non-monotonic stat (such as
    affinity_rate causing crit crowding, min_phys_atk inversion, five-stats, or tier),
    neither can prune the other!
    """
    if a_eq.current_tier != b_eq.current_tier:
        return False
    a_vec = _item_stat_vector(a_eq)
    b_vec = _item_stat_vector(b_eq)
    all_keys = set(a_vec.keys()) | set(b_vec.keys())

    # Any unknown/unclassified stat disables dominance to guarantee zero false pruning
    known_stats = NON_MONOTONIC_PRUNE_EQ_STATS | MONOTONIC_POSITIVE_STATS
    if not all_keys.issubset(known_stats):
        return False

    # All non-monotonic / interacting dimensions must match strictly
    for k in NON_MONOTONIC_PRUNE_EQ_STATS:
        if abs(a_vec.get(k, 0.0) - b_vec.get(k, 0.0)) > 1e-12:
            return False

    strictly_better = False
    for k in MONOTONIC_POSITIVE_STATS:
        av = a_vec.get(k, 0.0)
        bv = b_vec.get(k, 0.0)
        if av < bv - 1e-12:
            return False
        if av > bv + 1e-12:
            strictly_better = True
    return strictly_better


def _apply_strict_pareto_pruning(
    choices: list[_SlotChoice],
    equipments_by_id: Mapping[str, Equipment],
) -> tuple[list[_SlotChoice], bool]:
    """Prune strictly dominated items within identical (selected_set_id, weapon_subtype) groups."""
    groups: dict[tuple[str | None, str | None], list[_SlotChoice]] = {}
    passthrough: list[_SlotChoice] = []
    for ch in choices:
        if ch.equipment_id is None:
            passthrough.append(ch)
            continue
        eq = equipments_by_id[ch.equipment_id]
        key = (ch.selected_set_id, eq.weapon_subtype)
        groups.setdefault(key, []).append(ch)

    kept: list[_SlotChoice] = list(passthrough)
    pruned_any = False
    for group_choices in groups.values():
        if len(group_choices) <= 1:
            kept.extend(group_choices)
            continue
        for idx, cand in enumerate(group_choices):
            assert cand.equipment_id is not None
            cand_eq = equipments_by_id[cand.equipment_id]
            dominated = False
            for other_idx, other in enumerate(group_choices):
                if idx == other_idx:
                    continue
                assert other.equipment_id is not None
                other_eq = equipments_by_id[other.equipment_id]
                if _strictly_dominates(other_eq, cand_eq):
                    dominated = True
                    break
            if dominated:
                pruned_any = True
            else:
                kept.append(cand)
    return kept, pruned_any


def _meets_min_constraints(
    evaluation: SnapshotEvaluation, min_stat_constraints: Mapping[str, float]
) -> bool:
    if not min_stat_constraints:
        return True
    panel = evaluation.effective_panel
    for stat_k, min_v in min_stat_constraints.items():
        actual: float | None = None
        if panel is not None:
            if stat_k == "eff_precision":
                actual = panel.eff_precision
            elif stat_k == "eff_crit":
                actual = panel.eff_crit
            elif stat_k == "eff_affinity":
                actual = panel.eff_affinity
            elif stat_k == "hp":
                actual = panel.hp
            elif stat_k == "outer_def":
                actual = panel.outer_def
            elif stat_k == "max_phys_atk":
                actual = panel.max_phys_atk
            elif stat_k == "min_phys_atk":
                actual = panel.min_phys_atk
        if actual is None:
            actual = evaluation.gear_totals.get(stat_k)
        if actual is None or actual < min_v - 1e-9:
            return False
    return True


def _build_loadout_from_choices(
    base_loadout: Loadout,
    choices: Sequence[_SlotChoice],
) -> Loadout:
    slots = tuple(
        LoadoutSlot(
            loadout_id=base_loadout.loadout_id,
            slot_key=ch.slot_key,
            equipment_id=ch.equipment_id,
            selected_set_id=ch.selected_set_id,
        )
        for ch in choices
        if ch.equipment_id is not None
    )
    return replace(base_loadout, slots=slots)


def _rank_key(loadout: Loadout, evaluation: SnapshotEvaluation) -> tuple[float, tuple[str, ...]]:
    primary = (
        evaluation.score
        if evaluation.score is not None
        else (
            evaluation.gear_totals.get("max_phys_atk", 0.0)
            + 0.5 * evaluation.gear_totals.get("min_phys_atk", 0.0)
            + 100.0 * evaluation.gear_totals.get("white_precision", 0.0)
            + 100.0 * evaluation.gear_totals.get("white_crit", 0.0)
            + 100.0 * evaluation.gear_totals.get("white_affinity", 0.0)
        )
    )
    # Deterministic tie-breaker: negate primary for min-sort or keep ascending tuple for max-sort
    slot_sig = tuple(
        f"{s.slot_key.value}:{s.equipment_id}:{s.selected_set_id or ''}" for s in loadout.slots
    )
    return (round(primary, 10), slot_sig)


def _is_better(
    cand_pair: tuple[Loadout, SnapshotEvaluation],
    best_pair: tuple[Loadout, SnapshotEvaluation],
) -> bool:
    c_score, c_sig = _rank_key(*cand_pair)
    b_score, b_sig = _rank_key(*best_pair)
    if abs(c_score - b_score) > 1e-9:
        return c_score > b_score
    return c_sig < b_sig


def _build_slot_candidates(
    request: LoadoutSearchRequest,
    equipments_by_id: Mapping[str, Equipment],
) -> tuple[dict[LoadoutSlotKey, list[_SlotChoice]], bool, str | None]:
    base_loadout = request.base_loadout
    main_weapon_sub, sub_weapon_sub = request.rule_pack.get_weapon_pair_for_loadout(base_loadout)
    shared_weapon_pool = main_weapon_sub == sub_weapon_sub

    pinned_exact = set(
        request.pinned_slots if request.pinned_slots is not None else base_loadout.pinned_slots
    )
    pinned_eq_only = set(request.pin_equipment_only_slots)
    base_slots_by_key = {s.slot_key: s for s in base_loadout.slots}

    slot_candidates: dict[LoadoutSlotKey, list[_SlotChoice]] = {}
    pruned_any = False
    prune_disabled_reason: str | None = None

    for slot_key in SLOT_SEARCH_ORDER:
        expected_type = SLOT_TYPE_BY_LOADOUT_KEY[slot_key]
        existing_slot = base_slots_by_key.get(slot_key)

        # Pinned exact slot (fixed equipment_id + fixed selected_set_id)
        if slot_key in pinned_exact and existing_slot is not None:
            slot_candidates[slot_key] = [
                _SlotChoice(slot_key, existing_slot.equipment_id, existing_slot.selected_set_id)
            ]
            continue

        # Pinned equipment only (equipment fixed, unlocked sets may switch freely!)
        if slot_key in pinned_eq_only and existing_slot is not None:
            eq = equipments_by_id.get(existing_slot.equipment_id)
            if eq is not None and eq.lifecycle_status == LifecycleStatus.IN_INVENTORY:
                if expected_type in SET_BEARING_SLOT_TYPES and eq.unlocked_set_ids:
                    slot_candidates[slot_key] = [
                        _SlotChoice(slot_key, eq.equipment_id, sid)
                        for sid in sorted(dict.fromkeys(eq.unlocked_set_ids))
                    ]
                else:
                    slot_candidates[slot_key] = [
                        _SlotChoice(slot_key, eq.equipment_id, existing_slot.selected_set_id)
                    ]
                continue

        choices: list[_SlotChoice] = []
        for eq in sorted(equipments_by_id.values(), key=lambda item: item.equipment_id):
            if eq.lifecycle_status != LifecycleStatus.IN_INVENTORY:
                continue
            if eq.slot_type != expected_type:
                continue
            if slot_key == LoadoutSlotKey.MAIN_WEAPON and eq.weapon_subtype != main_weapon_sub:
                continue
            if slot_key == LoadoutSlotKey.SUB_WEAPON and eq.weapon_subtype != sub_weapon_sub:
                continue

            if expected_type in SET_BEARING_SLOT_TYPES and eq.unlocked_set_ids:
                for sid in sorted(dict.fromkeys(eq.unlocked_set_ids)):
                    choices.append(_SlotChoice(slot_key, eq.equipment_id, sid))
            else:
                choices.append(_SlotChoice(slot_key, eq.equipment_id, None))

        if not choices:
            choices = [_SlotChoice(slot_key, None, None)]
        elif request.enable_pareto_pruning:
            is_shared_weapon_slot = shared_weapon_pool and slot_key in {
                LoadoutSlotKey.MAIN_WEAPON,
                LoadoutSlotKey.SUB_WEAPON,
            }
            if is_shared_weapon_slot:
                prune_disabled_reason = "SHARED_DUAL_WEAPON_POOL_DISABLES_PRUNING"
            else:
                choices, slot_pruned = _apply_strict_pareto_pruning(choices, equipments_by_id)
                pruned_any = pruned_any or slot_pruned

        slot_candidates[slot_key] = choices

    return slot_candidates, pruned_any, prune_disabled_reason


def optimize_loadout(request: LoadoutSearchRequest) -> LoadoutSearchResult:
    """Find the optimal legal loadout using exact search or explicitly marked beam search.

    Covers AC-029 ~ AC-033:
    - Free unlocked-set switching per slot across 4 / 2+2 / 2+1+1 / 1+1+1+1 shapes.
    - Respects pinned slots and strictly forbids reusing the same equipment_id across slots.
    - Lossless Pareto pruning requires exact equality on all interacting/non-monotonic stats.
    - Exceeding `exact_combination_limit` switches to Beam Search + 1-opt marked APPROXIMATE.
    """
    equipments_by_id = {eq.equipment_id: eq for eq in request.equipments}
    bound_ref = request.bound_loadout if request.bound_loadout is not None else request.base_loadout
    slot_candidates, pruned_any, prune_disabled_reason = _build_slot_candidates(
        request, equipments_by_id
    )

    total_est = 1
    for slot_key in SLOT_SEARCH_ORDER:
        total_est *= max(1, len(slot_candidates[slot_key]))

    def _eval_choices(choices: Sequence[_SlotChoice]) -> tuple[Loadout, SnapshotEvaluation]:
        ld = _build_loadout_from_choices(request.base_loadout, choices)
        ev = evaluate_loadout_snapshot(
            ld,
            equipments_by_id,
            rule_pack=request.rule_pack,
            base_snapshot=request.base_snapshot,
            bound_loadout=bound_ref,
            combat_params=request.combat_params,
        )
        return ld, ev

    evaluated = 0
    feasible_top: list[tuple[Loadout, SnapshotEvaluation]] = []
    fallback_best: tuple[Loadout, SnapshotEvaluation] | None = None

    def _record(pair: tuple[Loadout, SnapshotEvaluation]) -> None:
        nonlocal evaluated, fallback_best
        evaluated += 1
        if fallback_best is None or _is_better(pair, fallback_best):
            fallback_best = pair
        if _meets_min_constraints(pair[1], request.min_stat_constraints):
            feasible_top.append(pair)
            if len(feasible_top) > request.top_k * 4:
                feasible_top.sort(key=lambda item: (-_rank_key(*item)[0], _rank_key(*item)[1]))
                del feasible_top[request.top_k :]

    if total_est <= request.exact_combination_limit:
        guarantee = OptimalityGuarantee.EXACT
        chosen: list[_SlotChoice] = []
        used_eq_ids: set[str] = set()

        def _dfs(idx: int) -> None:
            if idx == len(SLOT_SEARCH_ORDER):
                _record(_eval_choices(chosen))
                return
            slot_key = SLOT_SEARCH_ORDER[idx]
            for ch in slot_candidates[slot_key]:
                if ch.equipment_id is not None and ch.equipment_id in used_eq_ids:
                    continue
                if ch.equipment_id is not None:
                    used_eq_ids.add(ch.equipment_id)
                chosen.append(ch)
                _dfs(idx + 1)
                chosen.pop()
                if ch.equipment_id is not None:
                    used_eq_ids.remove(ch.equipment_id)

        _dfs(0)
    else:
        guarantee = OptimalityGuarantee.APPROXIMATE
        beam: list[tuple[list[_SlotChoice], frozenset[str], float, tuple[str, ...]]] = [
            ([], frozenset(), 0.0, ())
        ]
        for slot_key in SLOT_SEARCH_ORDER:
            next_beam: list[tuple[list[_SlotChoice], frozenset[str], float, tuple[str, ...]]] = []
            for partial, used_ids, _, _ in beam:
                for ch in slot_candidates[slot_key]:
                    if ch.equipment_id is not None and ch.equipment_id in used_ids:
                        continue
                    new_partial = [*partial, ch]
                    new_used = used_ids | ({ch.equipment_id} if ch.equipment_id else frozenset())
                    ld, ev = _eval_choices(new_partial)
                    evaluated += 1
                    score_val, sig = _rank_key(ld, ev)
                    next_beam.append((new_partial, new_used, score_val, sig))
            next_beam.sort(key=lambda item: (-item[2], item[3]))
            beam = next_beam[: max(1, request.beam_width)]

        for partial, _, _, _ in beam:
            _record(_eval_choices(partial))

        # 1-opt local coordinate swap refinement on top beam solution (deterministic)
        if beam:
            best_choices = list(beam[0][0])
            best_pair = _eval_choices(best_choices)
            improved = True
            while improved:
                improved = False
                for idx, slot_key in enumerate(SLOT_SEARCH_ORDER):
                    other_ids = {
                        c.equipment_id
                        for i, c in enumerate(best_choices)
                        if i != idx and c.equipment_id is not None
                    }
                    for ch in slot_candidates[slot_key]:
                        if ch.equipment_id is not None and ch.equipment_id in other_ids:
                            continue
                        if ch == best_choices[idx]:
                            continue
                        trial_choices = list(best_choices)
                        trial_choices[idx] = ch
                        trial_pair = _eval_choices(trial_choices)
                        _record(trial_pair)
                        if _meets_min_constraints(
                            trial_pair[1], request.min_stat_constraints
                        ) and _is_better(trial_pair, best_pair):
                            best_choices = trial_choices
                            best_pair = trial_pair
                            improved = True

    feasible_top.sort(key=lambda item: (-_rank_key(*item)[0], _rank_key(*item)[1]))
    deduped_top: list[tuple[Loadout, SnapshotEvaluation]] = []
    seen_sigs: set[tuple[str, ...]] = set()
    for pair in feasible_top:
        sig = _rank_key(*pair)[1]
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            deduped_top.append(pair)
        if len(deduped_top) >= request.top_k:
            break

    if deduped_top:
        best_ld, best_ev = deduped_top[0]
        constraints_ok = True
    else:
        assert fallback_best is not None
        best_ld, best_ev = fallback_best
        deduped_top = [(best_ld, best_ev)]
        constraints_ok = False

    return LoadoutSearchResult(
        optimality_guarantee=guarantee,
        best_loadout=best_ld,
        evaluation=best_ev,
        total_combinations_estimate=total_est,
        evaluated_combinations=evaluated,
        pareto_pruning_applied=pruned_any,
        pareto_pruning_disabled_reason=prune_disabled_reason,
        set_shape_left=format_set_shape(best_ev.set_summary["left"]),
        set_shape_right=format_set_shape(best_ev.set_summary["right"]),
        top_candidates=tuple(deduped_top),
        constraints_satisfied=constraints_ok,
    )

"""Deterministic snapshot calculator tests: AC-003, AC-009, AC-039, AC-048, AC-052."""

from __future__ import annotations

from pathlib import Path

from yanyun_optimizer.calculator import (
    CombatParameters,
    EvaluationTier,
    compare_loadouts_delta,
    compute_four_outcome_weights,
    compute_penetration_multiplier,
    compute_precision_rates,
    derive_base_panel,
    evaluate_loadout_snapshot,
)
from yanyun_optimizer.domain import (
    AffixPositionKind,
    BaselineMode,
    BaseStatSnapshot,
    Equipment,
    EquipmentAffix,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    Rarity,
    SceneType,
    SlotType,
    new_uuid7,
)
from yanyun_optimizer.rules import load_rule_pack

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"


def _make_item(
    *,
    eq_id: str,
    slot_type: SlotType,
    affixes: tuple[EquipmentAffix, ...],
    weapon_subtype: str | None = None,
    set_id: str | None = "shiyu",
    unlocked_sets: tuple[str, ...] | None = None,
    graduated_for_paths: tuple[str, ...] = (),
) -> Equipment:
    return Equipment(
        equipment_id=eq_id,
        character_id="char-1",
        slot_type=slot_type,
        weapon_subtype=weapon_subtype,
        rarity=Rarity.GOLD,
        name=f"装备-{eq_id}",
        origin_tier=115,
        current_tier=115,
        initial_set_id=set_id,
        unlocked_set_ids=(
            unlocked_sets if unlocked_sets is not None else ((set_id,) if set_id else ())
        ),
        affixes=affixes,
        graduated_for_paths=graduated_for_paths,
    )


def test_combat_math_penetration_piecewise_and_four_outcome_crit_crowding() -> None:
    """RULE-010, RULE-011, RULE-012: exact piecewise penetration & 100%-crit crowding."""
    assert abs(compute_penetration_multiplier(20.0) - 1.10) < 1e-9
    assert abs(compute_penetration_multiplier(-50.0) - 0.50) < 1e-9
    assert abs(compute_penetration_multiplier(-100.0) - 0.20) < 1e-9

    pre_p, eff_p = compute_precision_rates(1.36, 1.0)
    assert abs(pre_p - 1.005) < 1e-9
    assert abs(eff_p - 1.0) < 1e-9

    # eff_crit=0.75 + eff_affinity=0.35 > 1.0 -> affinity crowds crit down to 0.65
    graze, normal, crit, aff, crowded = compute_four_outcome_weights(1.0, 0.75, 0.35)
    assert crowded is True
    assert abs(graze - 0.0) < 1e-9
    assert abs(aff - 0.35) < 1e-9
    assert abs(crit - 0.65) < 1e-9
    assert abs(normal - 0.0) < 1e-9


def test_ac009_derived_base_prevents_double_counting_and_rejects_negative_residuals() -> None:
    """AC-009: Derived base roundtrips < 0.01 without double-counting; bad residual falls back."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = CombatParameters(resistance_r=1.0, is_synthetic=True)

    head_a = _make_item(
        eq_id="head-a",
        slot_type=SlotType.HEAD,
        affixes=(
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "precision_rate", 10.0, unit="percent"),
        ),
    )
    head_b = _make_item(
        eq_id="head-b",
        slot_type=SlotType.HEAD,
        affixes=(
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 150.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "precision_rate", 14.0, unit="percent"),
        ),
    )
    eq_map = {head_a.equipment_id: head_a, head_b.equipment_id: head_b}
    ld_a = Loadout(
        loadout_id="L1",
        character_id="char-1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1", LoadoutSlotKey.HEAD, "head-a", "shiyu"),),
    )
    ld_b = Loadout(
        loadout_id="L1",
        character_id="char-1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1", LoadoutSlotKey.HEAD, "head-b", "shiyu"),),
    )

    observed = {
        "min_phys_atk": 1000.0,
        "max_phys_atk": 2000.0,
        "white_precision": 1.25,
        "white_crit": 1.00,
        "white_affinity": 0.20,
    }
    derived = derive_base_panel(observed, ld_a, eq_map, params)
    assert derived.ok is True
    assert abs(derived.derived_base_panel["max_phys_atk"] - 1900.0) < 1e-9
    assert abs(derived.derived_base_panel["white_precision"] - 1.15) < 1e-9

    snap = BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.DERIVED_BASE,
        bound_loadout_id="L1",
        observed_panel=observed,
        derived_base_panel=derived.derived_base_panel,
    )
    ev_a = evaluate_loadout_snapshot(
        ld_a,
        eq_map,
        rule_pack=rule_pack,
        base_snapshot=snap,
        bound_loadout=ld_a,
        combat_params=params,
    )
    assert ev_a.effective_panel is not None
    # Round-trip error < 0.01 (no double-counting of head_a!)
    assert abs(ev_a.effective_panel.max_phys_atk - 2000.0) < 0.01
    assert ev_a.effective_panel.white_precision is not None
    assert abs(ev_a.effective_panel.white_precision - 1.25) < 1e-6

    # Swapping head_a -> head_b adds exact delta (+50 max_phys_atk, +0.04 white_precision)
    ev_b = evaluate_loadout_snapshot(
        ld_b,
        eq_map,
        rule_pack=rule_pack,
        base_snapshot=snap,
        bound_loadout=ld_a,
        combat_params=params,
    )
    assert ev_b.effective_panel is not None
    assert abs(ev_b.effective_panel.max_phys_atk - 2050.0) < 0.01
    assert ev_b.effective_panel.white_precision is not None
    assert abs(ev_b.effective_panel.white_precision - 1.29) < 1e-6

    # Negative residual observed panel (max_phys_atk=50 < head_a's 100) must fall back to DELTA_ONLY
    bad_snap = BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.DERIVED_BASE,
        bound_loadout_id="L1",
        observed_panel={**observed, "max_phys_atk": 50.0},
    )
    bad_ev = evaluate_loadout_snapshot(
        ld_a,
        eq_map,
        rule_pack=rule_pack,
        base_snapshot=bad_snap,
        bound_loadout=ld_a,
        combat_params=params,
    )
    assert bad_ev.baseline_mode == BaselineMode.DELTA_ONLY
    assert bad_ev.evaluation_tier == EvaluationTier.DELTA_ONLY_NO_SCORE
    assert "NEGATIVE_BASE_RESIDUAL_FALLBACK_DELTA_ONLY" in bad_ev.pending_verification_reasons


def test_ac003_unequipped_graduated_item_contributes_zero_to_active_panel() -> None:
    """AC-003: Unequipped graduated equipment contributes 0 to active loadout snapshot."""
    rule_pack = load_rule_pack(RULES_DIR)
    worn = _make_item(
        eq_id="worn-head",
        slot_type=SlotType.HEAD,
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 80.0),),
    )
    grad_unequipped = _make_item(
        eq_id="grad-ring",
        slot_type=SlotType.RING,
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 500.0),),
        set_id="feisun",
        graduated_for_paths=("lieshi_jun",),
    )
    eq_map = {worn.equipment_id: worn, grad_unequipped.equipment_id: grad_unequipped}
    active_ld = Loadout(
        loadout_id="L1",
        character_id="char-1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1", LoadoutSlotKey.HEAD, "worn-head", "shiyu"),),
    )
    ev = evaluate_loadout_snapshot(active_ld, eq_map, rule_pack=rule_pack)
    assert ev.active_equipment_ids == ("worn-head",)
    assert ev.gear_totals["max_phys_atk"] == 80.0
    assert "grad-ring" not in ev.active_equipment_ids


def test_ac052_clamped_effective_precision_blocks_overflow_proof() -> None:
    """AC-052 (synthetic): Clamped 100% display cannot prove overflow; pre-cap white value can."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = CombatParameters(resistance_r=1.0, is_synthetic=True)

    # Current head has +6% white precision; candidate removes that +6% precision for +120 max atk
    cur_head = _make_item(
        eq_id="head-with-prec",
        slot_type=SlotType.HEAD,
        affixes=(
            EquipmentAffix(AffixPositionKind.TUNED, 1, "precision_rate", 6.0, unit="percent"),
        ),
    )
    cand_head = _make_item(
        eq_id="head-no-prec",
        slot_type=SlotType.HEAD,
        affixes=(EquipmentAffix(AffixPositionKind.TUNED, 1, "max_phys_atk", 120.0),),
    )
    eq_map = {cur_head.equipment_id: cur_head, cand_head.equipment_id: cand_head}
    ld_cur = Loadout(
        loadout_id="L1",
        character_id="char-1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1", LoadoutSlotKey.HEAD, "head-with-prec", "shiyu"),),
    )
    ld_cand = Loadout(
        loadout_id="L1-cand",
        character_id="char-1",
        name="换掉精准",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1-cand", LoadoutSlotKey.HEAD, "head-no-prec", "shiyu"),),
    )

    # 1) Clamped-only PARTIAL_BASELINE (eff_precision=1.0, NO white_precision)
    clamped_snap = BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.PARTIAL_BASELINE,
        bound_loadout_id="L1",
        observed_panel={
            "min_phys_atk": 1200.0,
            "max_phys_atk": 2000.0,
            "eff_precision": 1.0,
            "eff_crit": 0.60,
            "eff_affinity": 0.10,
        },
    )
    cmp_clamped = compare_loadouts_delta(
        ld_cur,
        ld_cand,
        eq_map,
        rule_pack=rule_pack,
        base_snapshot=clamped_snap,
        combat_params=params,
    )
    assert cmp_clamped.precision_drop_safe is None
    assert cmp_clamped.score_delta is None
    assert (
        "CLAMPED_EFFECTIVE_PRECISION_CANNOT_PROVE_OVERFLOW"
        in cmp_clamped.pending_verification_reasons
    )

    # 2) Supply pre-cap white_precision: Panel A (w=1.36 -> 100.5%) drops to 97.5% (UNSAFE)
    snap_a = BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.PARTIAL_BASELINE,
        bound_loadout_id="L1",
        observed_panel={
            "min_phys_atk": 1200.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.36,
            "white_crit": 1.20,
            "white_affinity": 0.20,
        },
    )
    cmp_a = compare_loadouts_delta(
        ld_cur, ld_cand, eq_map, rule_pack=rule_pack, base_snapshot=snap_a, combat_params=params
    )
    assert cmp_a.precision_drop_safe is False
    ev_cand_a = evaluate_loadout_snapshot(
        ld_cand,
        eq_map,
        rule_pack=rule_pack,
        base_snapshot=snap_a,
        bound_loadout=ld_cur,
        combat_params=params,
    )
    assert ev_cand_a.effective_panel is not None
    assert ev_cand_a.effective_panel.eff_precision is not None
    assert abs(ev_cand_a.effective_panel.eff_precision - 0.975) < 1e-6

    # 3) Panel B (w=1.48 -> 106.5%) drops to 103.5% -> still clamped 100% (SAFE)
    snap_b = BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.PARTIAL_BASELINE,
        bound_loadout_id="L1",
        observed_panel={
            "min_phys_atk": 1200.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.48,
            "white_crit": 1.20,
            "white_affinity": 0.20,
        },
    )
    cmp_b = compare_loadouts_delta(
        ld_cur, ld_cand, eq_map, rule_pack=rule_pack, base_snapshot=snap_b, combat_params=params
    )
    assert cmp_b.precision_drop_safe is True
    assert cmp_b.score_delta is not None and cmp_b.score_delta > 0.0


def test_ac048_delta_only_preserves_stat_deltas_sets_and_pauses_thresholds() -> None:
    """AC-048: DELTA_ONLY keeps deterministic stat diffs & set changes while pausing thresholds."""
    rule_pack = load_rule_pack(RULES_DIR)
    ring_a = _make_item(
        eq_id="r-a",
        slot_type=SlotType.RING,
        set_id="feisun",
        unlocked_sets=("feisun", "hantian"),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),),
    )
    ring_b = _make_item(
        eq_id="r-b",
        slot_type=SlotType.RING,
        set_id="hantian",
        affixes=(
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 135.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "precision_rate", 8.0, unit="percent"),
        ),
    )
    eq_map = {ring_a.equipment_id: ring_a, ring_b.equipment_id: ring_b}
    ld1 = Loadout(
        loadout_id="L1",
        character_id="char-1",
        name="当前",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1", LoadoutSlotKey.RING, "r-a", "feisun"),),
    )
    ld2 = Loadout(
        loadout_id="L2",
        character_id="char-1",
        name="候选",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L2", LoadoutSlotKey.RING, "r-b", "hantian"),),
    )
    cmp_res = compare_loadouts_delta(ld1, ld2, eq_map, rule_pack=rule_pack, base_snapshot=None)
    assert cmp_res.score_delta is None
    assert abs(cmp_res.stat_deltas["max_phys_atk"] - 35.0) < 1e-6
    assert abs(cmp_res.stat_deltas["white_precision"] - 0.08) < 1e-6
    assert cmp_res.set_changes["left"] == {"feisun": -1, "hantian": 1}
    assert "MISSING_BASELINE_PANEL_PRECISION" in cmp_res.pending_verification_reasons
    assert "DETERMINISTIC_STAT_DELTAS" in cmp_res.computable_capabilities


def test_ac039_all_12_official_paths_and_custom_dual_evaluate_honestly() -> None:
    """AC-039: All 12 official paths + custom cross-family evaluate with honest tiers."""
    rule_pack = load_rule_pack(RULES_DIR)
    assert len(rule_pack.official_paths) == 12
    params = CombatParameters(resistance_r=1.0, is_synthetic=True)

    snap = BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.PARTIAL_BASELINE,
        observed_panel={
            "min_phys_atk": 1100.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.35,
            "white_crit": 0.90,
            "white_affinity": 0.20,
        },
    )

    for path_spec in rule_pack.official_paths.values():
        w1 = _make_item(
            eq_id=f"w1-{path_spec.id}",
            slot_type=SlotType.WEAPON,
            weapon_subtype=path_spec.weapon_pair[0],
            set_id="duanyue",
            affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 300.0),),
        )
        w2 = _make_item(
            eq_id=f"w2-{path_spec.id}",
            slot_type=SlotType.WEAPON,
            weapon_subtype=path_spec.weapon_pair[1],
            set_id="duanyue",
            affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 280.0),),
        )
        ld = Loadout(
            loadout_id=f"L-{path_spec.id}",
            character_id="char-1",
            name=path_spec.name_zh,
            path_id=path_spec.id,
            martial_art_main_id=path_spec.main_martial_art_id,
            martial_art_sub_id=path_spec.sub_martial_art_id,
            scene=SceneType.PVE_RAID,
            slots=(
                LoadoutSlot(
                    f"L-{path_spec.id}", LoadoutSlotKey.MAIN_WEAPON, w1.equipment_id, "duanyue"
                ),
                LoadoutSlot(
                    f"L-{path_spec.id}", LoadoutSlotKey.SUB_WEAPON, w2.equipment_id, "duanyue"
                ),
            ),
        )
        ev = evaluate_loadout_snapshot(
            ld,
            {w1.equipment_id: w1, w2.equipment_id: w2},
            rule_pack=rule_pack,
            base_snapshot=snap,
            bound_loadout=ld,
            combat_params=params,
        )
        assert ev.score is not None and ev.score > 0.0
        assert ev.evaluation_tier != EvaluationTier.TIER_1_VERIFIED_DPS
        assert ev.numeric_validation_status == path_spec.numeric_validation_status

    # Custom cross-family dual build (hengdao + nine-sword)
    cw1 = _make_item(
        eq_id="cw1",
        slot_type=SlotType.WEAPON,
        weapon_subtype="hengdao",
        set_id="duanyue",
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 300.0),),
    )
    cw2 = _make_item(
        eq_id="cw2",
        slot_type=SlotType.WEAPON,
        weapon_subtype="sword",
        set_id="feisun",
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 290.0),),
    )
    custom_ld = Loadout(
        loadout_id="L-CUSTOM",
        character_id="char-1",
        name="自定义跨系双武学",
        path_id="custom",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="jiju_nine_sword",
        slots=(
            LoadoutSlot("L-CUSTOM", LoadoutSlotKey.MAIN_WEAPON, "cw1", "duanyue"),
            LoadoutSlot("L-CUSTOM", LoadoutSlotKey.SUB_WEAPON, "cw2", "feisun"),
        ),
    )
    ev_custom = evaluate_loadout_snapshot(
        custom_ld,
        {"cw1": cw1, "cw2": cw2},
        rule_pack=rule_pack,
        base_snapshot=snap,
        bound_loadout=custom_ld,
        combat_params=params,
    )
    assert ev_custom.score is not None
    assert ev_custom.evaluation_tier == EvaluationTier.TIER_3_TRANSPARENT_PROXY
    assert ev_custom.numeric_validation_status == "unverified"

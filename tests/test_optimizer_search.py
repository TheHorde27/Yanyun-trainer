"""Exact exhaustive and approximate beam loadout search tests (AC-029 ~ AC-033)."""

from __future__ import annotations

from pathlib import Path

from yanyun_optimizer.calculator import CombatParameters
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
    SlotType,
    new_uuid7,
)
from yanyun_optimizer.optimizer import (
    LoadoutSearchRequest,
    OptimalityGuarantee,
    optimize_loadout,
)
from yanyun_optimizer.rules import load_rule_pack

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"


def _eq(
    eq_id: str,
    slot_type: SlotType,
    affixes: tuple[EquipmentAffix, ...],
    *,
    weapon_subtype: str | None = None,
    unlocked_sets: tuple[str, ...] = ("duanyue",),
) -> Equipment:
    return Equipment(
        equipment_id=eq_id,
        character_id="char-1",
        slot_type=slot_type,
        weapon_subtype=weapon_subtype,
        rarity=Rarity.GOLD,
        name=eq_id,
        origin_tier=115,
        current_tier=115,
        initial_set_id=unlocked_sets[0] if unlocked_sets else None,
        unlocked_set_ids=unlocked_sets,
        affixes=affixes,
    )


def _baseline_snap(
    *,
    white_crit: float = 1.10,
    white_affinity: float = 0.10,
    white_precision: float = 1.35,
) -> BaseStatSnapshot:
    return BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.DERIVED_BASE,
        derived_base_panel={
            "min_phys_atk": 1200.0,
            "max_phys_atk": 2000.0,
            "white_precision": white_precision,
            "white_crit": white_crit,
            "white_affinity": white_affinity,
        },
    )


def test_ac029_ac030_exact_search_covers_2_1_1_and_free_unlocked_set_switching() -> None:
    """AC-029/030 (synthetic): Exact search finds 2+1+1 optimal shape & switches unlocked set."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = CombatParameters(
        resistance_r=1.0,
        set_2pc_bonuses={"duanyue": {"max_phys_atk": 60.0}},
        set_4pc_bonuses={"duanyue": {"max_phys_atk": 40.0}},
        is_synthetic=True,
    )
    # Main weapon (duanyue), sub weapon (unlocked: feisun + duanyue -> free switch to duanyue!),
    # Ring (scatter 'hantian' with huge +300 atk beats duanyue ring +10),
    # Pendant (scatter 'yudou' with huge +300 atk beats duanyue pendant +10) -> optimal is 2+1+1!
    equips = [
        _eq(
            "w-main",
            SlotType.WEAPON,
            (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 300.0),),
            weapon_subtype="hengdao",
            unlocked_sets=("duanyue",),
        ),
        _eq(
            "w-sub",
            SlotType.WEAPON,
            (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 280.0),),
            weapon_subtype="modao",
            unlocked_sets=("feisun", "duanyue"),
        ),
        _eq(
            "r-set",
            SlotType.RING,
            (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 10.0),),
            unlocked_sets=("duanyue",),
        ),
        _eq(
            "r-scatter",
            SlotType.RING,
            (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 300.0),),
            unlocked_sets=("hantian",),
        ),
        _eq(
            "p-set",
            SlotType.PENDANT,
            (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 10.0),),
            unlocked_sets=("duanyue",),
        ),
        _eq(
            "p-scatter",
            SlotType.PENDANT,
            (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 300.0),),
            unlocked_sets=("yudou",),
        ),
    ]
    base_ld = Loadout(
        loadout_id="L-HD",
        character_id="char-1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(),
    )
    res = optimize_loadout(
        LoadoutSearchRequest(
            base_loadout=base_ld,
            equipments=equips,
            rule_pack=rule_pack,
            base_snapshot=_baseline_snap(),
            combat_params=params,
        )
    )
    assert res.optimality_guarantee == OptimalityGuarantee.EXACT
    assert res.set_shape_left == "2+1+1"
    slot_map = {s.slot_key: s for s in res.best_loadout.slots}
    # Sub weapon switched freely to 'duanyue' to activate 2pc alongside main weapon
    assert slot_map[LoadoutSlotKey.SUB_WEAPON].selected_set_id == "duanyue"
    assert slot_map[LoadoutSlotKey.RING].equipment_id == "r-scatter"
    assert slot_map[LoadoutSlotKey.PENDANT].equipment_id == "p-scatter"


def test_ac031_exact_search_enforces_dual_spear_anti_reuse_and_pinned_slot() -> None:
    """AC-031: Dual-spear (mingjin_ting) never reuses W1 in both slots; pinned chest stays fixed."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = CombatParameters(resistance_r=1.0, is_synthetic=True)

    spear_god = _eq(
        "spear-w1",
        SlotType.WEAPON,
        (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 900.0),),
        weapon_subtype="spear",
        unlocked_sets=("feisun",),
    )
    spear_normal = _eq(
        "spear-w2",
        SlotType.WEAPON,
        (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 200.0),),
        weapon_subtype="spear",
        unlocked_sets=("feisun",),
    )
    chest_pinned = _eq(
        "chest-pinned",
        SlotType.CHEST,
        (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 10.0),),
        unlocked_sets=("shiyu",),
    )
    chest_stronger = _eq(
        "chest-stronger",
        SlotType.CHEST,
        (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 500.0),),
        unlocked_sets=("shiyu",),
    )
    base_ld = Loadout(
        loadout_id="L-TING",
        character_id="char-1",
        name="双枪",
        path_id="mingjin_ting",
        martial_art_main_id="jueyu_spear",
        martial_art_sub_id="boshan_spear",
        pinned_slots=(LoadoutSlotKey.CHEST,),
        slots=(LoadoutSlot("L-TING", LoadoutSlotKey.CHEST, "chest-pinned", "shiyu"),),
    )
    res = optimize_loadout(
        LoadoutSearchRequest(
            base_loadout=base_ld,
            equipments=[spear_god, spear_normal, chest_pinned, chest_stronger],
            rule_pack=rule_pack,
            base_snapshot=_baseline_snap(),
            combat_params=params,
        )
    )
    assert res.optimality_guarantee == OptimalityGuarantee.EXACT
    assert res.pareto_pruning_disabled_reason == "SHARED_DUAL_WEAPON_POOL_DISABLES_PRUNING"
    slot_map = {s.slot_key: s for s in res.best_loadout.slots}
    # Anti-reuse: main & sub weapons MUST be two distinct equipment IDs
    main_id = slot_map[LoadoutSlotKey.MAIN_WEAPON].equipment_id
    sub_id = slot_map[LoadoutSlotKey.SUB_WEAPON].equipment_id
    assert {main_id, sub_id} == {"spear-w1", "spear-w2"}
    assert main_id != sub_id
    # Pinned chest strictly preserved
    assert slot_map[LoadoutSlotKey.CHEST].equipment_id == "chest-pinned"


def test_ac032_non_monotonic_affinity_crowding_never_wrongly_pruned() -> None:
    """AC-032 (synthetic): Crit build item A with affinity crowds out crit; optimizer picks B."""
    rule_pack = load_rule_pack(RULES_DIR)
    # High crit multiplier (2.20), low affinity multiplier (1.20), min~=max so affinity hurts!
    params = CombatParameters(
        resistance_r=1.0,
        crit_mult_base=2.20,
        affinity_mult_base=1.20,
        is_synthetic=True,
    )
    snap = BaseStatSnapshot(
        snapshot_id=new_uuid7(),
        character_id="char-1",
        mode=BaselineMode.DERIVED_BASE,
        derived_base_panel={
            "min_phys_atk": 1950.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.35,
            "white_crit": 1.60,  # eff_crit = 0.80
            "white_affinity": 0.40,  # eff_affinity = 0.20 -> sum already 1.00!
        },
    )
    # Item A has slightly MORE max_phys_atk (+10) PLUS +20% white_affinity (crowds 2.2x crit!)
    item_a = _eq(
        "head-a-crowding",
        SlotType.HEAD,
        (
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 60.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "affinity_rate", 20.0, unit="percent"),
        ),
        unlocked_sets=("shiyu",),
    )
    # Item B has slightly less max_phys_atk (+50) and NO affinity -> higher true combo score!
    item_b = _eq(
        "head-b-clean",
        SlotType.HEAD,
        (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 50.0),),
        unlocked_sets=("shiyu",),
    )
    base_ld = Loadout(
        loadout_id="L-CRIT",
        character_id="char-1",
        name="高会心",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(),
    )
    res = optimize_loadout(
        LoadoutSearchRequest(
            base_loadout=base_ld,
            equipments=[item_a, item_b],
            rule_pack=rule_pack,
            base_snapshot=snap,
            combat_params=params,
            enable_pareto_pruning=True,
        )
    )
    assert res.optimality_guarantee == OptimalityGuarantee.EXACT
    slot_map = {s.slot_key: s for s in res.best_loadout.slots}
    assert slot_map[LoadoutSlotKey.HEAD].equipment_id == "head-b-clean"


def test_ac033_large_space_triggers_beam_search_explicitly_marked_approximate() -> None:
    """AC-033: Exceeding exact_combination_limit switches to Beam Search marked APPROXIMATE."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = CombatParameters(resistance_r=1.0, is_synthetic=True)

    # Create 4 items per slot across 4 armor slots + ring + pendant -> 4^6 = 4096 combinations,
    # with exact_combination_limit=100 to cleanly force beam search!
    equips: list[Equipment] = []
    for stype in (
        SlotType.RING,
        SlotType.PENDANT,
        SlotType.HEAD,
        SlotType.CHEST,
        SlotType.LEG,
        SlotType.WRIST,
    ):
        for i in range(4):
            equips.append(
                _eq(
                    f"{stype.value}-{i}",
                    stype,
                    (
                        EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 50.0 + i * 20),
                        EquipmentAffix(
                            AffixPositionKind.TUNED, 1, "affinity_rate", float(i), unit="percent"
                        ),
                    ),
                    unlocked_sets=("shiyu",),
                )
            )
    base_ld = Loadout(
        loadout_id="L-BEAM",
        character_id="char-1",
        name="大规模束搜索",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(),
    )
    res = optimize_loadout(
        LoadoutSearchRequest(
            base_loadout=base_ld,
            equipments=equips,
            rule_pack=rule_pack,
            base_snapshot=_baseline_snap(),
            combat_params=params,
            exact_combination_limit=100,
            beam_width=16,
        )
    )
    assert res.optimality_guarantee == OptimalityGuarantee.APPROXIMATE
    assert res.total_combinations_estimate > 100
    assert res.evaluation.score is not None and res.evaluation.score > 0.0

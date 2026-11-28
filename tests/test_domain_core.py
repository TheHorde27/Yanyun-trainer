"""Pure domain core tests: isolation (AC-041), material protection (AC-025~028), sets (AC-029)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from yanyun_optimizer.domain import (
    ActionCostQuote,
    Character,
    CostQuoteSource,
    DuplicateLoadoutEquipmentError,
    Equipment,
    FeedbackActionType,
    InvalidEquipmentLifecycleError,
    InvalidSetSelectionError,
    LifecycleStatus,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    ProtectedAssetConsumptionError,
    QuoteBindingError,
    Rarity,
    ResourceBalance,
    SessionBudgetCap,
    SlotType,
    active_equipped_equipments,
    check_protected_consumption,
    effective_available_resource,
    evaluate_material_eligibility,
    evaluate_quote_applicability,
    is_eligible_material_candidate,
    new_uuid7,
    validate_loadout_slots,
    validate_quote_binding_invariants,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_CORE_IMPORTS: frozenset[str] = frozenset(
    {
        "sqlite3",
        "fastapi",
        "starlette",
        "uvicorn",
        "pydantic",
        "rapidocr_onnxruntime",
        "onnxruntime",
        "cv2",
        "openai",
        "anthropic",
        "mcp",
        "yanyun_optimizer.adapters",
    }
)


def test_core_packages_have_zero_external_framework_or_sqlite_imports() -> None:
    """AC-041: domain/calculator/optimizer/planner must stay isolated from SQLite/Web/OCR/AI."""
    core_dirs = (
        REPO_ROOT / "src" / "yanyun_optimizer" / "domain",
        REPO_ROOT / "src" / "yanyun_optimizer" / "calculator",
        REPO_ROOT / "src" / "yanyun_optimizer" / "optimizer",
        REPO_ROOT / "src" / "yanyun_optimizer" / "planner",
    )
    for directory in core_dirs:
        for py_file in sorted(directory.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not any(
                            alias.name == bad or alias.name.startswith(f"{bad}.")
                            for bad in FORBIDDEN_CORE_IMPORTS
                        ), f"Forbidden import '{alias.name}' in {py_file}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert not any(
                        node.module == bad or node.module.startswith(f"{bad}.")
                        for bad in FORBIDDEN_CORE_IMPORTS
                    ), f"Forbidden import from '{node.module}' in {py_file}"


def test_uuid7_is_unique_and_version_7() -> None:
    ids = [new_uuid7() for _ in range(50)]
    assert len(set(ids)) == 50
    for uid in ids:
        assert uid.split("-")[2].startswith("7")


def _make_equipment(**overrides: object) -> Equipment:
    base: dict[str, object] = {
        "equipment_id": new_uuid7(),
        "character_id": "char-1",
        "slot_type": SlotType.RING,
        "rarity": Rarity.GOLD,
        "name": "测试环",
        "current_tier": 115,
        "initial_set_id": "feisun",
        "unlocked_set_ids": ("feisun",),
    }
    base.update(overrides)
    return Equipment(**base)  # type: ignore[arg-type]


def test_unified_8_rule_material_eligibility_protects_graduated_reserved_and_all_flags() -> None:
    """AC-025, AC-026, AC-027: All 8 material protection rules enforced from single predicate."""
    # Plain eligible inventory gear
    fodder = _make_equipment(name="普通狗粮")
    assert is_eligible_material_candidate(fodder, ()) is True

    # AC-025: Graduated gear unequipped, zero loadout references, path switched
    graduated = _make_equipment(name="已毕业环", graduated_for_paths=("mingjin_ying",))
    res_grad = evaluate_material_eligibility(graduated, ())
    assert res_grad.eligible is False
    assert any("GRADUATED_FOR_PATHS:mingjin_ying" in r for r in res_grad.blocking_reasons)

    # AC-026: Reserved for unknown-formula path (qiansi_lin), unequipped, zero references
    reserved = _make_equipment(name="预留纯奶环", reserved_for_paths=("qiansi_lin",))
    res_res = evaluate_material_eligibility(reserved, ())
    assert res_res.eligible is False
    assert any("RESERVED_FOR_PATHS:qiansi_lin" in r for r in res_res.blocking_reasons)

    # AC-027: Locked, protected, non-active loadout reference, non-inventory, high-potential, bow
    assert is_eligible_material_candidate(_make_equipment(is_locked=True), ()) is False
    assert is_eligible_material_candidate(_make_equipment(is_protected=True), ()) is False
    assert is_eligible_material_candidate(fodder, ("loadout-inactive-2",)) is False
    assert (
        is_eligible_material_candidate(
            _make_equipment(lifecycle_status=LifecycleStatus.STORED_IN_ARMORY), ()
        )
        is False
    )
    assert (
        is_eligible_material_candidate(
            _make_equipment(lifecycle_status=LifecycleStatus.CONSUMED_AS_MATERIAL), ()
        )
        is False
    )
    assert (
        is_eligible_material_candidate(
            _make_equipment(auto_high_potential_paths=("lieshi_jun",)), ()
        )
        is False
    )
    assert (
        is_eligible_material_candidate(
            _make_equipment(slot_type=SlotType.BOW, initial_set_id=None, unlocked_set_ids=()), ()
        )
        is False
    )


def test_protected_consumption_check_requires_explicit_force_confirmation() -> None:
    """AC-028 domain pre-check: rejects without force confirm, returns reasons when confirmed."""
    graduated = _make_equipment(graduated_for_paths=("mingjin_ying",))
    with pytest.raises(ProtectedAssetConsumptionError) as exc_info:
        check_protected_consumption(
            graduated, ("loadout-1",), force_record_protected_consumption=False
        )
    assert "GRADUATED_FOR_PATHS:mingjin_ying" in exc_info.value.protection_reasons
    assert exc_info.value.referenced_loadout_ids == ("loadout-1",)

    overridden = check_protected_consumption(
        graduated, ("loadout-1",), force_record_protected_consumption=True
    )
    assert "GRADUATED_FOR_PATHS:mingjin_ying" in overridden
    assert "REFERENCED_BY_LOADOUTS:loadout-1" in overridden

    already_gone = _make_equipment(lifecycle_status=LifecycleStatus.DISMANTLED)
    with pytest.raises(InvalidEquipmentLifecycleError):
        check_protected_consumption(already_gone, (), force_record_protected_consumption=True)


def test_loadout_unlocked_sets_dual_weapon_anti_reuse_and_unequipped_exclusion() -> None:
    """AC-003, AC-029: Multi-loadout unlocked sets, reject locked set, prevent same-id reuse."""
    ring = _make_equipment(
        initial_set_id="feisun",
        unlocked_set_ids=("feisun", "hantian"),
        graduated_for_paths=("lieshi_jun",),
    )
    spear = _make_equipment(
        slot_type=SlotType.WEAPON,
        weapon_subtype="spear",
        initial_set_id="feisun",
        unlocked_set_ids=("feisun",),
    )
    consumed = _make_equipment(
        slot_type=SlotType.CHEST,
        lifecycle_status=LifecycleStatus.CONSUMED_AS_MATERIAL,
    )
    eq_map = {
        ring.equipment_id: ring,
        spear.equipment_id: spear,
        consumed.equipment_id: consumed,
    }

    # Valid independent set selections across L1 & L2
    l1_slot = LoadoutSlot("L1", LoadoutSlotKey.RING, ring.equipment_id, selected_set_id="feisun")
    l2_slot = LoadoutSlot("L2", LoadoutSlotKey.RING, ring.equipment_id, selected_set_id="hantian")
    validate_loadout_slots([l1_slot], eq_map)
    validate_loadout_slots([l2_slot], eq_map)

    # Reject non-unlocked set 'yudou'
    bad_set_slot = LoadoutSlot(
        "L1", LoadoutSlotKey.RING, ring.equipment_id, selected_set_id="yudou"
    )
    with pytest.raises(InvalidSetSelectionError):
        validate_loadout_slots([bad_set_slot], eq_map)

    # Reject reusing same spear in both main_weapon and sub_weapon slots
    with pytest.raises(DuplicateLoadoutEquipmentError):
        validate_loadout_slots(
            [
                LoadoutSlot("L3", LoadoutSlotKey.MAIN_WEAPON, spear.equipment_id, "feisun"),
                LoadoutSlot("L3", LoadoutSlotKey.SUB_WEAPON, spear.equipment_id, "feisun"),
            ],
            eq_map,
        )

    # Reject equipping consumed gear
    with pytest.raises(InvalidEquipmentLifecycleError):
        validate_loadout_slots(
            [LoadoutSlot("L1", LoadoutSlotKey.CHEST, consumed.equipment_id, "feisun")],
            eq_map,
        )

    # AC-003: Unequipped graduated ring does not appear in active_equipped_equipments
    char = Character(character_id="char-1", name="侠客", active_loadout_id="L1")
    empty_l1 = Loadout(
        loadout_id="L1",
        character_id="char-1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(),
    )
    assert active_equipped_equipments(char, {"L1": empty_l1}, eq_map) == ()


def test_effective_available_resource_and_quote_binding_contract() -> None:
    """AC-049 budget cap math & AC-053 player quote entity/revision binding."""
    bal = ResourceBalance("char-1", "transmute_stone", "115", quantity=10, safety_floor=1)
    cap_zero = SessionBudgetCap(
        "sess-1", "transmute_stone", "115", initial_budget=2, spent_in_session=2
    )
    assert cap_zero.remaining_budget == 0
    assert cap_zero.overspent_amount == 0
    assert effective_available_resource(bal, cap_zero) == 0

    cap_over = SessionBudgetCap(
        "sess-1", "transmute_stone", "115", initial_budget=2, spent_in_session=3
    )
    assert cap_over.remaining_budget == 0
    assert cap_over.overspent_amount == 1
    assert effective_available_resource(bal, cap_over) == 0

    # Player quote missing equipment_id/revision_id fails invariant
    invalid_quote = ActionCostQuote(
        quote_id="q-bad",
        character_id="char-1",
        source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
        server="CN",
        game_version="2.9.5B",
        current_tier=115,
        rarity=Rarity.GOLD,
        slot_type=SlotType.HEAD,
        target_slot_index=3,
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        costs={"lvzhun_stone": 4},
    )
    with pytest.raises(QuoteBindingError):
        validate_quote_binding_invariants(invalid_quote)

    eq1 = _make_equipment(slot_type=SlotType.HEAD, revision_id="rev-1")
    eq2 = _make_equipment(slot_type=SlotType.HEAD, revision_id="rev-a")
    eq1_mutated = _make_equipment(
        equipment_id=eq1.equipment_id, slot_type=SlotType.HEAD, revision_id="rev-2"
    )
    player_quote = ActionCostQuote(
        quote_id="q-p1",
        character_id="char-1",
        source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
        equipment_id=eq1.equipment_id,
        applicable_equipment_revision_id="rev-1",
        server="CN",
        game_version="2.9.5B",
        current_tier=115,
        rarity=Rarity.GOLD,
        slot_type=SlotType.HEAD,
        target_slot_index=3,
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        costs={"lvzhun_stone": 4},
    )
    validate_quote_binding_invariants(player_quote)

    assert evaluate_quote_applicability(
        player_quote,
        eq1,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    ) == (True, None)
    # Same-spec different equipment cannot reuse player quote
    assert evaluate_quote_applicability(
        player_quote,
        eq2,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    ) == (False, "QUOTE_EQUIPMENT_ID_MISMATCH")
    # Revision change invalidates player quote
    assert evaluate_quote_applicability(
        player_quote,
        eq1_mutated,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    ) == (False, "BLOCKED_COST_QUOTE_STALE")

    # Verified global rule table quote remains spec-matched across items
    rule_quote = ActionCostQuote(
        quote_id="q-rule",
        character_id="char-1",
        source=CostQuoteSource.VERIFIED_RULE_TABLE,
        rule_id="RULE-014",
        server="CN",
        game_version="2.9.5B",
        current_tier=115,
        rarity=Rarity.GOLD,
        slot_type=SlotType.HEAD,
        target_slot_index=3,
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        costs={"lvzhun_stone": 4},
    )
    validate_quote_binding_invariants(rule_quote)
    assert evaluate_quote_applicability(
        rule_quote,
        eq2,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    ) == (True, None)

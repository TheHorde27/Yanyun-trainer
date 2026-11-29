"""State-transition planner, stop-loss counterexamples, and local CLI loop tests.

Covers AC-002, AC-017~023, AC-034~038, AC-040, AC-047~050, AC-053 and CLI manual loop.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from yanyun_optimizer.adapters.sqlite import SqliteCharacterRepository
from yanyun_optimizer.calculator import CombatParameters
from yanyun_optimizer.cli import main as cli_main
from yanyun_optimizer.cli import run_demo_loop
from yanyun_optimizer.domain import (
    ActionCostQuote,
    AffixPositionKind,
    BaselineMode,
    BaseStatSnapshot,
    Character,
    CostQuoteSource,
    CultivationSession,
    Equipment,
    EquipmentAffix,
    FeedbackActionType,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    PlanStatus,
    Rarity,
    ResourceBalance,
    SessionBudgetCap,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
)
from yanyun_optimizer.planner import (
    PlanningState,
    RecommendationKind,
    RiskProfile,
    StopLossProofScope,
    StopLossStatus,
    evaluate_transmute_correction_stop_loss,
    evaluate_tuning_stop_loss,
    generate_single_step_plan,
)
from yanyun_optimizer.rules import load_rule_pack

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples" / "synthetic"


def _quote_for(
    eq: Equipment,
    *,
    slot_idx: int,
    op: FeedbackActionType = FeedbackActionType.TUNE_NEXT_SLOT,
    costs: dict[str, int] | None = None,
) -> ActionCostQuote:
    return ActionCostQuote(
        quote_id=f"q-{eq.equipment_id}-{eq.revision_id}-{slot_idx}",
        character_id=eq.character_id,
        source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
        equipment_id=eq.equipment_id,
        applicable_equipment_revision_id=eq.revision_id,
        server="CN",
        game_version="2.9.5B",
        current_tier=eq.current_tier,
        rarity=eq.rarity,
        slot_type=eq.slot_type,
        target_slot_index=slot_idx,
        operation_type=op,
        costs=costs or {"lvzhun_stone": 2},
    )


def _setup_precision_gap_state(
    *,
    head_affixes: tuple[EquipmentAffix, ...],
    chest_affixes: tuple[EquipmentAffix, ...],
    head_tuned: int = 2,
    chest_tuned: int = 2,
    head_rev: str = "rev-h1",
    chest_rev: str = "rev-c1",
    worn_head_id: str = "worn-head",
    budget_spent: int = 0,
    stock_qty: int = 10,
    budget_cap: int = 4,
    quotes: tuple[ActionCostQuote, ...] | None = None,
) -> tuple[PlanningState, Equipment, Equipment]:
    rule_pack = load_rule_pack(RULES_DIR)
    char = Character(character_id="char-1", name="横刀侠", active_loadout_id="L1")

    worn_head = Equipment(
        equipment_id="worn-head",
        character_id="char-1",
        revision_id="rev-wh",
        slot_type=SlotType.HEAD,
        rarity=Rarity.GOLD,
        name="旧头盔",
        origin_tier=115,
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),),
        tuned_count=4,
        is_fully_tuned=True,
    )
    worn_chest = Equipment(
        equipment_id="worn-chest",
        character_id="char-1",
        revision_id="rev-wc",
        slot_type=SlotType.CHEST,
        rarity=Rarity.GOLD,
        name="旧胸甲",
        origin_tier=115,
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),),
        tuned_count=4,
        is_fully_tuned=True,
    )
    cand_h = Equipment(
        equipment_id="cand-H",
        character_id="char-1",
        revision_id=head_rev,
        slot_type=SlotType.HEAD,
        rarity=Rarity.GOLD,
        name="候选头盔H",
        origin_tier=115,
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=head_affixes,
        tuned_count=head_tuned,
        is_fully_tuned=(head_tuned >= 4),
    )
    cand_c = Equipment(
        equipment_id="cand-C",
        character_id="char-1",
        revision_id=chest_rev,
        slot_type=SlotType.CHEST,
        rarity=Rarity.GOLD,
        name="候选胸甲C",
        origin_tier=115,
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=chest_affixes,
        tuned_count=chest_tuned,
        is_fully_tuned=(chest_tuned >= 4),
    )
    ld = Loadout(
        loadout_id="L1",
        character_id="char-1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(
            LoadoutSlot("L1", LoadoutSlotKey.HEAD, worn_head_id, "shiyu"),
            LoadoutSlot("L1", LoadoutSlotKey.CHEST, "worn-chest", "shiyu"),
        ),
    )
    # Effective precision = (1.23 - 0.65)/2 + 0.65 = 0.94 (6% gap!)
    snap = BaseStatSnapshot(
        snapshot_id="snap-1",
        character_id="char-1",
        mode=BaselineMode.DERIVED_BASE,
        bound_loadout_id="L1",
        derived_base_panel={
            "min_phys_atk": 1200.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.23,
            "white_crit": 1.20,
            "white_affinity": 0.16,
        },
    )
    session = CultivationSession(
        session_id="sess-1",
        character_id="char-1",
        budget_caps=(
            SessionBudgetCap("sess-1", "lvzhun_stone", "115", budget_cap, budget_spent),
        ),
    )
    params = CombatParameters(
        resistance_r=1.0,
        crit_mult_base=1.75,
        affinity_mult_base=1.35,
        affix_hard_caps={"precision_rate": 0.14, "outer_def": 120.0},
        is_synthetic=True,
    )
    default_quotes = (
        _quote_for(cand_h, slot_idx=head_tuned + 1),
        _quote_for(cand_c, slot_idx=chest_tuned + 1),
    )
    state = PlanningState(
        character=char,
        equipments=(worn_head, worn_chest, cand_h, cand_c),
        loadouts=(ld,),
        rule_pack=rule_pack,
        combat_params=params,
        base_snapshot=snap,
        resource_balances=(
            ResourceBalance("char-1", "lvzhun_stone", "115", quantity=stock_qty, safety_floor=1),
        ),
        active_session=session,
        cost_quotes=quotes if quotes is not None else default_quotes,
        risk_profile=RiskProfile.AGGRESSIVE,
        now_iso="2026-11-29T00:00:00+00:00",
        candidate_equipment_ids=("cand-H", "cand-C"),
        candidate_tune_pools={
            "head": ("precision_rate", "outer_def"),
            "chest": ("precision_rate", "outer_def"),
        },
        reference_roll_values={"precision_rate": 0.12, "outer_def": 90.0},
        allow_synthetic_demo=True,
    )
    return state, cand_h, cand_c


def test_ac017_ac018_ac019_full_state_recalc_gap_closed_junk_roll_and_deviation() -> None:
    """AC-017, AC-018, AC-019: Full-state re-evaluation eliminates duplicate gap investment."""
    base_affixes = (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),)

    # Initial S0 (eff_precision = 94%): BOTH cand-H and cand-C show positive precision gain
    s0, _, _ = _setup_precision_gap_state(head_affixes=base_affixes, chest_affixes=base_affixes)
    p1 = generate_single_step_plan(s0)
    assert p1.recommendation_kind == RecommendationKind.PAID_SINGLE_STEP
    assert p1.primary_action is not None
    # Tie-breaker (lexicographic equipment_id) deterministically picks cand-C or cand-H consistently
    first_choice = p1.primary_action.target_equipment_id
    assert first_choice in {"cand-C", "cand-H"}
    assert p1.primary_action.high_delta > 0.0

    # AC-017: Suppose cand-H rolls +12% precision (now eff_precision = 100%!) and is equipped
    h_with_prec = (
        *base_affixes,
        EquipmentAffix(AffixPositionKind.TUNED, 3, "precision_rate", 12.0, unit="percent"),
    )
    s1_closed, _, _ = _setup_precision_gap_state(
        head_affixes=h_with_prec,
        chest_affixes=base_affixes,
        head_tuned=3,
        head_rev="rev-h2",
        worn_head_id="cand-H",
        budget_spent=2,
        stock_qty=8,
    )
    p2_closed = generate_single_step_plan(s1_closed)
    # In S1, cand-C's precision scenario delta MUST drop to 0 (precision already 100% capped!)
    c_action = next(
        a for a in (*p2_closed.ranked_actions, *p2_closed.blocked_actions)
        if a.target_equipment_id == "cand-C"
    )
    prec_sc = next(s for s in c_action.scenarios if s.rolled_stat_id == "precision_rate")
    assert abs(prec_sc.delta_score) < 1e-6
    assert p2_closed.recommendation_kind == RecommendationKind.HOLD_RESOURCES

    # AC-018: Instead, suppose cand-H rolls junk outer_def and fills slots -> planner switches to C!
    h_junk = (
        *base_affixes,
        EquipmentAffix(AffixPositionKind.TUNED, 3, "outer_def", 90.0),
        EquipmentAffix(AffixPositionKind.TUNED, 4, "hp", 800.0),
    )
    s1_junk, _, _ = _setup_precision_gap_state(
        head_affixes=h_junk,
        chest_affixes=base_affixes,
        head_tuned=4,
        head_rev="rev-h2",
        budget_spent=2,
        stock_qty=8,
    )
    p2_junk = generate_single_step_plan(s1_junk)
    assert p2_junk.recommendation_kind == RecommendationKind.PAID_SINGLE_STEP
    assert p2_junk.primary_action is not None
    assert p2_junk.primary_action.target_equipment_id == "cand-C"

    # AC-019: Player deviates and tunes cand-C instead of H, getting outer_def -> H stays viable
    c_junk = (
        *base_affixes,
        EquipmentAffix(AffixPositionKind.TUNED, 3, "outer_def", 90.0),
        EquipmentAffix(AffixPositionKind.TUNED, 4, "hp", 800.0),
    )
    s1_dev, _, _ = _setup_precision_gap_state(
        head_affixes=base_affixes,
        chest_affixes=c_junk,
        chest_tuned=4,
        chest_rev="rev-c2",
        budget_spent=2,
        stock_qty=8,
    )
    p2_dev = generate_single_step_plan(s1_dev)
    assert p2_dev.recommendation_kind == RecommendationKind.PAID_SINGLE_STEP
    assert p2_dev.primary_action is not None
    assert p2_dev.primary_action.target_equipment_id == "cand-H"


def test_ac020_ac038_shared_equipment_multi_loadout_hengdao_vs_huiyi_same_contract() -> None:
    """AC-020 & AC-038: Shared ring updates both loadouts; affinity+shi diverges data-driven."""
    rule_pack = load_rule_pack(RULES_DIR)
    char = Character(character_id="char-dual", name="双修侠", active_loadout_id="L-HD")
    shared_ring = Equipment(
        equipment_id="ring-shared",
        character_id="char-dual",
        revision_id="rev-r1",
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="双修共享环",
        origin_tier=115,
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun", "hantian"),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),),
        tuned_count=2,
        is_fully_tuned=False,
    )
    # Candidate ring carrying affinity_rate + shi for cross-path comparison
    aff_shi_ring = Equipment(
        equipment_id="ring-aff-shi",
        character_id="char-dual",
        revision_id="rev-as1",
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="会意势对比环",
        origin_tier=115,
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun", "hantian"),
        affixes=(
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "affinity_rate", 14.0, unit="percent"),
            EquipmentAffix(AffixPositionKind.TUNED, 2, "shi", 35.0),
        ),
        tuned_count=4,
        is_fully_tuned=True,
    )
    ld_hd = Loadout(
        loadout_id="L-HD",
        character_id="char-dual",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        priority_weight=1.0,
        slots=(LoadoutSlot("L-HD", LoadoutSlotKey.RING, "ring-shared", "hantian"),),
    )
    ld_hy = Loadout(
        loadout_id="L-HY",
        character_id="char-dual",
        name="会意",
        path_id="mingjin_ying",
        martial_art_main_id="jiju_nine_sword",
        martial_art_sub_id="jiuqu_spear",
        priority_weight=1.0,
        slots=(LoadoutSlot("L-HY", LoadoutSlotKey.RING, "ring-shared", "feisun"),),
    )

    # Multi-loadout joint planning improves BOTH L-HD and L-HY simultaneously (affected=2)
    snap_hd = BaseStatSnapshot(
        snapshot_id="s-hd",
        character_id="char-dual",
        mode=BaselineMode.DERIVED_BASE,
        derived_base_panel={
            "min_phys_atk": 1800.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.35,
            "white_crit": 1.60,
            "white_affinity": 0.40,
        },
    )
    snap_hy = BaseStatSnapshot(
        snapshot_id="s-hy",
        character_id="char-dual",
        mode=BaselineMode.DERIVED_BASE,
        derived_base_panel={
            "min_phys_atk": 1000.0,
            "max_phys_atk": 2600.0,
            "white_precision": 1.35,
            "white_crit": 0.40,
            "white_affinity": 0.30,
        },
    )
    params_joint = CombatParameters(
        resistance_r=1.0,
        crit_mult_base=1.80,
        affinity_mult_base=1.50,
        five_stat_coeffs={"shi": {"max_phys_atk": 2.0, "white_affinity": 0.001}},
        is_synthetic=True,
    )
    sess_joint = CultivationSession(
        session_id="sess-joint",
        character_id="char-dual",
        budget_caps=(SessionBudgetCap("sess-joint", "lvzhun_stone", "115", 4, 0),),
    )
    plan_joint = generate_single_step_plan(
        PlanningState(
            character=char,
            equipments=(shared_ring,),
            loadouts=(ld_hd, ld_hy),
            target_loadout_ids=("L-HD", "L-HY"),
            rule_pack=rule_pack,
            combat_params=params_joint,
            base_snapshots_by_loadout={"L-HD": snap_hd, "L-HY": snap_hy},
            resource_balances=(ResourceBalance("char-dual", "lvzhun_stone", "115", 10, 0),),
            active_session=sess_joint,
            cost_quotes=(_quote_for(shared_ring, slot_idx=3),),
            candidate_equipment_ids=("ring-shared",),
            candidate_tune_pools={"ring": ("max_phys_atk",)},
            reference_roll_values={"max_phys_atk": 120.0},
            now_iso="2026-11-29T00:00:00+00:00",
            allow_synthetic_demo=True,
        )
    )
    assert plan_joint.primary_action is not None
    assert plan_joint.primary_action.affected_loadout_count == 2

    # Same affinity+shi equipment yields strictly higher gain on Huiyi than crit-crowded Hengdao
    from yanyun_optimizer.calculator import compare_loadouts_delta

    ld_hd_alt = replace(
        ld_hd,
        loadout_id="L-HD-ALT",
        slots=(LoadoutSlot("L-HD-ALT", LoadoutSlotKey.RING, "ring-aff-shi", "hantian"),),
    )
    ld_hy_alt = replace(
        ld_hy,
        loadout_id="L-HY-ALT",
        slots=(LoadoutSlot("L-HY-ALT", LoadoutSlotKey.RING, "ring-aff-shi", "feisun"),),
    )
    eq_map = {"ring-shared": shared_ring, "ring-aff-shi": aff_shi_ring}
    cmp_hd = compare_loadouts_delta(
        ld_hd,
        ld_hd_alt,
        eq_map,
        rule_pack=rule_pack,
        base_snapshot=snap_hd,
        combat_params=params_joint,
    )
    cmp_hy = compare_loadouts_delta(
        ld_hy,
        ld_hy_alt,
        eq_map,
        rule_pack=rule_pack,
        base_snapshot=snap_hy,
        combat_params=params_joint,
    )
    assert cmp_hd.score_delta is not None and cmp_hy.score_delta is not None
    assert cmp_hy.score_delta > cmp_hd.score_delta


def test_ac021_ac022_ac023_safety_floor_tie_breaker_and_hold() -> None:
    """AC-021 (safety floor), AC-022 (deterministic single-step), AC-023 (HOLD wins)."""
    base_affixes = (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),)

    # AC-021: stock=2, safety_floor=1 -> only 1 available, cost=2 MUST be blocked!
    s_floor, _, _ = _setup_precision_gap_state(
        head_affixes=base_affixes,
        chest_affixes=base_affixes,
        stock_qty=2,
        budget_cap=4,
    )
    p_floor = generate_single_step_plan(s_floor)
    assert p_floor.recommendation_kind == RecommendationKind.HOLD_RESOURCES
    assert all(
        any("BLOCKED_SAFETY_FLOOR_OR_STOCK" in r for r in b.blocking_reasons)
        for b in p_floor.blocked_actions
    )

    # AC-022: Identical candidates run twice produce 100% identical deterministic primary choice
    s_tie, _, _ = _setup_precision_gap_state(head_affixes=base_affixes, chest_affixes=base_affixes)
    r1 = generate_single_step_plan(s_tie)
    r2 = generate_single_step_plan(s_tie)
    assert r1.primary_action is not None and r2.primary_action is not None
    assert r1.primary_action.action_id == r2.primary_action.action_id
    assert len(r1.primary_action.conditional_branches) >= 1

    # AC-023: High HOLD ROI threshold causes HOLD_RESOURCES to win explicitly
    s_hold = replace(s_tie, hold_roi_threshold=99999.0)
    p_hold = generate_single_step_plan(s_hold)
    assert p_hold.recommendation_kind == RecommendationKind.HOLD_RESOURCES
    assert p_hold.hold_comparison["decision"] == "HOLD_RESOURCES_WINS"


def test_ac034_ac035_ac036_ac050_scoped_stop_loss_and_both_counterexamples() -> None:
    """AC-034 (95% vs 100%), AC-035 (unverified), AC-036 (provable), AC-050 (2-step transmute)."""
    rule_pack = load_rule_pack(RULES_DIR)
    cand_b = Equipment(
        equipment_id="chest-B",
        character_id="char-1",
        slot_type=SlotType.CHEST,
        rarity=Rarity.GOLD,
        name="半成品胸甲B",
        origin_tier=115,
        current_tier=115,
        affixes=(
            EquipmentAffix(AffixPositionKind.TUNED, 1, "min_phys_atk", 50.0),
            EquipmentAffix(AffixPositionKind.TUNED, 2, "hp", 1000.0),
        ),
        tuned_count=2,
        is_fully_tuned=False,
    )
    scope_tune = StopLossProofScope(
        budget_scope={"lvzhun_stone": 4},
        time_or_cooldown_horizon_days=0.0,
        allowed_actions=("TUNE_NEXT_SLOT",),
        target_loadout_ids=("L1",),
        comparison_baseline_label="已毕业胸甲A(100.00)",
        covered_scope="remaining_2_tune_slots_only",
    )

    # Synthetic score function reproducing calculation-and-optimization.md §4.2 exactly:
    # 95% (133.0 + 0.152) -> 99.40 <= 100.00; 100% (140.0 + 0.16) -> 100.80 > 100.00!
    def _score_ac034(eq: Equipment) -> float:
        atk = sum(a.value for a in eq.affixes if a.stat_id == "max_phys_atk")
        crit = sum(a.value for a in eq.affixes if a.stat_id == "crit_rate")
        return 72.8 + (atk / 140.0) * 14.0 + (crit / 0.16) * 14.0

    params_caps = CombatParameters(
        affix_hard_caps={"max_phys_atk": 140.0, "crit_rate": 0.16},
        is_synthetic=True,
    )
    # AC-034: 95% is 99.40 (no gain), 100% is 100.80 (beats 100.00) -> MUST NOT be HARD_STOP_LOSS
    v34 = evaluate_tuning_stop_loss(
        cand_b,
        candidate_stat_pool=("max_phys_atk", "crit_rate"),
        baseline_score=100.0,
        score_equipment_fn=_score_ac034,
        proof_scope=scope_tune,
        combat_params=params_caps,
        search_exact_coverage=True,
        monotonic_non_decreasing_stats=("max_phys_atk", "crit_rate"),
    )
    assert v34.status == StopLossStatus.CONDITIONAL_STOP_WARNING
    assert v34.empirical_95_score is not None and abs(v34.empirical_95_score - 99.40) < 0.01
    assert v34.provable_upper_bound_score is not None
    assert abs(v34.provable_upper_bound_score - 100.80) < 0.01
    assert "极小概率" not in v34.explanation

    # AC-035: Missing verified caps OR approximate search coverage -> CONDITIONAL_STOP_WARNING
    v35_nocaps = evaluate_tuning_stop_loss(
        cand_b,
        candidate_stat_pool=("max_phys_atk", "crit_rate"),
        baseline_score=105.0,
        score_equipment_fn=_score_ac034,
        proof_scope=scope_tune,
        combat_params=CombatParameters(affix_hard_caps=None),
        monotonic_non_decreasing_stats=("max_phys_atk", "crit_rate"),
    )
    assert v35_nocaps.status == StopLossStatus.CONDITIONAL_STOP_WARNING
    assert "AFFIX_HARD_CAPS_UNVERIFIED_RULE_006" in v35_nocaps.unverified_assumptions

    v35_approx = evaluate_tuning_stop_loss(
        cand_b,
        candidate_stat_pool=("max_phys_atk", "crit_rate"),
        baseline_score=105.0,
        score_equipment_fn=_score_ac034,
        proof_scope=scope_tune,
        combat_params=params_caps,
        search_exact_coverage=False,
        monotonic_non_decreasing_stats=("max_phys_atk", "crit_rate"),
    )
    assert v35_approx.status == StopLossStatus.CONDITIONAL_STOP_WARNING
    assert "SEARCH_COVERAGE_APPROXIMATE_OR_TRUNCATED" in v35_approx.unverified_assumptions

    # AC-036: Verified caps + exact coverage + 100% bound (100.80) <= baseline (102.00) -> HARD_STOP
    v36 = evaluate_tuning_stop_loss(
        cand_b,
        candidate_stat_pool=("max_phys_atk", "crit_rate"),
        baseline_score=102.0,
        score_equipment_fn=_score_ac034,
        proof_scope=scope_tune,
        combat_params=params_caps,
        search_exact_coverage=True,
        monotonic_non_decreasing_stats=("max_phys_atk", "crit_rate"),
    )
    assert v36.status == StopLossStatus.HARD_STOP_LOSS
    assert v36.proof_scope.covered_scope == "remaining_2_tune_slots_only"

    # AC-050: 4-stat closed library {X1, X2, X3, X4}; budget=2, horizon=4d (cooldown=3d -> 2 steps)
    # Step 1 reaches X3 (99.20 <= 100.00); Step 2 resets history and reaches X4 (101.50 > 100.00)!
    eq_tr = Equipment(
        equipment_id="eq-tr-50",
        character_id="char-1",
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="多步转律反例件",
        origin_tier=115,
        current_tier=115,
        affixes=(
            EquipmentAffix(AffixPositionKind.TUNED, 4, "X1", 10.0, is_transmuted=True),
        ),
        tuned_count=4,
        is_fully_tuned=True,
        transmute_status=TransmuteStatus.TRANSMUTED,
        transmute_history_completeness=TransmuteHistoryCompleteness.COMPLETE,
        transmuted_slot_index=4,
        historical_transmuted_stats=frozenset({"X2", "X4"}),
    )
    score_by_stat = {"X1": 96.0, "X2": 98.0, "X3": 99.20, "X4": 101.50}

    def _score_ac050(eq: Equipment) -> float:
        for a in eq.affixes:
            if a.position_kind == AffixPositionKind.TUNED and a.slot_index == 4:
                return score_by_stat[a.stat_id] * (a.value / 100.0)
        return 0.0

    params_50 = CombatParameters(
        transmute_libraries={"syn_4": ("X1", "X2", "X3", "X4")},
        affix_hard_caps={"X1": 100.0, "X2": 100.0, "X3": 100.0, "X4": 100.0},
        empty_pool_reset_policy="RESET_HISTORY_KEEP_CURRENT",
        is_synthetic=True,
    )
    scope_50 = StopLossProofScope(
        budget_scope={"transmute_stone": 2},
        time_or_cooldown_horizon_days=4.0,
        allowed_actions=("TRANSMUTE_CORRECTION",),
        target_loadout_ids=("L1",),
        comparison_baseline_label="穿戴件A(100.00)",
        covered_scope="round_2_steps_4d",
    )

    # Single-step only check degrades to CONDITIONAL_STOP_WARNING with single_next_correction_only
    v50_single = evaluate_transmute_correction_stop_loss(
        eq_tr,
        library_id="syn_4",
        transmuted_slot_index=4,
        baseline_score=100.0,
        score_equipment_fn=_score_ac050,
        proof_scope=scope_50,
        rule_pack=rule_pack,
        combat_params=params_50,
        budget_transmute_stones=2,
        single_step_only=True,
        monotonic_non_decreasing_stats=("X1", "X2", "X3", "X4"),
    )
    assert v50_single.status == StopLossStatus.CONDITIONAL_STOP_WARNING
    assert v50_single.proof_scope.covered_scope == "single_next_correction_only"

    # Full 2-step expansion finds X4=101.50 > 100.00 -> MUST NOT emit HARD_STOP_LOSS
    v50_full = evaluate_transmute_correction_stop_loss(
        eq_tr,
        library_id="syn_4",
        transmuted_slot_index=4,
        baseline_score=100.0,
        score_equipment_fn=_score_ac050,
        proof_scope=scope_50,
        rule_pack=rule_pack,
        combat_params=params_50,
        budget_transmute_stones=2,
        single_step_only=False,
        monotonic_non_decreasing_stats=("X1", "X2", "X3", "X4"),
    )
    assert v50_full.status != StopLossStatus.HARD_STOP_LOSS
    assert v50_full.provable_upper_bound_score is not None
    assert abs(v50_full.provable_upper_bound_score - 101.50) < 0.01


def test_ac040_ac047_ac048_ac049_ac053_planner_gates_and_zero_budget_stop() -> None:
    """AC-040, AC-047, AC-048, AC-049 (planner part), AC-053 (planner part)."""
    base_affixes = (EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),)

    # AC-049: stock=8 > safety_floor=1, BUT session remaining_budget=0 -> planner MUST stop!
    s_zero_budget, _, _ = _setup_precision_gap_state(
        head_affixes=base_affixes,
        chest_affixes=base_affixes,
        stock_qty=8,
        budget_cap=2,
        budget_spent=2,
    )
    p_zero = generate_single_step_plan(s_zero_budget)
    assert p_zero.recommendation_kind == RecommendationKind.HOLD_RESOURCES
    assert p_zero.remaining_effective_budgets["lvzhun_stone@115"] == 0
    assert all(
        any("BLOCKED_SESSION_BUDGET_EXHAUSTED" in r for r in b.blocking_reasons)
        for b in p_zero.blocked_actions
    )

    # AC-047 & AC-053: Missing quote for cand-C, stale revision quote for cand-H
    s_base, cand_h, _ = _setup_precision_gap_state(
        head_affixes=base_affixes,
        chest_affixes=base_affixes,
        head_rev="rev-h2",
    )
    stale_q_h = _quote_for(replace(cand_h, revision_id="rev-h1"), slot_idx=3)
    p_quotes = generate_single_step_plan(replace(s_base, cost_quotes=(stale_q_h,)))
    blk_by_eq = {b.target_equipment_id: b for b in p_quotes.blocked_actions}
    assert "BLOCKED_COST_QUOTE_STALE" in blk_by_eq["cand-H"].blocking_reasons
    assert "BLOCKED_COST_UNKNOWN" in blk_by_eq["cand-C"].blocking_reasons

    # AC-048: DELTA_ONLY blocks paid actions while keeping free optimization & material filter
    p_delta = generate_single_step_plan(replace(s_base, base_snapshot=None))
    assert p_delta.recommendation_kind == RecommendationKind.BLOCKED_NEEDS_VERIFICATION
    assert p_delta.free_loadout_optimization is not None
    assert "MISSING_BASELINE_PANEL_PRECISION" in p_delta.pending_verification_reasons
    assert all(
        "BLOCKED_MISSING_BASELINE_PANEL" in b.blocking_reasons for b in p_delta.blocked_actions
    )

    # AC-040: Purely five-stat tune pool with RULE-016 five_stat_coeffs=None pauses paid action
    p_five = generate_single_step_plan(
        replace(
            s_base,
            candidate_tune_pools={"head": ("jin", "agility"), "chest": ("shi",)},
        )
    )
    assert all(
        "BLOCKED_MISSING_FIVE_STAT_COEFFICIENTS_RULE_016" in b.blocking_reasons
        for b in p_five.blocked_actions
    )


def test_ac002_graduated_item_persisted_across_restart_serves_as_planner_benchmark(
    tmp_path: Path,
) -> None:
    """AC-002: Graduated ring persists across restart, acts as benchmark, not re-recommended."""
    db_path = tmp_path / "ac002_grad.db"
    rule_pack = load_rule_pack(RULES_DIR)

    repo1 = SqliteCharacterRepository(db_path)
    char = Character(character_id="char-grad", name="横刀毕业测试")
    repo1.save_character(char)

    grad_ring = Equipment(
        equipment_id="ring-grad-1",
        character_id="char-grad",
        revision_id="rev-g1",
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="已毕业神戒",
        origin_tier=115,
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun",),
        affixes=(
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 150.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "max_phys_atk", 140.0),
            EquipmentAffix(AffixPositionKind.TUNED, 2, "crit_rate", 14.0, unit="percent"),
            EquipmentAffix(AffixPositionKind.TUNED, 3, "min_phys_atk", 120.0),
        ),
        tuned_count=3,
        is_fully_tuned=False,
        graduated_for_paths=("lieshi_jun",),
    )
    weak_blank = Equipment(
        equipment_id="ring-blank-1",
        character_id="char-grad",
        revision_id="rev-b1",
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="未毕业坯子戒",
        origin_tier=115,
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun",),
        affixes=(
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "hp", 500.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "outer_def", 60.0),
            EquipmentAffix(AffixPositionKind.TUNED, 2, "hp", 600.0),
            EquipmentAffix(AffixPositionKind.TUNED, 3, "outer_def", 50.0),
        ),
        tuned_count=3,
        is_fully_tuned=False,
    )
    repo1.save_equipment(grad_ring)
    repo1.save_equipment(weak_blank)

    ld = Loadout(
        loadout_id="L1",
        character_id="char-grad",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1", LoadoutSlotKey.RING, "ring-grad-1", "feisun"),),
    )
    repo1.save_loadout(ld)
    repo1.set_active_loadout("char-grad", "L1")
    repo1.set_resource_balance(ResourceBalance("char-grad", "lvzhun_stone", "115", 10, 0))
    repo1.open_session(
        character_id="char-grad",
        initial_caps=[("lvzhun_stone", "115", 4)],
        goal_summary="AC-002 毕业基准测试轮次",
    )
    repo1.save_cost_quote(_quote_for(weak_blank, slot_idx=4))
    repo1.save_cost_quote(_quote_for(grad_ring, slot_idx=4))

    # Simulate restart by opening a brand new repository instance
    repo2 = SqliteCharacterRepository(db_path)
    loaded_char = repo2.get_character("char-grad")
    assert loaded_char is not None
    loaded_grad = repo2.get_equipment("ring-grad-1")
    assert loaded_grad is not None
    assert "lieshi_jun" in loaded_grad.graduated_for_paths

    snap = BaseStatSnapshot(
        snapshot_id="snap-grad",
        character_id="char-grad",
        mode=BaselineMode.DERIVED_BASE,
        bound_loadout_id="L1",
        derived_base_panel={
            "min_phys_atk": 1200.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.35,
            "white_crit": 1.00,
            "white_affinity": 0.15,
        },
    )
    params = CombatParameters(
        resistance_r=1.0,
        affix_hard_caps={"max_phys_atk": 140.0, "crit_rate": 0.14},
        is_synthetic=True,
    )
    plan = generate_single_step_plan(
        PlanningState(
            character=loaded_char,
            equipments=tuple(repo2.list_equipments("char-grad")),
            loadouts=tuple(repo2.list_loadouts("char-grad")),
            rule_pack=rule_pack,
            combat_params=params,
            base_snapshot=snap,
            resource_balances=tuple(repo2.list_resource_balances("char-grad")),
            active_session=repo2.get_active_session("char-grad"),
            cost_quotes=tuple(repo2.list_cost_quotes("char-grad")),
            candidate_equipment_ids=None,  # Default discovery must skip graduated piece!
            candidate_tune_pools={"ring": ("max_phys_atk", "crit_rate")},
            reference_roll_values={"max_phys_atk": 120.0, "crit_rate": 0.12},
            now_iso="2026-11-29T00:00:00+00:00",
            allow_synthetic_demo=True,
        )
    )
    all_targets = {
        a.target_equipment_id for a in (*plan.ranked_actions, *plan.blocked_actions)
    }
    assert "ring-grad-1" not in all_targets
    assert "ring-blank-1" in all_targets
    assert len(plan.stop_loss_verdicts) == 1
    verdict = plan.stop_loss_verdicts[0]
    assert verdict.status == StopLossStatus.HARD_STOP_LOSS
    assert "已毕业基准件:已毕业神戒(ring-grad-1)" in verdict.proof_scope.comparison_baseline_label


def test_cli_manual_entry_and_demo_loops_hengdao_and_huiyi(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-037/AC-038 synthetic loops + local CLI manual workflow: plan -> feedback -> re-plan."""
    # 1) Hengdao synthetic demo loop: Step 1 closes precision gap -> P1 STALE -> P2 HOLD
    hd_db = tmp_path / "hengdao_demo.db"
    hd_res = run_demo_loop("hengdao", hd_db, rules_dir=RULES_DIR)
    assert hd_res["synthetic"] is True
    assert hd_res["real_sample_status"] == "PENDING_REAL_DATA_CAPTURE"
    assert hd_res["plan1"]["recommendation_kind"] == "PAID_SINGLE_STEP"
    assert hd_res["plan1"]["primary_equipment_id"] == "eq-hd-cand-head"
    assert hd_res["feedback"]["plan1_status_after_feedback"] == PlanStatus.STALE.value
    assert hd_res["feedback"]["old_revision_id"] != hd_res["feedback"]["new_revision_id"]
    assert hd_res["plan2"]["remaining_effective_budgets"]["lvzhun_stone@115"] == 2
    # After H closed the 6% precision gap, free swap into upgraded H beats spending more stones!
    assert hd_res["plan2"]["recommendation_kind"] in {"FREE_LOADOUT_SWAP", "HOLD_RESOURCES"}

    # 2) Huiyi synthetic demo loop: Step 1 exhausts round cap 2 -> P2 stops despite stock=8 (AC-049)
    hy_db = tmp_path / "huiyi_demo.db"
    hy_res = run_demo_loop("huiyi", hy_db, rules_dir=RULES_DIR)
    assert hy_res["synthetic"] is True
    assert hy_res["plan1"]["recommendation_kind"] == "PAID_SINGLE_STEP"
    assert hy_res["plan1"]["primary_equipment_id"] == "eq-hy-cand-ring"
    assert hy_res["feedback"]["plan1_status_after_feedback"] == PlanStatus.STALE.value
    assert hy_res["plan2"]["remaining_effective_budgets"]["lvzhun_stone@115"] == 0
    assert any(
        any("BLOCKED_SESSION_BUDGET_EXHAUSTED" in r for r in b["blocking_reasons"])
        for b in hy_res["plan2"]["blocked_actions"]
    )

    # 3) Direct CLI subcommand invocation: init -> plan -> feedback -> add-quote -> plan -> status
    manual_db = tmp_path / "manual_cli.db"
    hd_json = EXAMPLES_DIR / "hengdao_manual_entry.json"
    assert cli_main(["init", "--input", str(hd_json), "--db", str(manual_db)]) == 0
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(manual_db),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(hd_json),
                "--json",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "feedback",
                "--db",
                str(manual_db),
                "--character-id",
                "demo-char-hengdao-001",
                "--idempotency-key",
                "K_CLI_MANUAL_1",
                "--action-type",
                "TUNE_NEXT_SLOT",
                "--equipment-id",
                "eq-hd-cand-head",
                "--add-affix",
                "outer_def:88:flat:3",
                "--tuned-count",
                "3",
                "--spend",
                "lvzhun_stone:115:2",
                "--session-id",
                "sess-hd-round-1",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "add-quote",
                "--db",
                str(manual_db),
                "--character-id",
                "demo-char-hengdao-001",
                "--equipment-id",
                "eq-hd-cand-head",
                "--operation",
                "TUNE_NEXT_SLOT",
                "--slot-index",
                "4",
                "--cost",
                "lvzhun_stone:2",
            ]
        )
        == 0
    )
    # Flush earlier stdout before capturing status JSON cleanly
    capsys.readouterr()
    assert (
        cli_main(
            [
                "status",
                "--db",
                str(manual_db),
                "--character-id",
                "demo-char-hengdao-001",
            ]
        )
        == 0
    )

    repo = SqliteCharacterRepository(manual_db)
    plans = repo.list_decision_plans("demo-char-hengdao-001")
    assert len(plans) == 1 and plans[0].status == PlanStatus.STALE
    bal = repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115")
    assert bal is not None and bal.quantity == 8
    # Verify CLI JSON output parses cleanly
    raw_out = capsys.readouterr().out
    status_payload = json.loads(raw_out)
    assert status_payload["character"]["character_id"] == "demo-char-hengdao-001"

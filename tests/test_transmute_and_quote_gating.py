"""Transmutation eligibility/cooldown/history/preview & cost-quote gate tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from yanyun_optimizer.calculator import CombatParameters
from yanyun_optimizer.domain import (
    ActionCostQuote,
    AffixPositionKind,
    CooldownEvidence,
    CostQuoteSource,
    Equipment,
    EquipmentAffix,
    FeedbackActionType,
    PreviewPoolSnapshot,
    Rarity,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
)
from yanyun_optimizer.planner import (
    TransmuteEligibilityStatus,
    assess_transmutation,
    resolve_action_cost_quote,
)
from yanyun_optimizer.rules import load_rule_pack

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"
CRIT_6 = ("max_phys_atk", "min_phys_atk", "crit_rate", "agility", "jin", "lieshi_atk")


def _params_with_lib() -> CombatParameters:
    return CombatParameters(
        transmute_libraries={"crit_6": CRIT_6},
        is_synthetic=True,
    )


def _base_gear(**overrides: object) -> Equipment:
    data: dict[str, object] = {
        "equipment_id": "eq-1",
        "character_id": "char-1",
        "revision_id": "rev-1",
        "slot_type": SlotType.RING,
        "rarity": Rarity.GOLD,
        "name": "测试金环",
        "origin_tier": 115,
        "current_tier": 115,
        "is_chengyin": False,
        "tuned_count": 4,
        "is_fully_tuned": True,
        "affixes": (
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "hp", 1000.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "max_phys_atk", 120.0),
            EquipmentAffix(AffixPositionKind.TUNED, 2, "agility", 32.0),
            EquipmentAffix(AffixPositionKind.TUNED, 3, "jin", 32.0),
            EquipmentAffix(AffixPositionKind.TUNED, 4, "min_phys_atk", 60.0),
        ),
    }
    data.update(overrides)
    return Equipment(**data)  # type: ignore[arg-type]


def test_ac011_ac012_chengyin_transmute_rejects_105_to_115_and_pauses_unknown_origin() -> None:
    """AC-011 (105->115 INELIGIBLE) and AC-012 (origin_tier=None -> ELIGIBILITY_UNKNOWN)."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = _params_with_lib()

    # AC-011: origin_tier=105 upgraded to 115 chengyin gear MUST be INELIGIBLE (RULE-009c)
    eq_105 = _base_gear(
        is_chengyin=True,
        origin_tier=105,
        current_tier=115,
        transmute_status=TransmuteStatus.CONFIRMED_NEVER_TRANSMUTED,
    )
    res_105 = assess_transmutation(
        eq_105,
        operation_type=FeedbackActionType.POST_CHENGYIN_TRANSMUTE,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_105.status == TransmuteEligibilityStatus.INELIGIBLE
    assert res_105.eligible is False
    assert "INELIGIBLE_CHENGYIN_ORIGIN_BELOW_110_RULE_009C" in res_105.blocking_reasons

    # AC-012: chengyin gear with unknown origin_tier=None MUST pause as ELIGIBILITY_UNKNOWN
    eq_unknown = _base_gear(
        is_chengyin=True,
        origin_tier=None,
        current_tier=115,
        transmute_status=TransmuteStatus.CONFIRMED_NEVER_TRANSMUTED,
    )
    res_unk = assess_transmutation(
        eq_unknown,
        operation_type=FeedbackActionType.POST_CHENGYIN_TRANSMUTE,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_unk.status == TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN
    assert res_unk.eligible is False
    assert "BLOCKED_CHENGYIN_ORIGIN_TIER_UNKNOWN_RULE_009C" in res_unk.blocking_reasons


def test_ac013_transmute_correction_cooldown_active_utc_normalized() -> None:
    """AC-013: Last transmute 36h ago under CN 3-day cooldown -> COOLDOWN_ACTIVE with 36h left."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = _params_with_lib()

    eq_cd = _base_gear(
        transmute_status=TransmuteStatus.TRANSMUTED,
        transmute_history_completeness=TransmuteHistoryCompleteness.COMPLETE,
        transmuted_slot_index=4,
        cooldown_evidence=CooldownEvidence.KNOWN_TIMESTAMP,
        # 2026-11-27T20:00:00+08:00 == 2026-11-27T12:00:00+00:00 (36h before 2026-11-29T00:00:00Z)
        last_transmute_at="2026-11-27T20:00:00+08:00",
    )
    res = assess_transmutation(
        eq_cd,
        operation_type=FeedbackActionType.TRANSMUTE_CORRECTION,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res.status == TransmuteEligibilityStatus.COOLDOWN_ACTIVE
    assert res.eligible is False
    assert res.remaining_cooldown_hours is not None
    assert abs(res.remaining_cooldown_hours - 36.0) < 1e-4


def test_ac014_first_transmute_distinguishes_confirmed_never_vs_unknown_empty_history() -> None:
    """AC-014: CONFIRMED_NEVER_TRANSMUTED succeeds; UNKNOWN with empty history is blocked."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = _params_with_lib()

    eq_confirmed = _base_gear(
        transmute_status=TransmuteStatus.CONFIRMED_NEVER_TRANSMUTED,
        transmute_history_completeness=TransmuteHistoryCompleteness.NOT_APPLICABLE,
        transmute_history=(),
    )
    res_ok = assess_transmutation(
        eq_confirmed,
        operation_type=FeedbackActionType.FIRST_TRANSMUTE,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_ok.eligible is True
    assert res_ok.candidate_pool == ("crit_rate", "lieshi_atk")
    assert "非概率" in res_ok.probability_disclaimer or "严禁解读" in res_ok.probability_disclaimer

    # Quick-entered item with transmute_history=() but transmute_status=UNKNOWN MUST block!
    eq_unknown = _base_gear(
        transmute_status=TransmuteStatus.UNKNOWN,
        transmute_history_completeness=TransmuteHistoryCompleteness.PARTIAL_OR_UNKNOWN,
        transmute_history=(),
    )
    res_blk = assess_transmutation(
        eq_unknown,
        operation_type=FeedbackActionType.FIRST_TRANSMUTE,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_blk.eligible is False
    assert res_blk.status == TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN
    assert "BLOCKED_TRANSMUTE_STATUS_UNKNOWN" in res_blk.blocking_reasons


def test_ac015_ac016_transmute_correction_history_exclusion_and_empty_pool_pause() -> None:
    """AC-015: History exclusion shrinks pool to 1; AC-016: exhausted pool pauses cleanly."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = _params_with_lib()

    # AC-015: kept {max_phys_atk, agility, jin}, current slot4=min_phys_atk, hist={lieshi_atk}
    eq_15 = _base_gear(
        transmute_status=TransmuteStatus.TRANSMUTED,
        transmute_history_completeness=TransmuteHistoryCompleteness.COMPLETE,
        transmuted_slot_index=4,
        historical_transmuted_stats=frozenset({"lieshi_atk"}),
        cooldown_evidence=CooldownEvidence.USER_CONFIRMED_READY,
    )
    res_15 = assess_transmutation(
        eq_15,
        operation_type=FeedbackActionType.TRANSMUTE_CORRECTION,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_15.eligible is True
    assert res_15.candidate_pool == ("crit_rate",)

    # AC-016: adding crit_rate to history exhausts all 6 stats -> CANDIDATE_POOL_EMPTY
    eq_16 = replace(eq_15, historical_transmuted_stats=frozenset({"lieshi_atk", "crit_rate"}))
    res_16 = assess_transmutation(
        eq_16,
        operation_type=FeedbackActionType.TRANSMUTE_CORRECTION,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_16.eligible is False
    assert res_16.status == TransmuteEligibilityStatus.CANDIDATE_POOL_EMPTY
    assert "BLOCKED_EMPTY_POOL" in res_16.blocking_reasons


def test_ac045_ac046_seen_transmuted_mark_blocks_until_preview_and_cooldown_confirmed() -> None:
    """AC-045/046: [转] with empty history/unknown cooldown blocks; preview+cooldown recovers."""
    rule_pack = load_rule_pack(RULES_DIR)
    params = _params_with_lib()

    # AC-045: OCR/manual saw [转] on slot 4, history empty & incomplete, cooldown unknown
    eq_45 = _base_gear(
        transmute_status=TransmuteStatus.TRANSMUTED,
        transmute_history_completeness=TransmuteHistoryCompleteness.PARTIAL_OR_UNKNOWN,
        transmuted_slot_index=4,
        transmute_history=(),
        cooldown_evidence=CooldownEvidence.UNKNOWN,
        last_transmute_at=None,
    )
    # Must NOT allow FIRST_TRANSMUTE
    first_try = assess_transmutation(
        eq_45,
        operation_type=FeedbackActionType.FIRST_TRANSMUTE,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert first_try.eligible is False
    assert first_try.status == TransmuteEligibilityStatus.INELIGIBLE

    # Must block TRANSMUTE_CORRECTION with BOTH history & cooldown reasons and empty pool
    corr_45 = assess_transmutation(
        eq_45,
        operation_type=FeedbackActionType.TRANSMUTE_CORRECTION,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert corr_45.eligible is False
    assert corr_45.candidate_pool == ()
    assert "BLOCKED_HISTORY_INCOMPLETE" in corr_45.blocking_reasons
    assert "BLOCKED_COOLDOWN_UNKNOWN" in corr_45.blocking_reasons

    # Stale preview bound to an OLD revision must NOT unblock!
    eq_stale_preview = replace(
        eq_45,
        cooldown_evidence=CooldownEvidence.USER_CONFIRMED_READY,
        in_game_preview_pool=PreviewPoolSnapshot(
            library_id="crit_6",
            candidate_stat_ids=("crit_rate", "agility"),
            equipment_revision_id="rev-OLD",
            captured_at="2026-11-28T00:00:00+00:00",
        ),
    )
    res_stale = assess_transmutation(
        eq_stale_preview,
        operation_type=FeedbackActionType.TRANSMUTE_CORRECTION,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_stale.eligible is False
    assert "PREVIEW_POOL_STALE_REVISION_MISMATCH" in res_stale.blocking_reasons

    # AC-046: Confirm cooldown ready + current-revision preview -> recovers single-step pool
    eq_46 = replace(
        eq_45,
        cooldown_evidence=CooldownEvidence.USER_CONFIRMED_READY,
        in_game_preview_pool=PreviewPoolSnapshot(
            library_id="crit_6",
            candidate_stat_ids=("crit_rate", "agility"),
            equipment_revision_id=eq_45.revision_id,
            captured_at="2026-11-29T00:00:00+00:00",
        ),
    )
    res_46 = assess_transmutation(
        eq_46,
        operation_type=FeedbackActionType.TRANSMUTE_CORRECTION,
        library_id="crit_6",
        target_slot_index=4,
        rule_pack=rule_pack,
        combat_params=params,
        now_iso="2026-11-29T00:00:00+00:00",
    )
    assert res_46.eligible is True
    assert res_46.candidate_pool == ("crit_rate", "agility")
    assert res_46.pool_source == "IN_GAME_PREVIEW_POOL"
    assert "PROBABILITY_DISTRIBUTION_UNKNOWN_RULE_017" in res_46.unrecovered_boundaries
    assert "SINGLE_STEP_PREVIEW_ONLY_NO_MULTI_STEP_HARD_STOP" in res_46.unrecovered_boundaries
    assert "EMPTY_POOL_RESET_BEHAVIOR_UNKNOWN_RULE_009B" in res_46.unrecovered_boundaries


def test_ac047_ac053_cost_quote_binding_blocks_unknown_other_item_and_stale_revision() -> None:
    """AC-047 & AC-053: Player quote binds target item & revision; rule table matches globally."""
    eq1 = _base_gear(equipment_id="E1", revision_id="rev-1", slot_type=SlotType.HEAD)
    eq2 = _base_gear(equipment_id="E2", revision_id="rev-a", slot_type=SlotType.HEAD)
    eq1_rev2 = replace(eq1, revision_id="rev-2")

    q_e1 = ActionCostQuote(
        quote_id="Q-E1",
        character_id="char-1",
        source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
        equipment_id="E1",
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

    # E1@rev-1 matches
    ok_res = resolve_action_cost_quote(
        [q_e1],
        eq1,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    )
    assert ok_res.ok is True and ok_res.quote == q_e1

    # Same-spec E2 MUST NOT reuse E1's player quote -> BLOCKED_COST_UNKNOWN
    e2_res = resolve_action_cost_quote(
        [q_e1],
        eq2,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    )
    assert e2_res.ok is False and e2_res.blocking_code == "BLOCKED_COST_UNKNOWN"

    # E1 after revision change -> BLOCKED_COST_QUOTE_STALE
    stale_res = resolve_action_cost_quote(
        [q_e1],
        eq1_rev2,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    )
    assert stale_res.ok is False and stale_res.blocking_code == "BLOCKED_COST_QUOTE_STALE"

    # Verified global rule table still matches E2 cleanly
    q_rule = ActionCostQuote(
        quote_id="Q-RULE",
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
    rule_res = resolve_action_cost_quote(
        [q_e1, q_rule],
        eq2,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    )
    assert rule_res.ok is True and rule_res.quote == q_rule

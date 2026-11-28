"""Atomic idempotent feedback, budget sessions (AC-020, AC-024, AC-028, AC-049, AC-051)."""

from __future__ import annotations

from pathlib import Path

import pytest

from yanyun_optimizer.adapters.sqlite import SqliteCharacterRepository
from yanyun_optimizer.domain import (
    ActionCostQuote,
    ActionFeedbackRequest,
    AffixPositionKind,
    Character,
    ConsumedEquipmentRecord,
    CostQuoteSource,
    DecisionPlanRecord,
    Equipment,
    EquipmentAffix,
    EquipmentMutation,
    FeedbackActionType,
    InsufficientResourceStockError,
    InvalidEquipmentLifecycleError,
    LifecycleStatus,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    PlanStatus,
    ProtectedAssetConsumptionError,
    Rarity,
    ResourceBalance,
    ResourceSpendItem,
    SessionAttributionMode,
    SessionAttributionRequiredError,
    SlotType,
    effective_available_resource,
    new_uuid7,
)


def _setup_character_and_ring(
    tmp_path: Path,
) -> tuple[Path, SqliteCharacterRepository, str, Equipment]:
    db_path = tmp_path / "feedback.db"
    repo = SqliteCharacterRepository(db_path)
    char_id = new_uuid7()
    repo.save_character(Character(character_id=char_id, name="调律侠"))
    ring = Equipment(
        equipment_id=new_uuid7(),
        character_id=char_id,
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="共享金环",
        origin_tier=115,
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun", "hantian"),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),),
        tuned_count=0,
    )
    saved_ring = repo.save_equipment(ring)
    return db_path, repo, char_id, saved_ring


def test_ac049_round_budget_exhausted_persists_across_restart_replay_and_overspend(
    tmp_path: Path,
) -> None:
    """AC-049 (persistence & transaction part): stock=10, cap=2, spend=2 -> stock=8, rem=0."""
    db_path, repo, char_id, ring = _setup_character_and_ring(tmp_path)
    repo.set_resource_balance(
        ResourceBalance(char_id, "transmute_stone", "115", quantity=10, safety_floor=1)
    )
    session = repo.open_session(
        character_id=char_id,
        initial_caps=[("transmute_stone", "115", 2)],
        goal_summary="首轮转律",
    )
    char_before = repo.get_character(char_id)
    assert char_before is not None

    req_k1 = ActionFeedbackRequest(
        idempotency_key="K1",
        character_id=char_id,
        action_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_session_id=session.session_id,
        target_equipment_mutation=EquipmentMutation(
            equipment_id=ring.equipment_id,
            new_affixes=(
                EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),
                EquipmentAffix(AffixPositionKind.TUNED, 1, "precision_rate", 12.0, unit="percent"),
            ),
            tuned_count=1,
        ),
        resource_spends=(ResourceSpendItem("transmute_stone", "115", 2),),
    )
    receipt1 = repo.submit_action_feedback(req_k1)
    assert receipt1.replayed is False
    assert receipt1.new_state_version == char_before.state_version + 1
    assert receipt1.recorded_session_id == session.session_id

    # Simulate refresh & full process restart with new SqliteCharacterRepository
    restarted = SqliteCharacterRepository(db_path)
    bal = restarted.get_resource_balance(char_id, "transmute_stone", "115")
    sess_after = restarted.get_active_session(char_id)
    assert bal is not None and bal.quantity == 8
    assert sess_after is not None
    cap = sess_after.get_cap("transmute_stone", "115")
    assert cap is not None
    assert cap.initial_budget == 2
    assert cap.spent_in_session == 2
    assert cap.remaining_budget == 0
    assert effective_available_resource(bal, cap) == 0

    # Duplicate submit (AC-024 + AC-049): cached receipt, stock stays 8, spent stays 2
    receipt_replay = restarted.submit_action_feedback(req_k1)
    assert receipt_replay.replayed is True
    assert receipt_replay.feedback_id == receipt1.feedback_id
    bal_after_replay = restarted.get_resource_balance(char_id, "transmute_stone", "115")
    sess_after_replay = restarted.get_active_session(char_id)
    assert bal_after_replay is not None and bal_after_replay.quantity == 8
    assert sess_after_replay is not None
    cap_replay = sess_after_replay.get_cap("transmute_stone", "115")
    assert cap_replay is not None and cap_replay.spent_in_session == 2
    assert len(restarted.list_equipment_revisions(ring.equipment_id)) == 2

    # Explicit budget adjustment preserves spent_in_session
    adjusted = restarted.adjust_session_budget(
        session.session_id,
        resource_code="transmute_stone",
        tier_scope="115",
        new_initial_budget=4,
    )
    adj_cap = adjusted.get_cap("transmute_stone", "115")
    assert adj_cap is not None and adj_cap.spent_in_session == 2 and adj_cap.remaining_budget == 2

    # Overspend sub-case: new session with initial_budget=2, player deviates and spends 3
    sess2 = restarted.open_session(
        character_id=char_id,
        initial_caps=[("transmute_stone", "115", 2)],
        close_existing_reason="START_ROUND_2",
    )
    receipt_over = restarted.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K2",
            character_id=char_id,
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=sess2.session_id,
            resource_spends=(ResourceSpendItem("transmute_stone", "115", 3),),
        )
    )
    assert len(receipt_over.overspent_warnings) == 1
    bal_over = restarted.get_resource_balance(char_id, "transmute_stone", "115")
    sess2_after = restarted.get_active_session(char_id)
    assert bal_over is not None and bal_over.quantity == 5
    assert sess2_after is not None
    cap2 = sess2_after.get_cap("transmute_stone", "115")
    assert cap2 is not None
    assert cap2.spent_in_session == 3
    assert cap2.remaining_budget == 0
    assert cap2.overspent_amount == 1
    assert effective_available_resource(bal_over, cap2) == 0


def test_ac051_delayed_feedback_books_to_round_a_leaves_round_b_untouched_and_blocks_ambiguous(
    tmp_path: Path,
) -> None:
    """AC-051: Round A delayed backfill deducts stock once, books to A, keeps B untouched."""
    _db_path, repo, char_id, ring = _setup_character_and_ring(tmp_path)
    repo.set_resource_balance(
        ResourceBalance(char_id, "lvzhun_stone", "115", quantity=10, safety_floor=0)
    )

    session_a = repo.open_session(
        character_id=char_id,
        initial_caps=[("lvzhun_stone", "115", 2)],
        goal_summary="A 轮",
    )
    repo.close_session(session_a.session_id, reason="FINISHED_A")
    session_b = repo.open_session(
        character_id=char_id,
        initial_caps=[("lvzhun_stone", "115", 3)],
        goal_summary="B 轮",
    )

    # 1) Ambiguous delayed feedback without target_session_id must require explicit attribution
    with pytest.raises(SessionAttributionRequiredError) as exc_info:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_AMBIGUOUS",
                character_id=char_id,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=None,
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            )
        )
    assert session_a.session_id in exc_info.value.candidate_session_ids
    assert session_b.session_id in exc_info.value.candidate_session_ids
    assert exc_info.value.active_session_id == session_b.session_id
    # Stock must remain untouched after rollback
    bal_unchanged = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    assert bal_unchanged is not None and bal_unchanged.quantity == 10

    # 2) Explicit delayed backfill attributed to closed Round A
    delayed_req = ActionFeedbackRequest(
        idempotency_key="K_DELAY_A",
        character_id=char_id,
        action_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_session_id=session_a.session_id,
        target_equipment_mutation=EquipmentMutation(
            equipment_id=ring.equipment_id,
            tuned_count=1,
        ),
        resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
    )
    receipt = repo.submit_action_feedback(delayed_req)
    assert receipt.recorded_session_id == session_a.session_id

    # Replaying delayed feedback keeps stock at 8 and does not double-book Round A
    replay = repo.submit_action_feedback(delayed_req)
    assert replay.replayed is True

    bal_after = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    assert bal_after is not None and bal_after.quantity == 8

    a_after = repo.get_session(session_a.session_id)
    b_after = repo.get_session(session_b.session_id)
    assert a_after is not None and b_after is not None
    cap_a = a_after.get_cap("lvzhun_stone", "115")
    cap_b = b_after.get_cap("lvzhun_stone", "115")
    assert cap_a is not None and cap_a.spent_in_session == 2 and cap_a.remaining_budget == 0
    assert cap_b is not None and cap_b.spent_in_session == 0 and cap_b.remaining_budget == 3

    # 3) Explicit OUT_OF_SESSION_BACKFILL deducts stock without touching Round A or B
    repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_OUT_OF_SESSION",
            character_id=char_id,
            action_type=FeedbackActionType.MANUAL_ADJUSTMENT,
            attribution_mode=SessionAttributionMode.OUT_OF_SESSION_BACKFILL,
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
        )
    )
    bal_final = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    b_final = repo.get_session(session_b.session_id)
    assert bal_final is not None and bal_final.quantity == 7
    assert b_final is not None
    cap_b_final = b_final.get_cap("lvzhun_stone", "115")
    assert cap_b_final is not None and cap_b_final.spent_in_session == 0


def test_ac020_shared_equipment_feedback_updates_both_loadouts_stales_plans_and_quotes(
    tmp_path: Path,
) -> None:
    """AC-020 (domain/persistence part) & AC-053 (revision invalidates player quote)."""
    _db_path, repo, char_id, ring = _setup_character_and_ring(tmp_path)

    repo.save_loadout(
        Loadout(
            loadout_id="L1",
            character_id=char_id,
            name="横刀配装",
            path_id="lieshi_jun",
            martial_art_main_id="zhanxue_hengdao",
            martial_art_sub_id="shifang_modao",
            slots=(LoadoutSlot("L1", LoadoutSlotKey.RING, ring.equipment_id, "feisun"),),
        )
    )
    repo.save_loadout(
        Loadout(
            loadout_id="L2",
            character_id=char_id,
            name="会意配装",
            path_id="mingjin_ying",
            martial_art_main_id="jiju_nine_sword",
            martial_art_sub_id="jiuqu_spear",
            slots=(LoadoutSlot("L2", LoadoutSlotKey.RING, ring.equipment_id, "hantian"),),
        )
    )
    char = repo.get_character(char_id)
    assert char is not None
    p1 = repo.save_decision_plan(
        DecisionPlanRecord("P1", char_id, None, "L1", char.state_version, summary="横刀计划")
    )
    p2 = repo.save_decision_plan(
        DecisionPlanRecord("P2", char_id, None, "L2", char.state_version, summary="会意计划")
    )
    # Bind player quote to current ring revision
    repo.save_cost_quote(
        ActionCostQuote(
            quote_id="Q1",
            character_id=char_id,
            source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
            equipment_id=ring.equipment_id,
            applicable_equipment_revision_id=ring.revision_id,
            server="CN",
            game_version="2.9.5B",
            current_tier=115,
            rarity=Rarity.GOLD,
            slot_type=SlotType.RING,
            target_slot_index=1,
            operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
            costs={"lvzhun_stone": 2},
        )
    )

    receipt = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_SHARED_RING",
            character_id=char_id,
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            attribution_mode=SessionAttributionMode.OUT_OF_SESSION_BACKFILL,
            target_equipment_mutation=EquipmentMutation(
                equipment_id=ring.equipment_id,
                new_affixes=(
                    EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),
                    EquipmentAffix(AffixPositionKind.TUNED, 1, "max_phys_atk", 132.0),
                ),
                tuned_count=1,
            ),
        )
    )
    assert set(receipt.invalidated_plan_ids) == {p1.plan_id, p2.plan_id}

    plans = {p.plan_id: p for p in repo.list_decision_plans(char_id)}
    assert plans["P1"].status == PlanStatus.STALE
    assert plans["P2"].status == PlanStatus.STALE

    updated_ring = repo.get_equipment(ring.equipment_id)
    assert updated_ring is not None
    assert updated_ring.revision_id == receipt.new_equipment_revision_id
    assert len(updated_ring.affixes) == 2

    # Both loadouts still point to the single unique equipment_id with independent sets
    l1 = repo.get_loadout("L1")
    l2 = repo.get_loadout("L2")
    assert l1 is not None and l1.slots[0].equipment_id == ring.equipment_id
    assert l2 is not None and l2.slots[0].equipment_id == ring.equipment_id
    assert l1.slots[0].selected_set_id == "feisun"
    assert l2.slots[0].selected_set_id == "hantian"

    # Prior revision-bound quote automatically stops matching after revision changed (AC-053)
    assert (
        repo.find_applicable_cost_quote(
            character_id=char_id,
            equipment=updated_ring,
            server="CN",
            game_version="2.9.5B",
            operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_slot_index=1,
        )
        is None
    )


def test_ac028_protected_equipment_consumption_requires_confirm_then_detaches_loadouts(
    tmp_path: Path,
) -> None:
    """AC-028: Unconfirmed protected consumption rolls back; confirmed truthfully updates."""
    _db_path, repo, char_id, ring = _setup_character_and_ring(tmp_path)
    grad_ring = Equipment(
        **{
            **ring.__dict__,
            "graduated_for_paths": ("lieshi_jun",),
            "is_locked": True,
        }
    )
    repo.save_equipment(grad_ring)
    repo.save_loadout(
        Loadout(
            loadout_id="L1",
            character_id=char_id,
            name="横刀",
            path_id="lieshi_jun",
            martial_art_main_id="zhanxue_hengdao",
            martial_art_sub_id="shifang_modao",
            slots=(LoadoutSlot("L1", LoadoutSlotKey.RING, ring.equipment_id, "feisun"),),
        )
    )
    char_before = repo.get_character(char_id)
    assert char_before is not None

    # First attempt without force confirmation -> rejected and rolled back
    with pytest.raises(ProtectedAssetConsumptionError) as exc_info:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_DISMANTLE_NO_CONFIRM",
                character_id=char_id,
                action_type=FeedbackActionType.DISMANTLE_EQUIPMENT,
                attribution_mode=SessionAttributionMode.OUT_OF_SESSION_BACKFILL,
                consumed_equipments=(
                    ConsumedEquipmentRecord(
                        equipment_id=ring.equipment_id,
                        target_lifecycle=LifecycleStatus.DISMANTLED,
                        force_record_protected_consumption=False,
                    ),
                ),
            )
        )
    assert "L1" in exc_info.value.referenced_loadout_ids
    char_still = repo.get_character(char_id)
    assert char_still is not None and char_still.state_version == char_before.state_version

    # Confirmed attempt -> truthfully marked DISMANTLED, detached from L1, audited
    receipt = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_DISMANTLE_CONFIRMED",
            character_id=char_id,
            action_type=FeedbackActionType.DISMANTLE_EQUIPMENT,
            attribution_mode=SessionAttributionMode.OUT_OF_SESSION_BACKFILL,
            consumed_equipments=(
                ConsumedEquipmentRecord(
                    equipment_id=ring.equipment_id,
                    target_lifecycle=LifecycleStatus.DISMANTLED,
                    force_record_protected_consumption=True,
                ),
            ),
        )
    )
    assert receipt.consumed_equipment_ids == (ring.equipment_id,)
    assert receipt.detached_loadout_refs == (
        {"equipment_id": ring.equipment_id, "loadout_id": "L1", "slot_key": "ring"},
    )
    eq_after = repo.get_equipment(ring.equipment_id)
    l1_after = repo.get_loadout("L1")
    assert eq_after is not None and eq_after.lifecycle_status == LifecycleStatus.DISMANTLED
    assert l1_after is not None and l1_after.slots == ()
    assert any(
        ev.event_type == "PROTECTED_ASSET_CONSUMPTION_RECORDED"
        for ev in repo.list_audit_events(char_id)
    )
    # Dismantled equipment cannot be re-equipped
    with pytest.raises(InvalidEquipmentLifecycleError):
        repo.save_loadout(
            Loadout(
                loadout_id="L1",
                character_id=char_id,
                name="横刀",
                path_id="lieshi_jun",
                martial_art_main_id="zhanxue_hengdao",
                martial_art_sub_id="shifang_modao",
                slots=(LoadoutSlot("L1", LoadoutSlotKey.RING, ring.equipment_id, "feisun"),),
            )
        )


def test_atomic_feedback_rolls_back_all_writes_on_mid_transaction_failure(
    tmp_path: Path,
) -> None:
    """Equipment revision, stock deduction, session spend, audit & state_version roll back."""
    _db_path, repo, char_id, ring = _setup_character_and_ring(tmp_path)
    repo.set_resource_balance(
        ResourceBalance(char_id, "lvzhun_stone", "115", quantity=5, safety_floor=0)
    )
    session = repo.open_session(
        character_id=char_id,
        initial_caps=[("lvzhun_stone", "115", 5)],
    )
    char_before = repo.get_character(char_id)
    assert char_before is not None
    plan = repo.save_decision_plan(
        DecisionPlanRecord(
            "P_ROLLBACK", char_id, session.session_id, None, char_before.state_version
        )
    )
    audit_count_before = len(repo.list_audit_events(char_id))
    rev_count_before = len(repo.list_equipment_revisions(ring.equipment_id))

    # Case 1: Simulated crash right before COMMIT
    def _boom() -> None:
        raise RuntimeError("Simulated disk failure before commit")

    with pytest.raises(RuntimeError, match="Simulated disk failure"):
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_ROLLBACK_1",
                character_id=char_id,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=session.session_id,
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ring.equipment_id,
                    tuned_count=1,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            ),
            _before_commit_hook=_boom,
        )

    # Case 2: Insufficient stock after mutating target equipment
    with pytest.raises(InsufficientResourceStockError):
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_ROLLBACK_2",
                character_id=char_id,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=session.session_id,
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ring.equipment_id,
                    tuned_count=1,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 99),),
            )
        )

    # Verify ZERO side effects persisted from either failed transaction
    char_after = repo.get_character(char_id)
    ring_after = repo.get_equipment(ring.equipment_id)
    bal_after = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    sess_after = repo.get_session(session.session_id)
    plans_after = {p.plan_id: p for p in repo.list_decision_plans(char_id)}

    assert char_after is not None and char_after.state_version == char_before.state_version
    assert ring_after is not None and ring_after.tuned_count == 0
    assert ring_after.revision_id == ring.revision_id
    assert bal_after is not None and bal_after.quantity == 5
    assert sess_after is not None
    cap_after = sess_after.get_cap("lvzhun_stone", "115")
    assert cap_after is not None and cap_after.spent_in_session == 0
    assert plans_after[plan.plan_id].status == PlanStatus.ACTIVE
    assert len(repo.list_audit_events(char_id)) == audit_count_before
    assert len(repo.list_equipment_revisions(ring.equipment_id)) == rev_count_before

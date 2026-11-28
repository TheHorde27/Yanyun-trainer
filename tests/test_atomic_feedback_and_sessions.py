"""Atomic idempotent feedback, budget sessions (AC-020, AC-024, AC-028, AC-049, AC-051)."""

from __future__ import annotations

from dataclasses import replace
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
    CrossCharacterOwnershipError,
    DecisionPlanRecord,
    DomainError,
    Equipment,
    EquipmentAffix,
    EquipmentMutation,
    EquipmentStateConflictError,
    FeedbackActionType,
    IdempotencyConflictError,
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


def test_delayed_feedback_cannot_overwrite_newer_confirmed_affixes_and_rolls_back(
    tmp_path: Path,
) -> None:
    """Finding 4: Newer result already logged; delayed older mutation conflicts and rolls back."""
    _db_path, repo, char_id, ring = _setup_character_and_ring(tmp_path)
    repo.set_resource_balance(
        ResourceBalance(char_id, "lvzhun_stone", "115", quantity=10, safety_floor=0)
    )
    session_a = repo.open_session(
        character_id=char_id,
        initial_caps=[("lvzhun_stone", "115", 2)],
        goal_summary="A 轮",
    )
    repo.close_session(session_a.session_id, reason="CLOSE_A")
    session_b = repo.open_session(
        character_id=char_id,
        initial_caps=[("lvzhun_stone", "115", 3)],
        goal_summary="B 轮",
    )

    # 1) Log NEWER Round B result first (T2) -> ring now has 2 tuned affixes & rev_new
    newer_affixes = (
        EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),
        EquipmentAffix(AffixPositionKind.TUNED, 1, "crit_rate", 13.0, unit="percent"),
        EquipmentAffix(AffixPositionKind.TUNED, 2, "max_phys_atk", 135.0),
    )
    rec_new = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_NEWER_B",
            character_id=char_id,
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=session_b.session_id,
            target_equipment_mutation=EquipmentMutation(
                equipment_id=ring.equipment_id,
                expected_equipment_revision_id=ring.revision_id,
                new_affixes=newer_affixes,
                tuned_count=2,
            ),
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
            occurred_at="2026-11-28T12:00:00+00:00",
        )
    )
    ring_after_b = repo.get_equipment(ring.equipment_id)
    char_after_b = repo.get_character(char_id)
    assert ring_after_b is not None and char_after_b is not None
    assert ring_after_b.revision_id == rec_new.new_equipment_revision_id

    # 2) Attempt delayed Round A feedback (T1 < T2) trying to overwrite ring with older affixes
    with pytest.raises(EquipmentStateConflictError) as exc_older:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_OLDER_A_MUTATE",
                character_id=char_id,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=session_a.session_id,
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ring.equipment_id,
                    new_affixes=(
                        EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),
                        EquipmentAffix(AffixPositionKind.TUNED, 1, "outer_def", 120.0),
                    ),
                    tuned_count=1,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
                occurred_at="2026-11-28T10:00:00+00:00",
            )
        )
    assert exc_older.value.code == "DELAYED_EQUIPMENT_MUTATION_CONFLICT"

    # 3) Explicit stale expected_equipment_revision_id also fails with full rollback
    with pytest.raises(EquipmentStateConflictError) as exc_stale:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_STALE_REV",
                character_id=char_id,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=session_b.session_id,
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ring.equipment_id,
                    expected_equipment_revision_id=ring.revision_id,
                    tuned_count=3,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
                occurred_at="2026-11-28T13:00:00+00:00",
            )
        )
    assert exc_stale.value.code == "STALE_EQUIPMENT_REVISION"

    # Verify ZERO partial updates after both conflicts
    ring_still = repo.get_equipment(ring.equipment_id)
    bal_still = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    sess_a_still = repo.get_session(session_a.session_id)
    sess_b_still = repo.get_session(session_b.session_id)
    char_still = repo.get_character(char_id)
    assert ring_still is not None and ring_still.affixes == newer_affixes
    assert ring_still.revision_id == ring_after_b.revision_id
    assert bal_still is not None and bal_still.quantity == 9
    assert sess_a_still is not None and sess_b_still is not None
    cap_a0 = sess_a_still.get_cap("lvzhun_stone", "115")
    cap_b0 = sess_b_still.get_cap("lvzhun_stone", "115")
    assert cap_a0 is not None and cap_a0.spent_in_session == 0
    assert cap_b0 is not None and cap_b0.spent_in_session == 1
    assert char_still is not None and char_still.state_version == char_after_b.state_version

    # 4) Provable historical spend-only backfill for Round A (T1 < T2, no state overwrite) succeeds
    rec_a_backfill = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_OLDER_A_SPEND_ONLY",
            character_id=char_id,
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=session_a.session_id,
            target_equipment_mutation=None,
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            notes=f"Backfill Round A spend for {ring.equipment_id}; current affixes already final.",
            occurred_at="2026-11-28T10:00:00+00:00",
        )
    )
    assert rec_a_backfill.recorded_session_id == session_a.session_id
    ring_final = repo.get_equipment(ring.equipment_id)
    bal_final = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    sess_a_final = repo.get_session(session_a.session_id)
    sess_b_final = repo.get_session(session_b.session_id)
    assert ring_final is not None and ring_final.affixes == newer_affixes
    assert bal_final is not None and bal_final.quantity == 7
    assert sess_a_final is not None and sess_b_final is not None
    cap_a_f = sess_a_final.get_cap("lvzhun_stone", "115")
    cap_b_f = sess_b_final.get_cap("lvzhun_stone", "115")
    assert cap_a_f is not None and cap_a_f.spent_in_session == 2 and cap_a_f.remaining_budget == 0
    assert cap_b_f is not None and cap_b_f.spent_in_session == 1 and cap_b_f.remaining_budget == 2


def test_cross_character_loadout_and_equipment_isolation_enforced(tmp_path: Path) -> None:
    """Finding 5a: Character B cannot overwrite Character A's entities or reference A's gear."""
    repo = SqliteCharacterRepository(tmp_path / "isolation.db")
    char_a = new_uuid7()
    char_b = new_uuid7()
    repo.save_character(Character(character_id=char_a, name="角色A"))
    repo.save_character(Character(character_id=char_b, name="角色B"))

    eq_a = repo.save_equipment(
        Equipment(
            equipment_id=new_uuid7(),
            character_id=char_a,
            slot_type=SlotType.RING,
            rarity=Rarity.GOLD,
            name="A的金环",
            current_tier=115,
            initial_set_id="feisun",
            unlocked_set_ids=("feisun",),
        )
    )
    eq_b = repo.save_equipment(
        Equipment(
            equipment_id=new_uuid7(),
            character_id=char_b,
            slot_type=SlotType.RING,
            rarity=Rarity.GOLD,
            name="B的金环",
            current_tier=115,
            initial_set_id="feisun",
            unlocked_set_ids=("feisun",),
        )
    )
    repo.save_loadout(
        Loadout(
            loadout_id="L_SHARED_ID",
            character_id=char_a,
            name="A的配装",
            path_id="lieshi_jun",
            martial_art_main_id="zhanxue_hengdao",
            martial_art_sub_id="shifang_modao",
            slots=(LoadoutSlot("L_SHARED_ID", LoadoutSlotKey.RING, eq_a.equipment_id, "feisun"),),
        )
    )

    # 1) Character B attempting to overwrite Character A's loadout ID -> blocked
    with pytest.raises(CrossCharacterOwnershipError) as exc_ld:
        repo.save_loadout(
            Loadout(
                loadout_id="L_SHARED_ID",
                character_id=char_b,
                name="B恶意覆盖",
                path_id="mingjin_ying",
                martial_art_main_id="jiju_nine_sword",
                martial_art_sub_id="jiuqu_spear",
                slots=(
                    LoadoutSlot("L_SHARED_ID", LoadoutSlotKey.RING, eq_b.equipment_id, "feisun"),
                ),
            )
        )
    assert exc_ld.value.code == "CROSS_CHARACTER_LOADOUT_CONFLICT"
    l_a = repo.get_loadout("L_SHARED_ID")
    assert l_a is not None and l_a.character_id == char_a and l_a.name == "A的配装"
    assert l_a.slots[0].equipment_id == eq_a.equipment_id

    # 2) Character B referencing Character A's equipment in B's loadout -> blocked
    with pytest.raises(CrossCharacterOwnershipError) as exc_ref:
        repo.save_loadout(
            Loadout(
                loadout_id="L_B_OWN",
                character_id=char_b,
                name="B越权引用",
                path_id="mingjin_ying",
                martial_art_main_id="jiju_nine_sword",
                martial_art_sub_id="jiuqu_spear",
                slots=(LoadoutSlot("L_B_OWN", LoadoutSlotKey.RING, eq_a.equipment_id, "feisun"),),
            )
        )
    assert exc_ref.value.code == "CROSS_CHARACTER_EQUIPMENT_REFERENCE"

    # 3) Character B overwriting Character A's equipment_id -> blocked
    with pytest.raises(CrossCharacterOwnershipError) as exc_eq:
        repo.save_equipment(replace(eq_a, character_id=char_b, name="窃取环"))
    assert exc_eq.value.code == "CROSS_CHARACTER_EQUIPMENT_CONFLICT"

    # 4) Character B referencing Character A's loadout in a decision plan -> blocked
    with pytest.raises(CrossCharacterOwnershipError) as exc_plan_ref:
        repo.save_decision_plan(
            DecisionPlanRecord("P_B_BAD", char_b, None, "L_SHARED_ID", 1, summary="越权计划")
        )
    assert exc_plan_ref.value.code == "CROSS_CHARACTER_LOADOUT_REFERENCE"


def test_idempotency_retry_vs_other_character_and_different_operation_conflict(
    tmp_path: Path,
) -> None:
    """Finding 5b: Same op retry returns receipt; other character or different op raises error."""
    repo = SqliteCharacterRepository(tmp_path / "idem_conflict.db")
    char_a = new_uuid7()
    char_b = new_uuid7()
    repo.save_character(Character(character_id=char_a, name="角色A"))
    repo.save_character(Character(character_id=char_b, name="角色B"))

    repo.set_resource_balance(ResourceBalance(char_a, "lvzhun_stone", "115", quantity=10))
    repo.set_resource_balance(ResourceBalance(char_b, "lvzhun_stone", "115", quantity=10))
    sess_a = repo.open_session(character_id=char_a, initial_caps=[("lvzhun_stone", "115", 5)])
    sess_b = repo.open_session(character_id=char_b, initial_caps=[("lvzhun_stone", "115", 5)])

    req_a = ActionFeedbackRequest(
        idempotency_key="K_UNIQUE_1",
        character_id=char_a,
        action_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_session_id=sess_a.session_id,
        resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
    )
    first = repo.submit_action_feedback(req_a)
    assert first.replayed is False

    # 1) Exact same character + same substantial operation retry -> returns original receipt once
    retry = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_UNIQUE_1",
            character_id=char_a,
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=sess_a.session_id,
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
        )
    )
    assert retry.replayed is True
    assert retry.feedback_id == first.feedback_id
    assert retry.character_id == char_a

    # 2) Different character reusing same idempotency_key -> conflict, never returns A's receipt
    with pytest.raises(IdempotencyConflictError) as exc_other_char:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_UNIQUE_1",
                character_id=char_b,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=sess_b.session_id,
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
            )
        )
    assert exc_other_char.value.code == "IDEMPOTENCY_KEY_CONFLICT_OTHER_CHARACTER"
    bal_b = repo.get_resource_balance(char_b, "lvzhun_stone", "115")
    assert bal_b is not None and bal_b.quantity == 10

    # 3) Same character reusing key for different substantial op (spend 2 instead of 1) -> conflict
    with pytest.raises(IdempotencyConflictError) as exc_diff_op:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_UNIQUE_1",
                character_id=char_a,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=sess_a.session_id,
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            )
        )
    assert exc_diff_op.value.code == "IDEMPOTENCY_KEY_CONFLICT_DIFFERENT_OPERATION"
    bal_a = repo.get_resource_balance(char_a, "lvzhun_stone", "115")
    assert bal_a is not None and bal_a.quantity == 9


def test_utc_instant_ordering_blocks_older_tz_same_instant_and_invalid_timestamps(
    tmp_path: Path,
) -> None:
    """P1-2: Compare feedback & session timestamps by UTC instant; block invalid/naive/tie."""
    import sqlite3

    db_path, repo, char_id, ring = _setup_character_and_ring(tmp_path)
    repo.set_resource_balance(
        ResourceBalance(char_id, "lvzhun_stone", "115", quantity=10, safety_floor=0)
    )
    session_a = repo.open_session(
        character_id=char_id,
        initial_caps=[("lvzhun_stone", "115", 2)],
        goal_summary="A 轮",
    )
    repo.close_session(session_a.session_id, reason="CLOSE_A")
    session_b = repo.open_session(
        character_id=char_id,
        initial_caps=[("lvzhun_stone", "115", 3)],
        goal_summary="B 轮",
    )

    # 1) Submit newer result at 2026-11-29T00:30:00+00:00 (00:30 UTC)
    newer_affixes = (
        EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),
        EquipmentAffix(AffixPositionKind.TUNED, 1, "crit_rate", 14.0, unit="percent"),
        EquipmentAffix(AffixPositionKind.TUNED, 2, "max_phys_atk", 136.0),
    )
    newer_req = ActionFeedbackRequest(
        idempotency_key="K_NEWER_UTC_0030",
        character_id=char_id,
        action_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_session_id=session_b.session_id,
        target_equipment_mutation=EquipmentMutation(
            equipment_id=ring.equipment_id,
            expected_equipment_revision_id=ring.revision_id,
            new_affixes=newer_affixes,
            tuned_count=2,
        ),
        resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
        occurred_at="2026-11-29T00:30:00+00:00",
    )
    rec_new = repo.submit_action_feedback(newer_req)
    ring_after_new = repo.get_equipment(ring.equipment_id)
    char_after_new = repo.get_character(char_id)
    assert ring_after_new is not None and char_after_new is not None

    # 2) Backfill OLDER result at 2026-11-29T08:00:00+08:00 (= 00:00 UTC < 00:30 UTC)
    # Lexicographically "08:00+08:00" > "00:30+00:00", so only true UTC comparison blocks it!
    with pytest.raises(EquipmentStateConflictError) as exc_older_tz:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_OLDER_CST_0800",
                character_id=char_id,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=session_a.session_id,
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ring.equipment_id,
                    new_affixes=(
                        EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),
                        EquipmentAffix(AffixPositionKind.TUNED, 1, "outer_def", 110.0),
                    ),
                    tuned_count=2,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
                occurred_at="2026-11-29T08:00:00+08:00",
            )
        )
    assert exc_older_tz.value.code == "DELAYED_EQUIPMENT_MUTATION_CONFLICT"

    # 3) Same UTC instant (2026-11-29T08:30:00+08:00 == 00:30 UTC) with different key -> tie error
    with pytest.raises(EquipmentStateConflictError) as exc_same_instant:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_SAME_INSTANT_CST_0830",
                character_id=char_id,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=session_b.session_id,
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ring.equipment_id,
                    tuned_count=3,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
                occurred_at="2026-11-29T08:30:00+08:00",
            )
        )
    assert exc_same_instant.value.code == "AMBIGUOUS_FEEDBACK_ORDER_CONFLICT"

    # 4) Invalid and naive (no timezone) timestamps must be rejected with zero side effects
    for bad_ts, expected_code in (
        ("not-a-timestamp", "INVALID_TIMESTAMP"),
        ("", "INVALID_TIMESTAMP"),
        ("2026-11-29T08:00:00", "MISSING_TIMEZONE_OFFSET"),
        ("2026-11-29", "MISSING_TIMEZONE_OFFSET"),
    ):
        with pytest.raises(DomainError) as exc_ts:
            repo.submit_action_feedback(
                ActionFeedbackRequest(
                    idempotency_key=f"K_BAD_TS_{expected_code}_{bad_ts}",
                    character_id=char_id,
                    action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                    target_session_id=session_b.session_id,
                    resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
                    occurred_at=bad_ts,
                )
            )
        assert exc_ts.value.code == expected_code

    # Verify affixes, revision, stock, session budgets, and state_version are 100% unchanged
    ring_check = repo.get_equipment(ring.equipment_id)
    bal_check = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    sess_a_check = repo.get_session(session_a.session_id)
    sess_b_check = repo.get_session(session_b.session_id)
    char_check = repo.get_character(char_id)
    assert ring_check is not None and ring_check.affixes == newer_affixes
    assert ring_check.revision_id == ring_after_new.revision_id
    assert bal_check is not None and bal_check.quantity == 9
    assert sess_a_check is not None and sess_b_check is not None
    cap_a = sess_a_check.get_cap("lvzhun_stone", "115")
    cap_b = sess_b_check.get_cap("lvzhun_stone", "115")
    assert cap_a is not None and cap_a.spent_in_session == 0
    assert cap_b is not None and cap_b.spent_in_session == 1
    assert char_check is not None and char_check.state_version == char_after_new.state_version

    # 5) Same request idempotent retry STILL succeeds without triggering tie conflict
    replay = repo.submit_action_feedback(newer_req)
    assert replay.replayed is True
    assert replay.feedback_id == rec_new.feedback_id

    # 6) AC-051 cross-round spend-only backfill at 2026-11-29T08:00:00+08:00 still books to A only
    backfill_a = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_AC051_CST_0800_SPEND_ONLY",
            character_id=char_id,
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=session_a.session_id,
            target_equipment_mutation=None,
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            occurred_at="2026-11-29T08:00:00+08:00",
        )
    )
    assert backfill_a.recorded_session_id == session_a.session_id
    sess_a_after = repo.get_session(session_a.session_id)
    sess_b_after = repo.get_session(session_b.session_id)
    bal_after_bf = repo.get_resource_balance(char_id, "lvzhun_stone", "115")
    assert sess_a_after is not None and sess_b_after is not None
    cap_a_after = sess_a_after.get_cap("lvzhun_stone", "115")
    cap_b_after = sess_b_after.get_cap("lvzhun_stone", "115")
    assert cap_a_after is not None and cap_a_after.spent_in_session == 2
    assert cap_b_after is not None and cap_b_after.spent_in_session == 1
    assert bal_after_bf is not None and bal_after_bf.quantity == 7

    # 7) Session attribution time comparison also normalizes timezones to UTC:
    # Single active session created at 00:30+00:00 must reject auto-attribution of 08:00+08:00
    char_tz = new_uuid7()
    repo.save_character(Character(character_id=char_tz, name="时区归属侠"))
    repo.set_resource_balance(
        ResourceBalance(char_tz, "lvzhun_stone", "115", quantity=5, safety_floor=0)
    )
    only_sess = repo.open_session(
        character_id=char_tz,
        initial_caps=[("lvzhun_stone", "115", 3)],
        goal_summary="单轮时区测试",
    )
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE cultivation_sessions SET created_at = ? WHERE session_id = ?;",
            ("2026-11-29T00:30:00+00:00", only_sess.session_id),
        )
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(SessionAttributionRequiredError):
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_TZ_PREDATES_SESSION",
                character_id=char_tz,
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=None,
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
                occurred_at="2026-11-29T08:00:00+08:00",
            )
        )
    bal_tz = repo.get_resource_balance(char_tz, "lvzhun_stone", "115")
    assert bal_tz is not None and bal_tz.quantity == 5

    # Reverse direction: session created at 08:30+08:00 (00:30 UTC), feedback at 00:45Z (00:45 UTC)
    # Lexicographically "00:45Z" < "08:30+08:00", but true UTC instant is AFTER session start.
    conn2 = sqlite3.connect(str(db_path))
    try:
        conn2.execute(
            "UPDATE cultivation_sessions SET created_at = ? WHERE session_id = ?;",
            ("2026-11-29T08:30:00+08:00", only_sess.session_id),
        )
        conn2.commit()
    finally:
        conn2.close()

    ok_after_tz = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_TZ_AFTER_SESSION_UTC",
            character_id=char_tz,
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=None,
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
            occurred_at="2026-11-29T00:45:00Z",
        )
    )
    assert ok_after_tz.recorded_session_id == only_sess.session_id
    bal_tz_after = repo.get_resource_balance(char_tz, "lvzhun_stone", "115")
    assert bal_tz_after is not None and bal_tz_after.quantity == 4

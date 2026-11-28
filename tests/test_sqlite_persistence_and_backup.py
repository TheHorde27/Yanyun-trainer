"""SQLite persistence, restart recovery (AC-001~003, AC-029), migrations, and backup (AC-010)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from yanyun_optimizer.adapters.sqlite import (
    LATEST_SCHEMA_VERSION,
    LOCAL_ONLY_RESTORE_WARNING,
    Migration,
    SqliteCharacterRepository,
    apply_migrations,
    export_logical_json,
    get_schema_version,
    restore_logical_json,
)
from yanyun_optimizer.adapters.sqlite.migrations import MIGRATIONS
from yanyun_optimizer.domain import (
    ActionCostQuote,
    ActionFeedbackRequest,
    AffixPositionKind,
    BackupRestoreAcknowledgementError,
    BaselineMode,
    BaseStatSnapshot,
    Character,
    CooldownEvidence,
    CostQuoteSource,
    DecisionPlanRecord,
    DomainError,
    Equipment,
    EquipmentAffix,
    EquipmentMutation,
    FeedbackActionType,
    IdempotencyConflictError,
    InvalidEquipmentLifecycleError,
    InvalidSetSelectionError,
    LifecycleStatus,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    PlanStatus,
    PreviewPoolSnapshot,
    Rarity,
    ResourceBalance,
    ResourceSpendItem,
    SceneType,
    SessionAttributionMode,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteRecord,
    TransmuteStatus,
    VaultStatEntry,
    active_equipped_equipments,
    compute_feedback_fingerprint,
    new_uuid7,
)


def test_full_character_archive_survives_restart_with_unlocked_sets_quotes_and_audit(
    tmp_path: Path,
) -> None:
    """AC-001, AC-002, AC-003, AC-029, AC-053 persistence: 100% lossless recovery on restart."""
    db_path = tmp_path / "yanyun.db"
    repo = SqliteCharacterRepository(db_path)

    char_id = new_uuid7()
    repo.save_character(Character(character_id=char_id, name="测试少侠", rule_tier=115))

    # Build full 10-slot equipment inventory + 1 unequipped graduated item
    ring_id = new_uuid7()
    ring_rev = new_uuid7()
    shared_ring = Equipment(
        equipment_id=ring_id,
        character_id=char_id,
        revision_id=ring_rev,
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="双套共享金环",
        origin_tier=115,
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun", "hantian"),
        affixes=(
            EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 55.0),
            EquipmentAffix(AffixPositionKind.TUNED, 1, "max_phys_atk", 130.0),
            EquipmentAffix(
                AffixPositionKind.TUNED, 2, "crit_rate", 14.5, unit="percent", is_transmuted=True
            ),
        ),
        tuned_count=2,
        transmute_status=TransmuteStatus.TRANSMUTED,
        transmute_history_completeness=TransmuteHistoryCompleteness.COMPLETE,
        transmuted_slot_index=2,
        transmute_history=(
            TransmuteRecord(
                record_id=new_uuid7(),
                operation_type="FIRST_TRANSMUTE",
                library_id="crit_6",
                slot_index=2,
                previous_stat_id="outer_def",
                rolled_stat_id="crit_rate",
                rolled_value=14.5,
                kept=True,
                occurred_at="2026-11-25T10:00:00+00:00",
            ),
        ),
        historical_transmuted_stats=frozenset({"crit_rate"}),
        in_game_preview_pool=PreviewPoolSnapshot(
            library_id="crit_6",
            candidate_stat_ids=("min_phys_atk", "agility"),
            equipment_revision_id=ring_rev,
            captured_at="2026-11-28T10:00:00+00:00",
        ),
        historical_transmute_vault=(VaultStatEntry(stat_id="agility", value=36.0),),
        last_transmute_at="2026-11-25T10:00:00+00:00",
        cooldown_evidence=CooldownEvidence.KNOWN_TIMESTAMP,
        graduated_for_paths=("lieshi_jun",),
    )
    repo.save_equipment(shared_ring)

    slot_specs: list[tuple[LoadoutSlotKey, SlotType, str | None, str | None]] = [
        (LoadoutSlotKey.MAIN_WEAPON, SlotType.WEAPON, "hengdao", "duanyue"),
        (LoadoutSlotKey.SUB_WEAPON, SlotType.WEAPON, "modao", "duanyue"),
        (LoadoutSlotKey.PENDANT, SlotType.PENDANT, None, "duanyue"),
        (LoadoutSlotKey.HEAD, SlotType.HEAD, None, "shiyu"),
        (LoadoutSlotKey.CHEST, SlotType.CHEST, None, "shiyu"),
        (LoadoutSlotKey.LEG, SlotType.LEG, None, "shiyu"),
        (LoadoutSlotKey.WRIST, SlotType.WRIST, None, "shiyu"),
        (LoadoutSlotKey.BOW, SlotType.BOW, None, None),
        (LoadoutSlotKey.THUMB_RING, SlotType.THUMB_RING, None, None),
    ]
    l1_slots: list[LoadoutSlot] = [
        LoadoutSlot("L1", LoadoutSlotKey.RING, ring_id, selected_set_id="feisun")
    ]
    for slot_key, stype, wsub, set_id in slot_specs:
        eq = Equipment(
            equipment_id=new_uuid7(),
            character_id=char_id,
            slot_type=stype,
            weapon_subtype=wsub,
            rarity=Rarity.GOLD,
            name=f"装备-{slot_key.value}",
            origin_tier=115,
            current_tier=115,
            initial_set_id=set_id,
            unlocked_set_ids=(set_id,) if set_id else (),
        )
        repo.save_equipment(eq)
        l1_slots.append(LoadoutSlot("L1", slot_key, eq.equipment_id, selected_set_id=set_id))

    unequipped_grad = Equipment(
        equipment_id=new_uuid7(),
        character_id=char_id,
        slot_type=SlotType.HEAD,
        rarity=Rarity.GOLD,
        name="已毕业未穿戴头",
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        graduated_for_paths=("lieshi_jun",),
    )
    repo.save_equipment(unequipped_grad)

    l1 = Loadout(
        loadout_id="L1",
        character_id=char_id,
        name="裂石·钧 横刀",
        path_id="lieshi_jun",
        sub_build_id="pure_hengdao",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        scene=SceneType.PVE_RAID,
        slots=tuple(l1_slots),
    )
    l2 = Loadout(
        loadout_id="L2",
        character_id=char_id,
        name="鸣金·影 会意",
        path_id="mingjin_ying",
        martial_art_main_id="jiju_nine_sword",
        martial_art_sub_id="jiuqu_spear",
        scene=SceneType.PVE_RAID,
        slots=(LoadoutSlot("L2", LoadoutSlotKey.RING, ring_id, selected_set_id="hantian"),),
    )
    repo.save_loadout(l1)
    repo.save_loadout(l2)
    repo.set_active_loadout(char_id, "L1")

    # Reject selecting non-unlocked set 'yudou' on L2
    with pytest.raises(InvalidSetSelectionError):
        repo.save_loadout(
            Loadout(
                loadout_id="L2",
                character_id=char_id,
                name="鸣金·影 会意",
                path_id="mingjin_ying",
                martial_art_main_id="jiju_nine_sword",
                martial_art_sub_id="jiuqu_spear",
                slots=(LoadoutSlot("L2", LoadoutSlotKey.RING, ring_id, selected_set_id="yudou"),),
            )
        )

    repo.save_base_stat_snapshot(
        BaseStatSnapshot(
            snapshot_id=new_uuid7(),
            character_id=char_id,
            mode=BaselineMode.PARTIAL_BASELINE,
            bound_loadout_id="L1",
            observed_panel={"eff_precision": 0.96, "white_precision": 1.27},
        )
    )
    repo.set_resource_balance(
        ResourceBalance(char_id, "transmute_stone", "115", quantity=10, safety_floor=2)
    )
    session = repo.open_session(
        character_id=char_id,
        initial_caps=[("transmute_stone", "115", 3)],
        goal_summary="横刀首轮调律",
    )
    quote = ActionCostQuote(
        quote_id=new_uuid7(),
        character_id=char_id,
        source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
        equipment_id=ring_id,
        applicable_equipment_revision_id=ring_rev,
        server="CN",
        game_version="2.9.5B",
        current_tier=115,
        rarity=Rarity.GOLD,
        slot_type=SlotType.RING,
        target_slot_index=3,
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        costs={"lvzhun_stone": 4},
    )
    repo.save_cost_quote(quote)
    char_before_restart = repo.get_character(char_id)
    assert char_before_restart is not None
    repo.save_decision_plan(
        DecisionPlanRecord(
            plan_id=new_uuid7(),
            character_id=char_id,
            session_id=session.session_id,
            loadout_id="L1",
            state_version=char_before_restart.state_version,
            summary="建议先调环第3槽",
        )
    )

    # Simulate process restart by instantiating a brand-new repository against the same SQLite file
    restarted = SqliteCharacterRepository(db_path)
    char_after = restarted.get_character(char_id)
    assert char_after is not None
    assert char_after.state_version == char_before_restart.state_version
    assert char_after.active_loadout_id == "L1"

    ring_after = restarted.get_equipment(ring_id)
    assert ring_after is not None
    assert ring_after.origin_tier == 115
    assert ring_after.unlocked_set_ids == ("feisun", "hantian")
    assert ring_after.graduated_for_paths == ("lieshi_jun",)
    assert len(ring_after.transmute_history) == 1
    assert ring_after.in_game_preview_pool is not None
    assert ring_after.in_game_preview_pool.candidate_stat_ids == ("min_phys_atk", "agility")
    assert len(ring_after.historical_transmute_vault) == 1

    # Verify independent selected_set_id across L1 & L2 after restart
    l1_after = restarted.get_loadout("L1")
    l2_after = restarted.get_loadout("L2")
    assert l1_after is not None and len(l1_after.slots) == 10
    assert l2_after is not None and l2_after.slots[0].selected_set_id == "hantian"
    l1_ring_slot = next(s for s in l1_after.slots if s.slot_key == LoadoutSlotKey.RING)
    assert l1_ring_slot.selected_set_id == "feisun"

    # AC-002 & AC-003: Unequipped graduated item persists graduation but is excluded from active set
    unequipped_after = restarted.get_equipment(unequipped_grad.equipment_id)
    assert unequipped_after is not None
    assert unequipped_after.graduated_for_paths == ("lieshi_jun",)
    eq_map = {e.equipment_id: e for e in restarted.list_equipments(char_id)}
    active_eqs = active_equipped_equipments(
        char_after, {ld.loadout_id: ld for ld in restarted.list_loadouts(char_id)}, eq_map
    )
    assert unequipped_grad.equipment_id not in {e.equipment_id for e in active_eqs}

    # Verify balances, session budget, quote, snapshot, plans, and audit events survive restart
    bal_after = restarted.get_resource_balance(char_id, "transmute_stone", "115")
    assert bal_after is not None and bal_after.quantity == 10 and bal_after.safety_floor == 2
    sess_after = restarted.get_active_session(char_id)
    assert sess_after is not None
    cap_after = sess_after.get_cap("transmute_stone", "115")
    assert (
        cap_after is not None
        and cap_after.initial_budget == 3
        and cap_after.remaining_budget == 3
    )
    matched_quote = restarted.find_applicable_cost_quote(
        character_id=char_id,
        equipment=ring_after,
        server="CN",
        game_version="2.9.5B",
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_slot_index=3,
    )
    assert matched_quote is not None and matched_quote.quote_id == quote.quote_id
    assert len(restarted.list_audit_events(char_id)) > 0


def test_repository_material_pool_filters_all_protected_and_referenced_items(
    tmp_path: Path,
) -> None:
    """AC-025, AC-026, AC-027 at repository level: only genuinely eligible items enter pool."""
    repo = SqliteCharacterRepository(tmp_path / "materials.db")
    char_id = new_uuid7()
    repo.save_character(Character(character_id=char_id, name="过滤测试"))

    eligible_fodder = Equipment(
        equipment_id=new_uuid7(),
        character_id=char_id,
        slot_type=SlotType.CHEST,
        rarity=Rarity.GOLD,
        name="可消耗素材胸甲",
        current_tier=115,
    )
    grad_unequipped = Equipment(
        equipment_id=new_uuid7(),
        character_id=char_id,
        slot_type=SlotType.CHEST,
        rarity=Rarity.GOLD,
        name="卸下已毕业胸甲",
        current_tier=115,
        graduated_for_paths=("mingjin_ying",),
    )
    reserved_unknown = Equipment(
        equipment_id=new_uuid7(),
        character_id=char_id,
        slot_type=SlotType.CHEST,
        rarity=Rarity.GOLD,
        name="预留牵丝霖胸甲",
        current_tier=115,
        reserved_for_paths=("qiansi_lin",),
    )
    inactive_ref = Equipment(
        equipment_id=new_uuid7(),
        character_id=char_id,
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="非激活配装引用环",
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun",),
    )
    for eq in (eligible_fodder, grad_unequipped, reserved_unknown, inactive_ref):
        repo.save_equipment(eq)

    repo.save_loadout(
        Loadout(
            loadout_id="L_INACTIVE",
            character_id=char_id,
            name="副修配装",
            path_id="mingjin_ying",
            martial_art_main_id="jiju_nine_sword",
            martial_art_sub_id="jiuqu_spear",
            slots=(
                LoadoutSlot(
                    "L_INACTIVE", LoadoutSlotKey.RING, inactive_ref.equipment_id, "feisun"
                ),
            ),
        )
    )

    pool_ids = [e.equipment_id for e in repo.list_eligible_material_candidates(char_id)]
    assert pool_ids == [eligible_fodder.equipment_id]


def test_pre_migration_hot_snapshot_created_before_schema_upgrade(tmp_path: Path) -> None:
    """Upgrading an existing SQLite DB must create a valid pre-migration snapshot first."""
    db_path = tmp_path / "upgrade.db"
    backup_dir = tmp_path / "backups"
    repo = SqliteCharacterRepository(db_path, backup_dir=backup_dir)
    char_id = new_uuid7()
    repo.save_character(Character(character_id=char_id, name="迁移前角色"))
    assert get_schema_version(db_path) == LATEST_SCHEMA_VERSION

    v2_migration = Migration(
        version=LATEST_SCHEMA_VERSION + 1,
        description="Test forward migration adding optional marker column",
        sql="ALTER TABLE characters ADD COLUMN test_marker TEXT DEFAULT 'v2';",
    )
    result = apply_migrations(
        db_path,
        backup_dir=backup_dir,
        migrations=(*MIGRATIONS, v2_migration),
    )
    assert result.previous_version == LATEST_SCHEMA_VERSION
    assert result.current_version == LATEST_SCHEMA_VERSION + 1
    assert result.pre_migration_snapshot_path is not None
    assert result.pre_migration_snapshot_path.is_file()

    # Verify snapshot preserved v1 schema and character data intact
    snap_conn = sqlite3.connect(str(result.pre_migration_snapshot_path))
    try:
        snap_ver = snap_conn.execute("SELECT MAX(version) FROM schema_migrations;").fetchone()[0]
        snap_name = snap_conn.execute(
            "SELECT name FROM characters WHERE character_id = ?;", (char_id,)
        ).fetchone()[0]
        assert snap_ver == LATEST_SCHEMA_VERSION
        assert snap_name == "迁移前角色"
    finally:
        snap_conn.close()


def test_logical_json_backup_and_restore_requires_local_only_acknowledgement(
    tmp_path: Path,
) -> None:
    """AC-010: Export logical JSON, reject restore without ack, restore cleanly with warning."""
    db_path = tmp_path / "backup_test.db"
    repo = SqliteCharacterRepository(db_path)
    char_id = new_uuid7()
    repo.save_character(Character(character_id=char_id, name="备份侠"))
    repo.set_resource_balance(
        ResourceBalance(char_id, "transmute_stone", "115", quantity=7, safety_floor=1)
    )
    repo.open_session(character_id=char_id, initial_caps=[("transmute_stone", "115", 2)])

    exported = export_logical_json(db_path)

    # Mutate live state after export
    repo.set_resource_balance(
        ResourceBalance(char_id, "transmute_stone", "115", quantity=0, safety_floor=0)
    )

    with pytest.raises(BackupRestoreAcknowledgementError):
        restore_logical_json(db_path, exported, acknowledge_local_only=False)

    res = restore_logical_json(
        db_path,
        exported,
        acknowledge_local_only=True,
        backup_dir=tmp_path / "restore_backups",
    )
    assert res.warning == LOCAL_ONLY_RESTORE_WARNING
    assert res.pre_restore_snapshot_path is not None and res.pre_restore_snapshot_path.is_file()

    restored_repo = SqliteCharacterRepository(db_path)
    bal = restored_repo.get_resource_balance(char_id, "transmute_stone", "115")
    assert bal is not None and bal.quantity == 7 and bal.safety_floor == 1
    sess = restored_repo.get_active_session(char_id)
    assert sess is not None
    cap = sess.get_cap("transmute_stone", "115")
    assert cap is not None and cap.initial_budget == 2 and cap.remaining_budget == 2


def test_restore_rejects_empty_missing_tables_bad_schema_and_preserves_live_db(
    tmp_path: Path,
) -> None:
    """Finding 1: Backup integrity validation rejects partial/invalid payloads without data loss."""
    db_path = tmp_path / "integrity.db"
    repo = SqliteCharacterRepository(db_path)
    char_id = new_uuid7()
    repo.save_character(Character(character_id=char_id, name="完整档案"))
    repo.set_resource_balance(
        ResourceBalance(char_id, "transmute_stone", "115", quantity=9, safety_floor=1)
    )
    valid_export = export_logical_json(db_path)

    # 1) tables: {} must fail and leave existing archive untouched
    empty_tables: dict[str, Any] = {**valid_export, "tables": {}}
    with pytest.raises(DomainError) as exc_empty:
        restore_logical_json(db_path, empty_tables, acknowledge_local_only=True)
    assert exc_empty.value.code == "MISSING_BACKUP_TABLES"

    # 2) Missing a single required table must fail
    missing_one_tables = dict(valid_export["tables"])
    del missing_one_tables["equipments"]
    with pytest.raises(DomainError) as exc_missing:
        restore_logical_json(
            db_path, {**valid_export, "tables": missing_one_tables}, acknowledge_local_only=True
        )
    assert exc_missing.value.code == "MISSING_BACKUP_TABLES"

    # 3) Unknown extra table must fail
    extra_table = dict(valid_export["tables"])
    extra_table["rogue_table"] = []
    with pytest.raises(DomainError) as exc_extra:
        restore_logical_json(
            db_path, {**valid_export, "tables": extra_table}, acknowledge_local_only=True
        )
    assert exc_extra.value.code == "UNKNOWN_BACKUP_TABLES"

    # 4) Invalid/missing schema_version (None, bool, 0, future) must fail
    for bad_ver in (None, True, 0, -1, "1", LATEST_SCHEMA_VERSION + 1):
        with pytest.raises(DomainError):
            restore_logical_json(
                db_path, {**valid_export, "schema_version": bad_ver}, acknowledge_local_only=True
            )

    # 5) Unknown column in row must fail
    bad_col_tables = {k: list(v) for k, v in valid_export["tables"].items()}
    bad_col_tables["characters"] = [{**bad_col_tables["characters"][0], "bogus_col": 123}]
    with pytest.raises(DomainError) as exc_col:
        restore_logical_json(
            db_path, {**valid_export, "tables": bad_col_tables}, acknowledge_local_only=True
        )
    assert exc_col.value.code == "UNKNOWN_BACKUP_COLUMN"

    # 6) Missing required NOT NULL column must fail
    missing_col_tables = {k: list(v) for k, v in valid_export["tables"].items()}
    char_row_incomplete = dict(missing_col_tables["characters"][0])
    del char_row_incomplete["name"]
    missing_col_tables["characters"] = [char_row_incomplete]
    with pytest.raises(DomainError) as exc_req:
        restore_logical_json(
            db_path, {**valid_export, "tables": missing_col_tables}, acknowledge_local_only=True
        )
    assert exc_req.value.code == "MISSING_REQUIRED_BACKUP_COLUMN"

    # 7) Foreign key violation inside payload must fail without touching live DB
    bad_fk_tables = {k: list(v) for k, v in valid_export["tables"].items()}
    bad_fk_tables["resource_balances"] = [
        {**bad_fk_tables["resource_balances"][0], "character_id": "nonexistent-char"}
    ]
    with pytest.raises(DomainError) as exc_fk:
        restore_logical_json(
            db_path, {**valid_export, "tables": bad_fk_tables}, acknowledge_local_only=True
        )
    assert exc_fk.value.code == "INVALID_BACKUP_CONSTRAINTS"

    # 8) Logical export read-snapshot isolation: concurrent writes do not leak mid-snapshot
    from yanyun_optimizer.adapters.sqlite import open_sqlite_connection, read_snapshot_transaction

    reader = open_sqlite_connection(db_path)
    try:
        with read_snapshot_transaction(reader):
            before_chars = reader.execute("SELECT character_id FROM characters;").fetchall()
            # Concurrent writer commits a new character while snapshot is open
            other_char = new_uuid7()
            repo.save_character(Character(character_id=other_char, name="并发写入角色"))
            after_chars = reader.execute("SELECT character_id FROM characters;").fetchall()
            assert [r["character_id"] for r in before_chars] == [
                r["character_id"] for r in after_chars
            ]
    finally:
        reader.close()

    # Live DB must remain 100% intact after all failed restore attempts
    live = SqliteCharacterRepository(db_path)
    char_live = live.get_character(char_id)
    bal_live = live.get_resource_balance(char_id, "transmute_stone", "115")
    assert char_live is not None and char_live.name == "完整档案"
    assert bal_live is not None and bal_live.quantity == 9


def test_stale_character_rename_does_not_clobber_state_version_or_active_loadout(
    tmp_path: Path,
) -> None:
    """Finding 2: Stale Character rename preserves version/loadout; planning edit bumps version."""
    repo = SqliteCharacterRepository(tmp_path / "char_ver.db")
    char_id = new_uuid7()
    stale_char = repo.save_character(Character(character_id=char_id, name="初名", rule_tier=115))
    assert stale_char.state_version == 1
    assert stale_char.active_loadout_id is None

    repo.save_loadout(
        Loadout(
            loadout_id="L1",
            character_id=char_id,
            name="横刀",
            path_id="lieshi_jun",
            martial_art_main_id="zhanxue_hengdao",
            martial_art_sub_id="shifang_modao",
            slots=(),
        )
    )
    after_switch = repo.set_active_loadout(char_id, "L1")
    assert after_switch.active_loadout_id == "L1"
    ver_after_switch = after_switch.state_version
    assert ver_after_switch > 1

    plan = repo.save_decision_plan(
        DecisionPlanRecord("P1", char_id, None, "L1", ver_after_switch, summary="有效计划")
    )

    # Rename using the STALE character object (state_version=1, active_loadout_id=None)
    renamed = repo.save_character(replace(stale_char, name="新名号"))
    assert renamed.name == "新名号"
    assert renamed.active_loadout_id == "L1"
    assert renamed.state_version == ver_after_switch
    plans_after_rename = {p.plan_id: p for p in repo.list_decision_plans(char_id)}
    assert plans_after_rename[plan.plan_id].status == PlanStatus.ACTIVE

    # Planning-relevant change (game_version / rule_tier) bumps state_version and stales plans
    upgraded = repo.save_character(replace(stale_char, name="新名号", game_version="2.9.6A"))
    assert upgraded.active_loadout_id == "L1"
    assert upgraded.game_version == "2.9.6A"
    assert upgraded.state_version == ver_after_switch + 1
    plans_after_upgrade = {p.plan_id: p for p in repo.list_decision_plans(char_id)}
    assert plans_after_upgrade[plan.plan_id].status == PlanStatus.STALE


def test_save_equipment_blocks_direct_dismantle_bypass_and_rotates_revision_invalidating_quote(
    tmp_path: Path,
) -> None:
    """Finding 3: save_equipment blocks direct dismantle bypass and rotates revision on edits."""
    repo = SqliteCharacterRepository(tmp_path / "eq_lifecycle.db")
    char_id = new_uuid7()
    repo.save_character(Character(character_id=char_id, name="防绕过侠"))

    init_rev = new_uuid7()
    ring = Equipment(
        equipment_id=new_uuid7(),
        character_id=char_id,
        revision_id=init_rev,
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="受保护金环",
        origin_tier=115,
        current_tier=115,
        initial_set_id="feisun",
        unlocked_set_ids=("feisun",),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),),
        tuned_count=0,
        in_game_preview_pool=PreviewPoolSnapshot(
            library_id="crit_6",
            candidate_stat_ids=("crit_rate", "max_phys_atk"),
            equipment_revision_id=init_rev,
            captured_at="2026-11-28T10:00:00+00:00",
        ),
        graduated_for_paths=("lieshi_jun",),
        is_locked=True,
    )
    saved_ring = repo.save_equipment(ring)
    repo.save_loadout(
        Loadout(
            loadout_id="L1",
            character_id=char_id,
            name="横刀",
            path_id="lieshi_jun",
            martial_art_main_id="zhanxue_hengdao",
            martial_art_sub_id="shifang_modao",
            slots=(LoadoutSlot("L1", LoadoutSlotKey.RING, saved_ring.equipment_id, "feisun"),),
        )
    )
    repo.save_cost_quote(
        ActionCostQuote(
            quote_id="Q_RING",
            character_id=char_id,
            source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
            equipment_id=saved_ring.equipment_id,
            applicable_equipment_revision_id=saved_ring.revision_id,
            server="CN",
            game_version="2.9.5B",
            current_tier=115,
            rarity=Rarity.GOLD,
            slot_type=SlotType.RING,
            target_slot_index=1,
            operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
            costs={"lvzhun_stone": 4},
        )
    )

    # 1) Direct save_equipment as DISMANTLED or CONSUMED_AS_MATERIAL must be rejected
    for forbidden_status in (LifecycleStatus.DISMANTLED, LifecycleStatus.CONSUMED_AS_MATERIAL):
        with pytest.raises(InvalidEquipmentLifecycleError) as exc_lc:
            repo.save_equipment(replace(saved_ring, lifecycle_status=forbidden_status))
        assert exc_lc.value.code == "LIFECYCLE_CONSUMPTION_REQUIRES_FEEDBACK"

    still_alive = repo.get_equipment(saved_ring.equipment_id)
    l1_still = repo.get_loadout("L1")
    assert still_alive is not None and still_alive.lifecycle_status == LifecycleStatus.IN_INVENTORY
    assert l1_still is not None and len(l1_still.slots) == 1

    # 2) Quote/preview-affecting edit with stale revision_id must mint a NEW revision & stale quote
    edited = repo.save_equipment(
        replace(
            saved_ring,
            tuned_count=1,
            affixes=(
                EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 50.0),
                EquipmentAffix(AffixPositionKind.TUNED, 1, "max_phys_atk", 130.0),
            ),
        ),
        revision_reason="MANUAL_EDIT_TUNE",
    )
    assert edited.revision_id != saved_ring.revision_id
    assert edited.in_game_preview_pool is None
    revs = repo.list_equipment_revisions(saved_ring.equipment_id)
    assert len(revs) == 2
    assert revs[-1].previous_revision_id == saved_ring.revision_id
    assert (
        repo.find_applicable_cost_quote(
            character_id=char_id,
            equipment=edited,
            server="CN",
            game_version="2.9.5B",
            operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_slot_index=1,
        )
        is None
    )


def _create_authentic_1dde046_v1_database(db_path: Path) -> dict[str, str]:
    """Create a real 1dde046 schema-v1 SQLite DB (no request_fingerprint/target_equipment_id)."""
    from yanyun_optimizer.adapters.sqlite.migrations import (
        V1_INITIAL_SCHEMA_SQL,
        _split_sql_statements,
    )

    char_id = new_uuid7()
    other_char_id = new_uuid7()
    ring_id = new_uuid7()
    rev1_id = new_uuid7()
    rev2_id = new_uuid7()
    session_id = new_uuid7()
    feedback_id = new_uuid7()
    now_iso = "2026-11-28T10:00:00+00:00"

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        # Execute v1 DDL directly (matching 1dde046 where action_feedbacks has 11 columns)
        for stmt in _split_sql_statements(V1_INITIAL_SCHEMA_SQL):
            conn.execute(stmt)
        # Assert authentic v1 shape: no request_fingerprint or target_equipment_id in v1 DDL
        v1_cols = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(action_feedbacks);").fetchall()
        }
        assert "request_fingerprint" not in v1_cols
        assert "target_equipment_id" not in v1_cols

        conn.execute(
            "INSERT INTO schema_migrations(version, description, applied_at) VALUES (1, ?, ?);",
            ("Initial Sprint 1.2 schema (1dde046)", now_iso),
        )
        for cid, cname, ver in ((char_id, "旧版主号", 3), (other_char_id, "旧版副号", 1)):
            conn.execute(
                "INSERT INTO characters(character_id, name, server, game_version, rule_tier, "
                "season_phase, active_loadout_id, state_version, created_at, updated_at) "
                "VALUES (?, ?, 'CN', '2.9.5B', 115, 'default', NULL, ?, ?, ?);",
                (cid, cname, ver, now_iso, now_iso),
            )
        conn.execute(
            "INSERT INTO equipments("
            "equipment_id, character_id, revision_id, slot_type, weapon_subtype, rarity, name, "
            "craft_score, origin_tier, current_tier, is_chengyin, initial_set_id, "
            "unlocked_set_ids_json, tuned_count, is_fully_tuned, transmute_status, "
            "transmute_history_completeness, transmuted_slot_index, "
            "historical_transmuted_stats_json, in_game_preview_pool_json, "
            "historical_transmute_vault_json, last_transmute_at, cooldown_evidence, "
            "cooldown_confirmed_at, last_reset_at, reset_cooldown_evidence, reset_count, "
            "dingyin_reforge_count, lifecycle_status, is_locked, is_protected, "
            "graduated_for_paths_json, reserved_for_paths_json, "
            "auto_high_potential_paths_json, created_at, updated_at"
            ") VALUES ("
            "?, ?, ?, 'ring', NULL, 'gold', '旧版金环', 100, 115, 115, 0, 'feisun', "
            "'[\"feisun\"]', 1, 0, 'CONFIRMED_NEVER_TRANSMUTED', 'NOT_APPLICABLE', NULL, "
            "'[]', NULL, '[]', NULL, 'UNKNOWN', NULL, NULL, 'UNKNOWN', 0, 0, 'IN_INVENTORY', "
            "0, 0, '[]', '[]', '[]', ?, ?);",
            (ring_id, char_id, rev2_id, now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO equipment_affixes("
            "equipment_id, position_kind, slot_index, stat_id, value, unit, "
            "is_transmuted, is_recommended"
            ") VALUES (?, 'INITIAL', 0, 'min_phys_atk', 50.0, 'flat', 0, 0);",
            (ring_id,),
        )
        conn.execute(
            "INSERT INTO equipment_affixes("
            "equipment_id, position_kind, slot_index, stat_id, value, unit, "
            "is_transmuted, is_recommended"
            ") VALUES (?, 'TUNED', 1, 'max_phys_atk', 120.0, 'flat', 0, 0);",
            (ring_id,),
        )
        conn.execute(
            "INSERT INTO equipment_revisions("
            "revision_id, equipment_id, character_id, previous_revision_id, reason, "
            "snapshot_payload_json, created_at"
            ") VALUES (?, ?, ?, ?, 'TUNE_NEXT_SLOT', '{}', ?);",
            (rev2_id, ring_id, char_id, rev1_id, now_iso),
        )
        conn.execute(
            "INSERT INTO resource_balances("
            "character_id, resource_code, tier_scope, quantity, safety_floor, updated_at"
            ") VALUES (?, 'lvzhun_stone', '115', 8, 1, ?);",
            (char_id, now_iso),
        )
        conn.execute(
            "INSERT INTO resource_balances("
            "character_id, resource_code, tier_scope, quantity, safety_floor, updated_at"
            ") VALUES (?, 'lvzhun_stone', '115', 10, 0, ?);",
            (other_char_id, now_iso),
        )
        conn.execute(
            "INSERT INTO cultivation_sessions("
            "session_id, character_id, status, goal_summary, created_at"
            ") VALUES (?, ?, 'ACTIVE', '旧版首轮', ?);",
            (session_id, char_id, now_iso),
        )
        conn.execute(
            "INSERT INTO session_budget_caps("
            "session_id, resource_code, tier_scope, initial_budget, spent_in_session"
            ") VALUES (?, 'lvzhun_stone', '115', 5, 2);",
            (session_id,),
        )
        legacy_receipt = {
            "feedback_id": feedback_id,
            "idempotency_key": "K_LEGACY_V1",
            "character_id": char_id,
            "recorded_session_id": session_id,
            "attribution_mode": "EXPLICIT_SESSION",
            "new_state_version": 3,
            "updated_equipment_id": ring_id,
            "new_equipment_revision_id": rev2_id,
            "consumed_equipment_ids": [],
            "detached_loadout_refs": [],
            "overspent_warnings": [],
            "invalidated_plan_ids": [],
            "recorded_at": now_iso,
        }
        conn.execute(
            "INSERT INTO action_feedbacks("
            "feedback_id, idempotency_key, character_id, action_type, attribution_mode, "
            "target_session_id, plan_id, notes, occurred_at, receipt_json, created_at"
            ") VALUES (?, 'K_LEGACY_V1', ?, 'TUNE_NEXT_SLOT', 'EXPLICIT_SESSION', "
            "?, NULL, 'v1 legacy feedback', ?, ?, ?);",
            (feedback_id, char_id, session_id, now_iso, json.dumps(legacy_receipt), now_iso),
        )
        audit_payload = {
            "feedback_id": feedback_id,
            "idempotency_key": "K_LEGACY_V1",
            "action_type": "TUNE_NEXT_SLOT",
            "recorded_session_id": session_id,
            "attribution_mode": "EXPLICIT_SESSION",
            "updated_equipment_id": ring_id,
            "consumed_equipment_ids": [],
            "resource_spends": [
                {"resource_code": "lvzhun_stone", "tier_scope": "115", "amount": 2}
            ],
            "overspent_warnings": [],
            "new_state_version": 3,
            "invalidated_plan_ids": [],
        }
        conn.execute(
            "INSERT INTO audit_events(event_id, character_id, event_type, payload_json, created_at)"
            " VALUES (?, ?, 'ACTION_FEEDBACK_RECORDED', ?, ?);",
            (new_uuid7(), char_id, json.dumps(audit_payload), now_iso),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "char_id": char_id,
        "other_char_id": other_char_id,
        "ring_id": ring_id,
        "session_id": session_id,
        "feedback_id": feedback_id,
    }


def test_real_v1_database_upgrade_to_v2_creates_snapshot_preserves_data_and_legacy_idempotency(
    tmp_path: Path,
) -> None:
    """P1-1a: Real 1dde046 v1 DB upgrades to v2 with hot snapshot, data preserved, no re-run."""
    db_path = tmp_path / "legacy_v1.db"
    backup_dir = tmp_path / "upgrade_backups"
    ids = _create_authentic_1dde046_v1_database(db_path)
    assert get_schema_version(db_path) == 1
    assert LATEST_SCHEMA_VERSION >= 2

    # 1) Explicit upgrade creates pre_migration_v1_to_v2 snapshot and migrates schema
    mig_res = apply_migrations(db_path, backup_dir=backup_dir)
    assert mig_res.previous_version == 1
    assert mig_res.current_version == LATEST_SCHEMA_VERSION
    assert 2 in mig_res.applied_versions
    assert mig_res.pre_migration_snapshot_path is not None
    assert mig_res.pre_migration_snapshot_path.is_file()
    assert "pre_migration_v1_to_v2" in mig_res.pre_migration_snapshot_path.name

    # Snapshot preserves authentic v1 schema without v2 columns
    snap_conn = sqlite3.connect(str(mig_res.pre_migration_snapshot_path))
    try:
        snap_ver = snap_conn.execute("SELECT MAX(version) FROM schema_migrations;").fetchone()[0]
        snap_cols = {
            str(r[1]) for r in snap_conn.execute("PRAGMA table_info(action_feedbacks);").fetchall()
        }
        assert snap_ver == 1
        assert "request_fingerprint" not in snap_cols
        assert "target_equipment_id" not in snap_cols
    finally:
        snap_conn.close()

    # Upgraded DB backfilled target_equipment_id from receipt_json
    live_conn = sqlite3.connect(str(db_path))
    try:
        fb_row = live_conn.execute(
            "SELECT request_fingerprint, target_equipment_id FROM action_feedbacks "
            "WHERE idempotency_key = 'K_LEGACY_V1';"
        ).fetchone()
        assert fb_row is not None
        assert fb_row[0] == ""
        assert fb_row[1] == ids["ring_id"]
    finally:
        live_conn.close()

    # 2) Opening repository preserves equipment, balances, and session budget
    repo = SqliteCharacterRepository(db_path, backup_dir=backup_dir)
    eq = repo.get_equipment(ids["ring_id"])
    bal = repo.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    sess = repo.get_active_session(ids["char_id"])
    assert eq is not None and eq.name == "旧版金环" and eq.tuned_count == 1
    assert bal is not None and bal.quantity == 8 and bal.safety_floor == 1
    assert sess is not None
    cap = sess.get_cap("lvzhun_stone", "115")
    assert cap is not None and cap.initial_budget == 5 and cap.spent_in_session == 2

    # 3) Legacy idempotency key compatibility: compatible retry replays WITHOUT double deduction
    legacy_retry = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_LEGACY_V1",
            character_id=ids["char_id"],
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=ids["session_id"],
            target_equipment_mutation=EquipmentMutation(
                equipment_id=ids["ring_id"],
                tuned_count=1,
            ),
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            occurred_at="2026-11-28T10:00:00+00:00",
        )
    )
    assert legacy_retry.replayed is True
    assert legacy_retry.feedback_id == ids["feedback_id"]
    bal_after_retry = repo.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_after_retry is not None and bal_after_retry.quantity == 8

    # Legacy key reused by another character -> conflict, zero deduction
    with pytest.raises(IdempotencyConflictError) as exc_legacy_other:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_LEGACY_V1",
                character_id=ids["other_char_id"],
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                attribution_mode=SessionAttributionMode.OUT_OF_SESSION_BACKFILL,
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            )
        )
    assert exc_legacy_other.value.code == "IDEMPOTENCY_KEY_CONFLICT_OTHER_CHARACTER"
    bal_other = repo.get_resource_balance(ids["other_char_id"], "lvzhun_stone", "115")
    assert bal_other is not None and bal_other.quantity == 10

    # Legacy key reused on same character with different spend -> conflict, zero deduction
    with pytest.raises(IdempotencyConflictError) as exc_legacy_diff:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_LEGACY_V1",
                character_id=ids["char_id"],
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=ids["session_id"],
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ids["ring_id"],
                    tuned_count=1,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 3),),
            )
        )
    assert exc_legacy_diff.value.code == "IDEMPOTENCY_KEY_CONFLICT_LEGACY_MISMATCH"
    bal_still = repo.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_still is not None and bal_still.quantity == 8

    # 4) Backfilled target_equipment_id also protects legacy v1 equipment from older delayed edits
    from yanyun_optimizer.domain import EquipmentStateConflictError

    with pytest.raises(EquipmentStateConflictError) as exc_v1_older:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_OLDER_BEFORE_V1",
                character_id=ids["char_id"],
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=ids["session_id"],
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ids["ring_id"],
                    tuned_count=1,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
                occurred_at="2026-11-28T17:00:00+08:00",
            )
        )
    assert exc_v1_older.value.code == "DELAYED_EQUIPMENT_MUTATION_CONFLICT"

    # 5) New v2 feedback submits cleanly after upgrade
    new_receipt = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_NEW_AFTER_V2",
            character_id=ids["char_id"],
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=ids["session_id"],
            target_equipment_mutation=EquipmentMutation(
                equipment_id=ids["ring_id"],
                tuned_count=2,
            ),
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
            occurred_at="2026-11-29T00:10:00+00:00",
        )
    )
    assert new_receipt.replayed is False
    bal_final = repo.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_final is not None and bal_final.quantity == 7

    # 5) Restart / re-running apply_migrations is a no-op with no extra snapshot
    snapshots_before = list(backup_dir.glob("*.db"))
    second_mig = apply_migrations(db_path, backup_dir=backup_dir)
    assert second_mig.applied_versions == ()
    assert second_mig.pre_migration_snapshot_path is None
    SqliteCharacterRepository(db_path, backup_dir=backup_dir)
    assert list(backup_dir.glob("*.db")) == snapshots_before


def test_restore_legacy_v1_logical_json_backup_into_v2_db_and_legacy_idempotency(
    tmp_path: Path,
) -> None:
    """P1-1b: Logical JSON backup from real v1 DB restores cleanly into v2 DB with backfill."""
    legacy_db = tmp_path / "src_v1.db"
    ids = _create_authentic_1dde046_v1_database(legacy_db)
    v1_export = export_logical_json(legacy_db)
    assert v1_export["schema_version"] == 1
    assert "request_fingerprint" not in v1_export["tables"]["action_feedbacks"][0]
    assert "target_equipment_id" not in v1_export["tables"]["action_feedbacks"][0]

    # Target live DB starts at v2 with different data
    target_db = tmp_path / "live_v2.db"
    target_repo = SqliteCharacterRepository(target_db)
    assert get_schema_version(target_db) == LATEST_SCHEMA_VERSION
    live_char = new_uuid7()
    target_repo.save_character(Character(character_id=live_char, name="现网角色"))

    # Corrupt v1 payload (genuinely unknown column) must fail with UNKNOWN_BACKUP_COLUMN
    bad_v1_unknown_col = {
        **v1_export,
        "tables": {
            **v1_export["tables"],
            "action_feedbacks": [
                {**v1_export["tables"]["action_feedbacks"][0], "bogus_col": "forged"}
            ],
        },
    }
    with pytest.raises(DomainError) as exc_bad_v1:
        restore_logical_json(target_db, bad_v1_unknown_col, acknowledge_local_only=True)
    assert exc_bad_v1.value.code == "UNKNOWN_BACKUP_COLUMN"
    assert target_repo.get_character(live_char) is not None

    # Half-baked v1 payload (only request_fingerprint without target_equipment_id) must fail
    bad_v1_half = {
        **v1_export,
        "tables": {
            **v1_export["tables"],
            "action_feedbacks": [
                {**v1_export["tables"]["action_feedbacks"][0], "request_fingerprint": "forged"}
            ],
        },
    }
    with pytest.raises(DomainError) as exc_half_v1:
        restore_logical_json(target_db, bad_v1_half, acknowledge_local_only=True)
    assert exc_half_v1.value.code == "INCONSISTENT_V1_BACKUP_SCHEMA"
    assert target_repo.get_character(live_char) is not None

    # Valid v1 logical JSON backup restores cleanly into v2 DB and backfills target_equipment_id
    res = restore_logical_json(
        target_db,
        v1_export,
        acknowledge_local_only=True,
        backup_dir=tmp_path / "restore_snaps",
    )
    assert res.pre_restore_snapshot_path is not None and res.pre_restore_snapshot_path.is_file()
    assert get_schema_version(target_db) == LATEST_SCHEMA_VERSION

    restored = SqliteCharacterRepository(target_db)
    assert restored.get_character(live_char) is None
    restored_eq = restored.get_equipment(ids["ring_id"])
    restored_bal = restored.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert restored_eq is not None and restored_eq.name == "旧版金环"
    assert restored_bal is not None and restored_bal.quantity == 8

    # Restored legacy feedback key replays without duplicate deduction
    replayed = restored.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_LEGACY_V1",
            character_id=ids["char_id"],
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=ids["session_id"],
            target_equipment_mutation=EquipmentMutation(
                equipment_id=ids["ring_id"],
                tuned_count=1,
            ),
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
        )
    )
    assert replayed.replayed is True
    assert replayed.feedback_id == ids["feedback_id"]
    bal_after = restored.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_after is not None and bal_after.quantity == 8


def _create_authentic_d3258a8_v1_database(
    db_path: Path,
) -> tuple[dict[str, str], ActionFeedbackRequest, str]:
    """Create a real d3258a8 schema-v1 DB (schema v1 with 13-column action_feedbacks)."""
    from yanyun_optimizer.adapters.sqlite.migrations import (
        V1_INITIAL_SCHEMA_SQL,
        _split_sql_statements,
    )

    char_id = new_uuid7()
    other_char_id = new_uuid7()
    ring_id = new_uuid7()
    rev1_id = new_uuid7()
    rev2_id = new_uuid7()
    session_id = new_uuid7()
    fb_eq_id = new_uuid7()
    fb_spend_id = new_uuid7()
    now_iso = "2026-11-28T11:00:00+00:00"

    orig_req = ActionFeedbackRequest(
        idempotency_key="K_D3258A8_V1",
        character_id=char_id,
        action_type=FeedbackActionType.TUNE_NEXT_SLOT,
        target_session_id=session_id,
        target_equipment_mutation=EquipmentMutation(
            equipment_id=ring_id,
            tuned_count=1,
        ),
        resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
        occurred_at=now_iso,
    )
    orig_fp = compute_feedback_fingerprint(orig_req)

    spend_req = ActionFeedbackRequest(
        idempotency_key="K_D3258A8_SPEND_ONLY",
        character_id=char_id,
        action_type=FeedbackActionType.MANUAL_ADJUSTMENT,
        target_session_id=session_id,
        resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
        occurred_at="2026-11-28T11:05:00+00:00",
    )
    spend_fp = compute_feedback_fingerprint(spend_req)

    # Build authentic d3258a8 v1 DDL: v1 tables with request_fingerprint & target_equipment_id
    d3258a8_v1_sql = V1_INITIAL_SCHEMA_SQL.replace(
        "    idempotency_key TEXT NOT NULL UNIQUE,\n"
        "    character_id TEXT NOT NULL,\n"
        "    action_type TEXT NOT NULL,\n"
        "    attribution_mode TEXT NOT NULL,\n"
        "    target_session_id TEXT,\n"
        "    plan_id TEXT,\n",
        "    idempotency_key TEXT NOT NULL UNIQUE,\n"
        "    request_fingerprint TEXT NOT NULL DEFAULT '',\n"
        "    character_id TEXT NOT NULL,\n"
        "    action_type TEXT NOT NULL,\n"
        "    attribution_mode TEXT NOT NULL,\n"
        "    target_session_id TEXT,\n"
        "    target_equipment_id TEXT,\n"
        "    plan_id TEXT,\n",
    )

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        for stmt in _split_sql_statements(d3258a8_v1_sql):
            conn.execute(stmt)
        cols = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(action_feedbacks);").fetchall()
        }
        assert "request_fingerprint" in cols
        assert "target_equipment_id" in cols

        conn.execute(
            "INSERT INTO schema_migrations(version, description, applied_at) VALUES (1, ?, ?);",
            ("Initial Sprint 1.2 schema (d3258a8 v1 with feedback metadata)", now_iso),
        )
        for cid, cname, ver in ((char_id, "d3258a8主号", 4), (other_char_id, "d3258a8副号", 1)):
            conn.execute(
                "INSERT INTO characters(character_id, name, server, game_version, rule_tier, "
                "season_phase, active_loadout_id, state_version, created_at, updated_at) "
                "VALUES (?, ?, 'CN', '2.9.5B', 115, 'default', NULL, ?, ?, ?);",
                (cid, cname, ver, now_iso, now_iso),
            )
        conn.execute(
            "INSERT INTO equipments("
            "equipment_id, character_id, revision_id, slot_type, weapon_subtype, rarity, name, "
            "craft_score, origin_tier, current_tier, is_chengyin, initial_set_id, "
            "unlocked_set_ids_json, tuned_count, is_fully_tuned, transmute_status, "
            "transmute_history_completeness, transmuted_slot_index, "
            "historical_transmuted_stats_json, in_game_preview_pool_json, "
            "historical_transmute_vault_json, last_transmute_at, cooldown_evidence, "
            "cooldown_confirmed_at, last_reset_at, reset_cooldown_evidence, reset_count, "
            "dingyin_reforge_count, lifecycle_status, is_locked, is_protected, "
            "graduated_for_paths_json, reserved_for_paths_json, "
            "auto_high_potential_paths_json, created_at, updated_at"
            ") VALUES ("
            "?, ?, ?, 'ring', NULL, 'gold', 'd3258a8金环', 120, 115, 115, 0, 'feisun', "
            "'[\"feisun\"]', 1, 0, 'CONFIRMED_NEVER_TRANSMUTED', 'NOT_APPLICABLE', NULL, "
            "'[]', NULL, '[]', NULL, 'UNKNOWN', NULL, NULL, 'UNKNOWN', 0, 0, 'IN_INVENTORY', "
            "0, 0, '[]', '[]', '[]', ?, ?);",
            (ring_id, char_id, rev2_id, now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO equipment_affixes("
            "equipment_id, position_kind, slot_index, stat_id, value, unit, "
            "is_transmuted, is_recommended"
            ") VALUES (?, 'INITIAL', 0, 'min_phys_atk', 52.0, 'flat', 0, 0);",
            (ring_id,),
        )
        conn.execute(
            "INSERT INTO equipment_affixes("
            "equipment_id, position_kind, slot_index, stat_id, value, unit, "
            "is_transmuted, is_recommended"
            ") VALUES (?, 'TUNED', 1, 'crit_rate', 12.5, 'percent', 0, 0);",
            (ring_id,),
        )
        conn.execute(
            "INSERT INTO equipment_revisions("
            "revision_id, equipment_id, character_id, previous_revision_id, reason, "
            "snapshot_payload_json, created_at"
            ") VALUES (?, ?, ?, ?, 'TUNE_NEXT_SLOT', '{}', ?);",
            (rev2_id, ring_id, char_id, rev1_id, now_iso),
        )
        conn.execute(
            "INSERT INTO resource_balances("
            "character_id, resource_code, tier_scope, quantity, safety_floor, updated_at"
            ") VALUES (?, 'lvzhun_stone', '115', 7, 1, ?);",
            (char_id, now_iso),
        )
        conn.execute(
            "INSERT INTO resource_balances("
            "character_id, resource_code, tier_scope, quantity, safety_floor, updated_at"
            ") VALUES (?, 'lvzhun_stone', '115', 10, 0, ?);",
            (other_char_id, now_iso),
        )
        conn.execute(
            "INSERT INTO cultivation_sessions("
            "session_id, character_id, status, goal_summary, created_at"
            ") VALUES (?, ?, 'ACTIVE', 'd3258a8首轮', ?);",
            (session_id, char_id, now_iso),
        )
        conn.execute(
            "INSERT INTO session_budget_caps("
            "session_id, resource_code, tier_scope, initial_budget, spent_in_session"
            ") VALUES (?, 'lvzhun_stone', '115', 6, 3);",
            (session_id,),
        )
        eq_receipt = {
            "feedback_id": fb_eq_id,
            "idempotency_key": "K_D3258A8_V1",
            "character_id": char_id,
            "recorded_session_id": session_id,
            "attribution_mode": "EXPLICIT_SESSION",
            "new_state_version": 3,
            "updated_equipment_id": ring_id,
            "new_equipment_revision_id": rev2_id,
            "consumed_equipment_ids": [],
            "detached_loadout_refs": [],
            "overspent_warnings": [],
            "invalidated_plan_ids": [],
            "recorded_at": now_iso,
        }
        spend_receipt = {
            "feedback_id": fb_spend_id,
            "idempotency_key": "K_D3258A8_SPEND_ONLY",
            "character_id": char_id,
            "recorded_session_id": session_id,
            "attribution_mode": "EXPLICIT_SESSION",
            "new_state_version": 4,
            "updated_equipment_id": None,
            "new_equipment_revision_id": None,
            "consumed_equipment_ids": [],
            "detached_loadout_refs": [],
            "overspent_warnings": [],
            "invalidated_plan_ids": [],
            "recorded_at": "2026-11-28T11:05:00+00:00",
        }
        conn.execute(
            "INSERT INTO action_feedbacks("
            "feedback_id, idempotency_key, request_fingerprint, character_id, action_type, "
            "attribution_mode, target_session_id, target_equipment_id, plan_id, notes, "
            "occurred_at, receipt_json, created_at"
            ") VALUES (?, 'K_D3258A8_V1', ?, ?, 'TUNE_NEXT_SLOT', 'EXPLICIT_SESSION', "
            "?, ?, NULL, 'd3258a8 eq feedback', ?, ?, ?);",
            (
                fb_eq_id,
                orig_fp,
                char_id,
                session_id,
                ring_id,
                now_iso,
                json.dumps(eq_receipt),
                now_iso,
            ),
        )
        conn.execute(
            "INSERT INTO action_feedbacks("
            "feedback_id, idempotency_key, request_fingerprint, character_id, action_type, "
            "attribution_mode, target_session_id, target_equipment_id, plan_id, notes, "
            "occurred_at, receipt_json, created_at"
            ") VALUES (?, 'K_D3258A8_SPEND_ONLY', ?, ?, 'MANUAL_ADJUSTMENT', 'EXPLICIT_SESSION', "
            "?, NULL, NULL, 'd3258a8 spend-only', ?, ?, ?);",
            (
                fb_spend_id,
                spend_fp,
                char_id,
                session_id,
                "2026-11-28T11:05:00+00:00",
                json.dumps(spend_receipt),
                "2026-11-28T11:05:00+00:00",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return (
        {
            "char_id": char_id,
            "other_char_id": other_char_id,
            "ring_id": ring_id,
            "session_id": session_id,
            "fb_eq_id": fb_eq_id,
            "fb_spend_id": fb_spend_id,
        },
        orig_req,
        orig_fp,
    )


def test_real_d3258a8_v1_database_upgrade_to_v2_preserves_fingerprints_and_idempotency(
    tmp_path: Path,
) -> None:
    """Real d3258a8 v1 DB (already has 2 cols) upgrades cleanly to v2 without duplicate col err."""
    from yanyun_optimizer.domain import EquipmentStateConflictError

    db_path = tmp_path / "d3258a8_v1.db"
    backup_dir = tmp_path / "d3258a8_upgrade_backups"
    ids, orig_req, orig_fp = _create_authentic_d3258a8_v1_database(db_path)
    assert get_schema_version(db_path) == 1

    # 1) Upgrade succeeds without duplicate-column error and creates pre_migration_v1_to_v2 snap
    mig_res = apply_migrations(db_path, backup_dir=backup_dir)
    assert mig_res.previous_version == 1
    assert mig_res.current_version == LATEST_SCHEMA_VERSION
    assert 2 in mig_res.applied_versions
    assert mig_res.pre_migration_snapshot_path is not None
    assert mig_res.pre_migration_snapshot_path.is_file()
    assert "pre_migration_v1_to_v2" in mig_res.pre_migration_snapshot_path.name

    # Verify index created and existing fingerprint + target_equipment_id preserved verbatim
    live_conn = sqlite3.connect(str(db_path))
    try:
        idx_row = live_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' "
            "AND name='idx_action_feedbacks_char_eq';"
        ).fetchone()
        assert idx_row is not None
        fb_row = live_conn.execute(
            "SELECT request_fingerprint, target_equipment_id FROM action_feedbacks "
            "WHERE idempotency_key = 'K_D3258A8_V1';"
        ).fetchone()
        assert fb_row is not None
        assert fb_row[0] == orig_fp
        assert fb_row[1] == ids["ring_id"]
    finally:
        live_conn.close()

    # 2) Verify equipment, stock, budget, and feedback receipt preserved
    repo = SqliteCharacterRepository(db_path, backup_dir=backup_dir)
    eq = repo.get_equipment(ids["ring_id"])
    bal = repo.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    sess = repo.get_active_session(ids["char_id"])
    assert eq is not None and eq.name == "d3258a8金环" and eq.tuned_count == 1
    assert bal is not None and bal.quantity == 7 and bal.safety_floor == 1
    assert sess is not None
    cap = sess.get_cap("lvzhun_stone", "115")
    assert cap is not None and cap.initial_budget == 6 and cap.spent_in_session == 3

    # 3) Retry original request returns cached receipt without duplicate stock deduction
    replayed = repo.submit_action_feedback(orig_req)
    assert replayed.replayed is True
    assert replayed.feedback_id == ids["fb_eq_id"]
    bal_after_retry = repo.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_after_retry is not None and bal_after_retry.quantity == 7

    # 4) Reusing key with different op hits STRICT preserved SHA-256 fingerprint conflict
    with pytest.raises(IdempotencyConflictError) as exc_diff:
        repo.submit_action_feedback(
            replace(orig_req, resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 3),))
        )
    assert exc_diff.value.code == "IDEMPOTENCY_KEY_CONFLICT_DIFFERENT_OPERATION"

    with pytest.raises(IdempotencyConflictError) as exc_other:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_D3258A8_V1",
                character_id=ids["other_char_id"],
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                attribution_mode=SessionAttributionMode.OUT_OF_SESSION_BACKFILL,
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 2),),
            )
        )
    assert exc_other.value.code == "IDEMPOTENCY_KEY_CONFLICT_OTHER_CHARACTER"

    # 5) Preserved target_equipment_id blocks older delayed mutation; new feedback works
    with pytest.raises(EquipmentStateConflictError) as exc_older:
        repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key="K_OLDER_THAN_D3258A8",
                character_id=ids["char_id"],
                action_type=FeedbackActionType.TUNE_NEXT_SLOT,
                target_session_id=ids["session_id"],
                target_equipment_mutation=EquipmentMutation(
                    equipment_id=ids["ring_id"],
                    tuned_count=1,
                ),
                resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
                occurred_at="2026-11-28T18:30:00+08:00",
            )
        )
    assert exc_older.value.code == "DELAYED_EQUIPMENT_MUTATION_CONFLICT"

    new_rec = repo.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_NEW_AFTER_D3258A8_UPGRADE",
            character_id=ids["char_id"],
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=ids["session_id"],
            target_equipment_mutation=EquipmentMutation(
                equipment_id=ids["ring_id"],
                tuned_count=2,
            ),
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
            occurred_at="2026-11-29T00:20:00+00:00",
        )
    )
    assert new_rec.replayed is False
    bal_final = repo.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_final is not None and bal_final.quantity == 6

    # 6) Restart / repeat apply_migrations does not re-migrate or create extra snapshots
    snaps_before = list(backup_dir.glob("*.db"))
    second_mig = apply_migrations(db_path, backup_dir=backup_dir)
    assert second_mig.applied_versions == ()
    assert second_mig.pre_migration_snapshot_path is None
    SqliteCharacterRepository(db_path, backup_dir=backup_dir)
    assert list(backup_dir.glob("*.db")) == snaps_before


def test_restore_d3258a8_v1_logical_json_backup_with_feedback_rows_and_reject_invalid(
    tmp_path: Path,
) -> None:
    """Real d3258a8 v1 JSON backup WITH non-empty feedback rows restores cleanly into v2 DB."""
    src_db = tmp_path / "src_d3258a8_v1.db"
    ids, orig_req, orig_fp = _create_authentic_d3258a8_v1_database(src_db)
    d3258a8_export = export_logical_json(src_db)
    assert d3258a8_export["schema_version"] == 1
    assert len(d3258a8_export["tables"]["action_feedbacks"]) == 2
    assert "request_fingerprint" in d3258a8_export["tables"]["action_feedbacks"][0]
    assert "target_equipment_id" in d3258a8_export["tables"]["action_feedbacks"][0]

    target_db = tmp_path / "live_v2_target.db"
    target_repo = SqliteCharacterRepository(target_db)
    live_char = new_uuid7()
    target_repo.save_character(Character(character_id=live_char, name="现网角色"))

    # 1) Reject genuinely unknown column on d3258a8 v1 backup
    bad_unknown = {
        **d3258a8_export,
        "tables": {
            **d3258a8_export["tables"],
            "action_feedbacks": [
                {**d3258a8_export["tables"]["action_feedbacks"][0], "bogus_col": 42},
                d3258a8_export["tables"]["action_feedbacks"][1],
            ],
        },
    }
    with pytest.raises(DomainError) as exc_unk:
        restore_logical_json(target_db, bad_unknown, acknowledge_local_only=True)
    assert exc_unk.value.code == "UNKNOWN_BACKUP_COLUMN"

    # 2) Reject mixed 11-col / 13-col v1 feedback rows in the same payload
    stripped_row = {
        k: v
        for k, v in d3258a8_export["tables"]["action_feedbacks"][1].items()
        if k not in {"request_fingerprint", "target_equipment_id"}
    }
    bad_mixed = {
        **d3258a8_export,
        "tables": {
            **d3258a8_export["tables"],
            "action_feedbacks": [d3258a8_export["tables"]["action_feedbacks"][0], stripped_row],
        },
    }
    with pytest.raises(DomainError) as exc_mix:
        restore_logical_json(target_db, bad_mixed, acknowledge_local_only=True)
    assert exc_mix.value.code == "INCONSISTENT_V1_BACKUP_SCHEMA"

    # 3) Reject missing table and NULL NOT-NULL column on d3258a8 v1 backup
    bad_missing = {
        **d3258a8_export,
        "tables": {k: v for k, v in d3258a8_export["tables"].items() if k != "equipments"},
    }
    with pytest.raises(DomainError) as exc_miss:
        restore_logical_json(target_db, bad_missing, acknowledge_local_only=True)
    assert exc_miss.value.code == "MISSING_BACKUP_TABLES"

    bad_null_fp = {
        **d3258a8_export,
        "tables": {
            **d3258a8_export["tables"],
            "action_feedbacks": [
                {**d3258a8_export["tables"]["action_feedbacks"][0], "request_fingerprint": None},
                d3258a8_export["tables"]["action_feedbacks"][1],
            ],
        },
    }
    with pytest.raises(DomainError) as exc_null_fp:
        restore_logical_json(target_db, bad_null_fp, acknowledge_local_only=True)
    assert exc_null_fp.value.code == "INVALID_BACKUP_CONSTRAINTS"
    assert target_repo.get_character(live_char) is not None

    # 4) Valid d3258a8 v1 backup WITH feedback rows restores cleanly and preserves fingerprints
    res = restore_logical_json(
        target_db,
        d3258a8_export,
        acknowledge_local_only=True,
        backup_dir=tmp_path / "d3258a8_restore_snaps",
    )
    assert res.pre_restore_snapshot_path is not None and res.pre_restore_snapshot_path.is_file()
    assert get_schema_version(target_db) == LATEST_SCHEMA_VERSION

    # Check preserved fingerprint and target_equipment_id in restored DB
    check_conn = sqlite3.connect(str(target_db))
    try:
        fb_row = check_conn.execute(
            "SELECT request_fingerprint, target_equipment_id FROM action_feedbacks "
            "WHERE idempotency_key = 'K_D3258A8_V1';"
        ).fetchone()
        assert fb_row is not None
        assert fb_row[0] == orig_fp
        assert fb_row[1] == ids["ring_id"]
    finally:
        check_conn.close()

    restored = SqliteCharacterRepository(target_db)
    assert restored.get_character(live_char) is None
    restored_eq = restored.get_equipment(ids["ring_id"])
    restored_bal = restored.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    restored_sess = restored.get_active_session(ids["char_id"])
    assert restored_eq is not None and restored_eq.name == "d3258a8金环"
    assert restored_bal is not None and restored_bal.quantity == 7
    assert restored_sess is not None
    cap = restored_sess.get_cap("lvzhun_stone", "115")
    assert cap is not None and cap.initial_budget == 6 and cap.spent_in_session == 3

    # Old request retry returns original receipt without duplicate deduction
    replayed = restored.submit_action_feedback(orig_req)
    assert replayed.replayed is True
    assert replayed.feedback_id == ids["fb_eq_id"]
    bal_still = restored.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_still is not None and bal_still.quantity == 7

    # Preserved SHA-256 rejects different op on same key
    with pytest.raises(IdempotencyConflictError) as exc_diff:
        restored.submit_action_feedback(
            replace(orig_req, resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 4),))
        )
    assert exc_diff.value.code == "IDEMPOTENCY_KEY_CONFLICT_DIFFERENT_OPERATION"

    # New feedback submits cleanly after restore
    new_rec = restored.submit_action_feedback(
        ActionFeedbackRequest(
            idempotency_key="K_NEW_AFTER_D3258A8_RESTORE",
            character_id=ids["char_id"],
            action_type=FeedbackActionType.TUNE_NEXT_SLOT,
            target_session_id=ids["session_id"],
            target_equipment_mutation=EquipmentMutation(
                equipment_id=ids["ring_id"],
                tuned_count=2,
            ),
            resource_spends=(ResourceSpendItem("lvzhun_stone", "115", 1),),
            occurred_at="2026-11-29T00:25:00+00:00",
        )
    )
    assert new_rec.replayed is False
    bal_final = restored.get_resource_balance(ids["char_id"], "lvzhun_stone", "115")
    assert bal_final is not None and bal_final.quantity == 6

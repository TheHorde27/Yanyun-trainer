"""SQLite persistence, restart recovery (AC-001~003, AC-029), migrations, and backup (AC-010)."""

from __future__ import annotations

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
    FeedbackActionType,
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
    SceneType,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteRecord,
    TransmuteStatus,
    VaultStatEntry,
    active_equipped_equipments,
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

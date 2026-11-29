"""SQLite repository implementing local persistence, budget sessions, and atomic feedback."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from yanyun_optimizer.adapters.sqlite.connection import (
    immediate_transaction,
    open_sqlite_connection,
)
from yanyun_optimizer.adapters.sqlite.migrations import apply_migrations
from yanyun_optimizer.domain.enums import (
    AffixPositionKind,
    BaselineMode,
    CooldownEvidence,
    CostQuoteSource,
    FeedbackActionType,
    LifecycleStatus,
    LoadoutSlotKey,
    PlanStatus,
    Rarity,
    SceneType,
    SessionAttributionMode,
    SessionStatus,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
)
from yanyun_optimizer.domain.errors import (
    CrossCharacterOwnershipError,
    DomainError,
    EntityNotFoundError,
    EquipmentStateConflictError,
    IdempotencyConflictError,
    InsufficientResourceStockError,
    InvalidEquipmentLifecycleError,
    SessionAlreadyActiveError,
    SessionAttributionRequiredError,
)
from yanyun_optimizer.domain.ids import (
    format_utc_timestamp,
    new_uuid7,
    parse_utc_timestamp,
    utc_now_iso,
)
from yanyun_optimizer.domain.matching import (
    ImportResolutionAction,
    compute_import_correction_diff,
)
from yanyun_optimizer.domain.models import (
    ActionCostQuote,
    ActionFeedbackReceipt,
    ActionFeedbackRequest,
    AuditEvent,
    BaseStatSnapshot,
    Character,
    CultivationSession,
    DecisionPlanRecord,
    Equipment,
    EquipmentAffix,
    EquipmentMutation,
    EquipmentRevision,
    Loadout,
    LoadoutSlot,
    PreviewPoolSnapshot,
    ResourceBalance,
    SessionBudgetCap,
    TransmuteRecord,
    VaultStatEntry,
)
from yanyun_optimizer.domain.policies import (
    canonical_resource_spend_dict,
    check_protected_consumption,
    compute_feedback_fingerprint,
    equipment_state_affects_quote_or_preview,
    evaluate_quote_applicability,
    is_eligible_material_candidate,
    resolve_feedback_budget_tier_scope,
    validate_loadout_slots,
    validate_quote_binding_invariants,
)


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _equipment_to_snapshot_dict(equipment: Equipment) -> dict[str, Any]:
    return {
        "equipment_id": equipment.equipment_id,
        "revision_id": equipment.revision_id,
        "slot_type": equipment.slot_type.value,
        "weapon_subtype": equipment.weapon_subtype,
        "rarity": equipment.rarity.value,
        "name": equipment.name,
        "origin_tier": equipment.origin_tier,
        "current_tier": equipment.current_tier,
        "is_chengyin": equipment.is_chengyin,
        "initial_set_id": equipment.initial_set_id,
        "unlocked_set_ids": list(equipment.unlocked_set_ids),
        "affixes": [asdict(a) for a in equipment.affixes],
        "tuned_count": equipment.tuned_count,
        "is_fully_tuned": equipment.is_fully_tuned,
        "transmute_status": equipment.transmute_status.value,
        "transmute_history_completeness": equipment.transmute_history_completeness.value,
        "transmuted_slot_index": equipment.transmuted_slot_index,
        "historical_transmuted_stats": sorted(equipment.historical_transmuted_stats),
        "last_transmute_at": equipment.last_transmute_at,
        "cooldown_evidence": equipment.cooldown_evidence.value,
        "lifecycle_status": equipment.lifecycle_status.value,
        "is_locked": equipment.is_locked,
        "is_protected": equipment.is_protected,
        "graduated_for_paths": list(equipment.graduated_for_paths),
        "reserved_for_paths": list(equipment.reserved_for_paths),
    }


def _receipt_to_json(receipt: ActionFeedbackReceipt) -> str:
    return _json_dumps(
        {
            "feedback_id": receipt.feedback_id,
            "idempotency_key": receipt.idempotency_key,
            "character_id": receipt.character_id,
            "recorded_session_id": receipt.recorded_session_id,
            "attribution_mode": receipt.attribution_mode.value,
            "new_state_version": receipt.new_state_version,
            "updated_equipment_id": receipt.updated_equipment_id,
            "new_equipment_revision_id": receipt.new_equipment_revision_id,
            "consumed_equipment_ids": list(receipt.consumed_equipment_ids),
            "detached_loadout_refs": [dict(r) for r in receipt.detached_loadout_refs],
            "overspent_warnings": list(receipt.overspent_warnings),
            "invalidated_plan_ids": list(receipt.invalidated_plan_ids),
            "recorded_at": receipt.recorded_at,
        }
    )


def _receipt_from_json(raw: str, *, replayed: bool) -> ActionFeedbackReceipt:
    data = json.loads(raw)
    return ActionFeedbackReceipt(
        feedback_id=str(data["feedback_id"]),
        idempotency_key=str(data["idempotency_key"]),
        character_id=str(data["character_id"]),
        recorded_session_id=data["recorded_session_id"],
        attribution_mode=SessionAttributionMode(data["attribution_mode"]),
        new_state_version=int(data["new_state_version"]),
        updated_equipment_id=data["updated_equipment_id"],
        new_equipment_revision_id=data["new_equipment_revision_id"],
        consumed_equipment_ids=tuple(data["consumed_equipment_ids"]),
        detached_loadout_refs=tuple(dict(r) for r in data["detached_loadout_refs"]),
        overspent_warnings=tuple(data["overspent_warnings"]),
        invalidated_plan_ids=tuple(data["invalidated_plan_ids"]),
        recorded_at=str(data["recorded_at"]),
        replayed=replayed,
    )


class SqliteCharacterRepository:
    """Local-first SQLite repository enforcing domain invariants and atomic transactions."""

    def __init__(self, db_path: Path, *, backup_dir: Path | None = None) -> None:
        self._db_path = db_path
        self._backup_dir = backup_dir
        apply_migrations(self._db_path, backup_dir=self._backup_dir)

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        return open_sqlite_connection(self._db_path)

    # ------------------------------------------------------------------
    # Internal state-version & audit helpers (run inside active tx)
    # ------------------------------------------------------------------

    def _bump_state_version_and_stale_plans(
        self, conn: sqlite3.Connection, character_id: str, now_iso: str
    ) -> tuple[int, tuple[str, ...]]:
        row = conn.execute(
            "SELECT state_version FROM characters WHERE character_id = ?;",
            (character_id,),
        ).fetchone()
        if row is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' does not exist.",
            )
        new_version = int(row["state_version"]) + 1
        conn.execute(
            "UPDATE characters SET state_version = ?, updated_at = ? WHERE character_id = ?;",
            (new_version, now_iso, character_id),
        )
        stale_rows = conn.execute(
            "SELECT plan_id FROM decision_plans "
            "WHERE character_id = ? AND status = 'ACTIVE' AND state_version < ?;",
            (character_id, new_version),
        ).fetchall()
        stale_ids = tuple(str(r["plan_id"]) for r in stale_rows)
        if stale_ids:
            conn.execute(
                "UPDATE decision_plans SET status = 'STALE' "
                "WHERE character_id = ? AND status = 'ACTIVE' AND state_version < ?;",
                (character_id, new_version),
            )
        return new_version, stale_ids

    def _append_audit_event(
        self,
        conn: sqlite3.Connection,
        character_id: str,
        event_type: str,
        payload: Mapping[str, Any],
        now_iso: str,
    ) -> None:
        conn.execute(
            "INSERT INTO audit_events(event_id, character_id, event_type, payload_json, created_at)"
            " VALUES (?, ?, ?, ?, ?);",
            (new_uuid7(), character_id, event_type, _json_dumps(dict(payload)), now_iso),
        )

    def _referenced_loadout_ids_for_equipment(
        self, conn: sqlite3.Connection, equipment_id: str
    ) -> tuple[str, ...]:
        rows = conn.execute(
            "SELECT loadout_id FROM loadout_slots WHERE equipment_id = ? ORDER BY loadout_id;",
            (equipment_id,),
        ).fetchall()
        return tuple(str(r["loadout_id"]) for r in rows)

    def initialize_character_workspace(
        self,
        *,
        character: Character,
        equipments: Sequence[Equipment],
        loadouts: Sequence[Loadout],
        active_loadout_id: str | None = None,
        base_snapshot: BaseStatSnapshot | None = None,
        resource_balances: Sequence[ResourceBalance] = (),
        session_id: str | None = None,
        session_goal_summary: str = "",
        session_budget_caps: Sequence[tuple[str, str, int]] = (),
        cost_quotes: Sequence[ActionCostQuote] = (),
        _on_stage_hook: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Atomically initialize a brand-new character workspace in ONE SQLite transaction.

        - If `character.character_id` already exists, raises `CHARACTER_ALREADY_EXISTS`
          immediately with zero writes / zero side effects.
        - Any validation or mid-write failure rolls back every table cleanly.
        """
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                if self._get_character_in_conn(conn, character.character_id) is not None:
                    raise DomainError(
                        code="CHARACTER_ALREADY_EXISTS",
                        message=(
                            f"Character '{character.character_id}' already exists; refusing to "
                            "overwrite existing equipments, stock, session budget, quotes, or "
                            "state_version via init."
                        ),
                    )
                if character.active_loadout_id is not None:
                    raise DomainError(
                        code="INVALID_INITIAL_ACTIVE_LOADOUT",
                        message=(
                            "Pass active_loadout_id as an argument to "
                            "initialize_character_workspace() rather than on Character."
                        ),
                    )

                conn.execute(
                    """
                    INSERT INTO characters (
                        character_id, name, server, game_version, rule_tier, season_phase,
                        active_loadout_id, state_version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, NULL, 1, ?, ?);
                    """,
                    (
                        character.character_id,
                        character.name,
                        character.server,
                        character.game_version,
                        character.rule_tier,
                        character.season_phase,
                        character.created_at,
                        now_iso,
                    ),
                )
                if _on_stage_hook is not None:
                    _on_stage_hook("after_character")

                eq_by_id: dict[str, Equipment] = {}
                for eq in equipments:
                    if eq.character_id != character.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_EQUIPMENT_CONFLICT",
                            message=(
                                f"Equipment '{eq.equipment_id}' character_id '{eq.character_id}' "
                                f"does not match '{character.character_id}'."
                            ),
                        )
                    existing_eq = self._get_equipment_in_conn(conn, eq.equipment_id)
                    if existing_eq is not None:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_EQUIPMENT_CONFLICT",
                            message=(
                                f"Equipment '{eq.equipment_id}' already exists for character "
                                f"'{existing_eq.character_id}'."
                            ),
                        )
                    self._upsert_equipment_in_conn(
                        conn,
                        eq,
                        revision_reason="INITIAL_CREATE",
                        previous_revision_id=None,
                        now_iso=now_iso,
                    )
                    eq_by_id[eq.equipment_id] = eq
                if _on_stage_hook is not None:
                    _on_stage_hook("after_equipments")

                loadout_ids: list[str] = []
                for ld in loadouts:
                    if ld.character_id != character.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_LOADOUT_CONFLICT",
                            message=(
                                f"Loadout '{ld.loadout_id}' character_id '{ld.character_id}' "
                                f"does not match '{character.character_id}'."
                            ),
                        )
                    existing_ld = conn.execute(
                        "SELECT character_id FROM loadouts WHERE loadout_id = ?;",
                        (ld.loadout_id,),
                    ).fetchone()
                    if existing_ld is not None:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_LOADOUT_CONFLICT",
                            message=(
                                f"Loadout '{ld.loadout_id}' already exists for character "
                                f"'{existing_ld['character_id']}'."
                            ),
                        )
                    for slot in ld.slots:
                        if slot.loadout_id != ld.loadout_id:
                            raise DomainError(
                                code="LOADOUT_SLOT_ID_MISMATCH",
                                message=(
                                    f"Slot loadout_id '{slot.loadout_id}' does not match "
                                    f"target loadout '{ld.loadout_id}'."
                                ),
                            )
                    validate_loadout_slots(ld.slots, eq_by_id)
                    conn.execute(
                        """
                        INSERT INTO loadouts (
                            loadout_id, character_id, name, path_id, sub_build_id,
                            martial_art_main_id, martial_art_sub_id, scene, role_priority,
                            priority_weight, inner_ways_json, bow_set_type, pinned_slots_json,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            ld.loadout_id,
                            ld.character_id,
                            ld.name,
                            ld.path_id,
                            ld.sub_build_id,
                            ld.martial_art_main_id,
                            ld.martial_art_sub_id,
                            ld.scene.value,
                            ld.role_priority,
                            ld.priority_weight,
                            _json_dumps(list(ld.inner_ways)),
                            ld.bow_set_type,
                            _json_dumps([k.value for k in ld.pinned_slots]),
                            ld.created_at,
                            now_iso,
                        ),
                    )
                    for slot in ld.slots:
                        conn.execute(
                            "INSERT INTO loadout_slots"
                            "(loadout_id, slot_key, equipment_id, selected_set_id) "
                            "VALUES (?, ?, ?, ?);",
                            (
                                ld.loadout_id,
                                slot.slot_key.value,
                                slot.equipment_id,
                                slot.selected_set_id,
                            ),
                        )
                    loadout_ids.append(ld.loadout_id)

                resolved_active_ld = active_loadout_id
                if resolved_active_ld is None and loadout_ids:
                    resolved_active_ld = loadout_ids[0]
                if resolved_active_ld is not None:
                    if resolved_active_ld not in loadout_ids:
                        raise EntityNotFoundError(
                            code="LOADOUT_NOT_FOUND",
                            message=(
                                f"active_loadout_id '{resolved_active_ld}' was not found among "
                                "initialized loadouts."
                            ),
                        )
                    conn.execute(
                        "UPDATE characters SET active_loadout_id = ?, updated_at = ? "
                        "WHERE character_id = ?;",
                        (resolved_active_ld, now_iso, character.character_id),
                    )
                if _on_stage_hook is not None:
                    _on_stage_hook("after_loadouts")

                if base_snapshot is not None:
                    if base_snapshot.character_id != character.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_SNAPSHOT_CONFLICT",
                            message="BaseStatSnapshot character_id mismatch.",
                        )
                    conn.execute(
                        """
                        INSERT INTO base_stat_snapshots (
                            snapshot_id, character_id, mode, bound_loadout_id,
                            observed_panel_json, derived_base_panel_json, captured_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            base_snapshot.snapshot_id,
                            base_snapshot.character_id,
                            base_snapshot.mode.value,
                            base_snapshot.bound_loadout_id,
                            _json_dumps(base_snapshot.observed_panel),
                            _json_dumps(base_snapshot.derived_base_panel),
                            base_snapshot.captured_at,
                        ),
                    )

                for bal in resource_balances:
                    if bal.character_id != character.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_BALANCE_CONFLICT",
                            message="ResourceBalance character_id mismatch.",
                        )
                    if bal.quantity < 0 or bal.safety_floor < 0:
                        raise DomainError(
                            code="INVALID_RESOURCE_BALANCE",
                            message="Resource quantity and safety_floor must be non-negative.",
                        )
                    conn.execute(
                        """
                        INSERT INTO resource_balances (
                            character_id, resource_code, tier_scope, quantity, safety_floor,
                            updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?);
                        """,
                        (
                            bal.character_id,
                            bal.resource_code,
                            bal.tier_scope,
                            bal.quantity,
                            bal.safety_floor,
                            now_iso,
                        ),
                    )
                if _on_stage_hook is not None:
                    _on_stage_hook("after_balances")

                created_session_id: str | None = None
                if session_id is not None or session_budget_caps or session_goal_summary:
                    sid = session_id or new_uuid7()
                    conn.execute(
                        "INSERT INTO cultivation_sessions"
                        "(session_id, character_id, status, goal_summary, created_at) "
                        "VALUES (?, ?, 'ACTIVE', ?, ?);",
                        (sid, character.character_id, session_goal_summary, now_iso),
                    )
                    for resource_code, tier_scope, budget in session_budget_caps:
                        if budget < 0:
                            raise DomainError(
                                code="INVALID_BUDGET",
                                message="initial_budget must be non-negative.",
                            )
                        conn.execute(
                            "INSERT INTO session_budget_caps"
                            "(session_id, resource_code, tier_scope, initial_budget, "
                            "spent_in_session) VALUES (?, ?, ?, ?, 0);",
                            (sid, resource_code, tier_scope, budget),
                        )
                    created_session_id = sid
                if _on_stage_hook is not None:
                    _on_stage_hook("after_session")

                quote_ids: list[str] = []
                for quote in cost_quotes:
                    if quote.character_id != character.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_QUOTE_CONFLICT",
                            message="ActionCostQuote character_id mismatch.",
                        )
                    validate_quote_binding_invariants(quote)
                    if quote.equipment_id is not None and quote.equipment_id not in eq_by_id:
                        raise EntityNotFoundError(
                            code="EQUIPMENT_NOT_FOUND",
                            message=(
                                f"Quoted equipment '{quote.equipment_id}' not found in "
                                "initialized workspace."
                            ),
                        )
                    conn.execute(
                        """
                        INSERT INTO action_cost_quotes (
                            quote_id, character_id, source, equipment_id,
                            applicable_equipment_revision_id, rule_id, server, game_version,
                            current_tier, rarity, slot_type, target_slot_index, operation_type,
                            costs_json, captured_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            quote.quote_id,
                            quote.character_id,
                            quote.source.value,
                            quote.equipment_id,
                            quote.applicable_equipment_revision_id,
                            quote.rule_id,
                            quote.server,
                            quote.game_version,
                            quote.current_tier,
                            quote.rarity.value,
                            quote.slot_type.value,
                            quote.target_slot_index,
                            quote.operation_type.value,
                            _json_dumps(quote.costs),
                            quote.captured_at,
                        ),
                    )
                    quote_ids.append(quote.quote_id)

                self._append_audit_event(
                    conn,
                    character.character_id,
                    "WORKSPACE_INITIALIZED",
                    {
                        "equipment_count": len(eq_by_id),
                        "loadout_count": len(loadout_ids),
                        "session_id": created_session_id,
                        "quote_count": len(quote_ids),
                    },
                    now_iso,
                )
                if _on_stage_hook is not None:
                    _on_stage_hook("before_commit")

            loaded_char = self.get_character(character.character_id)
            assert loaded_char is not None
            return {
                "character_id": loaded_char.character_id,
                "character_name": loaded_char.name,
                "state_version": loaded_char.state_version,
                "active_loadout_id": loaded_char.active_loadout_id,
                "session_id": created_session_id,
                "equipment_revisions": {eid: e.revision_id for eid, e in eq_by_id.items()},
                "quote_ids": quote_ids,
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Character CRUD
    # ------------------------------------------------------------------

    def save_character(self, character: Character) -> Character:
        """Create/update a character without letting stale objects overwrite version/loadout."""
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                existing = self._get_character_in_conn(conn, character.character_id)
                if existing is None:
                    if character.active_loadout_id is not None:
                        raise DomainError(
                            code="INVALID_INITIAL_ACTIVE_LOADOUT",
                            message=(
                                "A newly created character cannot reference active_loadout_id "
                                "before the loadout is created; call set_active_loadout() after "
                                "saving the loadout."
                            ),
                        )
                    conn.execute(
                        """
                        INSERT INTO characters (
                            character_id, name, server, game_version, rule_tier, season_phase,
                            active_loadout_id, state_version, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, NULL, 1, ?, ?);
                        """,
                        (
                            character.character_id,
                            character.name,
                            character.server,
                            character.game_version,
                            character.rule_tier,
                            character.season_phase,
                            character.created_at,
                            now_iso,
                        ),
                    )
                    self._append_audit_event(
                        conn,
                        character.character_id,
                        "CHARACTER_CREATED",
                        {
                            "name": character.name,
                            "server": character.server,
                            "game_version": character.game_version,
                            "rule_tier": character.rule_tier,
                        },
                        now_iso,
                    )
                else:
                    planning_changed = (
                        existing.server != character.server
                        or existing.game_version != character.game_version
                        or existing.rule_tier != character.rule_tier
                        or existing.season_phase != character.season_phase
                    )
                    # Preserve repository-managed state_version and active_loadout_id!
                    conn.execute(
                        """
                        UPDATE characters
                        SET name = ?, server = ?, game_version = ?, rule_tier = ?,
                            season_phase = ?, updated_at = ?
                        WHERE character_id = ?;
                        """,
                        (
                            character.name,
                            character.server,
                            character.game_version,
                            character.rule_tier,
                            character.season_phase,
                            now_iso,
                            character.character_id,
                        ),
                    )
                    if planning_changed:
                        new_ver, stale_ids = self._bump_state_version_and_stale_plans(
                            conn, character.character_id, now_iso
                        )
                        self._append_audit_event(
                            conn,
                            character.character_id,
                            "CHARACTER_PLANNING_FIELDS_UPDATED",
                            {
                                "server": character.server,
                                "game_version": character.game_version,
                                "rule_tier": character.rule_tier,
                                "season_phase": character.season_phase,
                                "state_version": new_ver,
                                "invalidated_plan_ids": list(stale_ids),
                            },
                            now_iso,
                        )
                    elif existing.name != character.name:
                        self._append_audit_event(
                            conn,
                            character.character_id,
                            "CHARACTER_RENAMED",
                            {"previous_name": existing.name, "new_name": character.name},
                            now_iso,
                        )
            loaded = self._get_character_in_conn(conn, character.character_id)
            assert loaded is not None
            return loaded
        finally:
            conn.close()

    def _get_character_in_conn(
        self, conn: sqlite3.Connection, character_id: str
    ) -> Character | None:
        row = conn.execute(
            "SELECT * FROM characters WHERE character_id = ?;", (character_id,)
        ).fetchone()
        if row is None:
            return None
        return Character(
            character_id=str(row["character_id"]),
            name=str(row["name"]),
            server=str(row["server"]),
            game_version=str(row["game_version"]),
            rule_tier=int(row["rule_tier"]),
            season_phase=str(row["season_phase"]),
            active_loadout_id=row["active_loadout_id"],
            state_version=int(row["state_version"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def get_character(self, character_id: str) -> Character | None:
        conn = self._connect()
        try:
            return self._get_character_in_conn(conn, character_id)
        finally:
            conn.close()

    def list_characters(self) -> tuple[Character, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM characters ORDER BY created_at, character_id;"
            ).fetchall()
            return tuple(
                Character(
                    character_id=str(row["character_id"]),
                    name=str(row["name"]),
                    server=str(row["server"]),
                    game_version=str(row["game_version"]),
                    rule_tier=int(row["rule_tier"]),
                    season_phase=str(row["season_phase"]),
                    active_loadout_id=row["active_loadout_id"],
                    state_version=int(row["state_version"]),
                    created_at=str(row["created_at"]),
                    updated_at=str(row["updated_at"]),
                )
                for row in rows
            )
        finally:
            conn.close()

    def delete_character_cascade(self, character_id: str) -> bool:
        """Delete a character and all dependent rows atomically (used for demo reset)."""
        conn = self._connect()
        try:
            with immediate_transaction(conn):
                existing = self._get_character_in_conn(conn, character_id)
                if existing is None:
                    return False
                conn.execute(
                    "UPDATE characters SET active_loadout_id = NULL WHERE character_id = ?;",
                    (character_id,),
                )
                conn.execute(
                    "DELETE FROM characters WHERE character_id = ?;",
                    (character_id,),
                )
                return True
        finally:
            conn.close()

    def set_active_loadout(self, character_id: str, loadout_id: str | None) -> Character:
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                if loadout_id is not None:
                    l_row = conn.execute(
                        "SELECT character_id FROM loadouts WHERE loadout_id = ?;",
                        (loadout_id,),
                    ).fetchone()
                    if l_row is None or str(l_row["character_id"]) != character_id:
                        raise EntityNotFoundError(
                            code="LOADOUT_NOT_FOUND",
                            message=f"Loadout '{loadout_id}' not found for '{character_id}'.",
                        )
                conn.execute(
                    "UPDATE characters SET active_loadout_id = ? WHERE character_id = ?;",
                    (loadout_id, character_id),
                )
                new_ver, stale_ids = self._bump_state_version_and_stale_plans(
                    conn, character_id, now_iso
                )
                self._append_audit_event(
                    conn,
                    character_id,
                    "ACTIVE_LOADOUT_CHANGED",
                    {
                        "active_loadout_id": loadout_id,
                        "state_version": new_ver,
                        "invalidated_plan_ids": list(stale_ids),
                    },
                    now_iso,
                )
            updated = self._get_character_in_conn(conn, character_id)
            assert updated is not None
            return updated
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Equipment CRUD & Material Pool Query
    # ------------------------------------------------------------------

    def _upsert_equipment_in_conn(
        self,
        conn: sqlite3.Connection,
        equipment: Equipment,
        *,
        revision_reason: str | None,
        previous_revision_id: str | None,
        now_iso: str,
    ) -> None:
        preview_json = (
            _json_dumps(
                {
                    "library_id": equipment.in_game_preview_pool.library_id,
                    "candidate_stat_ids": list(equipment.in_game_preview_pool.candidate_stat_ids),
                    "equipment_revision_id": equipment.in_game_preview_pool.equipment_revision_id,
                    "captured_at": equipment.in_game_preview_pool.captured_at,
                }
            )
            if equipment.in_game_preview_pool is not None
            else None
        )
        vault_json = _json_dumps([asdict(v) for v in equipment.historical_transmute_vault])

        conn.execute(
            """
            INSERT INTO equipments (
                equipment_id, character_id, revision_id, slot_type, weapon_subtype, rarity,
                name, craft_score, origin_tier, current_tier, is_chengyin, initial_set_id,
                unlocked_set_ids_json, tuned_count, is_fully_tuned, transmute_status,
                transmute_history_completeness, transmuted_slot_index,
                historical_transmuted_stats_json, in_game_preview_pool_json,
                historical_transmute_vault_json, last_transmute_at, cooldown_evidence,
                cooldown_confirmed_at, last_reset_at, reset_cooldown_evidence, reset_count,
                dingyin_reforge_count, lifecycle_status, is_locked, is_protected,
                graduated_for_paths_json, reserved_for_paths_json,
                auto_high_potential_paths_json, created_at, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(equipment_id) DO UPDATE SET
                revision_id = excluded.revision_id,
                slot_type = excluded.slot_type,
                weapon_subtype = excluded.weapon_subtype,
                rarity = excluded.rarity,
                name = excluded.name,
                craft_score = excluded.craft_score,
                origin_tier = excluded.origin_tier,
                current_tier = excluded.current_tier,
                is_chengyin = excluded.is_chengyin,
                initial_set_id = excluded.initial_set_id,
                unlocked_set_ids_json = excluded.unlocked_set_ids_json,
                tuned_count = excluded.tuned_count,
                is_fully_tuned = excluded.is_fully_tuned,
                transmute_status = excluded.transmute_status,
                transmute_history_completeness = excluded.transmute_history_completeness,
                transmuted_slot_index = excluded.transmuted_slot_index,
                historical_transmuted_stats_json = excluded.historical_transmuted_stats_json,
                in_game_preview_pool_json = excluded.in_game_preview_pool_json,
                historical_transmute_vault_json = excluded.historical_transmute_vault_json,
                last_transmute_at = excluded.last_transmute_at,
                cooldown_evidence = excluded.cooldown_evidence,
                cooldown_confirmed_at = excluded.cooldown_confirmed_at,
                last_reset_at = excluded.last_reset_at,
                reset_cooldown_evidence = excluded.reset_cooldown_evidence,
                reset_count = excluded.reset_count,
                dingyin_reforge_count = excluded.dingyin_reforge_count,
                lifecycle_status = excluded.lifecycle_status,
                is_locked = excluded.is_locked,
                is_protected = excluded.is_protected,
                graduated_for_paths_json = excluded.graduated_for_paths_json,
                reserved_for_paths_json = excluded.reserved_for_paths_json,
                auto_high_potential_paths_json = excluded.auto_high_potential_paths_json,
                updated_at = excluded.updated_at;
            """,
            (
                equipment.equipment_id,
                equipment.character_id,
                equipment.revision_id,
                equipment.slot_type.value,
                equipment.weapon_subtype,
                equipment.rarity.value,
                equipment.name,
                equipment.craft_score,
                equipment.origin_tier,
                equipment.current_tier,
                int(equipment.is_chengyin),
                equipment.initial_set_id,
                _json_dumps(list(equipment.unlocked_set_ids)),
                equipment.tuned_count,
                int(equipment.is_fully_tuned),
                equipment.transmute_status.value,
                equipment.transmute_history_completeness.value,
                equipment.transmuted_slot_index,
                _json_dumps(sorted(equipment.historical_transmuted_stats)),
                preview_json,
                vault_json,
                equipment.last_transmute_at,
                equipment.cooldown_evidence.value,
                equipment.cooldown_confirmed_at,
                equipment.last_reset_at,
                equipment.reset_cooldown_evidence.value,
                equipment.reset_count,
                equipment.dingyin_reforge_count,
                equipment.lifecycle_status.value,
                int(equipment.is_locked),
                int(equipment.is_protected),
                _json_dumps(list(equipment.graduated_for_paths)),
                _json_dumps(list(equipment.reserved_for_paths)),
                _json_dumps(list(equipment.auto_high_potential_paths)),
                equipment.created_at,
                now_iso,
            ),
        )

        conn.execute(
            "DELETE FROM equipment_affixes WHERE equipment_id = ?;", (equipment.equipment_id,)
        )
        for affix in equipment.affixes:
            conn.execute(
                """
                INSERT INTO equipment_affixes (
                    equipment_id, position_kind, slot_index, stat_id, value, unit,
                    is_transmuted, is_recommended
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    equipment.equipment_id,
                    affix.position_kind.value,
                    affix.slot_index,
                    affix.stat_id,
                    affix.value,
                    affix.unit,
                    int(affix.is_transmuted),
                    int(affix.is_recommended),
                ),
            )

        for rec in equipment.transmute_history:
            conn.execute(
                """
                INSERT OR IGNORE INTO equipment_transmute_history (
                    record_id, equipment_id, operation_type, library_id, slot_index,
                    previous_stat_id, rolled_stat_id, rolled_value, kept, occurred_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    rec.record_id,
                    equipment.equipment_id,
                    rec.operation_type,
                    rec.library_id,
                    rec.slot_index,
                    rec.previous_stat_id,
                    rec.rolled_stat_id,
                    rec.rolled_value,
                    int(rec.kept),
                    rec.occurred_at,
                ),
            )

        if revision_reason is not None:
            conn.execute(
                """
                INSERT OR IGNORE INTO equipment_revisions (
                    revision_id, equipment_id, character_id, previous_revision_id,
                    reason, snapshot_payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    equipment.revision_id,
                    equipment.equipment_id,
                    equipment.character_id,
                    previous_revision_id,
                    revision_reason,
                    _json_dumps(_equipment_to_snapshot_dict(equipment)),
                    now_iso,
                ),
            )

    def _hydrate_equipment(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Equipment:
        eq_id = str(row["equipment_id"])
        affix_rows = conn.execute(
            "SELECT * FROM equipment_affixes WHERE equipment_id = ? "
            "ORDER BY position_kind, slot_index;",
            (eq_id,),
        ).fetchall()
        affixes = tuple(
            EquipmentAffix(
                position_kind=AffixPositionKind(r["position_kind"]),
                slot_index=int(r["slot_index"]),
                stat_id=str(r["stat_id"]),
                value=float(r["value"]),
                unit=str(r["unit"]),
                is_transmuted=bool(r["is_transmuted"]),
                is_recommended=bool(r["is_recommended"]),
            )
            for r in affix_rows
        )
        hist_rows = conn.execute(
            "SELECT * FROM equipment_transmute_history WHERE equipment_id = ? "
            "ORDER BY occurred_at, record_id;",
            (eq_id,),
        ).fetchall()
        history = tuple(
            TransmuteRecord(
                record_id=str(r["record_id"]),
                operation_type=str(r["operation_type"]),
                library_id=str(r["library_id"]),
                slot_index=int(r["slot_index"]),
                previous_stat_id=r["previous_stat_id"],
                rolled_stat_id=str(r["rolled_stat_id"]),
                rolled_value=float(r["rolled_value"]),
                kept=bool(r["kept"]),
                occurred_at=str(r["occurred_at"]),
            )
            for r in hist_rows
        )
        preview_raw = row["in_game_preview_pool_json"]
        preview: PreviewPoolSnapshot | None = None
        if preview_raw is not None:
            p = json.loads(str(preview_raw))
            preview = PreviewPoolSnapshot(
                library_id=str(p["library_id"]),
                candidate_stat_ids=tuple(str(x) for x in p["candidate_stat_ids"]),
                equipment_revision_id=str(p["equipment_revision_id"]),
                captured_at=str(p["captured_at"]),
            )
        vault_raw = json.loads(str(row["historical_transmute_vault_json"]))
        vault = tuple(
            VaultStatEntry(
                stat_id=str(v["stat_id"]),
                value=float(v["value"]),
                unit=str(v["unit"]),
                stored_at=str(v["stored_at"]),
            )
            for v in vault_raw
        )

        return Equipment(
            equipment_id=eq_id,
            character_id=str(row["character_id"]),
            revision_id=str(row["revision_id"]),
            slot_type=SlotType(row["slot_type"]),
            weapon_subtype=row["weapon_subtype"],
            rarity=Rarity(row["rarity"]),
            name=str(row["name"]),
            craft_score=int(row["craft_score"]),
            origin_tier=int(row["origin_tier"]) if row["origin_tier"] is not None else None,
            current_tier=int(row["current_tier"]),
            is_chengyin=bool(row["is_chengyin"]),
            initial_set_id=row["initial_set_id"],
            unlocked_set_ids=tuple(json.loads(str(row["unlocked_set_ids_json"]))),
            affixes=affixes,
            tuned_count=int(row["tuned_count"]),
            is_fully_tuned=bool(row["is_fully_tuned"]),
            transmute_status=TransmuteStatus(row["transmute_status"]),
            transmute_history_completeness=TransmuteHistoryCompleteness(
                row["transmute_history_completeness"]
            ),
            transmuted_slot_index=(
                int(row["transmuted_slot_index"])
                if row["transmuted_slot_index"] is not None
                else None
            ),
            transmute_history=history,
            historical_transmuted_stats=frozenset(
                json.loads(str(row["historical_transmuted_stats_json"]))
            ),
            in_game_preview_pool=preview,
            historical_transmute_vault=vault,
            last_transmute_at=row["last_transmute_at"],
            cooldown_evidence=CooldownEvidence(row["cooldown_evidence"]),
            cooldown_confirmed_at=row["cooldown_confirmed_at"],
            last_reset_at=row["last_reset_at"],
            reset_cooldown_evidence=CooldownEvidence(row["reset_cooldown_evidence"]),
            reset_count=int(row["reset_count"]),
            dingyin_reforge_count=int(row["dingyin_reforge_count"]),
            lifecycle_status=LifecycleStatus(row["lifecycle_status"]),
            is_locked=bool(row["is_locked"]),
            is_protected=bool(row["is_protected"]),
            graduated_for_paths=tuple(json.loads(str(row["graduated_for_paths_json"]))),
            reserved_for_paths=tuple(json.loads(str(row["reserved_for_paths_json"]))),
            auto_high_potential_paths=tuple(
                json.loads(str(row["auto_high_potential_paths_json"]))
            ),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def _get_equipment_in_conn(
        self, conn: sqlite3.Connection, equipment_id: str
    ) -> Equipment | None:
        row = conn.execute(
            "SELECT * FROM equipments WHERE equipment_id = ?;", (equipment_id,)
        ).fetchone()
        if row is None:
            return None
        return self._hydrate_equipment(conn, row)

    def save_equipment(
        self, equipment: Equipment, *, revision_reason: str = "UPSERT_EQUIPMENT"
    ) -> Equipment:
        """Create or edit an equipment entity with lifecycle protection and revision rotation."""
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                if self._get_character_in_conn(conn, equipment.character_id) is None:
                    raise EntityNotFoundError(
                        code="CHARACTER_NOT_FOUND",
                        message=f"Character '{equipment.character_id}' does not exist.",
                    )
                existing = self._get_equipment_in_conn(conn, equipment.equipment_id)
                if existing is not None and existing.character_id != equipment.character_id:
                    raise CrossCharacterOwnershipError(
                        code="CROSS_CHARACTER_EQUIPMENT_CONFLICT",
                        message=(
                            f"Equipment '{equipment.equipment_id}' belongs to character "
                            f"'{existing.character_id}' and cannot be overwritten by "
                            f"'{equipment.character_id}'."
                        ),
                    )

                terminal_statuses = {
                    LifecycleStatus.CONSUMED_AS_MATERIAL,
                    LifecycleStatus.DISMANTLED,
                }
                if equipment.lifecycle_status in terminal_statuses and (
                    existing is None or existing.lifecycle_status != equipment.lifecycle_status
                ):
                    raise InvalidEquipmentLifecycleError(
                        code="LIFECYCLE_CONSUMPTION_REQUIRES_FEEDBACK",
                        message=(
                            "Normal save_equipment cannot transition equipment to "
                            f"'{equipment.lifecycle_status.value}'; use submit_action_feedback() "
                            "so protected-asset confirmation, loadout detachment, and audit "
                            "logging are enforced."
                        ),
                    )
                if (
                    existing is not None
                    and existing.lifecycle_status in terminal_statuses
                    and equipment.lifecycle_status != existing.lifecycle_status
                ):
                    raise InvalidEquipmentLifecycleError(
                        code="INVALID_LIFECYCLE_TRANSITION",
                        message=(
                            f"Cannot transition equipment '{equipment.equipment_id}' out of "
                            f"terminal lifecycle '{existing.lifecycle_status.value}'."
                        ),
                    )
                if equipment.lifecycle_status == LifecycleStatus.STORED_IN_ARMORY:
                    refs = self._referenced_loadout_ids_for_equipment(conn, equipment.equipment_id)
                    if refs:
                        raise InvalidEquipmentLifecycleError(
                            code="EQUIPMENT_REFERENCED_BY_LOADOUT",
                            message=(
                                f"Unequip equipment '{equipment.equipment_id}' from loadouts "
                                f"{list(refs)} before storing it in armory."
                            ),
                        )

                to_save = equipment
                prev_rev: str | None = None
                record_rev_reason: str | None = revision_reason
                if existing is not None:
                    prev_rev = existing.revision_id
                    if equipment_state_affects_quote_or_preview(existing, equipment):
                        new_rev_id = new_uuid7()
                        preview = equipment.in_game_preview_pool
                        if preview is not None and preview.equipment_revision_id != new_rev_id:
                            preview = None
                        to_save = replace(
                            equipment,
                            revision_id=new_rev_id,
                            in_game_preview_pool=preview,
                        )
                    else:
                        to_save = replace(equipment, revision_id=existing.revision_id)
                        record_rev_reason = None

                self._upsert_equipment_in_conn(
                    conn,
                    to_save,
                    revision_reason=record_rev_reason,
                    previous_revision_id=prev_rev,
                    now_iso=now_iso,
                )
                self._bump_state_version_and_stale_plans(conn, to_save.character_id, now_iso)
                self._append_audit_event(
                    conn,
                    to_save.character_id,
                    "EQUIPMENT_SAVED",
                    {
                        "equipment_id": to_save.equipment_id,
                        "revision_id": to_save.revision_id,
                        "previous_revision_id": prev_rev,
                        "reason": revision_reason,
                    },
                    now_iso,
                )
            saved = self._get_equipment_in_conn(conn, equipment.equipment_id)
            assert saved is not None
            return saved
        finally:
            conn.close()

    def get_equipment(self, equipment_id: str) -> Equipment | None:
        conn = self._connect()
        try:
            return self._get_equipment_in_conn(conn, equipment_id)
        finally:
            conn.close()

    def list_equipments(self, character_id: str) -> tuple[Equipment, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM equipments WHERE character_id = ? "
                "ORDER BY created_at, equipment_id;",
                (character_id,),
            ).fetchall()
            return tuple(self._hydrate_equipment(conn, r) for r in rows)
        finally:
            conn.close()

    def list_equipment_revisions(self, equipment_id: str) -> tuple[EquipmentRevision, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM equipment_revisions WHERE equipment_id = ? "
                "ORDER BY created_at, revision_id;",
                (equipment_id,),
            ).fetchall()
            return tuple(
                EquipmentRevision(
                    revision_id=str(r["revision_id"]),
                    equipment_id=str(r["equipment_id"]),
                    character_id=str(r["character_id"]),
                    previous_revision_id=r["previous_revision_id"],
                    reason=str(r["reason"]),
                    snapshot_payload=json.loads(str(r["snapshot_payload_json"])),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            )
        finally:
            conn.close()

    def list_eligible_material_candidates(self, character_id: str) -> tuple[Equipment, ...]:
        """Return ONLY equipment passing the unified 8-rule material contract (AC-025~027)."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM equipments WHERE character_id = ? "
                "ORDER BY created_at, equipment_id;",
                (character_id,),
            ).fetchall()
            eligible: list[Equipment] = []
            for row in rows:
                eq = self._hydrate_equipment(conn, row)
                refs = self._referenced_loadout_ids_for_equipment(conn, eq.equipment_id)
                if is_eligible_material_candidate(eq, refs):
                    eligible.append(eq)
            return tuple(eligible)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Loadouts & Slot-level Unlocked Set Selection (AC-029)
    # ------------------------------------------------------------------

    def _hydrate_loadout(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Loadout:
        loadout_id = str(row["loadout_id"])
        slot_rows = conn.execute(
            "SELECT * FROM loadout_slots WHERE loadout_id = ? ORDER BY slot_key;",
            (loadout_id,),
        ).fetchall()
        slots = tuple(
            LoadoutSlot(
                loadout_id=loadout_id,
                slot_key=LoadoutSlotKey(sr["slot_key"]),
                equipment_id=str(sr["equipment_id"]),
                selected_set_id=sr["selected_set_id"],
            )
            for sr in slot_rows
        )
        return Loadout(
            loadout_id=loadout_id,
            character_id=str(row["character_id"]),
            name=str(row["name"]),
            path_id=str(row["path_id"]),
            sub_build_id=row["sub_build_id"],
            martial_art_main_id=str(row["martial_art_main_id"]),
            martial_art_sub_id=str(row["martial_art_sub_id"]),
            scene=SceneType(row["scene"]),
            role_priority=int(row["role_priority"]),
            priority_weight=float(row["priority_weight"]),
            inner_ways=tuple(json.loads(str(row["inner_ways_json"]))),
            bow_set_type=row["bow_set_type"],
            pinned_slots=tuple(
                LoadoutSlotKey(k) for k in json.loads(str(row["pinned_slots_json"]))
            ),
            slots=slots,
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def save_loadout(self, loadout: Loadout) -> Loadout:
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                if self._get_character_in_conn(conn, loadout.character_id) is None:
                    raise EntityNotFoundError(
                        code="CHARACTER_NOT_FOUND",
                        message=f"Character '{loadout.character_id}' does not exist.",
                    )
                existing_ld = conn.execute(
                    "SELECT character_id FROM loadouts WHERE loadout_id = ?;",
                    (loadout.loadout_id,),
                ).fetchone()
                if (
                    existing_ld is not None
                    and str(existing_ld["character_id"]) != loadout.character_id
                ):
                    raise CrossCharacterOwnershipError(
                        code="CROSS_CHARACTER_LOADOUT_CONFLICT",
                        message=(
                            f"Loadout '{loadout.loadout_id}' belongs to character "
                            f"'{existing_ld['character_id']}' and cannot be overwritten by "
                            f"'{loadout.character_id}'."
                        ),
                    )

                for slot in loadout.slots:
                    if slot.loadout_id != loadout.loadout_id:
                        raise DomainError(
                            code="LOADOUT_SLOT_ID_MISMATCH",
                            message=(
                                f"Slot loadout_id '{slot.loadout_id}' does not match "
                                f"target loadout '{loadout.loadout_id}'."
                            ),
                        )
                    owner_row = conn.execute(
                        "SELECT character_id FROM equipments WHERE equipment_id = ?;",
                        (slot.equipment_id,),
                    ).fetchone()
                    if (
                        owner_row is not None
                        and str(owner_row["character_id"]) != loadout.character_id
                    ):
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_EQUIPMENT_REFERENCE",
                            message=(
                                f"Equipment '{slot.equipment_id}' belongs to character "
                                f"'{owner_row['character_id']}' and cannot be equipped by "
                                f"'{loadout.character_id}'."
                            ),
                        )

                eq_rows = conn.execute(
                    "SELECT * FROM equipments WHERE character_id = ?;",
                    (loadout.character_id,),
                ).fetchall()
                equipments_by_id = {
                    str(r["equipment_id"]): self._hydrate_equipment(conn, r) for r in eq_rows
                }
                validate_loadout_slots(loadout.slots, equipments_by_id)

                conn.execute(
                    """
                    INSERT INTO loadouts (
                        loadout_id, character_id, name, path_id, sub_build_id,
                        martial_art_main_id, martial_art_sub_id, scene, role_priority,
                        priority_weight, inner_ways_json, bow_set_type, pinned_slots_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(loadout_id) DO UPDATE SET
                        name = excluded.name,
                        path_id = excluded.path_id,
                        sub_build_id = excluded.sub_build_id,
                        martial_art_main_id = excluded.martial_art_main_id,
                        martial_art_sub_id = excluded.martial_art_sub_id,
                        scene = excluded.scene,
                        role_priority = excluded.role_priority,
                        priority_weight = excluded.priority_weight,
                        inner_ways_json = excluded.inner_ways_json,
                        bow_set_type = excluded.bow_set_type,
                        pinned_slots_json = excluded.pinned_slots_json,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        loadout.loadout_id,
                        loadout.character_id,
                        loadout.name,
                        loadout.path_id,
                        loadout.sub_build_id,
                        loadout.martial_art_main_id,
                        loadout.martial_art_sub_id,
                        loadout.scene.value,
                        loadout.role_priority,
                        loadout.priority_weight,
                        _json_dumps(list(loadout.inner_ways)),
                        loadout.bow_set_type,
                        _json_dumps([k.value for k in loadout.pinned_slots]),
                        loadout.created_at,
                        now_iso,
                    ),
                )
                conn.execute(
                    "DELETE FROM loadout_slots WHERE loadout_id = ?;", (loadout.loadout_id,)
                )
                for slot in loadout.slots:
                    conn.execute(
                        "INSERT INTO loadout_slots"
                        "(loadout_id, slot_key, equipment_id, selected_set_id) "
                        "VALUES (?, ?, ?, ?);",
                        (
                            loadout.loadout_id,
                            slot.slot_key.value,
                            slot.equipment_id,
                            slot.selected_set_id,
                        ),
                    )
                self._bump_state_version_and_stale_plans(conn, loadout.character_id, now_iso)
                self._append_audit_event(
                    conn,
                    loadout.character_id,
                    "LOADOUT_SAVED",
                    {"loadout_id": loadout.loadout_id, "slot_count": len(loadout.slots)},
                    now_iso,
                )
            row = conn.execute(
                "SELECT * FROM loadouts WHERE loadout_id = ?;", (loadout.loadout_id,)
            ).fetchone()
            assert row is not None
            return self._hydrate_loadout(conn, row)
        finally:
            conn.close()

    def get_loadout(self, loadout_id: str) -> Loadout | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM loadouts WHERE loadout_id = ?;", (loadout_id,)
            ).fetchone()
            return self._hydrate_loadout(conn, row) if row is not None else None
        finally:
            conn.close()

    def list_loadouts(self, character_id: str) -> tuple[Loadout, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM loadouts WHERE character_id = ? ORDER BY role_priority, loadout_id;",
                (character_id,),
            ).fetchall()
            return tuple(self._hydrate_loadout(conn, r) for r in rows)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Base Stat Snapshots, Resource Balances, Sessions, Quotes, Plans
    # ------------------------------------------------------------------

    def save_base_stat_snapshot(self, snapshot: BaseStatSnapshot) -> BaseStatSnapshot:
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                existing = conn.execute(
                    "SELECT character_id FROM base_stat_snapshots WHERE snapshot_id = ?;",
                    (snapshot.snapshot_id,),
                ).fetchone()
                if (
                    existing is not None
                    and str(existing["character_id"]) != snapshot.character_id
                ):
                    raise CrossCharacterOwnershipError(
                        code="CROSS_CHARACTER_SNAPSHOT_CONFLICT",
                        message=(
                            f"BaseStatSnapshot '{snapshot.snapshot_id}' belongs to character "
                            f"'{existing['character_id']}'."
                        ),
                    )
                if snapshot.bound_loadout_id is not None:
                    ld_row = conn.execute(
                        "SELECT character_id FROM loadouts WHERE loadout_id = ?;",
                        (snapshot.bound_loadout_id,),
                    ).fetchone()
                    if ld_row is not None and str(ld_row["character_id"]) != snapshot.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_LOADOUT_REFERENCE",
                            message=(
                                f"Loadout '{snapshot.bound_loadout_id}' does not belong to "
                                f"character '{snapshot.character_id}'."
                            ),
                        )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO base_stat_snapshots (
                        snapshot_id, character_id, mode, bound_loadout_id,
                        observed_panel_json, derived_base_panel_json, captured_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        snapshot.snapshot_id,
                        snapshot.character_id,
                        snapshot.mode.value,
                        snapshot.bound_loadout_id,
                        _json_dumps(snapshot.observed_panel),
                        _json_dumps(snapshot.derived_base_panel),
                        snapshot.captured_at,
                    ),
                )
                self._bump_state_version_and_stale_plans(conn, snapshot.character_id, now_iso)
            return snapshot
        finally:
            conn.close()

    def get_latest_base_stat_snapshot(self, character_id: str) -> BaseStatSnapshot | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM base_stat_snapshots WHERE character_id = ? "
                "ORDER BY captured_at DESC, snapshot_id DESC LIMIT 1;",
                (character_id,),
            ).fetchone()
            if row is None:
                return None
            return BaseStatSnapshot(
                snapshot_id=str(row["snapshot_id"]),
                character_id=str(row["character_id"]),
                mode=BaselineMode(row["mode"]),
                bound_loadout_id=row["bound_loadout_id"],
                observed_panel=json.loads(str(row["observed_panel_json"])),
                derived_base_panel=json.loads(str(row["derived_base_panel_json"])),
                captured_at=str(row["captured_at"]),
            )
        finally:
            conn.close()

    def set_resource_balance(self, balance: ResourceBalance) -> ResourceBalance:
        if balance.quantity < 0 or balance.safety_floor < 0:
            raise DomainError(
                code="INVALID_RESOURCE_BALANCE",
                message="Resource quantity and safety_floor must be non-negative.",
            )
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                conn.execute(
                    """
                    INSERT INTO resource_balances (
                        character_id, resource_code, tier_scope, quantity, safety_floor, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(character_id, resource_code, tier_scope) DO UPDATE SET
                        quantity = excluded.quantity,
                        safety_floor = excluded.safety_floor,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        balance.character_id,
                        balance.resource_code,
                        balance.tier_scope,
                        balance.quantity,
                        balance.safety_floor,
                        now_iso,
                    ),
                )
                self._bump_state_version_and_stale_plans(conn, balance.character_id, now_iso)
            loaded = self.get_resource_balance(
                balance.character_id, balance.resource_code, balance.tier_scope
            )
            assert loaded is not None
            return loaded
        finally:
            conn.close()

    def get_resource_balance(
        self, character_id: str, resource_code: str, tier_scope: str
    ) -> ResourceBalance | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM resource_balances "
                "WHERE character_id = ? AND resource_code = ? AND tier_scope = ?;",
                (character_id, resource_code, tier_scope),
            ).fetchone()
            if row is None:
                return None
            return ResourceBalance(
                character_id=str(row["character_id"]),
                resource_code=str(row["resource_code"]),
                tier_scope=str(row["tier_scope"]),
                quantity=int(row["quantity"]),
                safety_floor=int(row["safety_floor"]),
                updated_at=str(row["updated_at"]),
            )
        finally:
            conn.close()

    def list_resource_balances(self, character_id: str) -> tuple[ResourceBalance, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM resource_balances WHERE character_id = ? "
                "ORDER BY resource_code, tier_scope;",
                (character_id,),
            ).fetchall()
            return tuple(
                ResourceBalance(
                    character_id=str(r["character_id"]),
                    resource_code=str(r["resource_code"]),
                    tier_scope=str(r["tier_scope"]),
                    quantity=int(r["quantity"]),
                    safety_floor=int(r["safety_floor"]),
                    updated_at=str(r["updated_at"]),
                )
                for r in rows
            )
        finally:
            conn.close()

    def _hydrate_session(self, conn: sqlite3.Connection, row: sqlite3.Row) -> CultivationSession:
        session_id = str(row["session_id"])
        cap_rows = conn.execute(
            "SELECT * FROM session_budget_caps WHERE session_id = ? "
            "ORDER BY resource_code, tier_scope;",
            (session_id,),
        ).fetchall()
        caps = tuple(
            SessionBudgetCap(
                session_id=session_id,
                resource_code=str(c["resource_code"]),
                tier_scope=str(c["tier_scope"]),
                initial_budget=int(c["initial_budget"]),
                spent_in_session=int(c["spent_in_session"]),
            )
            for c in cap_rows
        )
        return CultivationSession(
            session_id=session_id,
            character_id=str(row["character_id"]),
            status=SessionStatus(row["status"]),
            goal_summary=str(row["goal_summary"]),
            budget_caps=caps,
            created_at=str(row["created_at"]),
            closed_at=row["closed_at"],
            closed_reason=row["closed_reason"],
        )

    def open_session(
        self,
        *,
        character_id: str,
        initial_caps: Sequence[tuple[str, str, int]],
        goal_summary: str = "",
        session_id: str | None = None,
        close_existing_reason: str | None = None,
    ) -> CultivationSession:
        """Open a new ACTIVE CultivationSession (optionally closing any prior active session)."""
        sid = session_id or new_uuid7()
        now_iso = utc_now_iso()
        conn = self._connect()
        try:
            with immediate_transaction(conn):
                active = conn.execute(
                    "SELECT session_id FROM cultivation_sessions "
                    "WHERE character_id = ? AND status = 'ACTIVE';",
                    (character_id,),
                ).fetchone()
                if active is not None:
                    if close_existing_reason is None:
                        raise SessionAlreadyActiveError(
                            code="SESSION_ALREADY_ACTIVE",
                            message=(
                                f"Character '{character_id}' already has active session "
                                f"'{active['session_id']}'. Close it explicitly or pass "
                                "close_existing_reason."
                            ),
                        )
                    conn.execute(
                        "UPDATE cultivation_sessions SET status = 'CLOSED', closed_at = ?, "
                        "closed_reason = ? WHERE session_id = ?;",
                        (now_iso, close_existing_reason, str(active["session_id"])),
                    )
                    self._append_audit_event(
                        conn,
                        character_id,
                        "SESSION_CLOSED",
                        {"session_id": str(active["session_id"]), "reason": close_existing_reason},
                        now_iso,
                    )

                conn.execute(
                    "INSERT INTO cultivation_sessions"
                    "(session_id, character_id, status, goal_summary, created_at) "
                    "VALUES (?, ?, 'ACTIVE', ?, ?);",
                    (sid, character_id, goal_summary, now_iso),
                )
                for resource_code, tier_scope, budget in initial_caps:
                    if budget < 0:
                        raise DomainError(
                            code="INVALID_BUDGET",
                            message="initial_budget must be non-negative.",
                        )
                    conn.execute(
                        "INSERT INTO session_budget_caps"
                        "(session_id, resource_code, tier_scope, initial_budget, spent_in_session) "
                        "VALUES (?, ?, ?, ?, 0);",
                        (sid, resource_code, tier_scope, budget),
                    )
                self._bump_state_version_and_stale_plans(conn, character_id, now_iso)
                self._append_audit_event(
                    conn,
                    character_id,
                    "SESSION_OPENED",
                    {"session_id": sid, "goal_summary": goal_summary},
                    now_iso,
                )
            row = conn.execute(
                "SELECT * FROM cultivation_sessions WHERE session_id = ?;", (sid,)
            ).fetchone()
            assert row is not None
            return self._hydrate_session(conn, row)
        finally:
            conn.close()

    def close_session(self, session_id: str, *, reason: str = "USER_CLOSED") -> CultivationSession:
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                row = conn.execute(
                    "SELECT * FROM cultivation_sessions WHERE session_id = ?;", (session_id,)
                ).fetchone()
                if row is None:
                    raise EntityNotFoundError(
                        code="SESSION_NOT_FOUND",
                        message=f"CultivationSession '{session_id}' does not exist.",
                    )
                char_id = str(row["character_id"])
                conn.execute(
                    "UPDATE cultivation_sessions SET status = 'CLOSED', closed_at = ?, "
                    "closed_reason = ? WHERE session_id = ?;",
                    (now_iso, reason, session_id),
                )
                self._bump_state_version_and_stale_plans(conn, char_id, now_iso)
                self._append_audit_event(
                    conn,
                    char_id,
                    "SESSION_CLOSED",
                    {"session_id": session_id, "reason": reason},
                    now_iso,
                )
            updated = conn.execute(
                "SELECT * FROM cultivation_sessions WHERE session_id = ?;", (session_id,)
            ).fetchone()
            assert updated is not None
            return self._hydrate_session(conn, updated)
        finally:
            conn.close()

    def adjust_session_budget(
        self,
        session_id: str,
        *,
        resource_code: str,
        tier_scope: str,
        new_initial_budget: int,
        reason: str = "USER_ADJUSTED_BUDGET",
    ) -> CultivationSession:
        """Explicitly adjust initial_budget while preserving spent_in_session (AC-049)."""
        if new_initial_budget < 0:
            raise DomainError(
                code="INVALID_BUDGET", message="new_initial_budget must be non-negative."
            )
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                row = conn.execute(
                    "SELECT * FROM cultivation_sessions WHERE session_id = ?;", (session_id,)
                ).fetchone()
                if row is None:
                    raise EntityNotFoundError(
                        code="SESSION_NOT_FOUND",
                        message=f"CultivationSession '{session_id}' does not exist.",
                    )
                char_id = str(row["character_id"])
                conn.execute(
                    """
                    INSERT INTO session_budget_caps (
                        session_id, resource_code, tier_scope, initial_budget, spent_in_session
                    ) VALUES (?, ?, ?, ?, 0)
                    ON CONFLICT(session_id, resource_code, tier_scope) DO UPDATE SET
                        initial_budget = excluded.initial_budget;
                    """,
                    (session_id, resource_code, tier_scope, new_initial_budget),
                )
                self._bump_state_version_and_stale_plans(conn, char_id, now_iso)
                self._append_audit_event(
                    conn,
                    char_id,
                    "SESSION_BUDGET_ADJUSTED",
                    {
                        "session_id": session_id,
                        "resource_code": resource_code,
                        "tier_scope": tier_scope,
                        "new_initial_budget": new_initial_budget,
                        "reason": reason,
                    },
                    now_iso,
                )
            updated = conn.execute(
                "SELECT * FROM cultivation_sessions WHERE session_id = ?;", (session_id,)
            ).fetchone()
            assert updated is not None
            return self._hydrate_session(conn, updated)
        finally:
            conn.close()

    def get_session(self, session_id: str) -> CultivationSession | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM cultivation_sessions WHERE session_id = ?;", (session_id,)
            ).fetchone()
            return self._hydrate_session(conn, row) if row is not None else None
        finally:
            conn.close()

    def get_active_session(self, character_id: str) -> CultivationSession | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM cultivation_sessions "
                "WHERE character_id = ? AND status = 'ACTIVE';",
                (character_id,),
            ).fetchone()
            return self._hydrate_session(conn, row) if row is not None else None
        finally:
            conn.close()

    def list_sessions(self, character_id: str) -> tuple[CultivationSession, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM cultivation_sessions WHERE character_id = ? "
                "ORDER BY created_at, session_id;",
                (character_id,),
            ).fetchall()
            return tuple(self._hydrate_session(conn, r) for r in rows)
        finally:
            conn.close()

    def save_cost_quote(self, quote: ActionCostQuote) -> ActionCostQuote:
        """Persist a verified rule-table quote or entity/revision-bound player quote (AC-053)."""
        validate_quote_binding_invariants(quote)
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                existing_q = conn.execute(
                    "SELECT character_id FROM action_cost_quotes WHERE quote_id = ?;",
                    (quote.quote_id,),
                ).fetchone()
                if (
                    existing_q is not None
                    and str(existing_q["character_id"]) != quote.character_id
                ):
                    raise CrossCharacterOwnershipError(
                        code="CROSS_CHARACTER_QUOTE_CONFLICT",
                        message=(
                            f"ActionCostQuote '{quote.quote_id}' belongs to character "
                            f"'{existing_q['character_id']}'."
                        ),
                    )
                if quote.equipment_id is not None:
                    eq = self._get_equipment_in_conn(conn, quote.equipment_id)
                    if eq is None:
                        raise EntityNotFoundError(
                            code="EQUIPMENT_NOT_FOUND",
                            message=(
                                f"Quoted equipment '{quote.equipment_id}' not found for "
                                f"character '{quote.character_id}'."
                            ),
                        )
                    if eq.character_id != quote.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_EQUIPMENT_REFERENCE",
                            message=(
                                f"Quoted equipment '{quote.equipment_id}' belongs to character "
                                f"'{eq.character_id}'."
                            ),
                        )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO action_cost_quotes (
                        quote_id, character_id, source, equipment_id,
                        applicable_equipment_revision_id, rule_id, server, game_version,
                        current_tier, rarity, slot_type, target_slot_index, operation_type,
                        costs_json, captured_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        quote.quote_id,
                        quote.character_id,
                        quote.source.value,
                        quote.equipment_id,
                        quote.applicable_equipment_revision_id,
                        quote.rule_id,
                        quote.server,
                        quote.game_version,
                        quote.current_tier,
                        quote.rarity.value,
                        quote.slot_type.value,
                        quote.target_slot_index,
                        quote.operation_type.value,
                        _json_dumps(quote.costs),
                        quote.captured_at,
                    ),
                )
                self._append_audit_event(
                    conn,
                    quote.character_id,
                    "COST_QUOTE_SAVED",
                    {
                        "quote_id": quote.quote_id,
                        "source": quote.source.value,
                        "equipment_id": quote.equipment_id,
                        "applicable_equipment_revision_id": quote.applicable_equipment_revision_id,
                        "operation_type": quote.operation_type.value,
                    },
                    now_iso,
                )
            return quote
        finally:
            conn.close()

    def list_cost_quotes(self, character_id: str) -> tuple[ActionCostQuote, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM action_cost_quotes WHERE character_id = ? "
                "ORDER BY captured_at DESC, quote_id DESC;",
                (character_id,),
            ).fetchall()
            return tuple(
                ActionCostQuote(
                    quote_id=str(r["quote_id"]),
                    character_id=str(r["character_id"]),
                    source=CostQuoteSource(r["source"]),
                    equipment_id=r["equipment_id"],
                    applicable_equipment_revision_id=r["applicable_equipment_revision_id"],
                    rule_id=r["rule_id"],
                    server=str(r["server"]),
                    game_version=str(r["game_version"]),
                    current_tier=int(r["current_tier"]),
                    rarity=Rarity(r["rarity"]),
                    slot_type=SlotType(r["slot_type"]),
                    target_slot_index=(
                        int(r["target_slot_index"])
                        if r["target_slot_index"] is not None
                        else None
                    ),
                    operation_type=FeedbackActionType(r["operation_type"]),
                    costs={str(k): int(v) for k, v in json.loads(str(r["costs_json"])).items()},
                    captured_at=str(r["captured_at"]),
                )
                for r in rows
            )
        finally:
            conn.close()

    def find_applicable_cost_quote(
        self,
        *,
        character_id: str,
        equipment: Equipment,
        server: str,
        game_version: str,
        operation_type: FeedbackActionType,
        target_slot_index: int | None,
    ) -> ActionCostQuote | None:
        """Find the latest stored quote valid for `equipment`'s current id and revision."""
        for quote in self.list_cost_quotes(character_id):
            ok, _ = evaluate_quote_applicability(
                quote,
                equipment,
                server=server,
                game_version=game_version,
                operation_type=operation_type,
                target_slot_index=target_slot_index,
            )
            if ok:
                return quote
        return None

    def save_decision_plan(self, plan: DecisionPlanRecord) -> DecisionPlanRecord:
        conn = self._connect()
        try:
            with immediate_transaction(conn):
                existing_p = conn.execute(
                    "SELECT character_id FROM decision_plans WHERE plan_id = ?;",
                    (plan.plan_id,),
                ).fetchone()
                if existing_p is not None and str(existing_p["character_id"]) != plan.character_id:
                    raise CrossCharacterOwnershipError(
                        code="CROSS_CHARACTER_PLAN_CONFLICT",
                        message=(
                            f"DecisionPlan '{plan.plan_id}' belongs to character "
                            f"'{existing_p['character_id']}'."
                        ),
                    )
                if plan.loadout_id is not None:
                    ld_row = conn.execute(
                        "SELECT character_id FROM loadouts WHERE loadout_id = ?;",
                        (plan.loadout_id,),
                    ).fetchone()
                    if ld_row is not None and str(ld_row["character_id"]) != plan.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_LOADOUT_REFERENCE",
                            message=(
                                f"Loadout '{plan.loadout_id}' does not belong to "
                                f"character '{plan.character_id}'."
                            ),
                        )
                if plan.session_id is not None:
                    s_row = conn.execute(
                        "SELECT character_id FROM cultivation_sessions WHERE session_id = ?;",
                        (plan.session_id,),
                    ).fetchone()
                    if s_row is not None and str(s_row["character_id"]) != plan.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_SESSION_REFERENCE",
                            message=(
                                f"Session '{plan.session_id}' does not belong to "
                                f"character '{plan.character_id}'."
                            ),
                        )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO decision_plans (
                        plan_id, character_id, session_id, loadout_id,
                        state_version, status, summary, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        plan.plan_id,
                        plan.character_id,
                        plan.session_id,
                        plan.loadout_id,
                        plan.state_version,
                        plan.status.value,
                        plan.summary,
                        plan.created_at,
                    ),
                )
            return plan
        finally:
            conn.close()

    def list_decision_plans(self, character_id: str) -> tuple[DecisionPlanRecord, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM decision_plans WHERE character_id = ? "
                "ORDER BY created_at, plan_id;",
                (character_id,),
            ).fetchall()
            return tuple(
                DecisionPlanRecord(
                    plan_id=str(r["plan_id"]),
                    character_id=str(r["character_id"]),
                    session_id=r["session_id"],
                    loadout_id=r["loadout_id"],
                    state_version=int(r["state_version"]),
                    status=PlanStatus(r["status"]),
                    summary=str(r["summary"]),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            )
        finally:
            conn.close()

    def list_audit_events(self, character_id: str) -> tuple[AuditEvent, ...]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE character_id = ? "
                "ORDER BY created_at, event_id;",
                (character_id,),
            ).fetchall()
            return tuple(
                AuditEvent(
                    event_id=str(r["event_id"]),
                    character_id=str(r["character_id"]),
                    event_type=str(r["event_type"]),
                    payload=json.loads(str(r["payload_json"])),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            )
        finally:
            conn.close()

    def list_import_records(self, character_id: str) -> tuple[AuditEvent, ...]:
        """Return confirmed/ignored equipment import audit records (newest first, AC-007)."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM audit_events "
                "WHERE character_id = ? "
                "AND event_type IN ('EQUIPMENT_IMPORT_CONFIRMED', 'EQUIPMENT_IMPORT_IGNORED') "
                "ORDER BY created_at DESC, event_id DESC;",
                (character_id,),
            ).fetchall()
            return tuple(
                AuditEvent(
                    event_id=str(r["event_id"]),
                    character_id=str(r["character_id"]),
                    event_type=str(r["event_type"]),
                    payload=json.loads(str(r["payload_json"])),
                    created_at=str(r["created_at"]),
                )
                for r in rows
            )
        finally:
            conn.close()

    def confirm_equipment_import(
        self,
        *,
        character_id: str,
        resolution_action: ImportResolutionAction,
        equipment: Equipment | None,
        target_equipment_id: str | None = None,
        raw_ocr_draft: Mapping[str, Any] | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        """Atomically commit a user-confirmed equipment import draft (AC-004 ~ AC-007).

        - IGNORE_DUPLICATE: records audit event without modifying equipments or state_version.
        - CREATE_NEW: allocates fresh UUIDv7 equipment_id (supports identical-affix coexistence).
        - UPDATE_EXISTING: preserves target_equipment_id, appends equipment_revision history.
        Persists raw_ocr_draft + field-level correction_diff inside audit_events.
        """
        conn = self._connect()
        now_iso = utc_now_iso()
        try:
            with immediate_transaction(conn):
                char = self._get_character_in_conn(conn, character_id)
                if char is None:
                    raise EntityNotFoundError(
                        code="CHARACTER_NOT_FOUND",
                        message=f"Character '{character_id}' does not exist.",
                    )

                if resolution_action == ImportResolutionAction.IGNORE_DUPLICATE:
                    self._append_audit_event(
                        conn,
                        character_id,
                        "EQUIPMENT_IMPORT_IGNORED",
                        {
                            "resolution_action": resolution_action.value,
                            "target_equipment_id": target_equipment_id,
                            "raw_ocr_draft": dict(raw_ocr_draft) if raw_ocr_draft else None,
                            "notes": notes,
                        },
                        now_iso,
                    )
                    return {
                        "resolution_action": resolution_action.value,
                        "equipment_id": target_equipment_id,
                        "revision_id": None,
                        "state_version": char.state_version,
                        "correction_diff": {},
                        "invalidated_plan_ids": [],
                    }

                if equipment is None:
                    raise DomainError(
                        code="MISSING_EQUIPMENT_PAYLOAD",
                        message="equipment payload is required for CREATE_NEW or UPDATE_EXISTING.",
                    )
                if equipment.character_id != character_id:
                    raise CrossCharacterOwnershipError(
                        code="CROSS_CHARACTER_EQUIPMENT_CONFLICT",
                        message="Equipment character_id does not match target character_id.",
                    )
                if equipment.lifecycle_status in {
                    LifecycleStatus.CONSUMED_AS_MATERIAL,
                    LifecycleStatus.DISMANTLED,
                }:
                    raise InvalidEquipmentLifecycleError(
                        code="INVALID_IMPORT_LIFECYCLE",
                        message="Imported equipment cannot start in consumed/dismantled status.",
                    )

                if resolution_action == ImportResolutionAction.CREATE_NEW:
                    new_id = new_uuid7()
                    new_rev = new_uuid7()
                    to_save = replace(
                        equipment,
                        equipment_id=new_id,
                        revision_id=new_rev,
                        created_at=now_iso,
                        updated_at=now_iso,
                    )
                    self._upsert_equipment_in_conn(
                        conn,
                        to_save,
                        revision_reason="IMPORT_CREATE_NEW",
                        previous_revision_id=None,
                        now_iso=now_iso,
                    )
                    saved_eq = to_save
                else:
                    if not target_equipment_id:
                        raise DomainError(
                            code="MISSING_TARGET_EQUIPMENT_ID",
                            message="UPDATE_EXISTING requires target_equipment_id.",
                        )
                    existing = self._get_equipment_in_conn(conn, target_equipment_id)
                    if existing is None:
                        raise EntityNotFoundError(
                            code="EQUIPMENT_NOT_FOUND",
                            message=f"Target equipment '{target_equipment_id}' not found.",
                        )
                    if existing.character_id != character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_EQUIPMENT_CONFLICT",
                            message=(
                                f"Target equipment '{target_equipment_id}' belongs to another "
                                "character."
                            ),
                        )
                    if existing.lifecycle_status != LifecycleStatus.IN_INVENTORY:
                        raise InvalidEquipmentLifecycleError(
                            code="EQUIPMENT_NOT_IN_INVENTORY",
                            message=(
                                f"Equipment '{target_equipment_id}' is in lifecycle "
                                f"'{existing.lifecycle_status.value}' and cannot be updated."
                            ),
                        )
                    merged_unlocked = tuple(
                        dict.fromkeys((*existing.unlocked_set_ids, *equipment.unlocked_set_ids))
                    )
                    new_rev = new_uuid7()
                    to_save = replace(
                        equipment,
                        equipment_id=existing.equipment_id,
                        revision_id=new_rev,
                        unlocked_set_ids=merged_unlocked,
                        transmute_history=existing.transmute_history,
                        historical_transmuted_stats=existing.historical_transmuted_stats,
                        historical_transmute_vault=existing.historical_transmute_vault,
                        is_locked=equipment.is_locked or existing.is_locked,
                        is_protected=equipment.is_protected or existing.is_protected,
                        graduated_for_paths=tuple(
                            dict.fromkeys(
                                (*existing.graduated_for_paths, *equipment.graduated_for_paths)
                            )
                        ),
                        reserved_for_paths=tuple(
                            dict.fromkeys(
                                (*existing.reserved_for_paths, *equipment.reserved_for_paths)
                            )
                        ),
                        created_at=existing.created_at,
                        updated_at=now_iso,
                    )
                    self._upsert_equipment_in_conn(
                        conn,
                        to_save,
                        revision_reason="IMPORT_UPDATE_EXISTING",
                        previous_revision_id=existing.revision_id,
                        now_iso=now_iso,
                    )
                    saved_eq = to_save

                confirmed_snapshot = {
                    "name": saved_eq.name,
                    "slot_type": saved_eq.slot_type.value,
                    "weapon_subtype": saved_eq.weapon_subtype,
                    "rarity": saved_eq.rarity.value,
                    "origin_tier": saved_eq.origin_tier,
                    "current_tier": saved_eq.current_tier,
                    "is_chengyin": saved_eq.is_chengyin,
                    "initial_set_id": saved_eq.initial_set_id,
                    "unlocked_set_ids": list(saved_eq.unlocked_set_ids),
                    "tuned_count": saved_eq.tuned_count,
                    "is_fully_tuned": saved_eq.is_fully_tuned,
                    "transmute_status": saved_eq.transmute_status.value,
                    "transmute_history_completeness": saved_eq.transmute_history_completeness.value,
                    "transmuted_slot_index": saved_eq.transmuted_slot_index,
                    "cooldown_evidence": saved_eq.cooldown_evidence.value,
                    "affixes": [
                        {
                            "position_kind": a.position_kind.value,
                            "slot_index": a.slot_index,
                            "stat_id": a.stat_id,
                            "value": a.value,
                            "unit": a.unit,
                            "is_transmuted": a.is_transmuted,
                        }
                        for a in saved_eq.affixes
                    ],
                }
                correction_diff = compute_import_correction_diff(raw_ocr_draft, confirmed_snapshot)
                new_ver, stale_ids = self._bump_state_version_and_stale_plans(
                    conn, character_id, now_iso
                )
                self._append_audit_event(
                    conn,
                    character_id,
                    "EQUIPMENT_IMPORT_CONFIRMED",
                    {
                        "resolution_action": resolution_action.value,
                        "equipment_id": saved_eq.equipment_id,
                        "revision_id": saved_eq.revision_id,
                        "raw_ocr_draft": dict(raw_ocr_draft) if raw_ocr_draft else None,
                        "confirmed_equipment": confirmed_snapshot,
                        "correction_diff": correction_diff,
                        "notes": notes,
                        "state_version": new_ver,
                        "invalidated_plan_ids": list(stale_ids),
                    },
                    now_iso,
                )
                return {
                    "resolution_action": resolution_action.value,
                    "equipment_id": saved_eq.equipment_id,
                    "revision_id": saved_eq.revision_id,
                    "state_version": new_ver,
                    "correction_diff": correction_diff,
                    "invalidated_plan_ids": list(stale_ids),
                }
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Atomic Idempotent Action Feedback (AC-020, AC-024, AC-028, AC-049, AC-051)
    # ------------------------------------------------------------------

    def _resolve_feedback_session(
        self,
        conn: sqlite3.Connection,
        request: ActionFeedbackRequest,
        occurred_dt_utc: datetime,
    ) -> str | None:
        if request.attribution_mode == SessionAttributionMode.OUT_OF_SESSION_BACKFILL:
            return None

        if request.target_session_id is not None:
            row = conn.execute(
                "SELECT session_id, character_id FROM cultivation_sessions WHERE session_id = ?;",
                (request.target_session_id,),
            ).fetchone()
            if row is None or str(row["character_id"]) != request.character_id:
                raise EntityNotFoundError(
                    code="SESSION_NOT_FOUND",
                    message=(
                        f"Target session '{request.target_session_id}' not found for "
                        f"character '{request.character_id}'."
                    ),
                )
            return str(row["session_id"])

        if request.plan_id is not None:
            p_row = conn.execute(
                "SELECT session_id, character_id FROM decision_plans WHERE plan_id = ?;",
                (request.plan_id,),
            ).fetchone()
            if (
                p_row is not None
                and str(p_row["character_id"]) == request.character_id
                and p_row["session_id"] is not None
            ):
                return str(p_row["session_id"])

        has_fodder_spend = any(
            c.target_lifecycle == LifecycleStatus.CONSUMED_AS_MATERIAL
            for c in request.consumed_equipments
        )
        if not request.resource_spends and not has_fodder_spend:
            active_row = conn.execute(
                "SELECT session_id FROM cultivation_sessions "
                "WHERE character_id = ? AND status = 'ACTIVE';",
                (request.character_id,),
            ).fetchone()
            return str(active_row["session_id"]) if active_row is not None else None

        session_rows = conn.execute(
            "SELECT session_id, status, created_at FROM cultivation_sessions "
            "WHERE character_id = ? ORDER BY created_at, session_id;",
            (request.character_id,),
        ).fetchall()
        candidate_ids = tuple(str(r["session_id"]) for r in session_rows)
        active_rows = [r for r in session_rows if str(r["status"]) == "ACTIVE"]
        active_id = str(active_rows[0]["session_id"]) if active_rows else None

        # Require explicit player choice whenever session ownership is ambiguous (AC-051):
        # multiple rounds exist, no active round exists, or occurred_at predates the active round.
        if len(session_rows) != 1 or not active_rows:
            raise SessionAttributionRequiredError(
                message=(
                    "Cannot automatically determine which cultivation session owns this spend. "
                    "Specify target_session_id explicitly or choose OUT_OF_SESSION_BACKFILL."
                ),
                candidate_session_ids=candidate_ids,
                active_session_id=active_id,
            )

        only_session = active_rows[0]
        session_created_utc = parse_utc_timestamp(
            str(only_session["created_at"]),
            field_name="cultivation_sessions.created_at",
        )
        if occurred_dt_utc < session_created_utc:
            raise SessionAttributionRequiredError(
                message=(
                    "Feedback occurred_at predates the active cultivation session; "
                    "explicitly confirm target_session_id or OUT_OF_SESSION_BACKFILL."
                ),
                candidate_session_ids=candidate_ids,
                active_session_id=active_id,
            )
        return str(only_session["session_id"])

    def _check_legacy_idempotency_compatibility(
        self,
        conn: sqlite3.Connection,
        existing_fb: sqlite3.Row,
        request: ActionFeedbackRequest,
    ) -> ActionFeedbackReceipt:
        """Handle migrated/restored v1 feedbacks lacking request_fingerprint without double-spend.

        Enforces exact match across all preserved legacy metadata (action_type, attribution_mode,
        target_session_id, plan_id, updated_equipment_id, consumed_equipment_ids, and linked audit
        resource_spends). Compatible retries replay the original receipt; mismatches raise error.
        """
        cached_receipt = _receipt_from_json(str(existing_fb["receipt_json"]), replayed=True)
        req_target_eq_id = (
            request.target_equipment_mutation.equipment_id
            if request.target_equipment_mutation is not None
            else None
        )
        req_consumed_ids = tuple(c.equipment_id for c in request.consumed_equipments)

        session_ok = True
        if request.attribution_mode == SessionAttributionMode.OUT_OF_SESSION_BACKFILL:
            session_ok = existing_fb["target_session_id"] is None
        elif request.target_session_id is not None:
            session_ok = existing_fb["target_session_id"] == request.target_session_id

        spends_ok = True
        audit_rows = conn.execute(
            "SELECT payload_json FROM audit_events "
            "WHERE character_id = ? AND event_type = 'ACTION_FEEDBACK_RECORDED';",
            (request.character_id,),
        ).fetchall()
        for a_row in audit_rows:
            payload = json.loads(str(a_row["payload_json"]))
            if payload.get("feedback_id") == cached_receipt.feedback_id:
                if "resource_spends" in payload:
                    stored_spends = [
                        {
                            k: v
                            for k, v in item.items()
                            if not (k == "budget_tier_scope" and v is None)
                        }
                        for item in payload["resource_spends"]
                    ]
                    spends_ok = stored_spends == [
                        canonical_resource_spend_dict(s) for s in request.resource_spends
                    ]
                break

        compatible = (
            str(existing_fb["action_type"]) == request.action_type.value
            and str(existing_fb["attribution_mode"]) == request.attribution_mode.value
            and existing_fb["plan_id"] == request.plan_id
            and session_ok
            and req_target_eq_id == cached_receipt.updated_equipment_id
            and req_consumed_ids == cached_receipt.consumed_equipment_ids
            and spends_ok
        )
        if not compatible:
            raise IdempotencyConflictError(
                code="IDEMPOTENCY_KEY_CONFLICT_LEGACY_MISMATCH",
                message=(
                    f"Legacy v1 idempotency_key '{request.idempotency_key}' was already recorded "
                    "for a different operation; refusing to reuse key or deduct again."
                ),
            )
        return cached_receipt

    def _apply_equipment_mutation(
        self, equipment: Equipment, mutation: EquipmentMutation, now_iso: str
    ) -> Equipment:
        new_rev_id = new_uuid7()
        unlocked = list(equipment.unlocked_set_ids)
        for set_id in mutation.add_unlocked_set_ids:
            if set_id not in unlocked:
                unlocked.append(set_id)

        history = list(equipment.transmute_history)
        if mutation.append_transmute_record is not None:
            history.append(mutation.append_transmute_record)

        hist_stats = set(equipment.historical_transmuted_stats)
        hist_stats.update(mutation.add_historical_transmuted_stats)

        if mutation.new_affixes is not None:
            resolved_affixes = mutation.new_affixes
        elif mutation.append_affixes:
            merged_affixes = list(equipment.affixes)
            next_auto_slot = equipment.tuned_count + 1
            for af in mutation.append_affixes:
                if af.slot_index <= 0:
                    merged_affixes.append(replace(af, slot_index=next_auto_slot))
                    next_auto_slot += 1
                else:
                    merged_affixes.append(af)
            resolved_affixes = tuple(merged_affixes)
        else:
            resolved_affixes = equipment.affixes

        return Equipment(
            equipment_id=equipment.equipment_id,
            character_id=equipment.character_id,
            revision_id=new_rev_id,
            slot_type=equipment.slot_type,
            weapon_subtype=equipment.weapon_subtype,
            rarity=equipment.rarity,
            name=equipment.name,
            craft_score=equipment.craft_score,
            origin_tier=equipment.origin_tier,
            current_tier=(
                mutation.current_tier
                if mutation.current_tier is not None
                else equipment.current_tier
            ),
            is_chengyin=(
                mutation.is_chengyin
                if mutation.is_chengyin is not None
                else equipment.is_chengyin
            ),
            initial_set_id=equipment.initial_set_id,
            unlocked_set_ids=tuple(unlocked),
            affixes=resolved_affixes,
            tuned_count=(
                mutation.tuned_count
                if mutation.tuned_count is not None
                else equipment.tuned_count
            ),
            is_fully_tuned=(
                mutation.is_fully_tuned
                if mutation.is_fully_tuned is not None
                else equipment.is_fully_tuned
            ),
            transmute_status=(
                mutation.transmute_status
                if mutation.transmute_status is not None
                else equipment.transmute_status
            ),
            transmute_history_completeness=(
                mutation.transmute_history_completeness
                if mutation.transmute_history_completeness is not None
                else equipment.transmute_history_completeness
            ),
            transmuted_slot_index=(
                mutation.transmuted_slot_index
                if mutation.transmuted_slot_index is not None
                else equipment.transmuted_slot_index
            ),
            transmute_history=tuple(history),
            historical_transmuted_stats=frozenset(hist_stats),
            in_game_preview_pool=(
                None if mutation.clear_preview_pool else equipment.in_game_preview_pool
            ),
            historical_transmute_vault=equipment.historical_transmute_vault,
            last_transmute_at=(
                mutation.last_transmute_at
                if mutation.last_transmute_at is not None
                else equipment.last_transmute_at
            ),
            cooldown_evidence=(
                mutation.cooldown_evidence
                if mutation.cooldown_evidence is not None
                else equipment.cooldown_evidence
            ),
            cooldown_confirmed_at=equipment.cooldown_confirmed_at,
            last_reset_at=(
                mutation.last_reset_at
                if mutation.last_reset_at is not None
                else equipment.last_reset_at
            ),
            reset_cooldown_evidence=(
                mutation.reset_cooldown_evidence
                if mutation.reset_cooldown_evidence is not None
                else equipment.reset_cooldown_evidence
            ),
            reset_count=equipment.reset_count + mutation.increment_reset_count,
            dingyin_reforge_count=(
                equipment.dingyin_reforge_count + mutation.increment_dingyin_reforge_count
            ),
            lifecycle_status=equipment.lifecycle_status,
            is_locked=equipment.is_locked,
            is_protected=equipment.is_protected,
            graduated_for_paths=equipment.graduated_for_paths,
            reserved_for_paths=equipment.reserved_for_paths,
            auto_high_potential_paths=equipment.auto_high_potential_paths,
            created_at=equipment.created_at,
            updated_at=now_iso,
        )

    def _book_session_cap_spend(
        self,
        conn: sqlite3.Connection,
        *,
        session_id: str,
        resource_code: str,
        stock_tier_scope: str,
        operation_tier_scope: str | None,
        explicit_budget_tier_scope: str | None,
        amount: int,
        overspent_warnings: list[str],
    ) -> tuple[str, int, int]:
        """Validate & book session spend separating stock source, op tier, and budget entry.

        Delegates attribution rules & priority (`specific -> ALL`) to
        `resolve_feedback_budget_tier_scope` in domain/policies.py so planning and feedback
        share a single source of truth.
        """
        cap_rows = conn.execute(
            "SELECT tier_scope, initial_budget, spent_in_session FROM session_budget_caps "
            "WHERE session_id = ? AND resource_code = ?;",
            (session_id, resource_code),
        ).fetchall()
        caps_by_scope = {str(r["tier_scope"]): r for r in cap_rows}

        booked_scope = resolve_feedback_budget_tier_scope(
            resource_code=resource_code,
            stock_tier_scope=stock_tier_scope,
            operation_tier_scope=operation_tier_scope,
            explicit_budget_tier_scope=explicit_budget_tier_scope,
            existing_cap_scopes=caps_by_scope.keys(),
        )

        cap_row = caps_by_scope.get(booked_scope)
        if cap_row is None:
            initial_budget = 0
            new_spent = amount
            conn.execute(
                "INSERT INTO session_budget_caps "
                "(session_id, resource_code, tier_scope, initial_budget, spent_in_session) "
                "VALUES (?, ?, ?, 0, ?);",
                (session_id, resource_code, booked_scope, new_spent),
            )
        else:
            initial_budget = int(cap_row["initial_budget"])
            new_spent = int(cap_row["spent_in_session"]) + amount
            conn.execute(
                "UPDATE session_budget_caps SET spent_in_session = ? "
                "WHERE session_id = ? AND resource_code = ? AND tier_scope = ?;",
                (new_spent, session_id, resource_code, booked_scope),
            )

        if new_spent > initial_budget:
            ref_scope = operation_tier_scope or stock_tier_scope
            scope_detail = (
                f"{booked_scope} via tier {ref_scope}"
                if booked_scope != ref_scope
                else booked_scope
            )
            overspent_warnings.append(
                f"Session '{session_id}' overspent '{resource_code}' ({scope_detail}): "
                f"spent={new_spent} > initial_budget={initial_budget}."
            )
        return booked_scope, initial_budget, new_spent

    def submit_action_feedback(
        self,
        request: ActionFeedbackRequest,
        *,
        enforce_expected_revision_id: str | None = None,
        _before_commit_hook: Callable[[], None] | None = None,
    ) -> ActionFeedbackReceipt:
        """Execute an atomic, idempotent feedback transaction in SQLite (BEGIN IMMEDIATE).

        Updates equipment revision, resource stock, target session cumulative spend,
        audit log, state_version, and plan STALE invalidation in a single transaction.
        """
        if not request.idempotency_key.strip():
            raise DomainError(
                code="MISSING_IDEMPOTENCY_KEY",
                message="idempotency_key must be a non-empty string.",
            )
        occurred_dt_utc = parse_utc_timestamp(request.occurred_at, field_name="occurred_at")
        occurred_at_utc_iso = format_utc_timestamp(occurred_dt_utc)

        conn = self._connect()
        now_iso = utc_now_iso()
        request_fingerprint = compute_feedback_fingerprint(request)
        try:
            with immediate_transaction(conn):
                # 1. Idempotency check with strict character, fingerprint & legacy v1 semantics
                existing_fb = conn.execute(
                    "SELECT character_id, request_fingerprint, action_type, attribution_mode, "
                    "target_session_id, plan_id, receipt_json "
                    "FROM action_feedbacks WHERE idempotency_key = ?;",
                    (request.idempotency_key,),
                ).fetchone()
                if existing_fb is not None:
                    if str(existing_fb["character_id"]) != request.character_id:
                        raise IdempotencyConflictError(
                            code="IDEMPOTENCY_KEY_CONFLICT_OTHER_CHARACTER",
                            message=(
                                f"idempotency_key '{request.idempotency_key}' was already used "
                                "by a different character."
                            ),
                        )
                    stored_fp = str(existing_fb["request_fingerprint"])
                    if stored_fp == "":
                        return self._check_legacy_idempotency_compatibility(
                            conn, existing_fb, request
                        )
                    if stored_fp != request_fingerprint:
                        raise IdempotencyConflictError(
                            code="IDEMPOTENCY_KEY_CONFLICT_DIFFERENT_OPERATION",
                            message=(
                                f"idempotency_key '{request.idempotency_key}' was already used "
                                "for a different substantial operation."
                            ),
                        )
                    return _receipt_from_json(str(existing_fb["receipt_json"]), replayed=True)

                if self._get_character_in_conn(conn, request.character_id) is None:
                    raise EntityNotFoundError(
                        code="CHARACTER_NOT_FOUND",
                        message=f"Character '{request.character_id}' does not exist.",
                    )

                # 2. Resolve session attribution using UTC-normalized timestamps (AC-051)
                resolved_session_id = self._resolve_feedback_session(
                    conn, request, occurred_dt_utc
                )

                # 3. Apply target equipment mutation with delayed/stale conflict guards
                updated_eq_id: str | None = None
                new_eq_rev_id: str | None = None
                target_operation_tier_scope: str | None = None
                if request.target_equipment_mutation is not None:
                    mut = request.target_equipment_mutation
                    target_eq = self._get_equipment_in_conn(conn, mut.equipment_id)
                    if target_eq is None:
                        raise EntityNotFoundError(
                            code="EQUIPMENT_NOT_FOUND",
                            message=f"Target equipment '{mut.equipment_id}' not found.",
                        )
                    if target_eq.character_id != request.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_EQUIPMENT_CONFLICT",
                            message=(
                                f"Target equipment '{mut.equipment_id}' does not belong to "
                                f"character '{request.character_id}'."
                            ),
                        )
                    target_operation_tier_scope = str(target_eq.current_tier)
                    if target_eq.lifecycle_status in {
                        LifecycleStatus.DISMANTLED,
                        LifecycleStatus.CONSUMED_AS_MATERIAL,
                    }:
                        raise EquipmentStateConflictError(
                            code="TERMINAL_EQUIPMENT_MUTATION_CONFLICT",
                            message=(
                                f"Equipment '{target_eq.equipment_id}' is already in terminal "
                                f"lifecycle '{target_eq.lifecycle_status.value}' and cannot "
                                "accept affix or state mutations."
                            ),
                        )
                    effective_expected_rev = (
                        mut.expected_equipment_revision_id
                        if mut.expected_equipment_revision_id is not None
                        else enforce_expected_revision_id
                    )
                    if (
                        effective_expected_rev is not None
                        and effective_expected_rev != target_eq.revision_id
                    ):
                        raise EquipmentStateConflictError(
                            code="STALE_EQUIPMENT_REVISION",
                            message=(
                                f"Expected equipment revision "
                                f"'{effective_expected_rev}', but current revision is "
                                f"'{target_eq.revision_id}'."
                            ),
                        )
                    prior_fb_rows = conn.execute(
                        "SELECT occurred_at FROM action_feedbacks "
                        "WHERE character_id = ? AND target_equipment_id = ?;",
                        (request.character_id, target_eq.equipment_id),
                    ).fetchall()
                    if prior_fb_rows:
                        latest_dt_utc = max(
                            parse_utc_timestamp(
                                str(r["occurred_at"]),
                                field_name="action_feedbacks.occurred_at",
                            )
                            for r in prior_fb_rows
                        )
                        if occurred_dt_utc < latest_dt_utc:
                            raise EquipmentStateConflictError(
                                code="DELAYED_EQUIPMENT_MUTATION_CONFLICT",
                                message=(
                                    f"Equipment '{target_eq.equipment_id}' already has a newer "
                                    f"confirmed feedback at '{format_utc_timestamp(latest_dt_utc)}"
                                    f"'; older delayed feedback at '{occurred_at_utc_iso}' cannot "
                                    "overwrite newer confirmed affixes."
                                ),
                            )
                        if occurred_dt_utc == latest_dt_utc:
                            raise EquipmentStateConflictError(
                                code="AMBIGUOUS_FEEDBACK_ORDER_CONFLICT",
                                message=(
                                    f"Equipment '{target_eq.equipment_id}' already has a confirmed "
                                    f"feedback at the exact same UTC instant "
                                    f"'{occurred_at_utc_iso}'; causal order cannot be determined."
                                ),
                            )
                    if (
                        mut.tuned_count is not None
                        and mut.tuned_count < target_eq.tuned_count
                        and request.action_type != FeedbackActionType.TUNING_RESET
                    ):
                        raise EquipmentStateConflictError(
                            code="EQUIPMENT_PROGRESS_REGRESSION",
                            message=(
                                f"Non-reset feedback cannot lower tuned_count from "
                                f"{target_eq.tuned_count} to {mut.tuned_count}."
                            ),
                        )

                    prev_rev = target_eq.revision_id
                    mutated_eq = self._apply_equipment_mutation(target_eq, mut, now_iso)
                    self._upsert_equipment_in_conn(
                        conn,
                        mutated_eq,
                        revision_reason=request.action_type.value,
                        previous_revision_id=prev_rev,
                        now_iso=now_iso,
                    )
                    updated_eq_id = mutated_eq.equipment_id
                    new_eq_rev_id = mutated_eq.revision_id

                # 4. Truthfully record consumed/dismantled equipment (AC-028)
                overspent_warnings: list[str] = []
                booked_budget_entries: list[dict[str, Any]] = []
                consumed_ids: list[str] = []
                detached_refs: list[dict[str, str]] = []
                for consumed in request.consumed_equipments:
                    if consumed.target_lifecycle not in {
                        LifecycleStatus.CONSUMED_AS_MATERIAL,
                        LifecycleStatus.DISMANTLED,
                    }:
                        raise DomainError(
                            code="INVALID_CONSUMPTION_LIFECYCLE",
                            message=(
                                "Consumed equipment target_lifecycle must be "
                                "CONSUMED_AS_MATERIAL or DISMANTLED."
                            ),
                        )
                    c_eq = self._get_equipment_in_conn(conn, consumed.equipment_id)
                    if c_eq is None:
                        raise EntityNotFoundError(
                            code="EQUIPMENT_NOT_FOUND",
                            message=f"Consumed equipment '{consumed.equipment_id}' not found.",
                        )
                    if c_eq.character_id != request.character_id:
                        raise CrossCharacterOwnershipError(
                            code="CROSS_CHARACTER_EQUIPMENT_CONFLICT",
                            message=(
                                f"Consumed equipment '{consumed.equipment_id}' does not belong "
                                f"to character '{request.character_id}'."
                            ),
                        )
                    ref_loadouts = self._referenced_loadout_ids_for_equipment(
                        conn, c_eq.equipment_id
                    )
                    overridden = check_protected_consumption(
                        c_eq,
                        ref_loadouts,
                        force_record_protected_consumption=(
                            consumed.force_record_protected_consumption
                        ),
                    )
                    # Detach from all referencing loadouts cleanly
                    slot_rows = conn.execute(
                        "SELECT loadout_id, slot_key FROM loadout_slots WHERE equipment_id = ? "
                        "ORDER BY loadout_id, slot_key;",
                        (c_eq.equipment_id,),
                    ).fetchall()
                    for sr in slot_rows:
                        detached_refs.append(
                            {
                                "equipment_id": c_eq.equipment_id,
                                "loadout_id": str(sr["loadout_id"]),
                                "slot_key": str(sr["slot_key"]),
                            }
                        )
                    conn.execute(
                        "DELETE FROM loadout_slots WHERE equipment_id = ?;",
                        (c_eq.equipment_id,),
                    )
                    prev_rev = c_eq.revision_id
                    updated_c_eq = replace(
                        c_eq,
                        revision_id=new_uuid7(),
                        lifecycle_status=consumed.target_lifecycle,
                        updated_at=now_iso,
                    )
                    self._upsert_equipment_in_conn(
                        conn,
                        updated_c_eq,
                        revision_reason=consumed.target_lifecycle.value,
                        previous_revision_id=prev_rev,
                        now_iso=now_iso,
                    )
                    consumed_ids.append(c_eq.equipment_id)
                    if (
                        resolved_session_id is not None
                        and consumed.target_lifecycle == LifecycleStatus.CONSUMED_AS_MATERIAL
                    ):
                        fodder_actual_tier = str(c_eq.current_tier)
                        booked_scope, _, _ = self._book_session_cap_spend(
                            conn,
                            session_id=resolved_session_id,
                            resource_code="fodder_equipment",
                            stock_tier_scope=fodder_actual_tier,
                            operation_tier_scope=fodder_actual_tier,
                            explicit_budget_tier_scope=consumed.budget_tier_scope,
                            amount=1,
                            overspent_warnings=overspent_warnings,
                        )
                        booked_budget_entries.append(
                            {
                                "resource_code": "fodder_equipment",
                                "equipment_id": c_eq.equipment_id,
                                "stock_tier_scope": fodder_actual_tier,
                                "operation_tier_scope": fodder_actual_tier,
                                "booked_budget_tier_scope": booked_scope,
                                "amount": 1,
                            }
                        )
                    if overridden:
                        self._append_audit_event(
                            conn,
                            request.character_id,
                            "PROTECTED_ASSET_CONSUMPTION_RECORDED",
                            {
                                "equipment_id": c_eq.equipment_id,
                                "target_lifecycle": consumed.target_lifecycle.value,
                                "overridden_protections": list(overridden),
                                "detached_loadouts": list(ref_loadouts),
                            },
                            now_iso,
                        )

                # 5. Deduct actual inventory stock and book spend to resolved session (AC-049/051)
                for spend in request.resource_spends:
                    if spend.amount < 0:
                        raise DomainError(
                            code="INVALID_RESOURCE_SPEND",
                            message="Resource spend amount must be non-negative.",
                        )
                    if spend.amount == 0:
                        continue
                    bal_row = conn.execute(
                        "SELECT quantity FROM resource_balances "
                        "WHERE character_id = ? AND resource_code = ? AND tier_scope = ?;",
                        (request.character_id, spend.resource_code, spend.tier_scope),
                    ).fetchone()
                    current_qty = int(bal_row["quantity"]) if bal_row is not None else 0
                    if current_qty < spend.amount:
                        raise InsufficientResourceStockError(
                            resource_code=spend.resource_code,
                            tier_scope=spend.tier_scope,
                            available=current_qty,
                            required=spend.amount,
                        )
                    conn.execute(
                        "UPDATE resource_balances SET quantity = quantity - ?, updated_at = ? "
                        "WHERE character_id = ? AND resource_code = ? AND tier_scope = ?;",
                        (
                            spend.amount,
                            now_iso,
                            request.character_id,
                            spend.resource_code,
                            spend.tier_scope,
                        ),
                    )

                    if resolved_session_id is not None:
                        booked_scope, _, _ = self._book_session_cap_spend(
                            conn,
                            session_id=resolved_session_id,
                            resource_code=spend.resource_code,
                            stock_tier_scope=spend.tier_scope,
                            operation_tier_scope=target_operation_tier_scope,
                            explicit_budget_tier_scope=spend.budget_tier_scope,
                            amount=spend.amount,
                            overspent_warnings=overspent_warnings,
                        )
                        booked_budget_entries.append(
                            {
                                "resource_code": spend.resource_code,
                                "stock_tier_scope": spend.tier_scope,
                                "operation_tier_scope": target_operation_tier_scope,
                                "booked_budget_tier_scope": booked_scope,
                                "amount": spend.amount,
                            }
                        )

                # 6. Bump state_version, mark old plans STALE, write audit & idempotency receipt
                new_ver, stale_ids = self._bump_state_version_and_stale_plans(
                    conn, request.character_id, now_iso
                )
                feedback_id = new_uuid7()
                receipt = ActionFeedbackReceipt(
                    feedback_id=feedback_id,
                    idempotency_key=request.idempotency_key,
                    character_id=request.character_id,
                    recorded_session_id=resolved_session_id,
                    attribution_mode=request.attribution_mode,
                    new_state_version=new_ver,
                    updated_equipment_id=updated_eq_id,
                    new_equipment_revision_id=new_eq_rev_id,
                    consumed_equipment_ids=tuple(consumed_ids),
                    detached_loadout_refs=tuple(detached_refs),
                    overspent_warnings=tuple(overspent_warnings),
                    invalidated_plan_ids=stale_ids,
                    recorded_at=now_iso,
                    replayed=False,
                )
                self._append_audit_event(
                    conn,
                    request.character_id,
                    "ACTION_FEEDBACK_RECORDED",
                    {
                        "feedback_id": feedback_id,
                        "idempotency_key": request.idempotency_key,
                        "action_type": request.action_type.value,
                        "recorded_session_id": resolved_session_id,
                        "attribution_mode": request.attribution_mode.value,
                        "updated_equipment_id": updated_eq_id,
                        "consumed_equipment_ids": consumed_ids,
                        "resource_spends": [
                            canonical_resource_spend_dict(s) for s in request.resource_spends
                        ],
                        "booked_budget_entries": booked_budget_entries,
                        "overspent_warnings": overspent_warnings,
                        "new_state_version": new_ver,
                        "invalidated_plan_ids": list(stale_ids),
                    },
                    now_iso,
                )
                conn.execute(
                    """
                    INSERT INTO action_feedbacks (
                        feedback_id, idempotency_key, request_fingerprint, character_id,
                        action_type, attribution_mode, target_session_id, target_equipment_id,
                        plan_id, notes, occurred_at, receipt_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        feedback_id,
                        request.idempotency_key,
                        request_fingerprint,
                        request.character_id,
                        request.action_type.value,
                        request.attribution_mode.value,
                        resolved_session_id,
                        updated_eq_id,
                        request.plan_id,
                        request.notes,
                        occurred_at_utc_iso,
                        _receipt_to_json(receipt),
                        now_iso,
                    ),
                )
                if _before_commit_hook is not None:
                    _before_commit_hook()

                return receipt
        finally:
            conn.close()

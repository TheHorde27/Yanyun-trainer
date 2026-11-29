"""Local-first FastAPI application serving REST API & offline React UI on 127.0.0.1."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from yanyun_optimizer.adapters.ocr import (
    OcrProvider,
    create_ocr_provider,
    parse_equipment_screenshot,
)
from yanyun_optimizer.adapters.sqlite import (
    SqliteCharacterRepository,
    export_logical_json,
    restore_logical_json,
)
from yanyun_optimizer.calculator.models import CombatParameters
from yanyun_optimizer.cli.app import (
    DEFAULT_RULES_DIR,
    REPO_ROOT,
    SYNTHETIC_EXAMPLES,
    _parse_combat_params,
    init_workspace_from_json,
)
from yanyun_optimizer.domain import (
    ActionCostQuote,
    ActionFeedbackRequest,
    AffixPositionKind,
    BaselineMode,
    BaseStatSnapshot,
    BudgetAttributionRequiredError,
    Character,
    ConsumedEquipmentRecord,
    CooldownEvidence,
    CostQuoteSource,
    CrossCharacterOwnershipError,
    DecisionPlanRecord,
    DomainError,
    EntityNotFoundError,
    Equipment,
    EquipmentAffix,
    EquipmentMutation,
    EquipmentStateConflictError,
    FeedbackActionType,
    IdempotencyConflictError,
    ImportResolutionAction,
    LifecycleStatus,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    PreviewPoolSnapshot,
    ProtectedAssetConsumptionError,
    Rarity,
    ResourceBalance,
    ResourceSpendItem,
    SceneType,
    SessionAlreadyActiveError,
    SessionAttributionMode,
    SessionAttributionRequiredError,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
    evaluate_material_eligibility,
    match_equipment_candidates,
    new_uuid7,
    utc_now_iso,
)
from yanyun_optimizer.optimizer import LoadoutSearchRequest, optimize_loadout
from yanyun_optimizer.planner import PlanningState, RiskProfile, generate_single_step_plan
from yanyun_optimizer.rules import load_rule_pack
from yanyun_optimizer.web.schemas import (
    ActiveLoadoutPutRequest,
    AffixInput,
    BackupRestoreRequest,
    BaseSnapshotPutRequest,
    CharacterCreateRequest,
    CharacterPatchRequest,
    ConfirmImportRequest,
    CostQuoteCreateRequest,
    DemoLoadRequest,
    EquipmentInput,
    EquipmentPatchRequest,
    FeedbackSubmitRequest,
    LoadoutUpsertRequest,
    MatchCandidatesRequest,
    PlanRequest,
    ResourceBalancePutRequest,
    SessionBudgetAdjustRequest,
    SessionCloseRequest,
    SessionOpenRequest,
)

DEFAULT_STATIC_DIR = REPO_ROOT / "frontend" / "dist"
DEMO_CHARACTER_TO_PROFILE: dict[str, str] = {
    "demo-char-hengdao-001": "hengdao",
    "demo-char-huiyi-001": "huiyi",
}

_CONFLICT_ERRORS = (
    ProtectedAssetConsumptionError,
    SessionAttributionRequiredError,
    BudgetAttributionRequiredError,
    IdempotencyConflictError,
    EquipmentStateConflictError,
    SessionAlreadyActiveError,
    CrossCharacterOwnershipError,
)


def _to_affix(inp: AffixInput) -> EquipmentAffix:
    return EquipmentAffix(
        position_kind=AffixPositionKind(inp.position_kind),
        slot_index=inp.slot_index,
        stat_id=inp.stat_id,
        value=inp.value,
        unit=inp.unit,
        is_transmuted=inp.is_transmuted,
        is_recommended=inp.is_recommended,
    )


def _to_equipment(character_id: str, inp: EquipmentInput) -> Equipment:
    eq_id = inp.equipment_id or new_uuid7()
    rev_id = new_uuid7()
    preview = (
        PreviewPoolSnapshot(
            library_id=inp.in_game_preview_pool.library_id,
            candidate_stat_ids=tuple(inp.in_game_preview_pool.candidate_stat_ids),
            equipment_revision_id=inp.in_game_preview_pool.equipment_revision_id or rev_id,
            captured_at=inp.in_game_preview_pool.captured_at or utc_now_iso(),
        )
        if inp.in_game_preview_pool is not None
        else None
    )
    return Equipment(
        equipment_id=eq_id,
        character_id=character_id,
        revision_id=rev_id,
        slot_type=SlotType(inp.slot_type),
        weapon_subtype=inp.weapon_subtype,
        rarity=Rarity(inp.rarity),
        name=inp.name,
        craft_score=inp.craft_score,
        origin_tier=inp.origin_tier,
        current_tier=inp.current_tier,
        is_chengyin=inp.is_chengyin,
        initial_set_id=inp.initial_set_id,
        unlocked_set_ids=tuple(inp.unlocked_set_ids),
        affixes=tuple(_to_affix(a) for a in inp.affixes),
        tuned_count=inp.tuned_count,
        is_fully_tuned=inp.is_fully_tuned,
        transmute_status=TransmuteStatus(inp.transmute_status),
        transmute_history_completeness=TransmuteHistoryCompleteness(
            inp.transmute_history_completeness
        ),
        transmuted_slot_index=inp.transmuted_slot_index,
        historical_transmuted_stats=frozenset(inp.historical_transmuted_stats),
        in_game_preview_pool=preview,
        last_transmute_at=inp.last_transmute_at,
        cooldown_evidence=CooldownEvidence(inp.cooldown_evidence),
        is_locked=inp.is_locked,
        is_protected=inp.is_protected,
        graduated_for_paths=tuple(inp.graduated_for_paths),
        reserved_for_paths=tuple(inp.reserved_for_paths),
    )


def _serialize_equipment(
    eq: Equipment,
    referenced_loadout_ids: list[str],
) -> dict[str, Any]:
    elig = evaluate_material_eligibility(eq, referenced_loadout_ids)
    data = asdict(eq)
    data["slot_type"] = eq.slot_type.value
    data["rarity"] = eq.rarity.value
    data["lifecycle_status"] = eq.lifecycle_status.value
    data["transmute_status"] = eq.transmute_status.value
    data["transmute_history_completeness"] = eq.transmute_history_completeness.value
    data["cooldown_evidence"] = eq.cooldown_evidence.value
    data["reset_cooldown_evidence"] = eq.reset_cooldown_evidence.value
    data["historical_transmuted_stats"] = sorted(eq.historical_transmuted_stats)
    data["referenced_loadout_ids"] = sorted(referenced_loadout_ids)
    data["eligible_as_fodder"] = elig.eligible
    data["material_protection_reasons"] = list(elig.blocking_reasons)
    return data


def _serialize_session(sess: Any) -> dict[str, Any]:
    return {
        "session_id": sess.session_id,
        "character_id": sess.character_id,
        "status": sess.status.value,
        "goal_summary": sess.goal_summary,
        "created_at": sess.created_at,
        "closed_at": sess.closed_at,
        "closed_reason": sess.closed_reason,
        "budget_caps": [
            {
                "session_id": c.session_id,
                "resource_code": c.resource_code,
                "tier_scope": c.tier_scope,
                "initial_budget": c.initial_budget,
                "spent_in_session": c.spent_in_session,
                "remaining_budget": c.remaining_budget,
                "overspent_amount": c.overspent_amount,
            }
            for c in sess.budget_caps
        ],
    }


def create_app(
    *,
    db_path: Path,
    rules_dir: Path = DEFAULT_RULES_DIR,
    ocr_provider: OcrProvider | None = None,
    static_dir: Path | None = DEFAULT_STATIC_DIR,
) -> FastAPI:
    """Create the local-only FastAPI web server composing core engines, SQLite, and passive OCR."""
    repo = SqliteCharacterRepository(db_path)
    provider = ocr_provider if ocr_provider is not None else create_ocr_provider()

    app = FastAPI(
        title="Yanyun Optimizer Local API",
        version="0.1.0a1",
        docs_url="/api/docs",
        redoc_url=None,
    )

    @app.exception_handler(DomainError)
    async def _domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        if isinstance(exc, EntityNotFoundError):
            status_code = 404
        elif isinstance(exc, _CONFLICT_ERRORS):
            status_code = 409
        else:
            status_code = 400
        return JSONResponse(
            status_code=status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(ValueError)
    async def _value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "INVALID_REQUEST_VALUE",
                    "message": str(exc),
                    "details": {},
                }
            },
        )

    # ------------------------------------------------------------------
    # Health & Rules Catalog
    # ------------------------------------------------------------------

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        st = provider.status()
        return {
            "status": "ok",
            "version": "0.1.0a1",
            "host_policy": "127.0.0.1_local_only",
            "offline_mode": True,
            "telemetry_enabled": False,
            "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
            "db_path": str(db_path),
            "ocr": {
                "available": st.available,
                "provider_name": st.provider_name,
                "reason": st.reason,
            },
        }

    @app.get("/api/v1/rules/catalog")
    def rules_catalog(server: str = "CN", game_version: str = "2.9.5B") -> dict[str, Any]:
        rp = load_rule_pack(rules_dir, server=server, game_version=game_version)
        return {
            "server": rp.server,
            "game_version": rp.game_version,
            "tier": rp.tier,
            "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
            "real_capture_accepted_paths": sorted(rp.real_capture_accepted_paths),
            "martial_paths": [
                {
                    "path_id": p.id,
                    "name": p.name_zh,
                    "element": p.attribute_family,
                    "archetype": p.mvp_vertical_slice_role,
                    "validation_status": p.numeric_validation_status,
                    "main_martial_art_id": p.main_martial_art_id,
                    "sub_martial_art_id": p.sub_martial_art_id,
                    "transmute_tendency": p.attribute_family,
                }
                for p in sorted(rp.official_paths.values(), key=lambda x: x.id)
            ],
            "martial_arts": [
                {
                    "martial_art_id": m.id,
                    "name": m.name_zh,
                    "weapon_type": m.weapon_subtype,
                    "element": m.attribute_family,
                }
                for m in sorted(rp.martial_arts.values(), key=lambda x: x.id)
            ],
            "pending_params": {
                k: {
                    "param_key": v.param_key,
                    "rule_id": ",".join(v.rule_ids),
                    "status": v.validation_status,
                    "is_verified": rp.is_param_verified(k),
                }
                for k, v in sorted(rp.pending_params.items())
            },
            "slot_types": [s.value for s in SlotType],
            "loadout_slot_keys": [k.value for k in LoadoutSlotKey],
            "rarities": [r.value for r in Rarity],
        }

    # ------------------------------------------------------------------
    # Characters & Synthetic Demo Loader
    # ------------------------------------------------------------------

    @app.get("/api/v1/characters")
    def list_characters() -> list[dict[str, Any]]:
        chars = repo.list_characters()
        return [
            {
                **asdict(c),
                "is_synthetic_demo": c.character_id in DEMO_CHARACTER_TO_PROFILE,
                "synthetic_demo_profile": DEMO_CHARACTER_TO_PROFILE.get(c.character_id),
                "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
            }
            for c in chars
        ]

    @app.post("/api/v1/characters", status_code=201)
    def create_character(req: CharacterCreateRequest) -> dict[str, Any]:
        cid = req.character_id or new_uuid7()
        if repo.get_character(cid) is not None:
            raise DomainError(
                code="CHARACTER_ALREADY_EXISTS",
                message=f"Character '{cid}' already exists.",
            )
        created = repo.save_character(
            Character(
                character_id=cid,
                name=req.name.strip(),
                server=req.server,
                game_version=req.game_version,
                rule_tier=req.rule_tier,
                season_phase=req.season_phase,
            )
        )
        return {
            **asdict(created),
            "is_synthetic_demo": False,
            "synthetic_demo_profile": None,
            "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
        }

    @app.post("/api/v1/demos/{example_name}/load")
    def load_synthetic_demo(
        example_name: str,
        req: DemoLoadRequest | None = None,
    ) -> dict[str, Any]:
        if example_name not in SYNTHETIC_EXAMPLES:
            raise EntityNotFoundError(
                code="DEMO_EXAMPLE_NOT_FOUND",
                message=f"Unknown synthetic demo '{example_name}'.",
            )
        ex_path = SYNTHETIC_EXAMPLES[example_name]
        doc: dict[str, Any] = json.loads(ex_path.read_text(encoding="utf-8"))
        char_id = str(doc["character"]["character_id"])
        do_reset = bool(req.reset) if req is not None else False
        existing = repo.get_character(char_id)
        if existing is not None and not do_reset:
            return {
                "character_id": existing.character_id,
                "character_name": existing.name,
                "already_existed": True,
                "synthetic": True,
                "synthetic_demo_profile": example_name,
                "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
            }
        if existing is not None and do_reset:
            repo.delete_character_cascade(char_id)
        info = init_workspace_from_json(ex_path, db_path)
        return {
            **info,
            "already_existed": False,
            "synthetic": True,
            "synthetic_demo_profile": example_name,
            "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
        }

    @app.get("/api/v1/characters/{character_id}")
    def get_character_workspace(character_id: str) -> dict[str, Any]:
        char = repo.get_character(character_id)
        if char is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        equipments = repo.list_equipments(character_id)
        loadouts = repo.list_loadouts(character_id)
        refs_by_eq: dict[str, list[str]] = {}
        for ld in loadouts:
            for slot in ld.slots:
                refs_by_eq.setdefault(slot.equipment_id, []).append(ld.loadout_id)

        active_sess = repo.get_active_session(character_id)
        sessions = repo.list_sessions(character_id)
        plans = repo.list_decision_plans(character_id)
        snap = repo.get_latest_base_stat_snapshot(character_id)
        quotes = repo.list_cost_quotes(character_id)
        balances = repo.list_resource_balances(character_id)
        import_records = repo.list_import_records(character_id)

        return {
            "character": {
                **asdict(char),
                "is_synthetic_demo": char.character_id in DEMO_CHARACTER_TO_PROFILE,
                "synthetic_demo_profile": DEMO_CHARACTER_TO_PROFILE.get(char.character_id),
                "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
            },
            "equipments": [
                _serialize_equipment(eq, refs_by_eq.get(eq.equipment_id, [])) for eq in equipments
            ],
            "loadouts": [
                {
                    **asdict(ld),
                    "scene": ld.scene.value,
                    "pinned_slots": [k.value for k in ld.pinned_slots],
                    "slots": [
                        {
                            "loadout_id": s.loadout_id,
                            "slot_key": s.slot_key.value,
                            "equipment_id": s.equipment_id,
                            "selected_set_id": s.selected_set_id,
                        }
                        for s in ld.slots
                    ],
                }
                for ld in loadouts
            ],
            "base_snapshot": (
                {**asdict(snap), "mode": snap.mode.value} if snap is not None else None
            ),
            "resource_balances": [asdict(b) for b in balances],
            "active_session": _serialize_session(active_sess) if active_sess is not None else None,
            "sessions": [_serialize_session(s) for s in sessions],
            "cost_quotes": [
                {
                    **asdict(q),
                    "source": q.source.value,
                    "rarity": q.rarity.value,
                    "slot_type": q.slot_type.value,
                    "operation_type": q.operation_type.value,
                }
                for q in quotes
            ],
            "plans": [
                {
                    **asdict(p),
                    "status": p.status.value,
                    "effective_status": p.effective_status(char.state_version).value,
                }
                for p in reversed(plans)
            ],
            "import_records": [asdict(ev) for ev in import_records[:20]],
        }

    @app.patch("/api/v1/characters/{character_id}")
    def patch_character(character_id: str, req: CharacterPatchRequest) -> dict[str, Any]:
        existing = repo.get_character(character_id)
        if existing is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        updated = repo.save_character(
            replace(
                existing,
                name=req.name.strip() if req.name is not None else existing.name,
                server=req.server if req.server is not None else existing.server,
                game_version=(
                    req.game_version if req.game_version is not None else existing.game_version
                ),
                rule_tier=req.rule_tier if req.rule_tier is not None else existing.rule_tier,
                season_phase=(
                    req.season_phase if req.season_phase is not None else existing.season_phase
                ),
            )
        )
        if req.active_loadout_id is not None:
            updated = repo.set_active_loadout(character_id, req.active_loadout_id)
        return asdict(updated)

    @app.put("/api/v1/characters/{character_id}/base-snapshot")
    def put_base_snapshot(character_id: str, req: BaseSnapshotPutRequest) -> dict[str, Any]:
        if repo.get_character(character_id) is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        snap = repo.save_base_stat_snapshot(
            BaseStatSnapshot(
                snapshot_id=new_uuid7(),
                character_id=character_id,
                mode=BaselineMode(req.mode),
                bound_loadout_id=req.bound_loadout_id,
                observed_panel=dict(req.observed_panel),
                derived_base_panel=dict(req.derived_base_panel),
            )
        )
        return {**asdict(snap), "mode": snap.mode.value}

    # ------------------------------------------------------------------
    # Passive Screenshot OCR & Soft-Fingerprint Import Disambiguation
    # ------------------------------------------------------------------

    @app.post("/api/v1/ocr/parse-equipment")
    async def ocr_parse_equipment(
        file: Annotated[UploadFile, File()],
        character_id: Annotated[str | None, Form()] = None,
    ) -> dict[str, Any]:
        image_bytes = await file.read()
        draft = parse_equipment_screenshot(
            image_bytes,
            filename=file.filename,
            provider=provider,
        )
        candidates_out: list[dict[str, Any]] = []
        if character_id and repo.get_character(character_id) is not None and draft.affixes:
            draft_eq = Equipment(
                equipment_id=draft.draft_id,
                character_id=character_id,
                slot_type=SlotType(draft.slot_type),
                weapon_subtype=draft.weapon_subtype,
                rarity=Rarity(draft.rarity),
                name=draft.name,
                origin_tier=draft.origin_tier,
                current_tier=draft.current_tier,
                is_chengyin=draft.is_chengyin,
                initial_set_id=draft.initial_set_id,
                unlocked_set_ids=draft.unlocked_set_ids,
                affixes=tuple(
                    EquipmentAffix(
                        position_kind=AffixPositionKind(a.position_kind),
                        slot_index=a.slot_index,
                        stat_id=a.stat_id,
                        value=a.value,
                        unit=a.unit,
                        is_transmuted=a.is_transmuted,
                    )
                    for a in draft.affixes
                ),
                tuned_count=draft.tuned_count,
                is_fully_tuned=draft.is_fully_tuned,
            )
            matches = match_equipment_candidates(draft_eq, repo.list_equipments(character_id))
            candidates_out = [
                {
                    "equipment_id": m.equipment_id,
                    "equipment_name": m.equipment_name,
                    "revision_id": m.revision_id,
                    "match_kind": m.match_kind.value,
                    "similarity_score": m.similarity_score,
                    "reasons": list(m.reasons),
                }
                for m in matches
            ]

        return {
            "draft": asdict(draft),
            "candidates": candidates_out,
        }

    @app.post("/api/v1/characters/{character_id}/equipments/match-candidates")
    def match_candidates(character_id: str, req: MatchCandidatesRequest) -> dict[str, Any]:
        if repo.get_character(character_id) is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        draft_eq = _to_equipment(character_id, req.draft)
        matches = match_equipment_candidates(draft_eq, repo.list_equipments(character_id))
        return {
            "candidates": [
                {
                    "equipment_id": m.equipment_id,
                    "equipment_name": m.equipment_name,
                    "revision_id": m.revision_id,
                    "match_kind": m.match_kind.value,
                    "similarity_score": m.similarity_score,
                    "reasons": list(m.reasons),
                }
                for m in matches
            ]
        }

    @app.post("/api/v1/characters/{character_id}/equipments/confirm-import")
    def confirm_import(character_id: str, req: ConfirmImportRequest) -> dict[str, Any]:
        action = ImportResolutionAction(req.resolution_action)
        eq_obj = _to_equipment(character_id, req.equipment) if req.equipment is not None else None
        return repo.confirm_equipment_import(
            character_id=character_id,
            resolution_action=action,
            equipment=eq_obj,
            target_equipment_id=req.target_equipment_id,
            raw_ocr_draft=req.raw_ocr_draft,
            notes=req.notes,
        )

    # ------------------------------------------------------------------
    # Equipments CRUD
    # ------------------------------------------------------------------

    @app.get("/api/v1/characters/{character_id}/equipments")
    def list_equipments(character_id: str) -> list[dict[str, Any]]:
        if repo.get_character(character_id) is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        loadouts = repo.list_loadouts(character_id)
        refs_by_eq: dict[str, list[str]] = {}
        for ld in loadouts:
            for slot in ld.slots:
                refs_by_eq.setdefault(slot.equipment_id, []).append(ld.loadout_id)
        return [
            _serialize_equipment(eq, refs_by_eq.get(eq.equipment_id, []))
            for eq in repo.list_equipments(character_id)
        ]

    @app.post("/api/v1/characters/{character_id}/equipments", status_code=201)
    def create_equipment(character_id: str, req: EquipmentInput) -> dict[str, Any]:
        if repo.get_character(character_id) is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        saved = repo.save_equipment(_to_equipment(character_id, req))
        return _serialize_equipment(saved, [])

    @app.patch("/api/v1/characters/{character_id}/equipments/{equipment_id}")
    def patch_equipment(
        character_id: str,
        equipment_id: str,
        req: EquipmentPatchRequest,
    ) -> dict[str, Any]:
        existing = repo.get_equipment(equipment_id)
        if existing is None or existing.character_id != character_id:
            raise EntityNotFoundError(
                code="EQUIPMENT_NOT_FOUND",
                message=f"Equipment '{equipment_id}' not found for character '{character_id}'.",
            )
        preview = existing.in_game_preview_pool
        if req.in_game_preview_pool is not None:
            preview = PreviewPoolSnapshot(
                library_id=req.in_game_preview_pool.library_id,
                candidate_stat_ids=tuple(req.in_game_preview_pool.candidate_stat_ids),
                equipment_revision_id=(
                    req.in_game_preview_pool.equipment_revision_id or existing.revision_id
                ),
                captured_at=req.in_game_preview_pool.captured_at or utc_now_iso(),
            )
        updated = replace(
            existing,
            name=req.name if req.name is not None else existing.name,
            origin_tier=req.origin_tier if req.origin_tier is not None else existing.origin_tier,
            current_tier=(
                req.current_tier if req.current_tier is not None else existing.current_tier
            ),
            is_chengyin=req.is_chengyin if req.is_chengyin is not None else existing.is_chengyin,
            initial_set_id=(
                req.initial_set_id if req.initial_set_id is not None else existing.initial_set_id
            ),
            unlocked_set_ids=(
                tuple(req.unlocked_set_ids)
                if req.unlocked_set_ids is not None
                else existing.unlocked_set_ids
            ),
            affixes=(
                tuple(_to_affix(a) for a in req.affixes)
                if req.affixes is not None
                else existing.affixes
            ),
            tuned_count=req.tuned_count if req.tuned_count is not None else existing.tuned_count,
            is_fully_tuned=(
                req.is_fully_tuned if req.is_fully_tuned is not None else existing.is_fully_tuned
            ),
            transmute_status=(
                TransmuteStatus(req.transmute_status)
                if req.transmute_status is not None
                else existing.transmute_status
            ),
            transmute_history_completeness=(
                TransmuteHistoryCompleteness(req.transmute_history_completeness)
                if req.transmute_history_completeness is not None
                else existing.transmute_history_completeness
            ),
            transmuted_slot_index=(
                req.transmuted_slot_index
                if req.transmuted_slot_index is not None
                else existing.transmuted_slot_index
            ),
            historical_transmuted_stats=(
                frozenset(req.historical_transmuted_stats)
                if req.historical_transmuted_stats is not None
                else existing.historical_transmuted_stats
            ),
            in_game_preview_pool=preview,
            last_transmute_at=(
                req.last_transmute_at
                if req.last_transmute_at is not None
                else existing.last_transmute_at
            ),
            cooldown_evidence=(
                CooldownEvidence(req.cooldown_evidence)
                if req.cooldown_evidence is not None
                else existing.cooldown_evidence
            ),
            is_locked=req.is_locked if req.is_locked is not None else existing.is_locked,
            is_protected=(
                req.is_protected if req.is_protected is not None else existing.is_protected
            ),
            graduated_for_paths=(
                tuple(req.graduated_for_paths)
                if req.graduated_for_paths is not None
                else existing.graduated_for_paths
            ),
            reserved_for_paths=(
                tuple(req.reserved_for_paths)
                if req.reserved_for_paths is not None
                else existing.reserved_for_paths
            ),
        )
        saved = repo.save_equipment(updated)
        refs = [
            ld.loadout_id
            for ld in repo.list_loadouts(character_id)
            if any(s.equipment_id == saved.equipment_id for s in ld.slots)
        ]
        return _serialize_equipment(saved, refs)

    # ------------------------------------------------------------------
    # Loadouts, Resources, Sessions & Quotes
    # ------------------------------------------------------------------

    @app.post("/api/v1/characters/{character_id}/loadouts")
    def upsert_loadout(character_id: str, req: LoadoutUpsertRequest) -> dict[str, Any]:
        if repo.get_character(character_id) is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        ld_id = req.loadout_id or new_uuid7()
        ld = Loadout(
            loadout_id=ld_id,
            character_id=character_id,
            name=req.name,
            path_id=req.path_id,
            sub_build_id=req.sub_build_id,
            martial_art_main_id=req.martial_art_main_id,
            martial_art_sub_id=req.martial_art_sub_id,
            scene=SceneType(req.scene),
            role_priority=req.role_priority,
            priority_weight=req.priority_weight,
            pinned_slots=tuple(LoadoutSlotKey(k) for k in req.pinned_slots),
            slots=tuple(
                LoadoutSlot(
                    loadout_id=ld_id,
                    slot_key=LoadoutSlotKey(s.slot_key),
                    equipment_id=s.equipment_id,
                    selected_set_id=s.selected_set_id,
                )
                for s in req.slots
            ),
        )
        saved = repo.save_loadout(ld)
        if req.set_active:
            repo.set_active_loadout(character_id, saved.loadout_id)
        return {**asdict(saved), "scene": saved.scene.value}

    @app.put("/api/v1/characters/{character_id}/active-loadout")
    def set_active_loadout(character_id: str, req: ActiveLoadoutPutRequest) -> dict[str, Any]:
        updated = repo.set_active_loadout(character_id, req.loadout_id)
        return asdict(updated)

    @app.put("/api/v1/characters/{character_id}/resources")
    def put_resource_balance(character_id: str, req: ResourceBalancePutRequest) -> dict[str, Any]:
        if repo.get_character(character_id) is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        saved = repo.set_resource_balance(
            ResourceBalance(
                character_id=character_id,
                resource_code=req.resource_code,
                tier_scope=req.tier_scope,
                quantity=req.quantity,
                safety_floor=req.safety_floor,
            )
        )
        return asdict(saved)

    @app.post("/api/v1/characters/{character_id}/sessions")
    def open_session(character_id: str, req: SessionOpenRequest) -> dict[str, Any]:
        if repo.get_character(character_id) is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        sess = repo.open_session(
            character_id=character_id,
            initial_caps=[
                (c.resource_code, c.tier_scope, c.initial_budget) for c in req.budget_caps
            ],
            goal_summary=req.goal_summary,
            session_id=req.session_id,
            close_existing_reason=req.close_existing_reason,
        )
        return _serialize_session(sess)

    @app.patch("/api/v1/characters/{character_id}/sessions/{session_id}/budget")
    def adjust_session_budget(
        character_id: str,
        session_id: str,
        req: SessionBudgetAdjustRequest,
    ) -> dict[str, Any]:
        existing = repo.get_session(session_id)
        if existing is None or existing.character_id != character_id:
            raise EntityNotFoundError(
                code="SESSION_NOT_FOUND",
                message=f"Session '{session_id}' not found for character '{character_id}'.",
            )
        sess = repo.adjust_session_budget(
            session_id,
            resource_code=req.resource_code,
            tier_scope=req.tier_scope,
            new_initial_budget=req.new_initial_budget,
            reason=req.reason,
        )
        return _serialize_session(sess)

    @app.post("/api/v1/characters/{character_id}/sessions/{session_id}/close")
    def close_session(
        character_id: str,
        session_id: str,
        req: SessionCloseRequest,
    ) -> dict[str, Any]:
        existing = repo.get_session(session_id)
        if existing is None or existing.character_id != character_id:
            raise EntityNotFoundError(
                code="SESSION_NOT_FOUND",
                message=f"Session '{session_id}' not found for character '{character_id}'.",
            )
        sess = repo.close_session(session_id, reason=req.reason)
        return _serialize_session(sess)

    @app.post("/api/v1/characters/{character_id}/cost-quotes")
    def create_cost_quote(character_id: str, req: CostQuoteCreateRequest) -> dict[str, Any]:
        char = repo.get_character(character_id)
        if char is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        eq = repo.get_equipment(req.equipment_id)
        if eq is None or eq.character_id != character_id:
            raise EntityNotFoundError(
                code="EQUIPMENT_NOT_FOUND",
                message=f"Equipment '{req.equipment_id}' not found.",
            )
        quote = repo.save_cost_quote(
            ActionCostQuote(
                quote_id=req.quote_id or new_uuid7(),
                character_id=character_id,
                source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
                equipment_id=eq.equipment_id,
                applicable_equipment_revision_id=eq.revision_id,
                server=char.server,
                game_version=char.game_version,
                current_tier=eq.current_tier,
                rarity=eq.rarity,
                slot_type=eq.slot_type,
                target_slot_index=req.target_slot_index,
                operation_type=FeedbackActionType(req.operation_type),
                costs=dict(req.costs),
            )
        )
        return {
            **asdict(quote),
            "source": quote.source.value,
            "rarity": quote.rarity.value,
            "slot_type": quote.slot_type.value,
            "operation_type": quote.operation_type.value,
        }

    # ------------------------------------------------------------------
    # Loadout Optimization, Single-Step Plan & Atomic Idempotent Feedback
    # ------------------------------------------------------------------

    @app.post("/api/v1/characters/{character_id}/optimize/loadout")
    def optimize_character_loadout(
        character_id: str,
        req: PlanRequest | None = None,
    ) -> dict[str, Any]:
        char = repo.get_character(character_id)
        if char is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        loadouts = repo.list_loadouts(character_id)
        if not loadouts:
            raise DomainError(
                code="NO_LOADOUT_AVAILABLE",
                message="Create at least one loadout before optimizing.",
            )
        base_ld = next(
            (ld for ld in loadouts if ld.loadout_id == char.active_loadout_id), loadouts[0]
        )
        rp = load_rule_pack(rules_dir, server=char.server, game_version=char.game_version)
        combat_params = CombatParameters()
        if req and req.synthetic_demo_profile in SYNTHETIC_EXAMPLES:
            demo_doc: dict[str, Any] = json.loads(
                SYNTHETIC_EXAMPLES[req.synthetic_demo_profile].read_text(encoding="utf-8")
            )
            combat_params = _parse_combat_params(demo_doc.get("combat_params"))

        res = optimize_loadout(
            LoadoutSearchRequest(
                base_loadout=base_ld,
                equipments=repo.list_equipments(character_id),
                rule_pack=rp,
                base_snapshot=repo.get_latest_base_stat_snapshot(character_id),
                bound_loadout=base_ld,
                combat_params=combat_params,
            )
        )
        return {
            "optimality_guarantee": res.optimality_guarantee.value,
            "evaluated_combinations": res.evaluated_combinations,
            "set_shape_left": res.set_shape_left,
            "set_shape_right": res.set_shape_right,
            "score": res.evaluation.score,
            "best_loadout_slots": [
                {
                    "slot_key": s.slot_key.value,
                    "equipment_id": s.equipment_id,
                    "selected_set_id": s.selected_set_id,
                }
                for s in res.best_loadout.slots
            ],
        }

    @app.post("/api/v1/characters/{character_id}/plan")
    def run_plan(character_id: str, req: PlanRequest) -> dict[str, Any]:
        char = repo.get_character(character_id)
        if char is None:
            raise EntityNotFoundError(
                code="CHARACTER_NOT_FOUND",
                message=f"Character '{character_id}' not found.",
            )
        rp = load_rule_pack(rules_dir, server=char.server, game_version=char.game_version)

        allow_synthetic = False
        combat_params = CombatParameters()
        tune_pools: dict[str, tuple[str, ...]] = {}
        ref_rolls: dict[str, float] = {}
        cand_ids: tuple[str, ...] | None = (
            tuple(req.candidate_equipment_ids)
            if req.candidate_equipment_ids is not None
            else None
        )
        transmute_lib: str | None = None
        hold_thresh: float | None = None

        if req.synthetic_demo_profile is not None:
            if req.synthetic_demo_profile not in SYNTHETIC_EXAMPLES:
                raise DomainError(
                    code="UNKNOWN_SYNTHETIC_DEMO_PROFILE",
                    message=f"Unknown synthetic_demo_profile '{req.synthetic_demo_profile}'.",
                )
            demo_doc: dict[str, Any] = json.loads(
                SYNTHETIC_EXAMPLES[req.synthetic_demo_profile].read_text(encoding="utf-8")
            )
            combat_params = _parse_combat_params(demo_doc.get("combat_params"))
            if demo_doc.get("synthetic") is True and combat_params.is_synthetic is True:
                allow_synthetic = True
            tune_pools = {
                str(k): tuple(str(s) for s in v)
                for k, v in demo_doc.get("candidate_tune_pools", {}).items()
            }
            ref_rolls = {
                str(k): float(v) for k, v in demo_doc.get("reference_roll_values", {}).items()
            }
            if cand_ids is None and demo_doc.get("candidate_equipment_ids") is not None:
                cand_ids = tuple(str(x) for x in demo_doc["candidate_equipment_ids"])
            transmute_lib = demo_doc.get("transmute_library_id")
            if demo_doc.get("hold_roi_threshold") is not None:
                hold_thresh = float(demo_doc["hold_roi_threshold"])

        fodder_allowed = (
            {
                str(k): tuple(int(t) for t in v)
                for k, v in req.fodder_allowed_tiers_by_target_tier.items()
            }
            if req.fodder_allowed_tiers_by_target_tier is not None
            else None
        )

        state = PlanningState(
            character=char,
            equipments=repo.list_equipments(character_id),
            loadouts=repo.list_loadouts(character_id),
            rule_pack=rp,
            combat_params=combat_params,
            target_loadout_ids=tuple(req.target_loadout_ids),
            base_snapshot=repo.get_latest_base_stat_snapshot(character_id),
            resource_balances=repo.list_resource_balances(character_id),
            active_session=repo.get_active_session(character_id),
            cost_quotes=repo.list_cost_quotes(character_id),
            risk_profile=RiskProfile(req.risk_profile.upper()),
            now_iso=req.now_iso or utc_now_iso(),
            candidate_equipment_ids=cand_ids,
            candidate_tune_pools=tune_pools,
            reference_roll_values=ref_rolls,
            transmute_library_id=transmute_lib,
            horizon_days=req.horizon_days,
            hold_roi_threshold=hold_thresh,
            allow_synthetic_demo=allow_synthetic,
            fodder_allowed_tiers_by_target_tier=fodder_allowed,
        )
        out = generate_single_step_plan(state)

        plan_rec: DecisionPlanRecord | None = None
        if req.persist_plan:
            plan_rec = repo.save_decision_plan(
                DecisionPlanRecord(
                    plan_id=new_uuid7(),
                    character_id=char.character_id,
                    session_id=out.session_id,
                    loadout_id=char.active_loadout_id,
                    state_version=char.state_version,
                    summary=" | ".join(out.summary_lines[:2]),
                )
            )

        return {
            "plan_id": plan_rec.plan_id if plan_rec else None,
            "character_id": out.character_id,
            "state_version": out.state_version,
            "session_id": out.session_id,
            "evaluated_at": out.evaluated_at,
            "recommendation_kind": out.recommendation_kind.value,
            "baseline_weighted_score": out.baseline_weighted_score,
            "primary_action": asdict(out.primary_action) if out.primary_action else None,
            "ranked_actions": [asdict(a) for a in out.ranked_actions],
            "blocked_actions": [asdict(b) for b in out.blocked_actions],
            "free_swap_read_only": True,
            "free_swap_delta": out.free_swap_delta,
            "free_swap_optimality_guarantee": (
                out.free_loadout_optimization.optimality_guarantee.value
                if out.free_loadout_optimization is not None
                else None
            ),
            "free_swap_changes": [asdict(c) for c in out.free_swap_changes],
            "eligible_material_ids": list(out.eligible_material_ids),
            "remaining_effective_budgets": out.remaining_effective_budgets,
            "resource_budget_breakdown": out.resource_budget_breakdown,
            "hold_comparison": out.hold_comparison,
            "stop_loss_verdicts": [asdict(v) for v in out.stop_loss_verdicts],
            "pending_verification_reasons": list(out.pending_verification_reasons),
            "summary_lines": list(out.summary_lines),
            "is_synthetic_model": out.is_synthetic_model,
            "real_sample_status": "PENDING_REAL_DATA_CAPTURE",
        }

    @app.post("/api/v1/characters/{character_id}/feedback")
    def submit_feedback(character_id: str, req: FeedbackSubmitRequest) -> dict[str, Any]:
        mut: EquipmentMutation | None = None
        if req.target_equipment_mutation is not None:
            m = req.target_equipment_mutation
            mut = EquipmentMutation(
                equipment_id=m.equipment_id,
                expected_equipment_revision_id=m.expected_equipment_revision_id,
                new_affixes=(
                    tuple(_to_affix(a) for a in m.new_affixes)
                    if m.new_affixes is not None
                    else None
                ),
                append_affixes=tuple(_to_affix(a) for a in m.append_affixes),
                tuned_count=m.tuned_count,
                is_fully_tuned=m.is_fully_tuned,
                current_tier=m.current_tier,
                is_chengyin=m.is_chengyin,
                add_unlocked_set_ids=tuple(m.add_unlocked_set_ids),
                transmute_status=(
                    TransmuteStatus(m.transmute_status) if m.transmute_status is not None else None
                ),
                transmute_history_completeness=(
                    TransmuteHistoryCompleteness(m.transmute_history_completeness)
                    if m.transmute_history_completeness is not None
                    else None
                ),
                transmuted_slot_index=m.transmuted_slot_index,
                last_transmute_at=m.last_transmute_at,
                cooldown_evidence=(
                    CooldownEvidence(m.cooldown_evidence)
                    if m.cooldown_evidence is not None
                    else None
                ),
            )

        consumed = tuple(
            ConsumedEquipmentRecord(
                equipment_id=c.equipment_id,
                target_lifecycle=LifecycleStatus(c.target_lifecycle),
                force_record_protected_consumption=c.force_record_protected_consumption,
                budget_tier_scope=c.budget_tier_scope,
            )
            for c in req.consumed_equipments
        )
        spends = tuple(
            ResourceSpendItem(
                resource_code=s.resource_code,
                tier_scope=s.tier_scope,
                amount=s.amount,
                budget_tier_scope=s.budget_tier_scope,
            )
            for s in req.resource_spends
        )

        receipt = repo.submit_action_feedback(
            ActionFeedbackRequest(
                idempotency_key=req.idempotency_key,
                character_id=character_id,
                action_type=FeedbackActionType(req.action_type),
                attribution_mode=SessionAttributionMode(req.attribution_mode),
                target_session_id=req.target_session_id,
                plan_id=req.plan_id,
                target_equipment_mutation=mut,
                consumed_equipments=consumed,
                resource_spends=spends,
                notes=req.notes,
                occurred_at=req.occurred_at or utc_now_iso(),
            )
        )
        return {**asdict(receipt), "attribution_mode": receipt.attribution_mode.value}

    # ------------------------------------------------------------------
    # Local Backup Export & Confirmed Restore (AC-010)
    # ------------------------------------------------------------------

    @app.get("/api/v1/backup/export")
    def backup_export() -> dict[str, Any]:
        return export_logical_json(db_path)

    @app.post("/api/v1/backup/restore")
    def backup_restore(req: BackupRestoreRequest) -> dict[str, Any]:
        res = restore_logical_json(
            db_path,
            req.backup,
            acknowledge_local_only=req.acknowledge_local_only,
        )
        return {
            "restored_table_counts": res.restored_table_counts,
            "pre_restore_snapshot_path": (
                str(res.pre_restore_snapshot_path)
                if res.pre_restore_snapshot_path is not None
                else None
            ),
            "warning": res.warning,
        }

    # ------------------------------------------------------------------
    # Offline Single-Process Static React Frontend Hosting
    # ------------------------------------------------------------------

    if static_dir is not None and (static_dir / "index.html").is_file():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        index_file = static_dir / "index.html"

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(index_file)

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa_fallback(full_path: str) -> Any:
            if full_path.startswith("api/"):
                return JSONResponse(
                    status_code=404,
                    content={"error": {"code": "NOT_FOUND", "message": f"/{full_path} not found."}},
                )
            candidate = (static_dir / full_path).resolve()
            if (
                candidate.is_file()
                and static_dir.resolve() in candidate.parents
            ):
                return FileResponse(candidate)
            return FileResponse(index_file)

    return app

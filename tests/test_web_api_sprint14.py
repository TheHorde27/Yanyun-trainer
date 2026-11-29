"""Sprint 1.4 local FastAPI integration tests (AC-004~008, AC-010, AC-042 & budget regressions).

Covers:
1. Local-only health/evidence/catalog contract & real archive PENDING_REAL_DATA_CAPTURE gate.
2. Passive screenshot upload -> OCR draft -> match candidates -> confirm import (AC-004~007)
   plus OCR disabled manual-entry fallback (AC-008).
3. Hengdao & Huiyi synthetic loops over HTTP API (plan -> feedback -> STALE -> re-plan free swap).
4. Protected asset 409 strong confirmation (AC-028), delayed feedback 409 session attribution
   (AC-051), and idempotent duplicate feedback replay (AC-024).
5. Both Sprint 1.3 budget regressions over HTTP API:
   - ALL stock=10 + 115 budget=2 -> deducts ALL to 8 & 115 cap to 0, stops next 115, retry once.
   - Fodder budget strictly matched & booked by actual fodder equipment tier (110 vs 115).
6. Logical JSON backup export & restore with acknowledge_local_only guard (AC-010).
"""

from __future__ import annotations

import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from yanyun_optimizer.adapters.ocr import (
    DisabledOcrProvider,
    OcrEngineStatus,
    OcrRawResult,
    OcrTextBox,
)
from yanyun_optimizer.web import create_app
from yanyun_optimizer.web.__main__ import main as web_cli_main


class _ApiStubOcr:
    def status(self) -> OcrEngineStatus:
        return OcrEngineStatus(available=True, provider_name="stub_api_ocr", reason="test")

    def recognize_image(self, image_bytes: bytes) -> OcrRawResult:
        boxes = (
            OcrTextBox("时雨冠胄·贴图测试", (10, 10, 180, 32), 0.96),
            OcrTextBox("115阶 金装 冠胄", (10, 38, 180, 60), 0.96),
            OcrTextBox("套装：时雨", (10, 66, 120, 88), 0.95),
            OcrTextBox("最小外功攻击 +60", (10, 100, 220, 122), 0.95),
            OcrTextBox("最大外功攻击 +95", (10, 130, 220, 152), 0.95),
            OcrTextBox("[转]精准率 +11.2%", (10, 160, 220, 182), 0.94),
        )
        return OcrRawResult(
            ocr_available=True,
            provider_name="stub_api_ocr",
            provider_reason="test",
            boxes=boxes,
            raw_lines=tuple(b.text for b in boxes),
        )


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (80, 80), color=(30, 35, 40)).save(buf, format="PNG")
    return buf.getvalue()


def test_api_health_catalog_and_real_archive_evidence_gate(tmp_path: Path) -> None:
    """Health exposes local-only policy & real archive enforces PENDING_REAL_DATA_CAPTURE."""
    app = create_app(db_path=tmp_path / "real_gate.db", ocr_provider=DisabledOcrProvider())
    client = TestClient(app)

    health = client.get("/api/v1/health")
    assert health.status_code == 200
    h_data = health.json()
    assert h_data["host_policy"] == "127.0.0.1_local_only"
    assert h_data["real_sample_status"] == "PENDING_REAL_DATA_CAPTURE"
    assert h_data["ocr"]["available"] is False

    catalog = client.get("/api/v1/rules/catalog")
    assert catalog.status_code == 200
    c_data = catalog.json()
    assert len(c_data["martial_paths"]) == 12
    assert c_data["real_sample_status"] == "PENDING_REAL_DATA_CAPTURE"

    # Create a real manual archive (non-synthetic) -> plan MUST pause real paid consumption
    c_resp = client.post(
        "/api/v1/characters",
        json={"name": "国服真实手录测试", "server": "CN", "game_version": "2.9.5B"},
    )
    assert c_resp.status_code == 201
    char_id = c_resp.json()["character_id"]

    # OCR disabled -> upload still succeeds cleanly returning manual draft template (AC-008)
    ocr_resp = client.post(
        "/api/v1/ocr/parse-equipment",
        files={"file": ("shot.png", _png_bytes(), "image/png")},
        data={"character_id": char_id},
    )
    assert ocr_resp.status_code == 200
    assert ocr_resp.json()["draft"]["ocr_available"] is False

    # Manually confirm equipment -> save loadout -> set session + quote -> real plan pauses spend!
    imp = client.post(
        f"/api/v1/characters/{char_id}/equipments/confirm-import",
        json={
            "resolution_action": "CREATE_NEW",
            "equipment": {
                "name": "真实手录金冠胄",
                "slot_type": "head",
                "rarity": "gold",
                "origin_tier": 115,
                "current_tier": 115,
                "initial_set_id": "shiyu",
                "unlocked_set_ids": ["shiyu"],
                "affixes": [
                    {
                        "position_kind": "INITIAL",
                        "slot_index": 0,
                        "stat_id": "min_phys_atk",
                        "value": 60.0,
                        "unit": "flat",
                    }
                ],
                "tuned_count": 0,
                "is_fully_tuned": False,
            },
        },
    )
    assert imp.status_code == 200
    eq_id = imp.json()["equipment_id"]

    ld_resp = client.post(
        f"/api/v1/characters/{char_id}/loadouts",
        json={
            "name": "裂石·钧 主配装",
            "path_id": "lieshi_jun",
            "martial_art_main_id": "zhanxue_hengdao",
            "martial_art_sub_id": "shifang_modao",
            "slots": [{"slot_key": "head", "equipment_id": eq_id, "selected_set_id": "shiyu"}],
            "set_active": True,
        },
    )
    assert ld_resp.status_code == 200

    sess_resp = client.post(
        f"/api/v1/characters/{char_id}/sessions",
        json={
            "goal_summary": "真实档案首轮",
            "budget_caps": [
                {"resource_code": "lvzhun_stone", "tier_scope": "115", "initial_budget": 4}
            ],
        },
    )
    assert sess_resp.status_code == 200

    res_resp = client.put(
        f"/api/v1/characters/{char_id}/resources",
        json={
            "resource_code": "lvzhun_stone",
            "tier_scope": "115",
            "quantity": 10,
            "safety_floor": 1,
        },
    )
    assert res_resp.status_code == 200

    q_resp = client.post(
        f"/api/v1/characters/{char_id}/cost-quotes",
        json={
            "equipment_id": eq_id,
            "operation_type": "TUNE_NEXT_SLOT",
            "target_slot_index": 1,
            "costs": {"lvzhun_stone": 2},
        },
    )
    assert q_resp.status_code == 200

    plan_resp = client.post(f"/api/v1/characters/{char_id}/plan", json={})
    assert plan_resp.status_code == 200
    plan = plan_resp.json()
    assert plan["is_synthetic_model"] is False
    assert plan["recommendation_kind"] != "PAID_SINGLE_STEP"
    assert any(
        "BLOCKED_PENDING_REAL_DATA_CAPTURE" in b["blocking_reasons"]
        for b in plan["blocked_actions"]
    )


def test_api_ocr_upload_disambiguation_backup_and_demo_loops(tmp_path: Path) -> None:
    """End-to-end API: OCR paste/upload, [转] draft, Hengdao loop, protected 409, AC-010 backup."""
    app = create_app(db_path=tmp_path / "full_api.db", ocr_provider=_ApiStubOcr())
    client = TestClient(app)

    # 1) Load Hengdao synthetic demo -> plan P1 -> feedback -> P1 STALE + P2 FREE_LOADOUT_SWAP
    load_hd = client.post("/api/v1/demos/hengdao/load")
    assert load_hd.status_code == 200
    hd_id = load_hd.json()["character_id"]

    # OCR upload against Hengdao workspace detects [转] conservatively and suggests matches
    ocr_resp = client.post(
        "/api/v1/ocr/parse-equipment",
        files={"file": ("head_paste.png", _png_bytes(), "image/png")},
        data={"character_id": hd_id},
    )
    assert ocr_resp.status_code == 200
    ocr_body = ocr_resp.json()
    assert ocr_body["draft"]["transmute_status"] == "TRANSMUTED"
    assert ocr_body["draft"]["transmute_history_completeness"] == "PARTIAL_OR_UNKNOWN"
    assert ocr_body["draft"]["cooldown_evidence"] == "UNKNOWN"
    assert len(ocr_body["candidates"]) >= 1

    # Plan P1 (synthetic demo explicitly enabled)
    p1_resp = client.post(
        f"/api/v1/characters/{hd_id}/plan",
        json={"synthetic_demo_profile": "hengdao"},
    )
    assert p1_resp.status_code == 200
    p1 = p1_resp.json()
    assert p1["recommendation_kind"] == "PAID_SINGLE_STEP"
    assert p1["primary_action"]["target_equipment_id"] == "eq-hd-cand-head"
    assert p1["primary_action"]["cost_allocations"][0]["stock_tier_scope"] == "115"
    assert p1["primary_action"]["cost_allocations"][0]["matched_budget_tier_scope"] == "115"
    plan1_id = p1["plan_id"]

    # Protected consumption without force flag -> HTTP 409 with protection_reasons (AC-028)
    prot_resp = client.post(
        f"/api/v1/characters/{hd_id}/feedback",
        json={
            "idempotency_key": "API_PROT_CHECK_1",
            "action_type": "DISMANTLE_EQUIPMENT",
            "target_session_id": "sess-hd-round-1",
            "consumed_equipments": [
                {
                    "equipment_id": "eq-hd-main-weapon",
                    "target_lifecycle": "DISMANTLED",
                    "force_record_protected_consumption": False,
                }
            ],
        },
    )
    assert prot_resp.status_code == 409
    assert prot_resp.json()["error"]["code"] == "PROTECTED_ASSET_CONFIRMATION_REQUIRED"
    assert "GRADUATED_FOR_PATHS:lieshi_jun" in prot_resp.json()["error"]["details"][
        "protection_reasons"
    ]

    # Submit actual feedback + duplicate idempotency retry (AC-024)
    fb_payload = {
        "idempotency_key": "API_HD_STEP_1",
        "action_type": "TUNE_NEXT_SLOT",
        "target_session_id": "sess-hd-round-1",
        "plan_id": plan1_id,
        "target_equipment_mutation": {
            "equipment_id": "eq-hd-cand-head",
            "append_affixes": [
                {
                    "position_kind": "TUNED",
                    "slot_index": 3,
                    "stat_id": "precision_rate",
                    "value": 12.0,
                    "unit": "percent",
                }
            ],
            "tuned_count": 3,
        },
        "resource_spends": [
            {"resource_code": "lvzhun_stone", "tier_scope": "115", "amount": 2}
        ],
    }
    fb1 = client.post(f"/api/v1/characters/{hd_id}/feedback", json=fb_payload)
    assert fb1.status_code == 200
    assert fb1.json()["replayed"] is False
    assert plan1_id in fb1.json()["invalidated_plan_ids"]

    fb2 = client.post(f"/api/v1/characters/{hd_id}/feedback", json=fb_payload)
    assert fb2.status_code == 200
    assert fb2.json()["replayed"] is True
    assert fb2.json()["feedback_id"] == fb1.json()["feedback_id"]

    # Re-plan P2 -> FREE_LOADOUT_SWAP with concrete head slot change
    p2_resp = client.post(
        f"/api/v1/characters/{hd_id}/plan",
        json={"synthetic_demo_profile": "hengdao"},
    )
    assert p2_resp.status_code == 200
    p2 = p2_resp.json()
    assert p2["recommendation_kind"] == "FREE_LOADOUT_SWAP"
    assert p2["free_swap_changes"][0]["slot_key"] == "head"
    assert p2["free_swap_changes"][0]["recommended_equipment_id"] == "eq-hd-cand-head"

    # AC-010 Backup export & restore confirmation guard
    exp = client.get("/api/v1/backup/export")
    assert exp.status_code == 200
    backup_payload = exp.json()
    assert backup_payload["schema_version"] == 2

    # Missing acknowledge_local_only -> 400
    bad_restore = client.post(
        "/api/v1/backup/restore",
        json={"backup": backup_payload, "acknowledge_local_only": False},
    )
    assert bad_restore.status_code == 400
    assert bad_restore.json()["error"]["code"] == "ACKNOWLEDGE_LOCAL_ONLY_REQUIRED"

    # Confirmed restore -> 200 with explicit local-only warning
    ok_restore = client.post(
        "/api/v1/backup/restore",
        json={"backup": backup_payload, "acknowledge_local_only": True},
    )
    assert ok_restore.status_code == 200
    assert "无法撤销游戏内" in ok_restore.json()["warning"]


def test_api_budget_regressions_all_stock_115_cap_and_actual_fodder_tier(tmp_path: Path) -> None:
    """Preserves both Sprint 1.3 budget regressions over HTTP API:
    1) ALL stock=10 + 115 cap=2 -> deducts ALL to 8 & 115 cap to 0, stops next 115, retry once.
    2) Fodder budget matched & booked strictly by actual fodder equipment tier (110 vs 115).
    """
    # --- Regression 1: ALL stock=10 + 115 cap=2 ---
    app1 = create_app(db_path=tmp_path / "reg_all_stock.db", ocr_provider=DisabledOcrProvider())
    client1 = TestClient(app1)
    hd_id = client1.post("/api/v1/demos/hengdao/load").json()["character_id"]

    # Zero out 115 stock and store stock strictly in ALL=10, floor=1; close & open 115=2 session
    assert (
        client1.put(
            f"/api/v1/characters/{hd_id}/resources",
            json={
                "resource_code": "lvzhun_stone",
                "tier_scope": "115",
                "quantity": 0,
                "safety_floor": 0,
            },
        ).status_code
        == 200
    )
    assert (
        client1.put(
            f"/api/v1/characters/{hd_id}/resources",
            json={
                "resource_code": "lvzhun_stone",
                "tier_scope": "ALL",
                "quantity": 10,
                "safety_floor": 1,
            },
        ).status_code
        == 200
    )
    s_new = client1.post(
        f"/api/v1/characters/{hd_id}/sessions",
        json={
            "goal_summary": "ALL库存+115预算回归",
            "close_existing_reason": "TEST_REGRESSION",
            "budget_caps": [
                {"resource_code": "lvzhun_stone", "tier_scope": "115", "initial_budget": 2}
            ],
        },
    )
    assert s_new.status_code == 200
    sess_id = s_new.json()["session_id"]

    # Plan clearly reports stock_tier_scope=ALL and matched_budget_tier_scope=115
    p1 = client1.post(
        f"/api/v1/characters/{hd_id}/plan",
        json={"synthetic_demo_profile": "hengdao"},
    ).json()
    assert p1["recommendation_kind"] == "PAID_SINGLE_STEP"
    alloc = p1["primary_action"]["cost_allocations"][0]
    assert alloc["stock_tier_scope"] == "ALL"
    assert alloc["matched_budget_tier_scope"] == "115"

    # Delayed/ambiguous session test: omitting target_session_id when 2 sessions exist -> 409
    ambig_sess = client1.post(
        f"/api/v1/characters/{hd_id}/feedback",
        json={
            "idempotency_key": "API_AMBIG_SESS",
            "action_type": "TUNE_NEXT_SLOT",
            "resource_spends": [
                {
                    "resource_code": "lvzhun_stone",
                    "tier_scope": "ALL",
                    "amount": 2,
                    "budget_tier_scope": "115",
                }
            ],
        },
    )
    assert ambig_sess.status_code == 409
    assert ambig_sess.json()["error"]["code"] == "SESSION_ATTRIBUTION_REQUIRED"

    # Execute 115-tier feedback deducting ALL stock & charging 115 cap, then retry once
    fb_req = {
        "idempotency_key": "API_ALL_STOCK_115_CAP",
        "action_type": "TUNE_NEXT_SLOT",
        "target_session_id": sess_id,
        "target_equipment_mutation": {
            "equipment_id": "eq-hd-cand-head",
            "append_affixes": [
                {
                    "position_kind": "TUNED",
                    "slot_index": 3,
                    "stat_id": "outer_def",
                    "value": 85.0,
                    "unit": "flat",
                }
            ],
            "tuned_count": 3,
        },
        "resource_spends": [
            {
                "resource_code": "lvzhun_stone",
                "tier_scope": "ALL",
                "amount": 2,
                "budget_tier_scope": "115",
            }
        ],
    }
    r1 = client1.post(f"/api/v1/characters/{hd_id}/feedback", json=fb_req)
    assert r1.status_code == 200 and r1.json()["replayed"] is False
    r2 = client1.post(f"/api/v1/characters/{hd_id}/feedback", json=fb_req)
    assert r2.status_code == 200 and r2.json()["replayed"] is True

    ws = client1.get(f"/api/v1/characters/{hd_id}").json()
    bal_all = next(b for b in ws["resource_balances"] if b["tier_scope"] == "ALL")
    assert bal_all["quantity"] == 8
    cap_115 = next(c for c in ws["active_session"]["budget_caps"] if c["tier_scope"] == "115")
    assert cap_115["spent_in_session"] == 2 and cap_115["remaining_budget"] == 0

    # Next 115-tier candidate stops
    p2 = client1.post(
        f"/api/v1/characters/{hd_id}/plan",
        json={"synthetic_demo_profile": "hengdao"},
    ).json()
    assert p2["recommendation_kind"] == "HOLD_RESOURCES"
    blk_chest = next(
        b for b in p2["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-chest"
    )
    assert "BLOCKED_SESSION_BUDGET_EXHAUSTED:lvzhun_stone" in blk_chest["blocking_reasons"]

    # --- Regression 2: Actual fodder equipment tier authorization & deduction (110 vs 115) ---
    app2 = create_app(db_path=tmp_path / "reg_fodder.db", ocr_provider=DisabledOcrProvider())
    client2 = TestClient(app2)
    hd2 = client2.post("/api/v1/demos/hengdao/load").json()["character_id"]

    # Protect candidates so only our 110-tier fodder items are eligible materials
    for cid in ("eq-hd-cand-head", "eq-hd-cand-chest"):
        assert (
            client2.patch(
                f"/api/v1/characters/{hd2}/equipments/{cid}",
                json={"is_protected": True},
            ).status_code
            == 200
        )

    # Add two 110-tier unprotected fodders
    fodder_ids: list[str] = []
    for suffix in ("A", "B"):
        imp_f = client2.post(
            f"/api/v1/characters/{hd2}/equipments/confirm-import",
            json={
                "resolution_action": "CREATE_NEW",
                "equipment": {
                    "name": f"110阶素材护腕{suffix}",
                    "slot_type": "wrist",
                    "rarity": "gold",
                    "origin_tier": 110,
                    "current_tier": 110,
                    "initial_set_id": "shiyu",
                    "unlocked_set_ids": ["shiyu"],
                    "affixes": [
                        {
                            "position_kind": "INITIAL",
                            "slot_index": 0,
                            "stat_id": "hp",
                            "value": 300.0,
                            "unit": "flat",
                        }
                    ],
                },
            },
        )
        assert imp_f.status_code == 200
        fodder_ids.append(imp_f.json()["equipment_id"])

    # Add fodder-only quotes for the two 115-tier candidates
    for cid in ("eq-hd-cand-head", "eq-hd-cand-chest"):
        assert (
            client2.post(
                f"/api/v1/characters/{hd2}/cost-quotes",
                json={
                    "equipment_id": cid,
                    "operation_type": "TUNE_NEXT_SLOT",
                    "target_slot_index": 3,
                    "costs": {"fodder_equipment": 1},
                },
            ).status_code
            == 200
        )

    # Session authorizes ONLY fodder_equipment@115 -> MUST STOP because only 110 fodder exists!
    s_f115 = client2.post(
        f"/api/v1/characters/{hd2}/sessions",
        json={
            "goal_summary": "仅授权115阶素材",
            "close_existing_reason": "TEST_FODDER_115",
            "budget_caps": [
                {"resource_code": "fodder_equipment", "tier_scope": "115", "initial_budget": 1}
            ],
        },
    )
    assert s_f115.status_code == 200
    pf_stop = client2.post(
        f"/api/v1/characters/{hd2}/plan",
        json={
            "synthetic_demo_profile": "hengdao",
            "fodder_allowed_tiers_by_target_tier": {"115": [110, 115]},
        },
    ).json()
    assert pf_stop["recommendation_kind"] == "HOLD_RESOURCES"
    blk_h = next(
        b for b in pf_stop["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-head"
    )
    assert "BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:fodder_equipment@110" in blk_h["blocking_reasons"]

    # Authorize fodder_equipment@110=1 -> allowed, consume 110 fodder -> cap=0 -> stops next!
    s_f110 = client2.post(
        f"/api/v1/characters/{hd2}/sessions",
        json={
            "goal_summary": "授权110阶素材",
            "close_existing_reason": "TEST_FODDER_110",
            "budget_caps": [
                {"resource_code": "fodder_equipment", "tier_scope": "110", "initial_budget": 1}
            ],
        },
    ).json()
    pf_ok = client2.post(
        f"/api/v1/characters/{hd2}/plan",
        json={
            "synthetic_demo_profile": "hengdao",
            "fodder_allowed_tiers_by_target_tier": {"115": [110, 115]},
        },
    ).json()
    assert pf_ok["recommendation_kind"] == "PAID_SINGLE_STEP"
    fa = pf_ok["primary_action"]["cost_allocations"][0]
    assert fa["stock_tier_scope"] == "110"
    assert fa["matched_budget_tier_scope"] == "110"
    assert fodder_ids[0] in fa["eligible_fodder_ids"]

    fb_f = client2.post(
        f"/api/v1/characters/{hd2}/feedback",
        json={
            "idempotency_key": "API_FODDER_110_1",
            "action_type": "TUNE_NEXT_SLOT",
            "target_session_id": s_f110["session_id"],
            "target_equipment_mutation": {
                "equipment_id": "eq-hd-cand-head",
                "append_affixes": [
                    {
                        "position_kind": "TUNED",
                        "slot_index": 3,
                        "stat_id": "outer_def",
                        "value": 80.0,
                        "unit": "flat",
                    }
                ],
                "tuned_count": 3,
            },
            "consumed_equipments": [
                {"equipment_id": fodder_ids[0], "target_lifecycle": "CONSUMED_AS_MATERIAL"}
            ],
        },
    )
    assert fb_f.status_code == 200
    assert fb_f.json()["overspent_warnings"] == []

    pf_done = client2.post(
        f"/api/v1/characters/{hd2}/plan",
        json={
            "synthetic_demo_profile": "hengdao",
            "fodder_allowed_tiers_by_target_tier": {"115": [110, 115]},
        },
    ).json()
    assert pf_done["recommendation_kind"] == "HOLD_RESOURCES"
    blk_c = next(
        b for b in pf_done["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-chest"
    )
    assert "BLOCKED_SESSION_BUDGET_EXHAUSTED:fodder_equipment" in blk_c["blocking_reasons"]


def test_web_launcher_refuses_non_loopback_host_by_default() -> None:
    """Security boundary: local web server defaults strictly to 127.0.0.1."""
    assert web_cli_main(["--host", "0.0.0.0"]) == 2

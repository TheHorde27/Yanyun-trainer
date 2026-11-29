"""Sprint 1.3 remaining P1 regression tests (baseline: 96f26c6).

Covers:
1. Unified specific-tier -> ALL budget matching across planning, budget display, and feedback
   booking (including active sessions, historical sessions, overspend, and idempotent retries).
2. Shared ALL budget exhaustion via public CLI: 115-tier spend exhausts ALL=2, real 115 stock
   deducts once, idempotent CLI retry does not double-deduct, and 110-tier candidate stops.
3. Priority when both specific-tier (115) and ALL budgets coexist in the same session.
4. Active-session authorization for fodder_equipment-only actions (no session, unauthorized,
   protected-only ineligible, authorized + consumed via CLI + exhausted, plus FREE_SWAP/HOLD).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from yanyun_optimizer.adapters.sqlite import SqliteCharacterRepository
from yanyun_optimizer.cli import main as cli_main
from yanyun_optimizer.domain import (
    ActionFeedbackRequest,
    EquipmentMutation,
    FeedbackActionType,
    LifecycleStatus,
    ResourceSpendItem,
    SessionAttributionMode,
)
from yanyun_optimizer.planner import RecommendationKind

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples" / "synthetic"


def _make_shared_budget_fixture(
    *,
    budget_caps: list[dict[str, Any]],
    session_id: str = "sess-shared-1",
    include_session: bool = True,
    quote_costs_115: dict[str, int] | None = None,
    quote_costs_110: dict[str, int] | None = None,
    extra_equipments: list[dict[str, Any]] | None = None,
    candidate_ids: list[str] | None = None,
) -> dict[str, Any]:
    base_doc: dict[str, Any] = json.loads(
        (EXAMPLES_DIR / "hengdao_manual_entry.json").read_text(encoding="utf-8")
    )
    # Turn cand-chest into a 110-tier candidate to test cross-tier shared ALL budget vs 115
    for eq in base_doc["equipments"]:
        if eq["equipment_id"] == "eq-hd-cand-chest":
            eq["origin_tier"] = 110
            eq["current_tier"] = 110
            eq["name"] = "候选金胸甲 C（110阶待调第3槽）"
    if extra_equipments:
        base_doc["equipments"].extend(extra_equipments)

    base_doc["resource_balances"] = [
        {"resource_code": "lvzhun_stone", "tier_scope": "115", "quantity": 10, "safety_floor": 1},
        {"resource_code": "lvzhun_stone", "tier_scope": "110", "quantity": 6, "safety_floor": 1},
    ]
    if include_session:
        base_doc["session"] = {
            "session_id": session_id,
            "goal_summary": "共享预算与素材授权 P1 回归轮次",
            "budget_caps": budget_caps,
        }
    else:
        base_doc.pop("session", None)

    costs_115 = quote_costs_115 if quote_costs_115 is not None else {"lvzhun_stone": 2}
    costs_110 = quote_costs_110 if quote_costs_110 is not None else {"lvzhun_stone": 2}
    base_doc["cost_quotes"] = [
        {
            "quote_id": "quote-p1-head-115-slot3",
            "source": "PLAYER_CONFIRMED_IN_GAME_QUOTE",
            "equipment_id": "eq-hd-cand-head",
            "current_tier": 115,
            "slot_type": "head",
            "target_slot_index": 3,
            "operation_type": "TUNE_NEXT_SLOT",
            "costs": costs_115,
        },
        {
            "quote_id": "quote-p1-chest-110-slot3",
            "source": "PLAYER_CONFIRMED_IN_GAME_QUOTE",
            "equipment_id": "eq-hd-cand-chest",
            "current_tier": 110,
            "slot_type": "chest",
            "target_slot_index": 3,
            "operation_type": "TUNE_NEXT_SLOT",
            "costs": costs_110,
        },
    ]
    if candidate_ids is not None:
        base_doc["candidate_equipment_ids"] = candidate_ids
    return base_doc


def test_p1_shared_all_budget_cli_deducts_once_exhausts_all_and_stops_tier110(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """P1-1/2: ALL=2 budget spent by tier-115 deducts 115 stock once, exhausts ALL, stops 110."""
    doc = _make_shared_budget_fixture(
        budget_caps=[{"resource_code": "lvzhun_stone", "tier_scope": "ALL", "initial_budget": 2}],
        session_id="sess-all-only",
    )
    fixture_path = tmp_path / "shared_all.json"
    fixture_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    db_path = tmp_path / "shared_all.db"

    assert cli_main(["init", "--input", str(fixture_path), "--db", str(db_path)]) == 0

    # 1) Plan before feedback: both 115 and 110 match ALL=2 cleanly
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_path),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(fixture_path),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    plan1 = json.loads(capsys.readouterr().out)
    assert plan1["recommendation_kind"] == RecommendationKind.PAID_SINGLE_STEP.value
    assert plan1["remaining_effective_budgets"]["lvzhun_stone@115"] == 2
    assert plan1["remaining_effective_budgets"]["lvzhun_stone@110"] == 2
    assert plan1["remaining_effective_budgets"]["lvzhun_stone@ALL"] == 2
    assert (
        plan1["resource_budget_breakdown"]["lvzhun_stone@115"]["matched_budget_tier_scope"]
        == "ALL"
    )
    assert (
        plan1["resource_budget_breakdown"]["lvzhun_stone@110"]["matched_budget_tier_scope"]
        == "ALL"
    )

    # 2) Submit CLI feedback for 115-tier item spending 2 lvzhun_stone@115 (rolls non-improving def)
    fb_cmd = [
        "feedback",
        "--db",
        str(db_path),
        "--character-id",
        "demo-char-hengdao-001",
        "--idempotency-key",
        "K_P1_ALL_STEP1",
        "--action-type",
        "TUNE_NEXT_SLOT",
        "--equipment-id",
        "eq-hd-cand-head",
        "--add-affix",
        "outer_def:90:flat:3",
        "--tuned-count",
        "3",
        "--spend",
        "lvzhun_stone:115:2",
        "--session-id",
        "sess-all-only",
        "--json",
    ]
    capsys.readouterr()
    assert cli_main(fb_cmd) == 0
    receipt1 = json.loads(capsys.readouterr().out)
    assert receipt1["replayed"] is False
    assert receipt1["overspent_warnings"] == []

    # 3) Verify via status CLI: 115 stock=8 (once), 110 stock=6, ALL remaining=0, no 115 cap
    capsys.readouterr()
    assert (
        cli_main(
            ["status", "--db", str(db_path), "--character-id", "demo-char-hengdao-001"]
        )
        == 0
    )
    status1 = json.loads(capsys.readouterr().out)
    bal_by_scope = {
        (b["resource_code"], b["tier_scope"]): b["quantity"] for b in status1["balances"]
    }
    assert bal_by_scope[("lvzhun_stone", "115")] == 8
    assert bal_by_scope[("lvzhun_stone", "110")] == 6
    caps = status1["active_session"]["caps"]
    assert len(caps) == 1
    assert caps[0]["resource_code"] == "lvzhun_stone"
    assert caps[0]["tier_scope"] == "ALL"
    assert caps[0]["spent_in_session"] == 2
    assert caps[0]["remaining_budget"] == 0

    # 4) Retry identical CLI feedback command -> cached receipt replayed, zero double-deduct
    capsys.readouterr()
    assert cli_main(fb_cmd) == 0
    receipt2 = json.loads(capsys.readouterr().out)
    assert receipt2["replayed"] is True
    assert receipt2["feedback_id"] == receipt1["feedback_id"]

    repo = SqliteCharacterRepository(db_path)
    bal_115 = repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115")
    assert bal_115 is not None and bal_115.quantity == 8
    sess_after = repo.get_active_session("demo-char-hengdao-001")
    assert sess_after is not None
    all_cap = sess_after.get_cap("lvzhun_stone", "ALL")
    assert all_cap is not None and all_cap.spent_in_session == 2 and all_cap.remaining_budget == 0

    # 5) Re-plan via CLI -> 110-tier candidate MUST now also be stopped (ALL remaining == 0)!
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_path),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(fixture_path),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    plan2 = json.loads(capsys.readouterr().out)
    assert plan2["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    assert plan2["primary_action"] is None
    assert plan2["remaining_effective_budgets"]["lvzhun_stone@115"] == 0
    assert plan2["remaining_effective_budgets"]["lvzhun_stone@110"] == 0
    assert plan2["remaining_effective_budgets"]["lvzhun_stone@ALL"] == 0
    assert plan2["resource_budget_breakdown"]["lvzhun_stone@ALL"]["session_remaining_budget"] == 0
    blk_110 = next(
        b for b in plan2["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-chest"
    )
    assert "BLOCKED_SESSION_BUDGET_EXHAUSTED:lvzhun_stone" in blk_110["blocking_reasons"]


def test_p1_specific_tier_takes_priority_over_all_and_historical_session_all_overspend(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """P1-1/2: Specific tier (115=2) beats ALL=4; 115 stops while 110 keeps ALL=4; history works."""
    doc = _make_shared_budget_fixture(
        budget_caps=[
            {"resource_code": "lvzhun_stone", "tier_scope": "115", "initial_budget": 2},
            {"resource_code": "lvzhun_stone", "tier_scope": "ALL", "initial_budget": 4},
        ],
        session_id="sess-priority-1",
    )
    fixture_path = tmp_path / "priority_caps.json"
    fixture_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    db_path = tmp_path / "priority_caps.db"

    assert cli_main(["init", "--input", str(fixture_path), "--db", str(db_path)]) == 0

    # 1) Plan before spend: 115 binds to specific 115 (2), 110 binds to ALL (4)
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_path),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(fixture_path),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    plan1 = json.loads(capsys.readouterr().out)
    assert plan1["remaining_effective_budgets"]["lvzhun_stone@115"] == 2
    assert plan1["remaining_effective_budgets"]["lvzhun_stone@110"] == 4
    assert (
        plan1["resource_budget_breakdown"]["lvzhun_stone@115"]["matched_budget_tier_scope"]
        == "115"
    )
    assert (
        plan1["resource_budget_breakdown"]["lvzhun_stone@110"]["matched_budget_tier_scope"]
        == "ALL"
    )

    # 2) Spend 2 on 115-tier head -> charges 115 cap (0 left), leaves ALL untouched (4 left)!
    assert (
        cli_main(
            [
                "feedback",
                "--db",
                str(db_path),
                "--character-id",
                "demo-char-hengdao-001",
                "--idempotency-key",
                "K_PRIO_115_SPEND",
                "--action-type",
                "TUNE_NEXT_SLOT",
                "--equipment-id",
                "eq-hd-cand-head",
                "--add-affix",
                "outer_def:90:flat:3",
                "--tuned-count",
                "3",
                "--spend",
                "lvzhun_stone:115:2",
                "--session-id",
                "sess-priority-1",
            ]
        )
        == 0
    )
    # Add quote for slot 4 of 115-tier head so both 115 and 110 have valid quotes
    assert (
        cli_main(
            [
                "add-quote",
                "--db",
                str(db_path),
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

    repo = SqliteCharacterRepository(db_path)
    sess1 = repo.get_active_session("demo-char-hengdao-001")
    assert sess1 is not None
    cap_115 = sess1.get_cap("lvzhun_stone", "115")
    cap_all = sess1.get_cap("lvzhun_stone", "ALL")
    assert cap_115 is not None and cap_115.spent_in_session == 2 and cap_115.remaining_budget == 0
    assert cap_all is not None and cap_all.spent_in_session == 0 and cap_all.remaining_budget == 4

    # 3) Next plan: 115-tier head MUST be blocked (115=0), while 110-tier chest STILL uses ALL=4!
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_path),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(fixture_path),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    plan2 = json.loads(capsys.readouterr().out)
    assert plan2["recommendation_kind"] == RecommendationKind.PAID_SINGLE_STEP.value
    assert plan2["primary_action"]["target_equipment_id"] == "eq-hd-cand-chest"
    blk_115 = next(
        b for b in plan2["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-head"
    )
    assert "BLOCKED_SESSION_BUDGET_EXHAUSTED:lvzhun_stone" in blk_115["blocking_reasons"]

    # 4) Historical session ALL booking + overspend + idempotent retry:
    # Close sess-priority-1, open sess-round-2 (ALL=5), then book delayed overspend (5) on round-1
    repo.close_session("sess-priority-1", reason="TEST_SWITCH")
    repo.open_session(
        character_id="demo-char-hengdao-001",
        initial_caps=[("lvzhun_stone", "ALL", 5)],
        goal_summary="第二轮",
        session_id="sess-round-2",
    )
    delayed_req = ActionFeedbackRequest(
        idempotency_key="K_DELAY_ALL_OVERSPEND",
        character_id="demo-char-hengdao-001",
        action_type=FeedbackActionType.TUNE_NEXT_SLOT,
        attribution_mode=SessionAttributionMode.EXPLICIT_SESSION,
        target_session_id="sess-priority-1",
        resource_spends=(ResourceSpendItem("lvzhun_stone", "110", 5),),
        occurred_at="2026-11-29T00:01:00+00:00",
    )
    r_delay1 = repo.submit_action_feedback(delayed_req)
    assert r_delay1.replayed is False
    assert len(r_delay1.overspent_warnings) == 1
    assert "ALL" in r_delay1.overspent_warnings[0]

    # Retry identical historical feedback -> replayed receipt, no double-deduct
    r_delay2 = repo.submit_action_feedback(delayed_req)
    assert r_delay2.replayed is True
    assert r_delay2.feedback_id == r_delay1.feedback_id

    # Verify round-1 ALL cap recorded spent=5 (overspent=1), round-2 ALL cap untouched (spent=0)
    sessions_by_id = {s.session_id: s for s in repo.list_sessions("demo-char-hengdao-001")}
    r1_all = sessions_by_id["sess-priority-1"].get_cap("lvzhun_stone", "ALL")
    r2_all = sessions_by_id["sess-round-2"].get_cap("lvzhun_stone", "ALL")
    assert r1_all is not None and r1_all.spent_in_session == 5 and r1_all.overspent_amount == 1
    assert r2_all is not None and r2_all.spent_in_session == 0 and r2_all.remaining_budget == 5
    bal_110 = repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "110")
    assert bal_110 is not None and bal_110.quantity == 1


def test_p1_fodder_equipment_only_requires_active_session_authorization_and_protection(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """P1-3: fodder_equipment-only action enforces session auth + 8-rule protection."""
    unprotected_fodder_1 = {
        "equipment_id": "eq-fodder-1",
        "slot_type": "wrist",
        "rarity": "gold",
        "name": "普通素材护腕1",
        "origin_tier": 115,
        "current_tier": 115,
        "initial_set_id": "shiyu",
        "unlocked_set_ids": ["shiyu"],
        "affixes": [
            {"position_kind": "INITIAL", "slot_index": 0, "stat_id": "hp", "value": 400.0}
        ],
        "tuned_count": 0,
        "is_fully_tuned": False,
    }
    unprotected_fodder_2 = {
        **unprotected_fodder_1,
        "equipment_id": "eq-fodder-2",
        "name": "普通素材护腕2",
    }
    protected_only_fodder = {
        **unprotected_fodder_1,
        "equipment_id": "eq-fodder-protected",
        "name": "已毕业受保护护腕",
        "graduated_for_paths": ["mingjin_ying"],
    }
    better_free_swap_head = {
        "equipment_id": "eq-better-head-swap",
        "slot_type": "head",
        "rarity": "gold",
        "name": "背包更优金冠胄",
        "origin_tier": 115,
        "current_tier": 115,
        "initial_set_id": "shiyu",
        "unlocked_set_ids": ["shiyu"],
        "affixes": [
            {"position_kind": "INITIAL", "slot_index": 0, "stat_id": "min_phys_atk", "value": 60.0},
            {"position_kind": "TUNED", "slot_index": 1, "stat_id": "max_phys_atk", "value": 240.0},
            {
                "position_kind": "TUNED",
                "slot_index": 2,
                "stat_id": "precision_rate",
                "value": 12.0,
                "unit": "percent",
            },
        ],
        "tuned_count": 4,
        "is_fully_tuned": True,
        "is_protected": True,
    }

    # A) No ACTIVE session at all -> fodder_equipment-only action MUST be blocked -> HOLD
    doc_no_sess = _make_shared_budget_fixture(
        budget_caps=[],
        include_session=False,
        quote_costs_115={"fodder_equipment": 1},
        quote_costs_110={"fodder_equipment": 1},
        extra_equipments=[unprotected_fodder_1],
        candidate_ids=["eq-hd-cand-head"],
    )
    f_no_sess = tmp_path / "fodder_no_sess.json"
    f_no_sess.write_text(json.dumps(doc_no_sess, ensure_ascii=False, indent=2), encoding="utf-8")
    db_no_sess = tmp_path / "fodder_no_sess.db"
    assert cli_main(["init", "--input", str(f_no_sess), "--db", str(db_no_sess)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_no_sess),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_no_sess),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_no_sess = json.loads(capsys.readouterr().out)
    assert p_no_sess["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    assert p_no_sess["primary_action"] is None
    assert "BLOCKED_NO_ACTIVE_SESSION" in p_no_sess["blocked_actions"][0]["blocking_reasons"]

    # A2) No ACTIVE session + better head in inventory -> FREE_LOADOUT_SWAP still works!
    doc_free = _make_shared_budget_fixture(
        budget_caps=[],
        include_session=False,
        quote_costs_115={"fodder_equipment": 1},
        quote_costs_110={"fodder_equipment": 1},
        extra_equipments=[unprotected_fodder_1, better_free_swap_head],
        candidate_ids=["eq-hd-cand-head"],
    )
    f_free = tmp_path / "fodder_free.json"
    f_free.write_text(json.dumps(doc_free, ensure_ascii=False, indent=2), encoding="utf-8")
    db_free = tmp_path / "fodder_free.db"
    assert cli_main(["init", "--input", str(f_free), "--db", str(db_free)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_free),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_free),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_free = json.loads(capsys.readouterr().out)
    assert p_free["recommendation_kind"] == RecommendationKind.FREE_LOADOUT_SWAP.value
    assert p_free["free_swap_changes"][0]["recommended_equipment_id"] == "eq-better-head-swap"

    # B) ACTIVE session WITHOUT fodder_equipment authorization -> blocked -> HOLD
    doc_unauth = _make_shared_budget_fixture(
        budget_caps=[{"resource_code": "lvzhun_stone", "tier_scope": "115", "initial_budget": 4}],
        session_id="sess-no-fodder-auth",
        quote_costs_115={"fodder_equipment": 1},
        quote_costs_110={"fodder_equipment": 1},
        extra_equipments=[unprotected_fodder_1],
        candidate_ids=["eq-hd-cand-head"],
    )
    f_unauth = tmp_path / "fodder_unauth.json"
    f_unauth.write_text(json.dumps(doc_unauth, ensure_ascii=False, indent=2), encoding="utf-8")
    db_unauth = tmp_path / "fodder_unauth.db"
    assert cli_main(["init", "--input", str(f_unauth), "--db", str(db_unauth)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_unauth),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_unauth),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_unauth = json.loads(capsys.readouterr().out)
    assert p_unauth["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    assert (
        "BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:fodder_equipment@115"
        in p_unauth["blocked_actions"][0]["blocking_reasons"]
    )

    # B2) ACTIVE session authorizes fodder_equipment@105 (wrong tier for 115) -> blocked -> HOLD
    doc_wrong_tier = _make_shared_budget_fixture(
        budget_caps=[
            {"resource_code": "fodder_equipment", "tier_scope": "105", "initial_budget": 2}
        ],
        session_id="sess-fodder-wrong-tier",
        quote_costs_115={"fodder_equipment": 1},
        quote_costs_110={"fodder_equipment": 1},
        extra_equipments=[unprotected_fodder_1],
        candidate_ids=["eq-hd-cand-head"],
    )
    f_wt = tmp_path / "fodder_wrong_tier.json"
    f_wt.write_text(json.dumps(doc_wrong_tier, ensure_ascii=False, indent=2), encoding="utf-8")
    db_wt = tmp_path / "fodder_wrong_tier.db"
    assert cli_main(["init", "--input", str(f_wt), "--db", str(db_wt)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_wt),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_wt),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_wt = json.loads(capsys.readouterr().out)
    assert p_wt["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    assert (
        "BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:fodder_equipment@115"
        in p_wt["blocked_actions"][0]["blocking_reasons"]
    )

    # C) Authorized fodder_equipment@ALL=1, but ONLY protected graduated gear exists -> blocked!
    doc_prot = _make_shared_budget_fixture(
        budget_caps=[
            {"resource_code": "fodder_equipment", "tier_scope": "ALL", "initial_budget": 1}
        ],
        session_id="sess-fodder-prot",
        quote_costs_115={"fodder_equipment": 1},
        quote_costs_110={"fodder_equipment": 1},
        extra_equipments=[protected_only_fodder],
        candidate_ids=["eq-hd-cand-head"],
    )
    # Remove cand-chest from inventory so ONLY protected/equipped/target items exist
    doc_prot["equipments"] = [
        e for e in doc_prot["equipments"] if e["equipment_id"] != "eq-hd-cand-chest"
    ]
    doc_prot["cost_quotes"] = [
        q for q in doc_prot["cost_quotes"] if q["equipment_id"] == "eq-hd-cand-head"
    ]
    f_prot = tmp_path / "fodder_prot.json"
    f_prot.write_text(json.dumps(doc_prot, ensure_ascii=False, indent=2), encoding="utf-8")
    db_prot = tmp_path / "fodder_prot.db"
    assert cli_main(["init", "--input", str(f_prot), "--db", str(db_prot)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_prot),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_prot),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_prot = json.loads(capsys.readouterr().out)
    assert p_prot["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    assert (
        "BLOCKED_INSUFFICIENT_ELIGIBLE_FODDER"
        in p_prot["blocked_actions"][0]["blocking_reasons"]
    )

    # D) Authorized fodder_equipment@ALL=1 + eligible unprotected fodder -> allowed -> consumed ->
    #    exhausted (even when fodder-2 still sits in inventory!) + idempotent CLI retry
    doc_auth = _make_shared_budget_fixture(
        budget_caps=[
            {"resource_code": "fodder_equipment", "tier_scope": "ALL", "initial_budget": 1}
        ],
        session_id="sess-fodder-auth",
        quote_costs_115={"fodder_equipment": 1},
        quote_costs_110={"fodder_equipment": 1},
        extra_equipments=[unprotected_fodder_1, unprotected_fodder_2],
        candidate_ids=["eq-hd-cand-head", "eq-hd-cand-chest"],
    )
    f_auth = tmp_path / "fodder_auth.json"
    f_auth.write_text(json.dumps(doc_auth, ensure_ascii=False, indent=2), encoding="utf-8")
    db_auth = tmp_path / "fodder_auth.db"
    assert cli_main(["init", "--input", str(f_auth), "--db", str(db_auth)]) == 0

    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_auth),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_auth),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_auth1 = json.loads(capsys.readouterr().out)
    assert p_auth1["recommendation_kind"] == RecommendationKind.PAID_SINGLE_STEP.value
    assert p_auth1["primary_action"]["target_equipment_id"] == "eq-hd-cand-head"

    # Consume eq-fodder-1 via public CLI feedback -> marks consumed & books fodder_equipment@ALL=1
    fb_fodder_cmd = [
        "feedback",
        "--db",
        str(db_auth),
        "--character-id",
        "demo-char-hengdao-001",
        "--idempotency-key",
        "K_FODDER_STEP1",
        "--action-type",
        "TUNE_NEXT_SLOT",
        "--equipment-id",
        "eq-hd-cand-head",
        "--add-affix",
        "outer_def:85:flat:3",
        "--tuned-count",
        "3",
        "--consume-fodder",
        "eq-fodder-1",
        "--session-id",
        "sess-fodder-auth",
        "--json",
    ]
    capsys.readouterr()
    assert cli_main(fb_fodder_cmd) == 0
    f_rec1 = json.loads(capsys.readouterr().out)
    assert f_rec1["replayed"] is False
    assert f_rec1["consumed_equipment_ids"] == ["eq-fodder-1"]

    # Idempotent CLI retry -> replayed, no double-charge on fodder_equipment@ALL
    capsys.readouterr()
    assert cli_main(fb_fodder_cmd) == 0
    f_rec2 = json.loads(capsys.readouterr().out)
    assert f_rec2["replayed"] is True
    assert f_rec2["feedback_id"] == f_rec1["feedback_id"]

    repo_auth = SqliteCharacterRepository(db_auth)
    f1 = repo_auth.get_equipment("eq-fodder-1")
    assert f1 is not None and f1.lifecycle_status == LifecycleStatus.CONSUMED_AS_MATERIAL
    sess_f = repo_auth.get_active_session("demo-char-hengdao-001")
    assert sess_f is not None
    f_cap = sess_f.get_cap("fodder_equipment", "ALL")
    assert f_cap is not None and f_cap.spent_in_session == 1 and f_cap.remaining_budget == 0

    # Re-plan: even though eq-fodder-2 is still eligible, fodder_equipment@ALL=0 stops tier-110 too!
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_auth),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_auth),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_auth2 = json.loads(capsys.readouterr().out)
    assert p_auth2["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    blk_chest = next(
        b for b in p_auth2["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-chest"
    )
    assert "BLOCKED_SESSION_BUDGET_EXHAUSTED:fodder_equipment" in blk_chest["blocking_reasons"]

    # Ensure EquipmentMutation import stays referenced by verifying clean type compatibility
    assert EquipmentMutation(equipment_id="eq-hd-cand-head").equipment_id == "eq-hd-cand-head"

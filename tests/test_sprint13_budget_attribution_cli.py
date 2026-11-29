"""Sprint 1.3 budget attribution & actual-tier fodder matching CLI regressions (baseline: aca99a8).

Covers:
1. Separating stock source (`lvzhun_stone@ALL` stock=10), operation tier (115), and matched
   session budget (`lvzhun_stone@115` budget=2): plan exposes explicit cost_allocations,
   feedback deducts ALL stock -> 8 and 115 budget -> 0, retry does not double-deduct, next
   115-tier candidate stops, and mismatched or ambiguous budget attribution is rejected.
2. Matching fodder_equipment budget strictly by actual fodder equipment tier:
   - Target 115-tier with only 110-tier fodder & only 115-tier fodder budget -> STOPPED.
   - Rules unable to confirm cross-tier (110 -> 115) fodder usability -> STOPPED with explicit
     reason `BLOCKED_FODDER_OPERATION_RULE_UNVERIFIED`.
   - 110-tier or ALL fodder budget explicitly authorized + cross-tier operation rule confirmed ->
     allowed, consumed via CLI `--consume-fodder`, quota drops to 0, re-plan STOPS.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from yanyun_optimizer.adapters.sqlite import SqliteCharacterRepository
from yanyun_optimizer.cli import main as cli_main
from yanyun_optimizer.domain import LifecycleStatus
from yanyun_optimizer.planner import RecommendationKind

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples" / "synthetic"


def _load_hengdao_base() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        (EXAMPLES_DIR / "hengdao_manual_entry.json").read_text(encoding="utf-8")
    )
    return data


def test_cli_all_stock_with_tier115_budget_deducts_both_validates_attribution_and_stops_next(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding 1 & 3: ALL stock=10 + 115 budget=2 -> 115 op deducts ALL to 8 & 115 cap to 0."""
    doc = _load_hengdao_base()
    # Stock ONLY in ALL (quantity=10, floor=1); Session budget ONLY in 115 (initial=2)
    doc["resource_balances"] = [
        {"resource_code": "lvzhun_stone", "tier_scope": "ALL", "quantity": 10, "safety_floor": 1}
    ]
    doc["session"] = {
        "session_id": "sess-all-stock-115-cap",
        "goal_summary": "ALL库存 + 115阶预算归属验证",
        "budget_caps": [
            {"resource_code": "lvzhun_stone", "tier_scope": "115", "initial_budget": 2}
        ],
    }
    # Both eq-hd-cand-head and eq-hd-cand-chest are 115-tier candidates costing 2 lvzhun_stone each
    fixture_path = tmp_path / "all_stock_115_budget.json"
    fixture_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    db_path = tmp_path / "all_stock_115_budget.db"

    assert cli_main(["init", "--input", str(fixture_path), "--db", str(db_path)]) == 0

    # 1) Plan explicitly exposes stock_tier_scope='ALL' and matched_budget_tier_scope='115'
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
    assert plan1["primary_action"]["target_equipment_id"] == "eq-hd-cand-head"
    allocs = plan1["primary_action"]["cost_allocations"]
    assert len(allocs) == 1
    assert allocs[0]["resource_code"] == "lvzhun_stone"
    assert allocs[0]["operation_tier_scope"] == "115"
    assert allocs[0]["stock_tier_scope"] == "ALL"
    assert allocs[0]["matched_budget_tier_scope"] == "115"

    # Also verify TEXT plan output clearly prints stock entry and matched budget entry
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
            ]
        )
        == 0
    )
    plan1_text = capsys.readouterr().out
    assert "lvzhun_stone@ALL" in plan1_text
    assert "lvzhun_stone@115" in plan1_text

    # 2a) Ambiguous spend-only backfill (ALL stock, NO target equipment, NO explicit budget_tier)
    #     MUST be rejected with BUDGET_ATTRIBUTION_REQUIRED (never silently book another cap!)
    capsys.readouterr()
    rc_ambig = cli_main(
        [
            "feedback",
            "--db",
            str(db_path),
            "--character-id",
            "demo-char-hengdao-001",
            "--idempotency-key",
            "K_AMBIG_BACKFILL",
            "--action-type",
            "MANUAL_ADJUSTMENT",
            "--spend",
            "lvzhun_stone:ALL:2",
            "--session-id",
            "sess-all-stock-115-cap",
        ]
    )
    assert rc_ambig != 0
    assert "BUDGET_ATTRIBUTION_REQUIRED" in capsys.readouterr().err

    # 2b) Mismatched explicit budget tier (110 budget for 115 equipment) MUST be rejected!
    capsys.readouterr()
    rc_mismatch = cli_main(
        [
            "feedback",
            "--db",
            str(db_path),
            "--character-id",
            "demo-char-hengdao-001",
            "--idempotency-key",
            "K_MISMATCH_TIER",
            "--action-type",
            "TUNE_NEXT_SLOT",
            "--equipment-id",
            "eq-hd-cand-head",
            "--add-affix",
            "outer_def:88:flat:3",
            "--tuned-count",
            "3",
            "--spend",
            "lvzhun_stone:ALL:2:110",
            "--session-id",
            "sess-all-stock-115-cap",
        ]
    )
    assert rc_mismatch != 0
    assert "INVALID_BUDGET_ATTRIBUTION_MISMATCH" in capsys.readouterr().err

    # 2c) Explicit ALL budget trying to bypass existing 115 specific cap MUST be rejected!
    capsys.readouterr()
    rc_prio = cli_main(
        [
            "feedback",
            "--db",
            str(db_path),
            "--character-id",
            "demo-char-hengdao-001",
            "--idempotency-key",
            "K_BYPASS_SPECIFIC_WITH_ALL",
            "--action-type",
            "TUNE_NEXT_SLOT",
            "--equipment-id",
            "eq-hd-cand-head",
            "--add-affix",
            "outer_def:88:flat:3",
            "--tuned-count",
            "3",
            "--spend",
            "lvzhun_stone:ALL:2:ALL",
            "--session-id",
            "sess-all-stock-115-cap",
        ]
    )
    assert rc_prio != 0
    assert "BUDGET_PRIORITY_VIOLATION_SPECIFIC_TIER_EXISTS" in capsys.readouterr().err

    # 3) Valid 115-tier CLI feedback deducting ALL stock & booking 115 budget
    fb_cmd = [
        "feedback",
        "--db",
        str(db_path),
        "--character-id",
        "demo-char-hengdao-001",
        "--idempotency-key",
        "K_ALL_STOCK_115_CAP_1",
        "--action-type",
        "TUNE_NEXT_SLOT",
        "--equipment-id",
        "eq-hd-cand-head",
        "--add-affix",
        "outer_def:88:flat:3",
        "--tuned-count",
        "3",
        "--spend",
        "lvzhun_stone:ALL:2:115",
        "--session-id",
        "sess-all-stock-115-cap",
        "--json",
    ]
    capsys.readouterr()
    assert cli_main(fb_cmd) == 0
    rec1 = json.loads(capsys.readouterr().out)
    assert rec1["replayed"] is False
    assert rec1["overspent_warnings"] == []

    # 4) Retry identical CLI feedback -> replayed receipt, zero double-deduction
    capsys.readouterr()
    assert cli_main(fb_cmd) == 0
    rec2 = json.loads(capsys.readouterr().out)
    assert rec2["replayed"] is True
    assert rec2["feedback_id"] == rec1["feedback_id"]

    # Verify via status CLI & repository: ALL stock=8, ONLY 115 cap exists with spent=2, rem=0
    capsys.readouterr()
    assert (
        cli_main(["status", "--db", str(db_path), "--character-id", "demo-char-hengdao-001"]) == 0
    )
    status = json.loads(capsys.readouterr().out)
    assert len(status["balances"]) == 1
    assert status["balances"][0]["tier_scope"] == "ALL"
    assert status["balances"][0]["quantity"] == 8
    caps = status["active_session"]["caps"]
    assert len(caps) == 1
    assert caps[0]["tier_scope"] == "115"
    assert caps[0]["spent_in_session"] == 2
    assert caps[0]["remaining_budget"] == 0

    # 5) Next plan: second 115-tier candidate (eq-hd-cand-chest) MUST be stopped!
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
    blk_chest = next(
        b for b in plan2["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-chest"
    )
    assert "BLOCKED_SESSION_BUDGET_EXHAUSTED:lvzhun_stone" in blk_chest["blocking_reasons"]


def test_cli_fodder_budget_matches_actual_fodder_tier_and_pauses_when_cross_tier_rule_unverified(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding 2: Target 115 with only 110 fodder stops under 115-only cap or unverified rule;
    works under explicit 110 or ALL cap when cross-tier rule confirmed, then stops at 0.
    """
    fodder_110_a = {
        "equipment_id": "eq-fodder-110-a",
        "slot_type": "wrist",
        "rarity": "gold",
        "name": "110阶普通素材护腕A",
        "origin_tier": 110,
        "current_tier": 110,
        "initial_set_id": "shiyu",
        "unlocked_set_ids": ["shiyu"],
        "affixes": [{"position_kind": "INITIAL", "slot_index": 0, "stat_id": "hp", "value": 300.0}],
        "tuned_count": 0,
        "is_fully_tuned": False,
    }
    fodder_110_b = {
        **fodder_110_a,
        "equipment_id": "eq-fodder-110-b",
        "name": "110阶普通素材护腕B",
    }

    def _build_fodder_doc(
        *,
        budget_caps: list[dict[str, Any]],
        session_id: str,
        allow_110_for_115: bool,
    ) -> dict[str, Any]:
        doc = _load_hengdao_base()
        # Keep ONLY eq-hd-cand-head & eq-hd-cand-chest (both 115-tier targets, protect cand-chest
        # from being used as fodder so ONLY 110-tier fodder_110_a/b are eligible materials!)
        for eq in doc["equipments"]:
            if eq["equipment_id"] in {"eq-hd-cand-head", "eq-hd-cand-chest"}:
                eq["is_protected"] = True
        doc["equipments"].extend([fodder_110_a, fodder_110_b])
        doc["session"] = {
            "session_id": session_id,
            "goal_summary": "实际素材等阶匹配测试",
            "budget_caps": budget_caps,
        }
        doc["cost_quotes"] = [
            {
                "quote_id": f"q-head-{session_id}",
                "source": "PLAYER_CONFIRMED_IN_GAME_QUOTE",
                "equipment_id": "eq-hd-cand-head",
                "current_tier": 115,
                "slot_type": "head",
                "target_slot_index": 3,
                "operation_type": "TUNE_NEXT_SLOT",
                "costs": {"fodder_equipment": 1},
            },
            {
                "quote_id": f"q-chest-{session_id}",
                "source": "PLAYER_CONFIRMED_IN_GAME_QUOTE",
                "equipment_id": "eq-hd-cand-chest",
                "current_tier": 115,
                "slot_type": "chest",
                "target_slot_index": 3,
                "operation_type": "TUNE_NEXT_SLOT",
                "costs": {"fodder_equipment": 1},
            },
        ]
        if allow_110_for_115:
            doc["fodder_allowed_tiers_by_target_tier"] = {"115": [110, 115]}
        return doc

    # A) Target 115, only 110 fodder exists, cross-tier rule confirmed, BUT session ONLY authorizes
    #    fodder_equipment@115 -> MUST STOP with unauthorized actual fodder tier 110!
    doc_115_cap_only = _build_fodder_doc(
        budget_caps=[
            {"resource_code": "fodder_equipment", "tier_scope": "115", "initial_budget": 1}
        ],
        session_id="sess-fodder-115-only",
        allow_110_for_115=True,
    )
    f_115 = tmp_path / "fodder_115_only.json"
    f_115.write_text(json.dumps(doc_115_cap_only, ensure_ascii=False, indent=2), encoding="utf-8")
    db_115 = tmp_path / "fodder_115_only.db"
    assert cli_main(["init", "--input", str(f_115), "--db", str(db_115)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_115),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_115),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_115 = json.loads(capsys.readouterr().out)
    assert p_115["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    assert p_115["primary_action"] is None
    blk_head = next(
        b for b in p_115["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-head"
    )
    assert "BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:fodder_equipment@110" in blk_head[
        "blocking_reasons"
    ]

    # B) Target 115, only 110 fodder exists, session authorizes 110=1, BUT rules do NOT confirm
    #    110-tier fodder is usable for 115-tier tuning -> MUST PAUSE with explicit rule reason!
    doc_unconfirmed = _build_fodder_doc(
        budget_caps=[
            {"resource_code": "fodder_equipment", "tier_scope": "110", "initial_budget": 1}
        ],
        session_id="sess-fodder-rule-unconfirmed",
        allow_110_for_115=False,
    )
    f_unc = tmp_path / "fodder_unconfirmed.json"
    f_unc.write_text(json.dumps(doc_unconfirmed, ensure_ascii=False, indent=2), encoding="utf-8")
    db_unc = tmp_path / "fodder_unconfirmed.db"
    assert cli_main(["init", "--input", str(f_unc), "--db", str(db_unc)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_unc),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_unc),
                "--synthetic-demo",
                "--json",
            ]
        )
        == 0
    )
    p_unc = json.loads(capsys.readouterr().out)
    assert p_unc["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    blk_unc = next(
        b for b in p_unc["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-head"
    )
    assert "BLOCKED_FODDER_OPERATION_RULE_UNVERIFIED" in blk_unc["blocking_reasons"]

    # C & D) Explicitly authorized `110` AND `ALL` with confirmed cross-tier rule:
    #        Plan recommends with concrete 110 fodder & matched budget, CLI consume drops cap to 0,
    #        re-plan stops even though fodder_110_b is still in inventory!
    for cap_scope in ("110", "ALL"):
        sid = f"sess-fodder-ok-{cap_scope.lower()}"
        doc_ok = _build_fodder_doc(
            budget_caps=[
                {"resource_code": "fodder_equipment", "tier_scope": cap_scope, "initial_budget": 1}
            ],
            session_id=sid,
            allow_110_for_115=True,
        )
        f_ok = tmp_path / f"fodder_ok_{cap_scope}.json"
        f_ok.write_text(json.dumps(doc_ok, ensure_ascii=False, indent=2), encoding="utf-8")
        db_ok = tmp_path / f"fodder_ok_{cap_scope}.db"
        assert cli_main(["init", "--input", str(f_ok), "--db", str(db_ok)]) == 0

        capsys.readouterr()
        assert (
            cli_main(
                [
                    "plan",
                    "--db",
                    str(db_ok),
                    "--character-id",
                    "demo-char-hengdao-001",
                    "--params",
                    str(f_ok),
                    "--synthetic-demo",
                    "--json",
                ]
            )
            == 0
        )
        p_ok1 = json.loads(capsys.readouterr().out)
        assert p_ok1["recommendation_kind"] == RecommendationKind.PAID_SINGLE_STEP.value
        assert p_ok1["primary_action"]["target_equipment_id"] == "eq-hd-cand-head"
        f_alloc = p_ok1["primary_action"]["cost_allocations"][0]
        assert f_alloc["resource_code"] == "fodder_equipment"
        assert f_alloc["stock_tier_scope"] == "110"
        assert f_alloc["matched_budget_tier_scope"] == cap_scope
        assert "eq-fodder-110-a" in f_alloc["eligible_fodder_ids"]

        # Reject mismatched explicit budget scope (claiming 110 fodder charges 115 budget)
        capsys.readouterr()
        rc_fodder_mismatch = cli_main(
            [
                "feedback",
                "--db",
                str(db_ok),
                "--character-id",
                "demo-char-hengdao-001",
                "--idempotency-key",
                f"K_FODDER_BAD_SCOPE_{cap_scope}",
                "--action-type",
                "TUNE_NEXT_SLOT",
                "--equipment-id",
                "eq-hd-cand-head",
                "--add-affix",
                "outer_def:88:flat:3",
                "--tuned-count",
                "3",
                "--consume-fodder",
                "eq-fodder-110-a:115",
                "--session-id",
                sid,
            ]
        )
        assert rc_fodder_mismatch != 0
        assert "INVALID_BUDGET_ATTRIBUTION_MISMATCH" in capsys.readouterr().err

        # Consume eq-fodder-110-a via CLI feedback -> charges `cap_scope` (110 or ALL) to 0
        fb_cmd = [
            "feedback",
            "--db",
            str(db_ok),
            "--character-id",
            "demo-char-hengdao-001",
            "--idempotency-key",
            f"K_FODDER_110_{cap_scope}",
            "--action-type",
            "TUNE_NEXT_SLOT",
            "--equipment-id",
            "eq-hd-cand-head",
            "--add-affix",
            "outer_def:88:flat:3",
            "--tuned-count",
            "3",
            "--consume-fodder",
            "eq-fodder-110-a",
            "--session-id",
            sid,
            "--json",
        ]
        capsys.readouterr()
        assert cli_main(fb_cmd) == 0
        rec = json.loads(capsys.readouterr().out)
        assert rec["replayed"] is False
        assert rec["overspent_warnings"] == []

        # Retry identical CLI feedback -> replayed, no double-charge
        capsys.readouterr()
        assert cli_main(fb_cmd) == 0
        rec_retry = json.loads(capsys.readouterr().out)
        assert rec_retry["replayed"] is True

        repo = SqliteCharacterRepository(db_ok)
        consumed_eq = repo.get_equipment("eq-fodder-110-a")
        assert consumed_eq is not None
        assert consumed_eq.lifecycle_status == LifecycleStatus.CONSUMED_AS_MATERIAL
        sess = repo.get_active_session("demo-char-hengdao-001")
        assert sess is not None
        cap = sess.get_cap("fodder_equipment", cap_scope)
        assert cap is not None and cap.spent_in_session == 1 and cap.remaining_budget == 0

        # Re-plan: eq-fodder-110-b is still in bag, yet cap_scope=0 MUST stop eq-hd-cand-chest!
        capsys.readouterr()
        assert (
            cli_main(
                [
                    "plan",
                    "--db",
                    str(db_ok),
                    "--character-id",
                    "demo-char-hengdao-001",
                    "--params",
                    str(f_ok),
                    "--synthetic-demo",
                    "--json",
                ]
            )
            == 0
        )
        p_ok2 = json.loads(capsys.readouterr().out)
        assert p_ok2["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
        blk2 = next(
            b for b in p_ok2["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-chest"
        )
        assert "BLOCKED_SESSION_BUDGET_EXHAUSTED:fodder_equipment" in blk2["blocking_reasons"]

    # E) Real (non-synthetic) plan MUST ignore unverified user fodder_allowed_tiers_by_target_tier
    #    and pause with BLOCKED_FODDER_OPERATION_RULE_UNVERIFIED even if user JSON sets it!
    doc_real = _build_fodder_doc(
        budget_caps=[
            {"resource_code": "fodder_equipment", "tier_scope": "110", "initial_budget": 1}
        ],
        session_id="sess-fodder-real-gate",
        allow_110_for_115=True,
    )
    doc_real["synthetic"] = False
    doc_real["combat_params"]["is_synthetic"] = False
    f_real = tmp_path / "fodder_real_gate.json"
    f_real.write_text(json.dumps(doc_real, ensure_ascii=False, indent=2), encoding="utf-8")
    db_real = tmp_path / "fodder_real_gate.db"
    assert cli_main(["init", "--input", str(f_real), "--db", str(db_real)]) == 0
    capsys.readouterr()
    assert (
        cli_main(
            [
                "plan",
                "--db",
                str(db_real),
                "--character-id",
                "demo-char-hengdao-001",
                "--params",
                str(f_real),
                "--json",
            ]
        )
        == 0
    )
    p_real = json.loads(capsys.readouterr().out)
    assert p_real["recommendation_kind"] == RecommendationKind.HOLD_RESOURCES.value
    blk_real = next(
        b for b in p_real["blocked_actions"] if b["target_equipment_id"] == "eq-hd-cand-head"
    )
    assert "BLOCKED_FODDER_OPERATION_RULE_UNVERIFIED" in blk_real["blocking_reasons"]


def test_cli_all_stock_auto_binds_to_target_equipment_specific_budget_over_all(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When both 115 and ALL caps coexist, 115 eq spending ALL stock auto-charges 115 cap only."""
    doc = _load_hengdao_base()
    doc["resource_balances"] = [
        {"resource_code": "lvzhun_stone", "tier_scope": "ALL", "quantity": 10, "safety_floor": 1}
    ]
    doc["session"] = {
        "session_id": "sess-all-stock-both-caps",
        "goal_summary": "ALL库存 + 115/ALL共存预算优先级验证",
        "budget_caps": [
            {"resource_code": "lvzhun_stone", "tier_scope": "115", "initial_budget": 2},
            {"resource_code": "lvzhun_stone", "tier_scope": "ALL", "initial_budget": 4},
        ],
    }
    fixture_path = tmp_path / "all_stock_both_caps.json"
    fixture_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    db_path = tmp_path / "all_stock_both_caps.db"

    assert cli_main(["init", "--input", str(fixture_path), "--db", str(db_path)]) == 0

    # Omit 4th budget_tier suffix: target eq (115) automatically binds ALL stock spend to 115 cap!
    fb_cmd = [
        "feedback",
        "--db",
        str(db_path),
        "--character-id",
        "demo-char-hengdao-001",
        "--idempotency-key",
        "K_AUTO_BIND_115",
        "--action-type",
        "TUNE_NEXT_SLOT",
        "--equipment-id",
        "eq-hd-cand-head",
        "--add-affix",
        "outer_def:80:flat:3",
        "--tuned-count",
        "3",
        "--spend",
        "lvzhun_stone:ALL:2",
        "--session-id",
        "sess-all-stock-both-caps",
        "--json",
    ]
    capsys.readouterr()
    assert cli_main(fb_cmd) == 0
    rec = json.loads(capsys.readouterr().out)
    assert rec["replayed"] is False
    assert rec["overspent_warnings"] == []

    repo = SqliteCharacterRepository(db_path)
    bal_all = repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "ALL")
    assert bal_all is not None and bal_all.quantity == 8
    sess = repo.get_active_session("demo-char-hengdao-001")
    assert sess is not None
    cap_115 = sess.get_cap("lvzhun_stone", "115")
    cap_all = sess.get_cap("lvzhun_stone", "ALL")
    assert cap_115 is not None and cap_115.spent_in_session == 2 and cap_115.remaining_budget == 0
    assert cap_all is not None and cap_all.spent_in_session == 0 and cap_all.remaining_budget == 4

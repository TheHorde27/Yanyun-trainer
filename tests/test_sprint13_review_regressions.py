"""Sprint 1.3 external-review regression tests (baseline: a5c0688).

Covers all 6 Codex external review findings:
1. Real recommendation evidence gate (user synthetic=false cannot bypass RulePack evidence).
2. Active session & authorized resource/tier scope gate + separate stock/floor/session math.
3. Atomic workspace initialization & zero-side-effect duplicate character rejection.
4. Stable CLI feedback idempotency (retry replay, first-commit revision check, conflict detection).
5. Provable monotonicity / safe upper-bound requirement for HARD_STOP_LOSS + interior-peak
   counterexample (95%=90, 100%=90, intermediate legal value=110, baseline=100) + None score.
6. Actionable read-only FREE_LOADOUT_SWAP output (slot, current gear, recommended gear, set)
   in both text and JSON from the normal `plan` CLI entry.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from yanyun_optimizer.adapters.sqlite import SqliteCharacterRepository
from yanyun_optimizer.calculator import CombatParameters
from yanyun_optimizer.cli import init_workspace_from_json, run_demo_loop
from yanyun_optimizer.cli import main as cli_main
from yanyun_optimizer.domain import (
    ActionCostQuote,
    AffixPositionKind,
    BaselineMode,
    BaseStatSnapshot,
    Character,
    CostQuoteSource,
    CultivationSession,
    DomainError,
    Equipment,
    EquipmentAffix,
    FeedbackActionType,
    Loadout,
    LoadoutSlot,
    LoadoutSlotKey,
    Rarity,
    ResourceBalance,
    SessionBudgetCap,
    SessionStatus,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
)
from yanyun_optimizer.planner import (
    PlanningState,
    RecommendationKind,
    RiskProfile,
    StopLossProofScope,
    StopLossStatus,
    evaluate_transmute_correction_stop_loss,
    evaluate_tuning_stop_loss,
    generate_single_step_plan,
)
from yanyun_optimizer.rules import load_rule_pack

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples" / "synthetic"


def _quote(eq: Equipment, *, slot_idx: int, cost: int = 2) -> ActionCostQuote:
    return ActionCostQuote(
        quote_id=f"q-{eq.equipment_id}-{eq.revision_id}-{slot_idx}",
        character_id=eq.character_id,
        source=CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE,
        equipment_id=eq.equipment_id,
        applicable_equipment_revision_id=eq.revision_id,
        server="CN",
        game_version="2.9.5B",
        current_tier=eq.current_tier,
        rarity=eq.rarity,
        slot_type=eq.slot_type,
        target_slot_index=slot_idx,
        operation_type=FeedbackActionType.TUNE_NEXT_SLOT,
        costs={"lvzhun_stone": cost},
    )


def _minimal_state(
    *,
    active_session: CultivationSession | None,
    stock_qty: int = 10,
    safety_floor: int = 1,
    is_synthetic: bool = True,
    allow_synthetic_demo: bool = True,
    extra_better_head: bool = False,
    tune_pool: tuple[str, ...] = ("precision_rate", "outer_def"),
    ref_rolls: dict[str, float] | None = None,
    hard_caps: dict[str, float] | None = None,
) -> PlanningState:
    rule_pack = load_rule_pack(RULES_DIR)
    char = Character(character_id="char-r1", name="复审测试侠", active_loadout_id="L1")
    worn_head = Equipment(
        equipment_id="worn-head",
        character_id="char-r1",
        revision_id="rev-wh",
        slot_type=SlotType.HEAD,
        rarity=Rarity.GOLD,
        name="旧冠胄",
        origin_tier=115,
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),),
        tuned_count=4,
        is_fully_tuned=True,
    )
    cand_head = Equipment(
        equipment_id="cand-head",
        character_id="char-r1",
        revision_id="rev-ch",
        slot_type=SlotType.HEAD,
        rarity=Rarity.GOLD,
        name="候选冠胄",
        origin_tier=115,
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=(EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 100.0),),
        tuned_count=2,
        is_fully_tuned=False,
    )
    equips: list[Equipment] = [worn_head, cand_head]
    if extra_better_head:
        equips.append(
            Equipment(
                equipment_id="better-head",
                character_id="char-r1",
                revision_id="rev-bh",
                slot_type=SlotType.HEAD,
                rarity=Rarity.GOLD,
                name="更优冠胄",
                origin_tier=115,
                current_tier=115,
                initial_set_id="shiyu",
                unlocked_set_ids=("shiyu",),
                affixes=(
                    EquipmentAffix(AffixPositionKind.INITIAL, 0, "max_phys_atk", 260.0),
                    EquipmentAffix(
                        AffixPositionKind.TUNED, 1, "precision_rate", 12.0, unit="percent"
                    ),
                ),
                tuned_count=4,
                is_fully_tuned=True,
            )
        )
    ld = Loadout(
        loadout_id="L1",
        character_id="char-r1",
        name="横刀",
        path_id="lieshi_jun",
        martial_art_main_id="zhanxue_hengdao",
        martial_art_sub_id="shifang_modao",
        slots=(LoadoutSlot("L1", LoadoutSlotKey.HEAD, "worn-head", "shiyu"),),
    )
    snap = BaseStatSnapshot(
        snapshot_id="snap-r1",
        character_id="char-r1",
        mode=BaselineMode.DERIVED_BASE,
        bound_loadout_id="L1",
        derived_base_panel={
            "min_phys_atk": 1200.0,
            "max_phys_atk": 2000.0,
            "white_precision": 1.23,
            "white_crit": 1.20,
            "white_affinity": 0.16,
        },
    )
    params = CombatParameters(
        resistance_r=1.0,
        crit_mult_base=1.75,
        affinity_mult_base=1.35,
        affix_hard_caps=(
            hard_caps
            if hard_caps is not None
            else {"precision_rate": 0.14, "outer_def": 120.0, "affinity_rate": 0.14}
        ),
        is_synthetic=is_synthetic,
    )
    return PlanningState(
        character=char,
        equipments=tuple(equips),
        loadouts=(ld,),
        rule_pack=rule_pack,
        combat_params=params,
        base_snapshot=snap,
        resource_balances=(
            ResourceBalance("char-r1", "lvzhun_stone", "115", stock_qty, safety_floor),
        ),
        active_session=active_session,
        cost_quotes=(_quote(cand_head, slot_idx=3),),
        risk_profile=RiskProfile.AGGRESSIVE,
        now_iso="2026-11-29T00:00:00+00:00",
        candidate_equipment_ids=("cand-head",),
        candidate_tune_pools={"head": tune_pool},
        reference_roll_values=(
            ref_rolls
            if ref_rolls is not None
            else {"precision_rate": 0.12, "outer_def": 90.0, "affinity_rate": 0.12}
        ),
        allow_synthetic_demo=allow_synthetic_demo,
    )


def test_finding1_evidence_gate_pauses_real_paid_plan_when_synthetic_flags_turned_off(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding 1: Setting synthetic=false & is_synthetic=false must NOT unlock real paid plans."""
    src_doc = json.loads(
        (EXAMPLES_DIR / "hengdao_manual_entry.json").read_text(encoding="utf-8")
    )
    src_doc["synthetic"] = False
    src_doc["combat_params"]["is_synthetic"] = False
    fake_real_json = tmp_path / "hengdao_fake_real.json"
    fake_real_json.write_text(json.dumps(src_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    db_path = tmp_path / "finding1.db"
    assert cli_main(["init", "--input", str(fake_real_json), "--db", str(db_path)]) == 0
    capsys.readouterr()

    # Normal `plan` MUST pause real material consumption recommendations!
    rc = cli_main(
        [
            "plan",
            "--db",
            str(db_path),
            "--character-id",
            "demo-char-hengdao-001",
            "--params",
            str(fake_real_json),
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["recommendation_kind"] != RecommendationKind.PAID_SINGLE_STEP.value
    assert payload["primary_action"] is None
    assert len(payload["blocked_actions"]) >= 2
    for blk in payload["blocked_actions"]:
        reasons = set(blk["blocking_reasons"])
        assert "BLOCKED_PENDING_REAL_DATA_CAPTURE" in reasons
        assert "BLOCKED_UNVERIFIED_COMBAT_MATH_SCOPE" in reasons
        assert "BLOCKED_UNVERIFIED_USER_PARAMETERS" in reasons
        if blk.get("stop_loss_verdict") is not None:
            assert blk["stop_loss_verdict"]["status"] != StopLossStatus.HARD_STOP_LOSS.value

    # Explicit --synthetic-demo MUST refuse a file marked synthetic=false
    capsys.readouterr()
    rc_bad_demo = cli_main(
        [
            "plan",
            "--db",
            str(db_path),
            "--character-id",
            "demo-char-hengdao-001",
            "--params",
            str(fake_real_json),
            "--synthetic-demo",
            "--json",
        ]
    )
    assert rc_bad_demo != 0

    # Pure core planner also enforces evidence gate directly when is_synthetic=False
    sess = CultivationSession(
        session_id="s-real",
        character_id="char-r1",
        budget_caps=(SessionBudgetCap("s-real", "lvzhun_stone", "115", 4, 0),),
    )
    core_plan = generate_single_step_plan(
        _minimal_state(
            active_session=sess,
            is_synthetic=False,
            allow_synthetic_demo=False,
        )
    )
    assert core_plan.recommendation_kind != RecommendationKind.PAID_SINGLE_STEP
    assert core_plan.primary_action is None
    assert all(
        "BLOCKED_PENDING_REAL_DATA_CAPTURE" in b.blocking_reasons
        for b in core_plan.blocked_actions
    )

    # Explicit synthetic demo loop continues to work transparently
    demo_db = tmp_path / "finding1_demo.db"
    demo_out = run_demo_loop("hengdao", demo_db, rules_dir=RULES_DIR)
    assert demo_out["synthetic"] is True
    assert demo_out["plan1"]["recommendation_kind"] == RecommendationKind.PAID_SINGLE_STEP.value


def test_finding2_session_budget_gate_and_separated_stock_floor_math() -> None:
    """Finding 2: Missing ACTIVE session or unauthorized resource/tier blocks paid spending."""
    # A) No ACTIVE session -> must block paid actions & compute stock/floor/session separately
    plan_no_sess = generate_single_step_plan(_minimal_state(active_session=None))
    assert plan_no_sess.recommendation_kind == RecommendationKind.HOLD_RESOURCES
    assert plan_no_sess.primary_action is None
    assert plan_no_sess.remaining_effective_budgets["lvzhun_stone@115"] == 0
    assert any(
        "BLOCKED_NO_ACTIVE_SESSION" in b.blocking_reasons for b in plan_no_sess.blocked_actions
    )
    bd = plan_no_sess.resource_budget_breakdown["lvzhun_stone@115"]
    assert bd["stock_quantity"] == 10
    assert bd["safety_floor"] == 1
    assert bd["stock_above_floor"] == 9
    assert bd["session_authorized"] is False
    assert bd["session_remaining_budget"] is None
    assert bd["effective_available"] == 0

    # A2) CLOSED session is NOT ACTIVE -> must also block with BLOCKED_NO_ACTIVE_SESSION
    closed_sess = CultivationSession(
        session_id="s-closed",
        character_id="char-r1",
        status=SessionStatus.CLOSED,
        budget_caps=(SessionBudgetCap("s-closed", "lvzhun_stone", "115", 4, 0),),
    )
    plan_closed = generate_single_step_plan(_minimal_state(active_session=closed_sess))
    assert plan_closed.recommendation_kind == RecommendationKind.HOLD_RESOURCES
    assert any(
        "BLOCKED_NO_ACTIVE_SESSION" in b.blocking_reasons for b in plan_closed.blocked_actions
    )

    # B) ACTIVE session only authorizes a different resource (transmute_stone@115, not lvzhun_stone)
    wrong_res_sess = CultivationSession(
        session_id="s-wrong-res",
        character_id="char-r1",
        budget_caps=(SessionBudgetCap("s-wrong-res", "transmute_stone", "115", 4, 0),),
    )
    plan_wrong_res = generate_single_step_plan(_minimal_state(active_session=wrong_res_sess))
    assert plan_wrong_res.recommendation_kind == RecommendationKind.HOLD_RESOURCES
    assert plan_wrong_res.remaining_effective_budgets["lvzhun_stone@115"] == 0
    assert any(
        "BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:lvzhun_stone@115" in b.blocking_reasons
        for b in plan_wrong_res.blocked_actions
    )

    # C) ACTIVE session only authorizes a different tier scope (lvzhun_stone@105, not 115)
    wrong_tier_sess = CultivationSession(
        session_id="s-wrong-tier",
        character_id="char-r1",
        budget_caps=(SessionBudgetCap("s-wrong-tier", "lvzhun_stone", "105", 4, 0),),
    )
    plan_wrong_tier = generate_single_step_plan(_minimal_state(active_session=wrong_tier_sess))
    assert plan_wrong_tier.recommendation_kind == RecommendationKind.HOLD_RESOURCES
    assert any(
        "BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:lvzhun_stone@115" in b.blocking_reasons
        for b in plan_wrong_tier.blocked_actions
    )

    # D) Stock below floor AND missing session BOTH reported independently
    plan_both = generate_single_step_plan(
        _minimal_state(active_session=None, stock_qty=1, safety_floor=1)
    )
    blk = plan_both.blocked_actions[0]
    assert "BLOCKED_NO_ACTIVE_SESSION" in blk.blocking_reasons
    assert "BLOCKED_SAFETY_FLOOR_OR_STOCK:lvzhun_stone" in blk.blocking_reasons

    # E) Free loadout swap is STILL preserved even when there is no ACTIVE session
    plan_free = generate_single_step_plan(
        _minimal_state(active_session=None, extra_better_head=True)
    )
    assert plan_free.recommendation_kind == RecommendationKind.FREE_LOADOUT_SWAP
    assert len(plan_free.free_swap_changes) == 1
    assert plan_free.free_swap_changes[0].recommended_equipment_id == "better-head"


def test_finding3_init_rejects_duplicate_character_without_side_effects_and_rolls_back_mid_write(
    tmp_path: Path,
) -> None:
    """Finding 3: Duplicate init after feedback leaves DB intact; mid-write failure rolls back."""
    hd_json = EXAMPLES_DIR / "hengdao_manual_entry.json"
    db_path = tmp_path / "finding3_dup.db"
    assert cli_main(["init", "--input", str(hd_json), "--db", str(db_path)]) == 0

    # Feedback reduces stock 10 -> 8, rotates eq-hd-cand-head revision, books session spend 2
    assert (
        cli_main(
            [
                "feedback",
                "--db",
                str(db_path),
                "--character-id",
                "demo-char-hengdao-001",
                "--idempotency-key",
                "K_F3_STEP1",
                "--action-type",
                "TUNE_NEXT_SLOT",
                "--equipment-id",
                "eq-hd-cand-head",
                "--add-affix",
                "precision_rate:12:percent:3",
                "--tuned-count",
                "3",
                "--spend",
                "lvzhun_stone:115:2",
                "--session-id",
                "sess-hd-round-1",
            ]
        )
        == 0
    )

    repo = SqliteCharacterRepository(db_path)
    char_before = repo.get_character("demo-char-hengdao-001")
    eq_before = repo.get_equipment("eq-hd-cand-head")
    bal_before = repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115")
    sess_before = repo.get_active_session("demo-char-hengdao-001")
    quotes_before = repo.list_cost_quotes("demo-char-hengdao-001")
    assert char_before is not None and eq_before is not None
    assert bal_before is not None and bal_before.quantity == 8
    assert sess_before is not None and sess_before.budget_caps[0].spent_in_session == 2

    # Re-running init on existing character MUST reject with zero side effects!
    rc_dup = cli_main(["init", "--input", str(hd_json), "--db", str(db_path)])
    assert rc_dup != 0
    with pytest.raises(DomainError) as exc_dup:
        init_workspace_from_json(hd_json, db_path)
    assert exc_dup.value.code == "CHARACTER_ALREADY_EXISTS"

    char_after = repo.get_character("demo-char-hengdao-001")
    eq_after = repo.get_equipment("eq-hd-cand-head")
    bal_after = repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115")
    sess_after = repo.get_active_session("demo-char-hengdao-001")
    quotes_after = repo.list_cost_quotes("demo-char-hengdao-001")
    assert char_after == char_before
    assert eq_after == eq_before
    assert bal_after == bal_before
    assert sess_after == sess_before
    assert quotes_after == quotes_before

    # Mid-write failure on a brand new DB MUST roll back ALL tables cleanly
    fresh_db = tmp_path / "finding3_rollback.db"

    def _boom_mid_write(stage: str) -> None:
        if stage == "after_session":
            raise RuntimeError("injected mid-init crash")

    with pytest.raises(RuntimeError, match="injected mid-init crash"):
        init_workspace_from_json(hd_json, fresh_db, _on_stage_hook=_boom_mid_write)

    conn = sqlite3.connect(str(fresh_db))
    try:
        for table in (
            "characters",
            "equipments",
            "equipment_revisions",
            "loadouts",
            "loadout_slots",
            "base_stat_snapshots",
            "resource_balances",
            "cultivation_sessions",
            "session_budget_caps",
            "action_cost_quotes",
            "audit_events",
        ):
            cnt = int(conn.execute(f"SELECT COUNT(*) FROM {table};").fetchone()[0])
            assert cnt == 0, f"Table {table} had {cnt} leaked rows after failed init rollback!"
    finally:
        conn.close()


def test_finding4_cli_feedback_idempotent_retry_first_commit_revision_and_conflict(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding 4: Identical CLI feedback retries replay receipt; changed spend/affix conflicts."""
    hd_json = EXAMPLES_DIR / "hengdao_manual_entry.json"
    db_path = tmp_path / "finding4.db"
    assert cli_main(["init", "--input", str(hd_json), "--db", str(db_path)]) == 0

    repo = SqliteCharacterRepository(db_path)
    char0 = repo.get_character("demo-char-hengdao-001")
    eq0 = repo.get_equipment("eq-hd-cand-head")
    assert char0 is not None and eq0 is not None

    # 1) First commit with stale/wrong --expected-revision MUST fail with zero side effects
    capsys.readouterr()
    rc_bad_rev = cli_main(
        [
            "feedback",
            "--db",
            str(db_path),
            "--character-id",
            "demo-char-hengdao-001",
            "--idempotency-key",
            "K_F4_BAD_REV",
            "--action-type",
            "TUNE_NEXT_SLOT",
            "--equipment-id",
            "eq-hd-cand-head",
            "--expected-revision",
            "rev-wrong-000",
            "--add-affix",
            "precision_rate:12:percent:3",
            "--tuned-count",
            "3",
            "--spend",
            "lvzhun_stone:115:2",
            "--session-id",
            "sess-hd-round-1",
        ]
    )
    assert rc_bad_rev != 0
    assert repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115").quantity == 10  # type: ignore[union-attr]

    # 2) First valid CLI submission
    base_cmd = [
        "feedback",
        "--db",
        str(db_path),
        "--character-id",
        "demo-char-hengdao-001",
        "--idempotency-key",
        "K_F4_RETRY_1",
        "--action-type",
        "TUNE_NEXT_SLOT",
        "--equipment-id",
        "eq-hd-cand-head",
        "--add-affix",
        "precision_rate:12:percent:3",
        "--tuned-count",
        "3",
        "--spend",
        "lvzhun_stone:115:2",
        "--session-id",
        "sess-hd-round-1",
        "--json",
    ]
    capsys.readouterr()
    assert cli_main(base_cmd) == 0
    receipt1 = json.loads(capsys.readouterr().out)
    assert receipt1["replayed"] is False

    char1 = repo.get_character("demo-char-hengdao-001")
    eq1 = repo.get_equipment("eq-hd-cand-head")
    bal1 = repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115")
    sess1 = repo.get_active_session("demo-char-hengdao-001")
    assert char1 is not None and char1.state_version == char0.state_version + 1
    assert eq1 is not None and eq1.revision_id != eq0.revision_id and len(eq1.affixes) == 4
    assert bal1 is not None and bal1.quantity == 8
    assert sess1 is not None and sess1.budget_caps[0].spent_in_session == 2

    # 3) Re-run IDENTICAL CLI command + same idempotency key -> MUST replay receipt ONCE!
    capsys.readouterr()
    assert cli_main(base_cmd) == 0
    receipt2 = json.loads(capsys.readouterr().out)
    assert receipt2["replayed"] is True
    assert receipt2["feedback_id"] == receipt1["feedback_id"]
    assert receipt2["new_equipment_revision_id"] == receipt1["new_equipment_revision_id"]

    assert repo.get_character("demo-char-hengdao-001") == char1
    assert repo.get_equipment("eq-hd-cand-head") == eq1
    assert repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115") == bal1
    assert repo.get_active_session("demo-char-hengdao-001") == sess1

    # 4) Same key with modified material spend (2 -> 3) -> MUST conflict & leave state intact
    diff_spend_cmd = [x if x != "lvzhun_stone:115:2" else "lvzhun_stone:115:3" for x in base_cmd]
    capsys.readouterr()
    assert cli_main(diff_spend_cmd) != 0
    assert "IDEMPOTENCY_KEY_CONFLICT" in capsys.readouterr().err
    assert repo.get_resource_balance("demo-char-hengdao-001", "lvzhun_stone", "115") == bal1

    # 5) Same key with modified affix -> MUST conflict & leave state intact
    diff_affix_cmd = [
        x if x != "precision_rate:12:percent:3" else "crit_rate:12:percent:3" for x in base_cmd
    ]
    capsys.readouterr()
    assert cli_main(diff_affix_cmd) != 0
    assert "IDEMPOTENCY_KEY_CONFLICT" in capsys.readouterr().err
    assert repo.get_equipment("eq-hd-cand-head") == eq1


def test_finding5_hard_stop_loss_interior_peak_counterexample_non_monotonic_and_missing_score() -> (
    None
):
    """Finding 5: 95%=90 & 100%=90 but intermediate legal value=110 > baseline=100; None score."""
    rule_pack = load_rule_pack(RULES_DIR)
    cand = Equipment(
        equipment_id="eq-peak",
        character_id="char-r1",
        slot_type=SlotType.CHEST,
        rarity=Rarity.GOLD,
        name="非单调反例件",
        origin_tier=115,
        current_tier=115,
        affixes=(
            EquipmentAffix(AffixPositionKind.TUNED, 1, "hp", 800.0),
            EquipmentAffix(AffixPositionKind.TUNED, 2, "outer_def", 60.0),
            EquipmentAffix(AffixPositionKind.TUNED, 3, "min_phys_atk", 50.0),
        ),
        tuned_count=3,
        is_fully_tuned=False,
    )
    scope = StopLossProofScope(
        budget_scope={"lvzhun_stone": 4},
        time_or_cooldown_horizon_days=0.0,
        allowed_actions=("TUNE_NEXT_SLOT",),
        target_loadout_ids=("L1",),
        comparison_baseline_label="基准件(100.00)",
        covered_scope="remaining_1_tune_slot_only",
    )

    # Synthetic interior-peak score: 95% (95.0) -> 90, 100% (100.0) -> 90, mid (50.0) -> 110!
    def _interior_peak_score(eq: Equipment) -> float:
        vals = [a.value for a in eq.affixes if a.stat_id == "peak_stat"]
        if not vals:
            return 85.0
        v = vals[-1]
        if 40.0 <= v <= 60.0:
            return 110.0
        return 90.0

    params = CombatParameters(
        affix_hard_caps={"peak_stat": 100.0},
        transmute_libraries={"peak_lib": ("peak_stat", "other_stat")},
        empty_pool_reset_policy="RESET_HISTORY_KEEP_CURRENT",
        is_synthetic=True,
    )

    # A) Without monotonicity proof: MUST NOT emit HARD_STOP_LOSS even though 95%=90 & 100%=90!
    verdict_unproven = evaluate_tuning_stop_loss(
        cand,
        candidate_stat_pool=("peak_stat",),
        baseline_score=100.0,
        score_equipment_fn=_interior_peak_score,
        proof_scope=scope,
        combat_params=params,
        search_exact_coverage=True,
    )
    assert verdict_unproven.status == StopLossStatus.CONDITIONAL_STOP_WARNING
    assert verdict_unproven.provable_upper_bound_score is None
    assert any("MONOTONIC" in r for r in verdict_unproven.unverified_assumptions)

    # B) Even if caller mistakenly asserts peak_stat is monotonic, interior witness catches 110>90!
    verdict_false_claim = evaluate_tuning_stop_loss(
        cand,
        candidate_stat_pool=("peak_stat",),
        baseline_score=100.0,
        score_equipment_fn=_interior_peak_score,
        proof_scope=scope,
        combat_params=params,
        search_exact_coverage=True,
        monotonic_non_decreasing_stats=("peak_stat",),
    )
    assert verdict_false_claim.status != StopLossStatus.HARD_STOP_LOSS

    # C) Transmute stop-loss with same interior-peak function MUST also refuse HARD_STOP_LOSS
    eq_tr = Equipment(
        equipment_id="eq-peak-tr",
        character_id="char-r1",
        slot_type=SlotType.RING,
        rarity=Rarity.GOLD,
        name="非单调转律件",
        origin_tier=115,
        current_tier=115,
        affixes=(
            EquipmentAffix(AffixPositionKind.TUNED, 4, "other_stat", 10.0, is_transmuted=True),
        ),
        tuned_count=4,
        is_fully_tuned=True,
        transmute_status=TransmuteStatus.TRANSMUTED,
        transmute_history_completeness=TransmuteHistoryCompleteness.COMPLETE,
        transmuted_slot_index=4,
    )
    tr_params = CombatParameters(
        affix_hard_caps={"peak_stat": 100.0, "other_stat": 100.0},
        transmute_libraries={"peak_lib": ("peak_stat", "other_stat")},
        empty_pool_reset_policy="RESET_HISTORY_KEEP_CURRENT",
        is_synthetic=True,
    )
    tr_verdict = evaluate_transmute_correction_stop_loss(
        eq_tr,
        library_id="peak_lib",
        transmuted_slot_index=4,
        baseline_score=100.0,
        score_equipment_fn=_interior_peak_score,
        proof_scope=StopLossProofScope(
            budget_scope={"transmute_stone": 1},
            time_or_cooldown_horizon_days=0.0,
            allowed_actions=("TRANSMUTE_CORRECTION",),
            target_loadout_ids=("L1",),
            comparison_baseline_label="基准件(100.00)",
            covered_scope="single_step",
        ),
        rule_pack=rule_pack,
        combat_params=tr_params,
        budget_transmute_stones=1,
    )
    assert tr_verdict.status == StopLossStatus.CONDITIONAL_STOP_WARNING

    # D) Missing / None score MUST degrade to CONDITIONAL_STOP_WARNING (never coerce None -> 0.0)
    def _missing_score(_eq: Equipment) -> float | None:
        return None

    verdict_missing = evaluate_tuning_stop_loss(
        cand,
        candidate_stat_pool=("peak_stat",),
        baseline_score=100.0,
        score_equipment_fn=_missing_score,
        proof_scope=scope,
        combat_params=params,
        search_exact_coverage=True,
        monotonic_non_decreasing_stats=("peak_stat",),
    )
    assert verdict_missing.status == StopLossStatus.CONDITIONAL_STOP_WARNING
    assert "SCORE_MISSING_OR_UNDEFINED" in verdict_missing.unverified_assumptions

    # E) Non-monotonic affinity_rate in planner stop-loss degrades to CONDITIONAL_STOP_WARNING
    sess = CultivationSession(
        session_id="s-aff",
        character_id="char-r1",
        budget_caps=(SessionBudgetCap("s-aff", "lvzhun_stone", "115", 4, 0),),
    )
    plan_aff = generate_single_step_plan(
        _minimal_state(
            active_session=sess,
            tune_pool=("affinity_rate", "outer_def"),
        )
    )
    assert len(plan_aff.stop_loss_verdicts) == 1
    assert plan_aff.stop_loss_verdicts[0].status != StopLossStatus.HARD_STOP_LOSS

    # F) Explicit provable_upper_bound_fn over entire legal interval [0, cap]
    v_oracle_high = evaluate_tuning_stop_loss(
        cand,
        candidate_stat_pool=("peak_stat",),
        baseline_score=100.0,
        score_equipment_fn=_interior_peak_score,
        proof_scope=scope,
        combat_params=params,
        search_exact_coverage=True,
        provable_upper_bound_fn=lambda _eq, _iv: 110.0,
    )
    assert v_oracle_high.status == StopLossStatus.CONDITIONAL_STOP_WARNING
    assert v_oracle_high.provable_upper_bound_score == 110.0

    v_oracle_safe = evaluate_tuning_stop_loss(
        cand,
        candidate_stat_pool=("peak_stat",),
        baseline_score=100.0,
        score_equipment_fn=_interior_peak_score,
        proof_scope=scope,
        combat_params=params,
        search_exact_coverage=True,
        provable_upper_bound_fn=lambda _eq, _iv: 98.0,
    )
    assert v_oracle_safe.status == StopLossStatus.HARD_STOP_LOSS
    assert v_oracle_safe.provable_upper_bound_score == 98.0


def test_finding6_normal_plan_outputs_actionable_readonly_free_swap_in_text_and_json(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding 6: After Hengdao feedback, normal `plan` outputs slot/current/recommended/set."""
    hd_json = EXAMPLES_DIR / "hengdao_manual_entry.json"
    db_path = tmp_path / "finding6.db"
    assert cli_main(["init", "--input", str(hd_json), "--db", str(db_path)]) == 0

    # Feedback gives eq-hd-cand-head +12% precision_rate, making it strictly superior to worn head
    assert (
        cli_main(
            [
                "feedback",
                "--db",
                str(db_path),
                "--character-id",
                "demo-char-hengdao-001",
                "--idempotency-key",
                "K_F6_STEP1",
                "--action-type",
                "TUNE_NEXT_SLOT",
                "--equipment-id",
                "eq-hd-cand-head",
                "--add-affix",
                "precision_rate:12:percent:3",
                "--tuned-count",
                "3",
                "--spend",
                "lvzhun_stone:115:2",
                "--session-id",
                "sess-hd-round-1",
            ]
        )
        == 0
    )

    # 1) Normal `plan` TEXT output contains slot, current gear, recommended gear, and selected set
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
                str(hd_json),
            ]
        )
        == 0
    )
    text_out = capsys.readouterr().out
    assert "FREE_LOADOUT_SWAP" in text_out
    assert "head" in text_out
    assert "eq-hd-head-worn" in text_out
    assert "eq-hd-cand-head" in text_out
    assert "shiyu" in text_out

    # 2) Normal `plan` JSON output contains structured free_swap_changes & read-only marker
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
                str(hd_json),
                "--json",
            ]
        )
        == 0
    )
    json_out = json.loads(capsys.readouterr().out)
    assert json_out["recommendation_kind"] == RecommendationKind.FREE_LOADOUT_SWAP.value
    assert json_out["free_swap_read_only"] is True
    changes = json_out["free_swap_changes"]
    assert len(changes) == 1
    assert changes[0]["slot_key"] == "head"
    assert changes[0]["current_equipment_id"] == "eq-hd-head-worn"
    assert changes[0]["current_selected_set_id"] == "shiyu"
    assert changes[0]["recommended_equipment_id"] == "eq-hd-cand-head"
    assert changes[0]["recommended_selected_set_id"] == "shiyu"

    # 3) Plan MUST stay strictly read-only: persisted loadout in SQLite still equips worn head!
    repo = SqliteCharacterRepository(db_path)
    ld = repo.get_loadout("L-HENGDAO-MAIN")
    assert ld is not None
    head_slot = next(s for s in ld.slots if s.slot_key == LoadoutSlotKey.HEAD)
    assert head_slot.equipment_id == "eq-hd-head-worn"

"""Sprint 1.4 passive OCR parsing, [转] conservative gating, and soft-fingerprint matching tests.

Covers:
- AC-004: Duplicate/similar screenshot disambiguation (no silent merge; create/update/ignore).
- AC-005: Identical-affix distinct physical equipments coexist with independent UUIDv7 IDs.
- AC-006: Same equipment evolving over time (update existing retains ID + appends revision).
- AC-007: Manual OCR correction persists corrected values AND raw OCR + correction_diff audit.
- AC-008: OCR unavailable/disabled gracefully degrades to full manual draft without error.
- AC-045: Detecting [转] only records TRANSMUTED + slot_index; history & cooldown stay UNKNOWN.
- Oblique-angle box DP pairing and conservative Levenshtein fuzzy matching (no ambiguous guesses).
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from yanyun_optimizer.adapters.ocr import (
    DisabledOcrProvider,
    OcrEngineStatus,
    OcrRawResult,
    OcrTextBox,
    parse_equipment_screenshot,
    parse_ocr_result_to_draft,
)
from yanyun_optimizer.adapters.sqlite import SqliteCharacterRepository
from yanyun_optimizer.domain import (
    AffixPositionKind,
    Character,
    CooldownEvidence,
    Equipment,
    EquipmentAffix,
    ImportResolutionAction,
    MatchKind,
    Rarity,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
    match_equipment_candidates,
)


class _StubOcrProvider:
    """Deterministic local OCR test double returning structured bounding boxes."""

    def __init__(self, boxes: tuple[OcrTextBox, ...]) -> None:
        self._boxes = boxes

    def status(self) -> OcrEngineStatus:
        return OcrEngineStatus(available=True, provider_name="stub_local_ocr", reason="test")

    def recognize_image(self, image_bytes: bytes) -> OcrRawResult:
        return OcrRawResult(
            ocr_available=True,
            provider_name="stub_local_ocr",
            provider_reason="test",
            boxes=self._boxes,
            raw_lines=tuple(b.text for b in self._boxes),
        )


def _make_tiny_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(24, 32, 36)).save(buf, format="PNG")
    return buf.getvalue()


def test_oblique_dp_pairing_conservative_fuzzy_and_transmute_marker_ac045() -> None:
    """Oblique tilted boxes pair accurately, [转] keeps history/cooldown UNKNOWN (AC-045)."""
    # Simulate slightly tilted screenshot where right-side values shift down by ~8px
    boxes = (
        OcrTextBox("时雨冠胄·绝", (20, 10, 180, 34), 0.96),
        OcrTextBox("115阶 金装 冠胄", (20, 40, 210, 62), 0.95),
        OcrTextBox("套装：时雨", (20, 68, 140, 90), 0.95),
        # Initial affix (tilted label + value boxes)
        OcrTextBox("最小外功攻击", (20, 110, 140, 132), 0.94),
        OcrTextBox("+60", (240, 117, 300, 139), 0.97),
        # Tuned slot 1 with minor OCR typo ("最大外功攻南" -> conservative distance-1 match)
        OcrTextBox("最大外功攻南", (20, 145, 145, 167), 0.88),
        OcrTextBox("+95", (240, 152, 300, 174), 0.96),
        # Tuned slot 2 with [转] marker
        OcrTextBox("[转]会心率", (20, 180, 140, 202), 0.93),
        OcrTextBox("+11.5%", (240, 188, 315, 210), 0.95),
        # Unrecognized noisy line must NOT be fabricated into a fake affix
        OcrTextBox("神秘未知乱码 999", (20, 220, 180, 242), 0.60),
    )
    draft = parse_equipment_screenshot(
        _make_tiny_png(),
        filename="head_tilted.png",
        provider=_StubOcrProvider(boxes),
    )

    assert draft.ocr_available is True
    assert draft.provider_name == "stub_local_ocr"
    assert draft.slot_type == SlotType.HEAD.value
    assert draft.rarity == Rarity.GOLD.value
    assert draft.current_tier == 115
    assert draft.initial_set_id == "shiyu"
    assert len(draft.affixes) == 3

    stat_map = {a.stat_id: a for a in draft.affixes}
    assert stat_map["min_phys_atk"].position_kind == AffixPositionKind.INITIAL.value
    assert stat_map["min_phys_atk"].value == 60.0
    assert stat_map["max_phys_atk"].value == 95.0
    assert stat_map["max_phys_atk"].corrected_from == "最大外功攻南"
    assert stat_map["crit_rate"].value == 11.5
    assert stat_map["crit_rate"].unit == "percent"
    assert stat_map["crit_rate"].is_transmuted is True

    # AC-045 hard safety boundary: [转] ONLY records TRANSMUTED + slot_index;
    # history completeness and cooldown evidence MUST stay independent & UNKNOWN!
    assert draft.transmute_status == TransmuteStatus.TRANSMUTED.value
    assert draft.transmuted_slot_index == stat_map["crit_rate"].slot_index
    assert (
        draft.transmute_history_completeness
        == TransmuteHistoryCompleteness.PARTIAL_OR_UNKNOWN.value
    )
    assert draft.cooldown_evidence == CooldownEvidence.UNKNOWN.value
    assert any("转律历史" in w or "冷却" in w for w in draft.warnings)
    assert any("神秘未知乱码" in line for line in draft.unparsed_lines)


def test_screenshot_without_transmute_marker_never_assumes_never_transmuted() -> None:
    """Screenshot lacking [转] MUST keep transmute_status=UNKNOWN (never CONFIRMED_NEVER)."""
    raw = OcrRawResult(
        ocr_available=True,
        provider_name="stub_local_ocr",
        provider_reason="test",
        boxes=(
            OcrTextBox("飞隼金环", (10, 10, 120, 32), 0.95),
            OcrTextBox("115阶 金装 环", (10, 40, 160, 62), 0.95),
            OcrTextBox("最大外功攻击 +102", (10, 80, 220, 102), 0.95),
            OcrTextBox("会意率 +8.5%", (10, 115, 220, 137), 0.95),
        ),
        raw_lines=("飞隼金环", "115阶 金装 环", "最大外功攻击 +102", "会意率 +8.5%"),
    )
    draft = parse_ocr_result_to_draft(raw)
    assert draft.slot_type == SlotType.RING.value
    assert draft.initial_set_id == "feisun"
    assert draft.transmute_status == TransmuteStatus.UNKNOWN.value
    assert (
        draft.transmute_history_completeness
        == TransmuteHistoryCompleteness.PARTIAL_OR_UNKNOWN.value
    )
    assert draft.cooldown_evidence == CooldownEvidence.UNKNOWN.value


def test_disabled_ocr_provider_degrades_gracefully_for_manual_entry_ac008() -> None:
    """AC-008: Unavailable/disabled OCR returns editable manual draft with zero error."""
    draft = parse_equipment_screenshot(
        _make_tiny_png(),
        filename="manual_fallback.png",
        provider=DisabledOcrProvider(reason="RAPIDOCR_UNAVAILABLE_ON_PY315"),
    )
    assert draft.ocr_available is False
    assert draft.provider_name == "disabled"
    assert "RAPIDOCR_UNAVAILABLE_ON_PY315" in draft.provider_reason
    assert draft.affixes == ()
    assert draft.transmute_status == TransmuteStatus.UNKNOWN.value
    assert draft.cooldown_evidence == CooldownEvidence.UNKNOWN.value
    assert any("手录" in w or "手动" in w for w in draft.warnings)


def test_soft_fingerprint_matching_and_confirm_import_ac004_ac005_ac006_ac007(
    tmp_path: Path,
) -> None:
    """AC-004~007: Duplicate detection, identical coexistence, evolution update, correction diff."""
    db_path = tmp_path / "import_matching.db"
    repo = SqliteCharacterRepository(db_path)
    char = repo.save_character(Character(character_id="char-imp-1", name="导入测试侠客"))

    base_eq = repo.save_equipment(
        Equipment(
            equipment_id="eq-head-base-1",
            character_id=char.character_id,
            slot_type=SlotType.HEAD,
            rarity=Rarity.GOLD,
            name="时雨冠胄 H",
            origin_tier=115,
            current_tier=115,
            initial_set_id="shiyu",
            unlocked_set_ids=("shiyu",),
            affixes=(
                EquipmentAffix(AffixPositionKind.INITIAL, 0, "min_phys_atk", 60.0),
                EquipmentAffix(AffixPositionKind.TUNED, 1, "max_phys_atk", 95.0),
                EquipmentAffix(AffixPositionKind.TUNED, 2, "outer_def", 80.0),
            ),
            tuned_count=2,
            is_fully_tuned=False,
        )
    )

    # 1) Exact duplicate candidate detection (AC-004)
    dup_draft = Equipment(
        equipment_id="draft-dup",
        character_id=char.character_id,
        slot_type=SlotType.HEAD,
        rarity=Rarity.GOLD,
        name="时雨冠胄 H",
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=base_eq.affixes,
        tuned_count=2,
    )
    matches_dup = match_equipment_candidates(dup_draft, (base_eq,))
    assert len(matches_dup) == 1
    assert matches_dup[0].equipment_id == base_eq.equipment_id
    assert matches_dup[0].match_kind == MatchKind.EXACT_DUPLICATE
    assert matches_dup[0].similarity_score >= 0.99

    # AC-004 IGNORE_DUPLICATE: zero equipment mutation, zero state_version bump, audit kept
    ver_before_ignore = repo.get_character(char.character_id)
    assert ver_before_ignore is not None
    ignore_res = repo.confirm_equipment_import(
        character_id=char.character_id,
        resolution_action=ImportResolutionAction.IGNORE_DUPLICATE,
        equipment=None,
        target_equipment_id=base_eq.equipment_id,
        raw_ocr_draft={"name": "时雨冠胄 H", "tuned_count": 2},
    )
    assert ignore_res["resolution_action"] == ImportResolutionAction.IGNORE_DUPLICATE.value
    assert len(repo.list_equipments(char.character_id)) == 1
    ver_after_ignore = repo.get_character(char.character_id)
    assert ver_after_ignore is not None
    assert ver_after_ignore.state_version == ver_before_ignore.state_version

    # AC-005 CREATE_NEW with identical affixes -> distinct UUIDv7 ID coexists!
    create_res = repo.confirm_equipment_import(
        character_id=char.character_id,
        resolution_action=ImportResolutionAction.CREATE_NEW,
        equipment=dup_draft,
        raw_ocr_draft={"name": "时雨冠胄 H（误识）", "tuned_count": 2},
    )
    new_eq_id = create_res["equipment_id"]
    assert new_eq_id != base_eq.equipment_id
    assert new_eq_id.split("-")[2].startswith("7")
    assert len(repo.list_equipments(char.character_id)) == 2

    # AC-006 EVOLVED_SAME_ITEM (same base + newly tuned slot 3) -> UPDATE_EXISTING retains ID
    # and records a new equipment_revision + AC-007 raw OCR vs corrected diff!
    evolved_eq = Equipment(
        equipment_id="draft-evolved",
        character_id=char.character_id,
        slot_type=SlotType.HEAD,
        rarity=Rarity.GOLD,
        name="时雨冠胄 H",
        origin_tier=115,
        current_tier=115,
        initial_set_id="shiyu",
        unlocked_set_ids=("shiyu",),
        affixes=(
            *base_eq.affixes,
            EquipmentAffix(AffixPositionKind.TUNED, 3, "precision_rate", 12.0, unit="percent"),
        ),
        tuned_count=3,
        is_fully_tuned=False,
    )
    matches_evolved = match_equipment_candidates(evolved_eq, (base_eq,))
    assert len(matches_evolved) == 1
    assert matches_evolved[0].match_kind == MatchKind.EVOLVED_SAME_ITEM

    raw_ocr_snapshot = {
        "name": "时雨冠胄 H",
        "slot_type": "head",
        "current_tier": 115,
        "tuned_count": 3,
        "affixes": [
            {"position_kind": "INITIAL", "slot_index": 0, "stat_id": "min_phys_atk", "value": 60.0},
            {"position_kind": "TUNED", "slot_index": 1, "stat_id": "max_phys_atk", "value": 95.0},
            {"position_kind": "TUNED", "slot_index": 2, "stat_id": "outer_def", "value": 80.0},
            {"position_kind": "TUNED", "slot_index": 3, "stat_id": "precision_rate", "value": 1.2},
        ],
    }
    upd_res = repo.confirm_equipment_import(
        character_id=char.character_id,
        resolution_action=ImportResolutionAction.UPDATE_EXISTING,
        equipment=evolved_eq,
        target_equipment_id=base_eq.equipment_id,
        raw_ocr_draft=raw_ocr_snapshot,
    )
    assert upd_res["equipment_id"] == base_eq.equipment_id
    assert upd_res["revision_id"] != base_eq.revision_id
    assert "affixes" in upd_res["correction_diff"]

    reloaded = repo.get_equipment(base_eq.equipment_id)
    assert reloaded is not None
    assert reloaded.tuned_count == 3
    assert any(a.stat_id == "precision_rate" and a.value == 12.0 for a in reloaded.affixes)
    revs = repo.list_equipment_revisions(base_eq.equipment_id)
    assert len(revs) >= 2
    assert revs[-1].previous_revision_id == base_eq.revision_id

    import_records = repo.list_import_records(char.character_id)
    assert len(import_records) == 3
    latest_rec = import_records[0]
    assert latest_rec.payload["resolution_action"] == ImportResolutionAction.UPDATE_EXISTING.value
    assert latest_rec.payload["raw_ocr_draft"] == raw_ocr_snapshot
    assert "affixes" in latest_rec.payload["correction_diff"]

"""Deterministic oblique-box DP pairing, conservative fuzzy matching, and [转] parser.

Design notes:
- Oblique-angle box pairing concept inspired by MIT `yanyun-gradecalc` (`ocr.py`) and conservative
  Levenshtein affix matching inspired by MIT `yysls-equip-exporter` (`parser.rs`), implemented
  100% independently in pure Python with original Chinese lexicon.
- Enforces AC-045 hard boundary: detecting `[转]` ONLY marks `transmute_status=TRANSMUTED` and
  `transmuted_slot_index`; `transmute_history_completeness` and `cooldown_evidence` ALWAYS stay
  independent (`PARTIAL_OR_UNKNOWN` / `UNKNOWN`).
- Never hallucinates values on ambiguous or unreadable lines; emits `unparsed_lines` + `warnings`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from statistics import median

from yanyun_optimizer.adapters.ocr.models import (
    EquipmentImportDraft,
    OcrRawResult,
    OcrTextBox,
    ParsedAffixDraft,
)
from yanyun_optimizer.domain import (
    AffixPositionKind,
    CooldownEvidence,
    Rarity,
    SlotType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
    new_uuid7,
)

# Original Chinese stat label lexicon: canonical label -> (stat_id, default_unit)
STAT_LEXICON: dict[str, tuple[str, str]] = {
    "最小外功攻击": ("min_phys_atk", "flat"),
    "小外功攻击": ("min_phys_atk", "flat"),
    "最小外功": ("min_phys_atk", "flat"),
    "小外": ("min_phys_atk", "flat"),
    "最大外功攻击": ("max_phys_atk", "flat"),
    "大外功攻击": ("max_phys_atk", "flat"),
    "最大外功": ("max_phys_atk", "flat"),
    "大外": ("max_phys_atk", "flat"),
    "精准率": ("precision_rate", "percent"),
    "会心率": ("crit_rate", "percent"),
    "会意率": ("affinity_rate", "percent"),
    "直接会心率": ("direct_crit_rate", "percent"),
    "直接会意率": ("direct_affinity_rate", "percent"),
    "外功穿透": ("phys_pen", "flat"),
    "属攻穿透": ("elem_pen", "flat"),
    "劲": ("jin", "flat"),
    "敏": ("min", "flat"),
    "势": ("shi", "flat"),
    "体": ("ti", "flat"),
    "御": ("yu", "flat"),
    "气血上限": ("hp", "flat"),
    "最大气血": ("hp", "flat"),
    "气血": ("hp", "flat"),
    "外功防御": ("outer_def", "flat"),
    "外防": ("outer_def", "flat"),
    "全武学增效": ("all_martial_dmg", "percent"),
    "首领增伤": ("boss_dmg", "percent"),
    "对首领单位增伤": ("boss_dmg", "percent"),
    "全奇术增伤": ("all_mystic_dmg_bonus", "percent"),
    "奇术增伤": ("all_mystic_dmg_bonus", "percent"),
    "横刀武学增效": ("weapon_dmg", "percent"),
    "陌刀武学增效": ("weapon_dmg", "percent"),
    "剑武学增效": ("weapon_dmg", "percent"),
    "枪武学增效": ("weapon_dmg", "percent"),
    "扇武学增效": ("weapon_dmg", "percent"),
    "伞武学增效": ("weapon_dmg", "percent"),
    "双刀武学增效": ("weapon_dmg", "percent"),
    "绳镖武学增效": ("weapon_dmg", "percent"),
    "拳甲武学增效": ("weapon_dmg", "percent"),
    "鸣金攻击": ("elem_atk", "flat"),
    "最大鸣金攻击": ("elem_atk", "flat"),
    "裂石攻击": ("elem_atk", "flat"),
    "最大裂石攻击": ("elem_atk", "flat"),
    "牵丝攻击": ("elem_atk", "flat"),
    "破竹攻击": ("elem_atk", "flat"),
    "无相攻击": ("elem_atk", "flat"),
    "最大无相攻击": ("elem_atk", "flat"),
    "属攻": ("elem_atk", "flat"),
    "会心伤害": ("crit_dmg_bonus", "percent"),
    "会意伤害": ("affinity_dmg_bonus", "percent"),
    "定音技能增伤": ("dingyin_skill_mult", "percent"),
}

SLOT_KEYWORDS: tuple[tuple[str, SlotType, str | None], ...] = (
    ("横刀", SlotType.WEAPON, "hengdao"),
    ("陌刀", SlotType.WEAPON, "modao"),
    ("双刀", SlotType.WEAPON, "dual_blades"),
    ("绳镖", SlotType.WEAPON, "rope_dart"),
    ("拳甲", SlotType.WEAPON, "gauntlet"),
    ("长剑", SlotType.WEAPON, "sword"),
    ("长枪", SlotType.WEAPON, "spear"),
    ("唐横刀", SlotType.WEAPON, "hengdao"),
    ("剑", SlotType.WEAPON, "sword"),
    ("枪", SlotType.WEAPON, "spear"),
    ("扇", SlotType.WEAPON, "fan"),
    ("伞", SlotType.WEAPON, "umbrella"),
    ("弓", SlotType.BOW, None),
    ("射玦", SlotType.THUMB_RING, None),
    ("扳指", SlotType.THUMB_RING, None),
    ("冠胄", SlotType.HEAD, None),
    ("头盔", SlotType.HEAD, None),
    ("冠", SlotType.HEAD, None),
    ("胸甲", SlotType.CHEST, None),
    ("护胸", SlotType.CHEST, None),
    ("胫甲", SlotType.LEG, None),
    ("护腿", SlotType.LEG, None),
    ("腕甲", SlotType.WRIST, None),
    ("护腕", SlotType.WRIST, None),
    ("金环", SlotType.RING, None),
    ("玉环", SlotType.RING, None),
    ("环", SlotType.RING, None),
    ("玉佩", SlotType.PENDANT, None),
    ("金佩", SlotType.PENDANT, None),
    ("佩", SlotType.PENDANT, None),
)

SET_KEYWORDS: dict[str, str] = {
    "时雨": "shiyu",
    "断岳": "duanyue",
    "飞隼": "feisun",
    "玉斗": "yudou",
    "寒天": "hantian",
    "烟柳": "yanliu",
    "桂月": "guiyue",
    "浣花": "huanhua",
    "易水": "yishui",
    "流云": "liuyun",
    "裁云": "caiyun",
    "倾觞": "qingshang",
    "寒芒": "hanmang",
    "岳山倾": "yueshanqing",
}

_VALUE_ONLY_RE = re.compile(r"^[+＋-]?\s*\d+(?:\.\d+)?\s*[%％]?$")
_INLINE_AFFIX_RE = re.compile(
    r"^(?P<prefix>(?:[\[【(（]?\s*(?:转|转律|定音|初始)\s*[\]】)）]?\s*)*)"
    r"(?P<label>[\u4e00-\u9fffA-Za-z_·]+?)\s*[:：]?\s*"
    r"(?P<sign>[+＋-])?\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>[%％])?$"
)
_TIER_RE = re.compile(r"(?P<tier>115|110|105|100|96|91|86|81|71|61)\s*阶")
_CRAFT_SCORE_RE = re.compile(r"造诣\s*[:：]?\s*(\d+)")
_TRANSMUTE_MARK_RE = re.compile(r"[\[【(（]\s*转(?:律)?\s*[\]】)）]|^转\s+")
_DINGYIN_MARK_RE = re.compile(r"[\[【(（]?\s*定音\s*[\]】)）]?")

_FULLWIDTH_TRANS = str.maketrans(
    {
        "．": ".",
        "。": ".",
        "％": "%",
        "＋": "+",
        "－": "-",
        "：": ":",
        "［": "[",
        "］": "]",
        "（": "(",
        "）": ")",
        "\u3000": " ",
    }
)


def normalize_ocr_line(text: str) -> str:
    """Normalize OCR spacing and full-width symbols (e.g. Windows WinRT CJK spacing)."""
    s = text.translate(_FULLWIDTH_TRANS).strip()
    # Collapse spaces between CJK characters or CJK and punctuation
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[:\[【(\]])", "", s)
    s = re.sub(r"(?<=[:\[【(])\s+(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\]】)])", "", s)
    s = re.sub(r"(?<=[\]】)])\s+(?=[\u4e00-\u9fff])", "", s)
    # Collapse spaces inside numbers, decimals, signs, and '115 阶'
    s = re.sub(r"(?<=[+-])\s+(?=\d)", "", s)
    s = re.sub(r"(?<=\d)\s+(?=[\d.%阶])", "", s)
    s = re.sub(r"(?<=\.)\s+(?=\d)", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def fuzzy_match_stat_label(raw_label: str) -> tuple[str | None, str | None, str | None]:
    """Conservative lexicon lookup returning `(stat_id, default_unit, corrected_from)`.

    Exact hits return `corrected_from=None`. Fuzzy hits require strict edit-distance bounds AND
    a unique winner (ambiguous ties are rejected so we never fabricate an affix).
    """
    cleaned = raw_label.strip().replace(" ", "")
    if not cleaned:
        return None, None, None
    if cleaned in STAT_LEXICON:
        sid, unit = STAT_LEXICON[cleaned]
        return sid, unit, None

    # Do not fuzzy-guess single-character noisy labels
    if len(cleaned) < 2:
        return None, None, None

    max_dist = 1 if len(cleaned) < 5 else 2
    best_dist = max_dist + 1
    best_matches: list[tuple[str, str, str]] = []
    for canonical, (sid, unit) in STAT_LEXICON.items():
        if abs(len(canonical) - len(cleaned)) > max_dist:
            continue
        dist = _levenshtein(cleaned, canonical)
        if dist < best_dist:
            best_dist = dist
            best_matches = [(canonical, sid, unit)]
        elif dist == best_dist:
            best_matches.append((canonical, sid, unit))

    if best_dist <= max_dist:
        unique_stat_ids = {(sid, unit) for _, sid, unit in best_matches}
        if len(unique_stat_ids) == 1:
            _, sid, unit = best_matches[0]
            return sid, unit, cleaned
    return None, None, None


def pair_oblique_text_boxes(boxes: Sequence[OcrTextBox]) -> tuple[tuple[str, float], ...]:
    """Pair left-column labels with right-column numeric values under oblique screenshot tilt.

    Uses a deterministic dynamic-programming monotone assignment over left-column label boxes
    and right-column numeric value boxes, estimating global vertical tilt drift (`dy/dx`) first.
    Returns `(merged_line_text, avg_confidence)` sorted top-to-bottom.
    """
    if not boxes:
        return ()

    sorted_boxes = sorted(boxes, key=lambda b: (b.cy, b.bbox[0]))
    median_h = median(b.height for b in sorted_boxes)
    row_tol = max(14.0, median_h * 0.95)

    value_indices: list[int] = []
    non_value_indices: list[int] = []
    for idx, b in enumerate(sorted_boxes):
        txt = normalize_ocr_line(b.text)
        if _VALUE_ONLY_RE.match(txt):
            value_indices.append(idx)
        else:
            non_value_indices.append(idx)

    if not value_indices or not non_value_indices:
        return tuple((b.text.strip(), b.confidence) for b in sorted_boxes if b.text.strip())

    # Estimate oblique tilt slope dy/dx from nearby (left label, right value) pairs
    slopes: list[float] = []
    for li in non_value_indices:
        lb = sorted_boxes[li]
        for vi in value_indices:
            vb = sorted_boxes[vi]
            dx = vb.cx - lb.cx
            dy = vb.cy - lb.cy
            if dx > median_h * 1.5 and abs(dy) <= row_tol * 1.4:
                slopes.append(dy / dx)
    est_slope = median(slopes) if slopes else 0.0
    # Clamp tilt slope to realistic oblique photo angles (~ +/- 14 degrees)
    est_slope = max(-0.25, min(0.25, est_slope))

    # Monotone DP matching between left label candidates and value-only boxes
    left_labels = sorted(non_value_indices, key=lambda i: sorted_boxes[i].cy)
    right_vals = sorted(value_indices, key=lambda i: sorted_boxes[i].cy)
    n_l = len(left_labels)
    n_r = len(right_vals)

    # dp[i][j] = (max_pairs, min_total_residual) matching prefixes left_labels[:i], right_vals[:j]
    dp: list[list[tuple[int, float]]] = [[(0, 0.0) for _ in range(n_r + 1)] for _ in range(n_l + 1)]
    choice: list[list[int]] = [[0 for _ in range(n_r + 1)] for _ in range(n_l + 1)]
    # choice: 1 = skip left, 2 = skip right, 3 = pair (i-1, j-1)

    def _better(a: tuple[int, float], b: tuple[int, float]) -> bool:
        if a[0] != b[0]:
            return a[0] > b[0]
        return a[1] < b[1]

    for i in range(1, n_l + 1):
        lb = sorted_boxes[left_labels[i - 1]]
        for j in range(1, n_r + 1):
            vb = sorted_boxes[right_vals[j - 1]]
            best = dp[i - 1][j]
            act = 1
            if _better(dp[i][j - 1], best):
                best = dp[i][j - 1]
                act = 2

            dx = vb.cx - lb.cx
            expected_cy = lb.cy + est_slope * dx
            residual = abs(vb.cy - expected_cy)
            if dx > 0 and residual <= row_tol:
                prev_cnt, prev_res = dp[i - 1][j - 1]
                cand = (prev_cnt + 1, prev_res + residual)
                if _better(cand, best):
                    best = cand
                    act = 3

            dp[i][j] = best
            choice[i][j] = act

    paired_map: dict[int, int] = {}
    used_vals: set[int] = set()
    ci, cj = n_l, n_r
    while ci > 0 and cj > 0:
        act = choice[ci][cj]
        if act == 3:
            l_idx = left_labels[ci - 1]
            r_idx = right_vals[cj - 1]
            paired_map[l_idx] = r_idx
            used_vals.add(r_idx)
            ci -= 1
            cj -= 1
        elif act == 1:
            ci -= 1
        else:
            cj -= 1

    output: list[tuple[float, str, float]] = []
    for idx, b in enumerate(sorted_boxes):
        if idx in used_vals:
            continue
        txt = b.text.strip()
        if not txt:
            continue
        if idx in paired_map:
            vb = sorted_boxes[paired_map[idx]]
            merged = f"{txt} {vb.text.strip()}"
            avg_conf = round((b.confidence + vb.confidence) / 2.0, 4)
            output.append((b.cy, merged, avg_conf))
        else:
            output.append((b.cy, txt, round(b.confidence, 4)))

    output.sort(key=lambda item: item[0])
    return tuple((text, conf) for _, text, conf in output)


def _detect_slot_and_weapon(full_text: str) -> tuple[SlotType, str | None]:
    for kw, stype, wsub in SLOT_KEYWORDS:
        if kw in full_text:
            return stype, wsub
    return SlotType.HEAD, None


def _detect_rarity(full_text: str) -> Rarity:
    if "金" in full_text or "绝世" in full_text or "传说" in full_text:
        return Rarity.GOLD
    if "紫" in full_text or "史诗" in full_text:
        return Rarity.PURPLE
    if "蓝" in full_text:
        return Rarity.BLUE
    return Rarity.GOLD


def _detect_set_ids(full_text: str) -> tuple[str | None, tuple[str, ...]]:
    found: list[str] = []
    for cn_name, set_id in SET_KEYWORDS.items():
        if cn_name in full_text and set_id not in found:
            found.append(set_id)
    if not found:
        return None, ()
    return found[0], tuple(found)


def parse_ocr_result_to_draft(
    raw: OcrRawResult,
    *,
    image_sha256: str | None = None,
    filename: str | None = None,
) -> EquipmentImportDraft:
    """Convert raw OCR result into an editable pending-confirmation EquipmentImportDraft."""
    draft_id = new_uuid7()
    if not raw.ocr_available:
        reason_text = raw.provider_reason or "OCR_ENGINE_UNAVAILABLE"
        return EquipmentImportDraft(
            draft_id=draft_id,
            image_sha256=image_sha256,
            filename=filename,
            ocr_available=False,
            provider_name=raw.provider_name,
            provider_reason=reason_text,
            name="",
            slot_type=SlotType.HEAD.value,
            weapon_subtype=None,
            rarity=Rarity.GOLD.value,
            origin_tier=None,
            current_tier=115,
            is_chengyin=False,
            initial_set_id=None,
            unlocked_set_ids=(),
            craft_score=0,
            affixes=(),
            tuned_count=0,
            is_fully_tuned=False,
            transmute_status=TransmuteStatus.UNKNOWN.value,
            transmute_history_completeness=TransmuteHistoryCompleteness.PARTIAL_OR_UNKNOWN.value,
            transmuted_slot_index=None,
            cooldown_evidence=CooldownEvidence.UNKNOWN.value,
            raw_lines=(),
            unparsed_lines=(),
            warnings=(
                f"本地 OCR 引擎当前不可用（{reason_text}），已自动保留完整手动录入流程，"
                "请直接填写装备信息并确认入库。",
            ),
            confidence=0.0,
        )

    paired_raw = (
        pair_oblique_text_boxes(raw.boxes)
        if raw.boxes
        else tuple((line.strip(), 0.85) for line in raw.raw_lines if line.strip())
    )
    paired_lines = tuple(
        (normalize_ocr_line(text), conf) for text, conf in paired_raw if normalize_ocr_line(text)
    )
    raw_lines = tuple(text for text, _ in paired_lines)
    full_text = "\n".join(raw_lines)

    slot_type, weapon_subtype = _detect_slot_and_weapon(full_text)
    rarity = _detect_rarity(full_text)
    initial_set_id, unlocked_set_ids = _detect_set_ids(full_text)

    tier_match = _TIER_RE.search(full_text)
    current_tier = int(tier_match.group("tier")) if tier_match else 115
    is_chengyin = "承音" in full_text
    origin_tier = None if is_chengyin else current_tier

    craft_match = _CRAFT_SCORE_RE.search(full_text)
    craft_score = int(craft_match.group(1)) if craft_match else 0

    warnings: list[str] = []
    unparsed: list[str] = []
    affixes: list[ParsedAffixDraft] = []
    name_candidate = ""
    tuned_slot_counter = 0
    transmuted_slot_idx: int | None = None
    has_transmute_marker = False
    conf_samples: list[float] = []

    for line_idx, (line_text, line_conf) in enumerate(paired_lines):
        if _TIER_RE.search(line_text) or _CRAFT_SCORE_RE.search(line_text):
            continue
        if line_text.startswith("套装") or "套装效果" in line_text:
            continue

        m = _INLINE_AFFIX_RE.match(line_text)
        if m is not None:
            prefix = m.group("prefix") or ""
            raw_label = m.group("label").strip()
            num_val = float(m.group("num"))
            is_pct = bool(m.group("pct"))

            is_transmuted = bool(
                _TRANSMUTE_MARK_RE.search(prefix) or _TRANSMUTE_MARK_RE.search(line_text)
            )
            is_dingyin = bool(_DINGYIN_MARK_RE.search(prefix))
            stat_id, default_unit, corrected_from = fuzzy_match_stat_label(raw_label)

            if stat_id is not None:
                unit = "percent" if is_pct else (default_unit or "flat")
                if is_dingyin:
                    pos_kind = AffixPositionKind.DINGYIN.value
                    slot_idx = 5
                elif not affixes and not is_transmuted:
                    pos_kind = AffixPositionKind.INITIAL.value
                    slot_idx = 0
                else:
                    tuned_slot_counter += 1
                    pos_kind = AffixPositionKind.TUNED.value
                    slot_idx = tuned_slot_counter
                    if is_transmuted:
                        has_transmute_marker = True
                        transmuted_slot_idx = slot_idx

                if corrected_from is not None:
                    warnings.append(
                        f"已对疑似错识词条「{corrected_from}」保守纠错为 {stat_id}，请人工核对。"
                    )
                affixes.append(
                    ParsedAffixDraft(
                        position_kind=pos_kind,
                        slot_index=slot_idx,
                        stat_id=stat_id,
                        value=num_val,
                        unit=unit,
                        is_transmuted=is_transmuted,
                        raw_label=raw_label,
                        raw_text=line_text,
                        confidence=line_conf,
                        corrected_from=corrected_from,
                    )
                )
                conf_samples.append(line_conf)
                continue

        if line_idx == 0 and not name_candidate and not _VALUE_ONLY_RE.match(line_text):
            name_candidate = line_text
            conf_samples.append(line_conf)
        else:
            unparsed.append(line_text)

    if not name_candidate:
        name_candidate = f"{current_tier}阶{slot_type.value}草稿"

    max_tuned = 4 if rarity == Rarity.GOLD else (3 if rarity == Rarity.PURPLE else 2)
    is_fully_tuned = tuned_slot_counter >= max_tuned

    # AC-045 hard safety boundary: [转] ONLY confirms TRANSMUTED + slot_index;
    # transmute_history_completeness and cooldown_evidence MUST stay UNKNOWN / PARTIAL_OR_UNKNOWN.
    if has_transmute_marker:
        transmute_status = TransmuteStatus.TRANSMUTED.value
        warnings.append(
            "检测到 [转] 标记：仅记录「已转律」与转律槽位；单张截图无法证实转律历史完整性"
            "与 3 天冷却状态，二者已独立保持 PARTIAL_OR_UNKNOWN / UNKNOWN，"
            "请核对游戏内「转律结果预览」与冷却时间。"
        )
    else:
        transmute_status = TransmuteStatus.UNKNOWN.value
        warnings.append(
            "截图未检测到 [转] 标记，已保守置为 transmute_status=UNKNOWN"
            "（仅在游戏内确认从未转律后才可勾选确认未转律）。"
        )

    if is_chengyin:
        warnings.append(
            "检测到「承音」标记：已将 origin_tier 保持为空（未知），"
            "请人工核对装备初始等阶（RULE-009c）。"
        )
    if unparsed:
        warnings.append(f"有 {len(unparsed)} 行 OCR 文本未可靠解析，请人工核对后再确认入库。")

    avg_conf = round(sum(conf_samples) / len(conf_samples), 4) if conf_samples else 0.0
    return EquipmentImportDraft(
        draft_id=draft_id,
        image_sha256=image_sha256,
        filename=filename,
        ocr_available=True,
        provider_name=raw.provider_name,
        provider_reason=raw.provider_reason,
        name=name_candidate,
        slot_type=slot_type.value,
        weapon_subtype=weapon_subtype,
        rarity=rarity.value,
        origin_tier=origin_tier,
        current_tier=current_tier,
        is_chengyin=is_chengyin,
        initial_set_id=initial_set_id,
        unlocked_set_ids=unlocked_set_ids,
        craft_score=craft_score,
        affixes=tuple(affixes),
        tuned_count=tuned_slot_counter,
        is_fully_tuned=is_fully_tuned,
        transmute_status=transmute_status,
        transmute_history_completeness=TransmuteHistoryCompleteness.PARTIAL_OR_UNKNOWN.value,
        transmuted_slot_index=transmuted_slot_idx,
        cooldown_evidence=CooldownEvidence.UNKNOWN.value,
        raw_lines=raw_lines,
        unparsed_lines=tuple(unparsed),
        warnings=tuple(warnings),
        confidence=avg_conf,
    )

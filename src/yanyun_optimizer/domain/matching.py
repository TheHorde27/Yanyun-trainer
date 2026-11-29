"""Pure stdlib soft-fingerprint equipment matching & import correction diff (AC-004 ~ AC-007)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from yanyun_optimizer.domain.enums import LifecycleStatus, SlotType
from yanyun_optimizer.domain.models import Equipment, EquipmentAffix


class MatchKind(StrEnum):
    """Classification of a soft-fingerprint duplicate / evolution match."""

    EXACT_DUPLICATE = "EXACT_DUPLICATE"
    EVOLVED_SAME_ITEM = "EVOLVED_SAME_ITEM"
    SIMILAR_CANDIDATE = "SIMILAR_CANDIDATE"


class ImportResolutionAction(StrEnum):
    """Explicit 3-way user decision when confirming an equipment import draft."""

    CREATE_NEW = "CREATE_NEW"
    UPDATE_EXISTING = "UPDATE_EXISTING"
    IGNORE_DUPLICATE = "IGNORE_DUPLICATE"


@dataclass(frozen=True)
class EquipmentMatchCandidate:
    """Single ranked candidate returned by soft-fingerprint equipment matching."""

    equipment_id: str
    equipment_name: str
    revision_id: str
    match_kind: MatchKind
    similarity_score: float
    reasons: tuple[str, ...]


def _affix_key(affix: EquipmentAffix) -> tuple[str, str, float]:
    return (affix.position_kind.value, affix.stat_id, round(float(affix.value), 2))


def _affix_stat_val_key(affix: EquipmentAffix) -> tuple[str, float]:
    return (affix.stat_id, round(float(affix.value), 2))


def _match_kind_rank(kind: MatchKind) -> int:
    if kind == MatchKind.EXACT_DUPLICATE:
        return 0
    if kind == MatchKind.EVOLVED_SAME_ITEM:
        return 1
    return 2


def match_equipment_candidates(
    draft: Equipment,
    existing_equipments: Sequence[Equipment],
    *,
    min_score: float = 0.50,
) -> tuple[EquipmentMatchCandidate, ...]:
    """Deterministically rank existing IN_INVENTORY equipments matching `draft` (AC-004~006).

    Never mutates state or auto-merges; callers present candidates for explicit user choice
    (CREATE_NEW / UPDATE_EXISTING / IGNORE_DUPLICATE).
    """
    draft_exact = Counter(_affix_key(a) for a in draft.affixes)
    draft_loose = Counter(_affix_stat_val_key(a) for a in draft.affixes)
    draft_stats = {a.stat_id for a in draft.affixes}

    candidates: list[EquipmentMatchCandidate] = []
    for eq in existing_equipments:
        if eq.lifecycle_status != LifecycleStatus.IN_INVENTORY:
            continue
        if eq.slot_type != draft.slot_type:
            continue
        if (
            draft.slot_type == SlotType.WEAPON
            and draft.weapon_subtype is not None
            and eq.weapon_subtype is not None
            and draft.weapon_subtype != eq.weapon_subtype
        ):
            continue

        reasons: list[str] = [f"同部位:{eq.slot_type.value}"]
        eq_exact = Counter(_affix_key(a) for a in eq.affixes)
        eq_loose = Counter(_affix_stat_val_key(a) for a in eq.affixes)
        eq_stats = {a.stat_id for a in eq.affixes}

        same_rarity = eq.rarity == draft.rarity
        same_tier = eq.current_tier == draft.current_tier
        same_set = (
            draft.initial_set_id is not None
            and eq.initial_set_id is not None
            and draft.initial_set_id == eq.initial_set_id
        )
        same_name = bool(draft.name.strip()) and draft.name.strip() == eq.name.strip()

        if same_rarity:
            reasons.append(f"同品质:{eq.rarity.value}")
        if same_tier:
            reasons.append(f"同等阶:{eq.current_tier}阶")
        if same_set:
            reasons.append(f"同初始套装:{eq.initial_set_id}")
        if same_name:
            reasons.append("名称完全一致")

        # 1) Exact duplicate: identical non-empty affix multiset + matching rarity & tier
        if (
            draft_exact
            and eq_exact == draft_exact
            and same_rarity
            and same_tier
            and (
                draft.initial_set_id is None
                or eq.initial_set_id is None
                or draft.initial_set_id == eq.initial_set_id
            )
        ):
            reasons.append(f"全部 {len(eq.affixes)} 条词条与数值完全一致")
            candidates.append(
                EquipmentMatchCandidate(
                    equipment_id=eq.equipment_id,
                    equipment_name=eq.name,
                    revision_id=eq.revision_id,
                    match_kind=MatchKind.EXACT_DUPLICATE,
                    similarity_score=1.0,
                    reasons=tuple(reasons),
                )
            )
            continue

        # 2) Evolved same item (AC-006): all prior non-transmuted affixes preserved + new slots
        eq_non_transmuted = Counter(
            _affix_stat_val_key(a) for a in eq.affixes if not a.is_transmuted
        )
        all_prior_preserved = bool(eq_non_transmuted) and all(
            draft_loose[k] >= cnt for k, cnt in eq_non_transmuted.items()
        )
        evolved_progress = (
            len(draft.affixes) > len(eq.affixes)
            or draft.tuned_count > eq.tuned_count
            or draft.current_tier > eq.current_tier
            or (
                any(a.is_transmuted for a in draft.affixes)
                and not any(a.is_transmuted for a in eq.affixes)
            )
        )
        if (
            all_prior_preserved
            and evolved_progress
            and same_rarity
            and (
                draft.initial_set_id is None
                or eq.initial_set_id is None
                or draft.initial_set_id == eq.initial_set_id
            )
        ):
            retained = sum(eq_non_transmuted.values())
            score = min(0.96, 0.84 + 0.04 * min(3, retained))
            reasons.append(f"保留原有 {retained} 条基础/前序词条并新增调律或转律进展")
            candidates.append(
                EquipmentMatchCandidate(
                    equipment_id=eq.equipment_id,
                    equipment_name=eq.name,
                    revision_id=eq.revision_id,
                    match_kind=MatchKind.EVOLVED_SAME_ITEM,
                    similarity_score=round(score, 4),
                    reasons=tuple(reasons),
                )
            )
            continue

        # 3) Similar candidate: weighted affix overlap + structural metadata similarity
        if draft_loose or eq_loose:
            inter_exact_val = sum((draft_loose & eq_loose).values())
            union_exact_val = sum((draft_loose | eq_loose).values())
            val_jaccard = inter_exact_val / union_exact_val if union_exact_val > 0 else 0.0
            stat_jaccard = (
                len(draft_stats & eq_stats) / len(draft_stats | eq_stats)
                if (draft_stats | eq_stats)
                else 0.0
            )
        else:
            val_jaccard = 0.0
            stat_jaccard = 0.0

        meta_bonus = (
            (0.10 if same_rarity else 0.0)
            + (0.10 if same_tier else 0.0)
            + (0.12 if same_set else 0.0)
            + (0.10 if same_name else 0.0)
        )
        score = round(min(0.89, 0.52 * val_jaccard + 0.24 * stat_jaccard + meta_bonus), 4)
        if score >= min_score:
            overlap_cnt = len(draft_stats & eq_stats)
            if overlap_cnt > 0:
                pct_val = int(val_jaccard * 100)
                reasons.append(f"词条重合度 {overlap_cnt} 项（精确数值匹配 {pct_val}%）")
            candidates.append(
                EquipmentMatchCandidate(
                    equipment_id=eq.equipment_id,
                    equipment_name=eq.name,
                    revision_id=eq.revision_id,
                    match_kind=MatchKind.SIMILAR_CANDIDATE,
                    similarity_score=score,
                    reasons=tuple(reasons),
                )
            )

    candidates.sort(
        key=lambda c: (-c.similarity_score, _match_kind_rank(c.match_kind), c.equipment_id)
    )
    return tuple(candidates)


def compute_import_correction_diff(
    raw_draft: Mapping[str, Any] | None,
    confirmed: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Compute field-level diff between raw OCR draft and user-confirmed equipment (AC-007)."""
    if not raw_draft:
        return {}
    tracked_fields = (
        "name",
        "slot_type",
        "weapon_subtype",
        "rarity",
        "origin_tier",
        "current_tier",
        "is_chengyin",
        "initial_set_id",
        "unlocked_set_ids",
        "tuned_count",
        "is_fully_tuned",
        "transmute_status",
        "transmute_history_completeness",
        "transmuted_slot_index",
        "cooldown_evidence",
        "affixes",
    )
    diff: dict[str, dict[str, Any]] = {}
    for key in tracked_fields:
        if key not in raw_draft and key not in confirmed:
            continue
        before = raw_draft.get(key)
        after = confirmed.get(key)
        if before != after:
            diff[key] = {"before": before, "after": after}
    return diff

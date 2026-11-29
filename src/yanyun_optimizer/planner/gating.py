"""Transmutation eligibility/cooldown/history/preview gating and cost-quote resolution."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from yanyun_optimizer.calculator.models import CombatParameters
from yanyun_optimizer.domain.enums import (
    AffixPositionKind,
    CooldownEvidence,
    CostQuoteSource,
    FeedbackActionType,
    TransmuteHistoryCompleteness,
    TransmuteStatus,
)
from yanyun_optimizer.domain.ids import parse_utc_timestamp
from yanyun_optimizer.domain.models import ActionCostQuote, Equipment
from yanyun_optimizer.domain.policies import evaluate_quote_applicability
from yanyun_optimizer.rules.loader import RulePack

PROBABILITY_DISCLAIMER_ZH = (
    "候选数量占比仅表示合法结果集合构成，严禁解读为游戏内真实出货概率（RULE-017）。"
)


class TransmuteEligibilityStatus(StrEnum):
    """Deterministic transmutation gate verdict."""

    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"
    ELIGIBILITY_UNKNOWN = "ELIGIBILITY_UNKNOWN"
    COOLDOWN_ACTIVE = "COOLDOWN_ACTIVE"
    BLOCKED_COOLDOWN_UNKNOWN = "BLOCKED_COOLDOWN_UNKNOWN"
    BLOCKED_HISTORY_INCOMPLETE = "BLOCKED_HISTORY_INCOMPLETE"
    CANDIDATE_POOL_EMPTY = "CANDIDATE_POOL_EMPTY"


@dataclass(frozen=True)
class TransmuteAssessment:
    """Structured eligibility, cooldown, candidate pool, and recovery-boundary assessment."""

    equipment_id: str
    equipment_revision_id: str
    operation_type: FeedbackActionType
    library_id: str
    status: TransmuteEligibilityStatus
    eligible: bool
    candidate_pool: tuple[str, ...]
    pool_source: str
    blocking_reasons: tuple[str, ...]
    verification_prompts: tuple[str, ...]
    remaining_cooldown_hours: float | None = None
    unrecovered_boundaries: tuple[str, ...] = ()
    probability_disclaimer: str = PROBABILITY_DISCLAIMER_ZH


@dataclass(frozen=True)
class CostQuoteResolution:
    """Result of resolving a traceable cost quote for a specific equipment, revision, and action."""

    ok: bool
    quote: ActionCostQuote | None
    blocking_code: str | None
    verification_prompt: str | None


def _current_tuned_stats(
    equipment: Equipment, *, exclude_slot_index: int | None = None
) -> set[str]:
    result: set[str] = set()
    for affix in equipment.affixes:
        if affix.position_kind == AffixPositionKind.TUNED:
            if exclude_slot_index is not None and affix.slot_index == exclude_slot_index:
                continue
            result.add(affix.stat_id)
    return result


def _slot_stat_at(equipment: Equipment, slot_index: int | None) -> str | None:
    if slot_index is None:
        return None
    for affix in equipment.affixes:
        if affix.position_kind == AffixPositionKind.TUNED and affix.slot_index == slot_index:
            return affix.stat_id
    return None


def _collect_unrecovered_boundaries(
    *,
    pool_source: str,
    equipment: Equipment,
    combat_params: CombatParameters,
) -> tuple[str, ...]:
    """Explicitly state what remains unrecovered even after single-step preview confirmation."""
    boundaries: list[str] = ["PROBABILITY_DISTRIBUTION_UNKNOWN_RULE_017"]
    if (
        pool_source == "IN_GAME_PREVIEW_POOL"
        and equipment.transmute_history_completeness != TransmuteHistoryCompleteness.COMPLETE
    ):
        boundaries.append("SINGLE_STEP_PREVIEW_ONLY_NO_MULTI_STEP_HARD_STOP")
    if combat_params.empty_pool_reset_policy is None:
        boundaries.append("EMPTY_POOL_RESET_BEHAVIOR_UNKNOWN_RULE_009B")
    if combat_params.affix_hard_caps is None:
        boundaries.append("AFFIX_HARD_CAPS_UNVERIFIED_RULE_006")
    return tuple(boundaries)


def assess_transmutation(
    equipment: Equipment,
    *,
    operation_type: FeedbackActionType,
    library_id: str,
    target_slot_index: int | None,
    rule_pack: RulePack,
    combat_params: CombatParameters,
    now_iso: str,
) -> TransmuteAssessment:
    """Assess FIRST_TRANSMUTE, TRANSMUTE_CORRECTION, or POST_CHENGYIN_TRANSMUTE.

    Enforces AC-011 ~ AC-016, AC-045, AC-046:
    - Distinguishes CONFIRMED_NEVER_TRANSMUTED vs UNKNOWN vs TRANSMUTED.
    - Never treats transmute_history==() as proof of never transmuted.
    - Rejects origin_tier=105 -> 115 chengyin gear (RULE-009c) and pauses when origin_tier is None.
    - Enforces cooldown_evidence (3 days in CN >=2.8.5), preview revision binding, and empty pool.
    """
    if operation_type not in {
        FeedbackActionType.FIRST_TRANSMUTE,
        FeedbackActionType.TRANSMUTE_CORRECTION,
        FeedbackActionType.POST_CHENGYIN_TRANSMUTE,
    }:
        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=TransmuteEligibilityStatus.INELIGIBLE,
            eligible=False,
            candidate_pool=(),
            pool_source="NONE",
            blocking_reasons=("UNSUPPORTED_TRANSMUTE_OPERATION",),
            verification_prompts=(),
        )

    now_utc = parse_utc_timestamp(now_iso, field_name="now_iso")
    library_stats = combat_params.transmute_libraries.get(library_id, ())

    # Helper to check revision-bound in-game preview snapshot
    preview = equipment.in_game_preview_pool
    valid_preview = (
        preview is not None
        and preview.equipment_revision_id == equipment.revision_id
        and preview.library_id == library_id
    )
    stale_preview = (
        preview is not None
        and preview.library_id == library_id
        and preview.equipment_revision_id != equipment.revision_id
    )

    # ------------------------------------------------------------------
    # 1. FIRST_TRANSMUTE (AC-014)
    # ------------------------------------------------------------------
    if operation_type == FeedbackActionType.FIRST_TRANSMUTE:
        if equipment.is_chengyin:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.INELIGIBLE,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("USE_POST_CHENGYIN_TRANSMUTE_FOR_CHENGYIN_GEAR",),
                verification_prompts=("该装备已承音，请按承音后转律（RULE-009c）核对原始等阶与资格。",),
            )
        if equipment.transmute_status == TransmuteStatus.TRANSMUTED:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.INELIGIBLE,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("ALREADY_TRANSMUTED_USE_CORRECTION",),
                verification_prompts=(
                    "装备已带 [转] 标记，禁止按首次转律处理，请改走转律修正核对。",
                ),
            )
        if equipment.transmute_status != TransmuteStatus.CONFIRMED_NEVER_TRANSMUTED:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("BLOCKED_TRANSMUTE_STATUS_UNKNOWN",),
                verification_prompts=(
                    "本地历史为空不能证明装备从未转律；请在游戏内核对是否带 [转] 标记并显式确认。",
                ),
            )
        if not equipment.is_fully_tuned:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.INELIGIBLE,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("EQUIPMENT_NOT_FULLY_TUNED",),
                verification_prompts=("装备尚未满调律，需先完成调律槽位再评估首次转律。",),
            )

        if valid_preview and preview is not None:
            pool = tuple(dict.fromkeys(preview.candidate_stat_ids))
            pool_source = "IN_GAME_PREVIEW_POOL"
        elif library_stats:
            occupied = _current_tuned_stats(equipment)
            slot_stat = _slot_stat_at(equipment, target_slot_index)
            if slot_stat is not None:
                occupied.add(slot_stat)
            pool = tuple(s for s in library_stats if s not in occupied)
            pool_source = "RULE_LIBRARY_EXCLUSION"
        else:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("BLOCKED_TRANSMUTE_LIBRARY_UNVERIFIED",),
                verification_prompts=(
                    "请录入当前修订有效的游戏内「转律结果预览」候选词条清单或选择已配置词库。",
                ),
            )

        if not pool:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.CANDIDATE_POOL_EMPTY,
                eligible=False,
                candidate_pool=(),
                pool_source=pool_source,
                blocking_reasons=("BLOCKED_EMPTY_POOL",),
                verification_prompts=("候选池为空，请核对游戏内「转律结果预览」后再决策。",),
            )

        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=TransmuteEligibilityStatus.ELIGIBLE,
            eligible=True,
            candidate_pool=pool,
            pool_source=pool_source,
            blocking_reasons=(),
            verification_prompts=(),
            unrecovered_boundaries=_collect_unrecovered_boundaries(
                pool_source=pool_source, equipment=equipment, combat_params=combat_params
            ),
        )

    # ------------------------------------------------------------------
    # 2. POST_CHENGYIN_TRANSMUTE (AC-011, AC-012)
    # ------------------------------------------------------------------
    if operation_type == FeedbackActionType.POST_CHENGYIN_TRANSMUTE:
        if not equipment.is_chengyin:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.INELIGIBLE,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("NOT_CHENGYIN_GEAR",),
                verification_prompts=("该装备非承音装，请改用首次转律或转律修正评估。",),
            )
        if equipment.origin_tier is None:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("BLOCKED_CHENGYIN_ORIGIN_TIER_UNKNOWN_RULE_009C",),
                verification_prompts=(
                    "承音装备缺失原始等阶（origin_tier），严禁按当前等阶放行；"
                    "请核对装备初始等阶（是否 >= 110 阶）及游戏内是否存在有效转律入口。",
                ),
            )
        if equipment.origin_tier < rule_pack.post_chengyin_min_origin_tier:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.INELIGIBLE,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("INELIGIBLE_CHENGYIN_ORIGIN_BELOW_110_RULE_009C",),
                verification_prompts=(
                    f"初始等阶为 {equipment.origin_tier} 阶的承音装备不具备承音后转律资格"
                    "（依据 RULE-009c 官方 2026-09-24 修复反例：105 阶升 115 阶承音装不可转律）。",
                ),
            )
        if (
            equipment.transmute_status == TransmuteStatus.TRANSMUTED
            and combat_params.post_chengyin_correction_allowed is not True
        ):
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("BLOCKED_POST_CHENGYIN_CORRECTION_UNKNOWN_RULE_009B",),
                verification_prompts=(
                    "承音装备再次转律修正尚未经独立实机核验（RULE-009b），暂停消耗转律石建议。",
                ),
            )
        if equipment.transmute_status == TransmuteStatus.UNKNOWN:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("BLOCKED_TRANSMUTE_STATUS_UNKNOWN",),
                verification_prompts=("请确认该承音装备是否已转律过并核对游戏内转律界面。",),
            )
        if valid_preview and preview is not None:
            pool = tuple(dict.fromkeys(preview.candidate_stat_ids))
            pool_source = "IN_GAME_PREVIEW_POOL"
        elif library_stats:
            occupied = _current_tuned_stats(equipment)
            slot_stat = _slot_stat_at(equipment, target_slot_index)
            if slot_stat is not None:
                occupied.add(slot_stat)
            pool = tuple(s for s in library_stats if s not in occupied)
            pool_source = "RULE_LIBRARY_EXCLUSION"
        else:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
                eligible=False,
                candidate_pool=(),
                pool_source="NONE",
                blocking_reasons=("BLOCKED_TRANSMUTE_LIBRARY_UNVERIFIED",),
                verification_prompts=("请核对并录入游戏内当前「转律结果预览」候选清单。",),
            )

        if not pool:
            return TransmuteAssessment(
                equipment_id=equipment.equipment_id,
                equipment_revision_id=equipment.revision_id,
                operation_type=operation_type,
                library_id=library_id,
                status=TransmuteEligibilityStatus.CANDIDATE_POOL_EMPTY,
                eligible=False,
                candidate_pool=(),
                pool_source=pool_source,
                blocking_reasons=("BLOCKED_EMPTY_POOL",),
                verification_prompts=("候选池为空，请核对游戏内「转律结果预览」。",),
            )
        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=TransmuteEligibilityStatus.ELIGIBLE,
            eligible=True,
            candidate_pool=pool,
            pool_source=pool_source,
            blocking_reasons=(),
            verification_prompts=(),
            unrecovered_boundaries=_collect_unrecovered_boundaries(
                pool_source=pool_source, equipment=equipment, combat_params=combat_params
            ),
        )

    # ------------------------------------------------------------------
    # 3. TRANSMUTE_CORRECTION (AC-013, AC-015, AC-016, AC-045, AC-046)
    # ------------------------------------------------------------------
    if equipment.is_chengyin and combat_params.post_chengyin_correction_allowed is not True:
        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
            eligible=False,
            candidate_pool=(),
            pool_source="NONE",
            blocking_reasons=("BLOCKED_POST_CHENGYIN_CORRECTION_UNKNOWN_RULE_009B",),
            verification_prompts=(
                "承音装备是否支持多次转律修正尚未经独立实机验证（RULE-009b），暂停转律修正建议。",
            ),
        )
    if equipment.current_tier < rule_pack.transmute_correction_min_tier:
        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=TransmuteEligibilityStatus.INELIGIBLE,
            eligible=False,
            candidate_pool=(),
            pool_source="NONE",
            blocking_reasons=("TIER_BELOW_105_FOR_CORRECTION",),
            verification_prompts=("仅 105 阶及以上装备支持转律修正（RULE-009b）。",),
        )
    if equipment.transmute_status == TransmuteStatus.CONFIRMED_NEVER_TRANSMUTED:
        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=TransmuteEligibilityStatus.INELIGIBLE,
            eligible=False,
            candidate_pool=(),
            pool_source="NONE",
            blocking_reasons=("NEVER_TRANSMUTED_USE_FIRST_TRANSMUTE",),
            verification_prompts=("该装备确认从未转律，请改用首次转律评估。",),
        )
    if equipment.transmute_status != TransmuteStatus.TRANSMUTED:
        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN,
            eligible=False,
            candidate_pool=(),
            pool_source="NONE",
            blocking_reasons=("BLOCKED_TRANSMUTE_STATUS_UNKNOWN",),
            verification_prompts=("请先确认该装备是否已带 [转] 标记。",),
        )

    blocking: list[str] = []
    prompts: list[str] = []
    rem_cd_hours: float | None = None

    slot_idx = (
        equipment.transmuted_slot_index
        if equipment.transmuted_slot_index is not None
        else target_slot_index
    )
    if slot_idx is None:
        blocking.append("BLOCKED_TRANSMUTED_SLOT_UNKNOWN")
        prompts.append("请指明该装备当前带 [转] 标记的副词条槽位（1~4）。")

    # Cooldown evidence check (UTC-normalized)
    if equipment.cooldown_evidence == CooldownEvidence.UNKNOWN:
        blocking.append("BLOCKED_COOLDOWN_UNKNOWN")
        prompts.append("请核对游戏内转律修正冷却时间（填入上次转律时间或确认当前无冷却）。")
    elif equipment.cooldown_evidence == CooldownEvidence.KNOWN_TIMESTAMP:
        if equipment.last_transmute_at is None:
            blocking.append("BLOCKED_COOLDOWN_UNKNOWN")
            prompts.append("缺少上次转律时间戳，请补录时间或核对游戏内冷却状态。")
        else:
            last_utc = parse_utc_timestamp(
                equipment.last_transmute_at, field_name="last_transmute_at"
            )
            elapsed_hours = (now_utc - last_utc).total_seconds() / 3600.0
            required_hours = float(rule_pack.transmute_cooldown_days) * 24.0
            if elapsed_hours < required_hours - 1e-9:
                rem_cd_hours = round(required_hours - elapsed_hours, 4)
                blocking.append("COOLDOWN_ACTIVE")
                prompts.append(
                    f"转律修正冷却中，剩余约 {rem_cd_hours:.1f} 小时"
                    f"（CN >=2.8.5 冷却 {rule_pack.transmute_cooldown_days} 天）。"
                )

    # Candidate pool resolution: revision-bound preview OR COMPLETE history exclusion
    pool = ()
    pool_source = "NONE"
    if valid_preview and preview is not None:
        pool = tuple(dict.fromkeys(preview.candidate_stat_ids))
        pool_source = "IN_GAME_PREVIEW_POOL"
        if not pool:
            blocking.append("BLOCKED_EMPTY_POOL")
            prompts.append("游戏内转律结果预览为空，暂停转律修正建议。")
    else:
        if stale_preview:
            blocking.append("PREVIEW_POOL_STALE_REVISION_MISMATCH")
            prompts.append("装备修订已变更，旧版「转律结果预览」已失效，请重新核对游戏内预览。")
        if equipment.transmute_history_completeness == TransmuteHistoryCompleteness.COMPLETE:
            if not library_stats:
                blocking.append("BLOCKED_TRANSMUTE_LIBRARY_UNVERIFIED")
                prompts.append("缺少当前流派词库定义，请录入游戏内「转律结果预览」。")
            else:
                excluded = _current_tuned_stats(equipment)
                cur_slot_stat = _slot_stat_at(equipment, slot_idx)
                if cur_slot_stat is not None:
                    excluded.add(cur_slot_stat)
                excluded.update(equipment.historical_transmuted_stats)
                excluded.update(rec.rolled_stat_id for rec in equipment.transmute_history)
                pool = tuple(s for s in library_stats if s not in excluded)
                pool_source = "RULE_LIBRARY_EXCLUSION"
                if not pool:
                    blocking.append("BLOCKED_EMPTY_POOL")
                    prompts.append(
                        "排除当前与全部历史转出词条后候选池为空（RULE-009b 空池重置规则未知），"
                        "请核对游戏内「转律结果预览」。"
                    )
        else:
            blocking.append("BLOCKED_HISTORY_INCOMPLETE")
            prompts.append(
                "已见 [转] 但本地转律历史未录全，禁止枚举完整 6 词条库；"
                "请核对游戏内「转律结果预览」或补全全部历史转出词条后重算。"
            )

    if blocking:
        if "COOLDOWN_ACTIVE" in blocking:
            status = TransmuteEligibilityStatus.COOLDOWN_ACTIVE
        elif "BLOCKED_EMPTY_POOL" in blocking:
            status = TransmuteEligibilityStatus.CANDIDATE_POOL_EMPTY
        elif "BLOCKED_HISTORY_INCOMPLETE" in blocking:
            status = TransmuteEligibilityStatus.BLOCKED_HISTORY_INCOMPLETE
        elif "BLOCKED_COOLDOWN_UNKNOWN" in blocking:
            status = TransmuteEligibilityStatus.BLOCKED_COOLDOWN_UNKNOWN
        else:
            status = TransmuteEligibilityStatus.ELIGIBILITY_UNKNOWN
        return TransmuteAssessment(
            equipment_id=equipment.equipment_id,
            equipment_revision_id=equipment.revision_id,
            operation_type=operation_type,
            library_id=library_id,
            status=status,
            eligible=False,
            candidate_pool=(),
            pool_source="NONE",
            blocking_reasons=tuple(dict.fromkeys(blocking)),
            verification_prompts=tuple(dict.fromkeys(prompts)),
            remaining_cooldown_hours=rem_cd_hours,
        )

    return TransmuteAssessment(
        equipment_id=equipment.equipment_id,
        equipment_revision_id=equipment.revision_id,
        operation_type=operation_type,
        library_id=library_id,
        status=TransmuteEligibilityStatus.ELIGIBLE,
        eligible=True,
        candidate_pool=pool,
        pool_source=pool_source,
        blocking_reasons=(),
        verification_prompts=(),
        remaining_cooldown_hours=0.0,
        unrecovered_boundaries=_collect_unrecovered_boundaries(
            pool_source=pool_source, equipment=equipment, combat_params=combat_params
        ),
    )


def resolve_action_cost_quote(
    quotes: Sequence[ActionCostQuote],
    equipment: Equipment,
    *,
    server: str,
    game_version: str,
    operation_type: FeedbackActionType,
    target_slot_index: int | None,
) -> CostQuoteResolution:
    """Resolve an exact matching quote or distinguish stale player quote vs unknown cost.

    Enforces AC-047 and AC-053:
    - PLAYER_CONFIRMED_IN_GAME_QUOTE MUST match both equipment_id and current revision_id.
    - Same-spec different equipment NEVER reuses another item's player quote.
    - VERIFIED_RULE_TABLE matches globally by (server, version, tier, rarity, slot, target_slot).
    """
    saw_stale_for_this_item = False

    # Prefer latest matching quote (ordered newest-first by captured_at, quote_id)
    ordered = sorted(quotes, key=lambda q: (q.captured_at, q.quote_id), reverse=True)
    for quote in ordered:
        ok, reason = evaluate_quote_applicability(
            quote,
            equipment,
            server=server,
            game_version=game_version,
            operation_type=operation_type,
            target_slot_index=target_slot_index,
        )
        if ok:
            return CostQuoteResolution(
                ok=True,
                quote=quote,
                blocking_code=None,
                verification_prompt=None,
            )
        if (
            quote.source == CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE
            and reason == "BLOCKED_COST_QUOTE_STALE"
        ):
            saw_stale_for_this_item = True

    if saw_stale_for_this_item:
        return CostQuoteResolution(
            ok=False,
            quote=None,
            blocking_code="BLOCKED_COST_QUOTE_STALE",
            verification_prompt=(
                f"装备 '{equipment.name}'（{equipment.equipment_id}）的修订已变更为 "
                f"'{equipment.revision_id}'，原玩家单步报价已自动失效；请重新核对游戏内本次实际消耗并录入报价。"
            ),
        )
    return CostQuoteResolution(
        ok=False,
        quote=None,
        blocking_code="BLOCKED_COST_UNKNOWN",
        verification_prompt=(
            f"缺少匹配 ({server}/{game_version}, {equipment.current_tier}阶, "
            f"{equipment.rarity.value}, {equipment.slot_type.value}, "
            f"操作={operation_type.value}, 槽位={target_slot_index}) 的可信成本来源；"
            "请从游戏内界面确认本件装备本次实际材料消耗并录入 PLAYER_CONFIRMED_IN_GAME_QUOTE。"
        ),
    )

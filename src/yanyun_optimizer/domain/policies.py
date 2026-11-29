"""Single-source-of-truth domain policies and invariants (zero external dependencies)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass

from yanyun_optimizer.domain.enums import (
    SET_BEARING_SLOT_TYPES,
    SLOT_TYPE_BY_LOADOUT_KEY,
    CostQuoteSource,
    FeedbackActionType,
    LifecycleStatus,
    SlotType,
)
from yanyun_optimizer.domain.errors import (
    BudgetAttributionRequiredError,
    DomainError,
    DuplicateLoadoutEquipmentError,
    EntityNotFoundError,
    InvalidEquipmentLifecycleError,
    InvalidSetSelectionError,
    ProtectedAssetConsumptionError,
    QuoteBindingError,
)
from yanyun_optimizer.domain.models import (
    ActionCostQuote,
    ActionFeedbackRequest,
    Character,
    ConsumedEquipmentRecord,
    CultivationSession,
    Equipment,
    Loadout,
    LoadoutSlot,
    ResourceBalance,
    ResourceSpendItem,
    SessionBudgetCap,
)


@dataclass(frozen=True)
class MaterialEligibilityResult:
    """Outcome of evaluating the unified 8-rule material candidate contract."""

    eligible: bool
    blocking_reasons: tuple[str, ...]


def evaluate_material_eligibility(
    equipment: Equipment,
    referenced_loadout_ids: Collection[str],
) -> MaterialEligibilityResult:
    """Single source of truth for the 8-rule system recommendation material contract.

    An item may ONLY be recommended as consumable fodder/material when ALL 8 rules pass.
    Graduated or explicitly reserved items are NEVER eligible even if unequipped,
    unreferenced, path-switched, or target-path ROI is unknown (AC-025 ~ AC-027).
    """
    reasons: list[str] = []

    if equipment.lifecycle_status != LifecycleStatus.IN_INVENTORY:
        reasons.append(f"LIFECYCLE_NOT_IN_INVENTORY:{equipment.lifecycle_status.value}")
    if equipment.is_locked:
        reasons.append("IS_LOCKED")
    if equipment.is_protected:
        reasons.append("IS_PROTECTED")
    if len(equipment.graduated_for_paths) > 0:
        reasons.append(f"GRADUATED_FOR_PATHS:{','.join(equipment.graduated_for_paths)}")
    if len(equipment.reserved_for_paths) > 0:
        reasons.append(f"RESERVED_FOR_PATHS:{','.join(equipment.reserved_for_paths)}")
    if len(referenced_loadout_ids) > 0:
        reasons.append(f"REFERENCED_BY_LOADOUTS:{','.join(sorted(referenced_loadout_ids))}")
    if len(equipment.auto_high_potential_paths) > 0:
        reasons.append(
            f"AUTO_HIGH_POTENTIAL_PATHS:{','.join(equipment.auto_high_potential_paths)}"
        )
    if equipment.slot_type in {SlotType.BOW, SlotType.THUMB_RING}:
        reasons.append(f"EXCLUDED_AUXILIARY_SLOT:{equipment.slot_type.value}")

    return MaterialEligibilityResult(
        eligible=len(reasons) == 0,
        blocking_reasons=tuple(reasons),
    )


def is_eligible_material_candidate(
    equipment: Equipment,
    referenced_loadout_ids: Collection[str],
) -> bool:
    """Boolean predicate for the unified 8-rule material candidate contract."""
    return evaluate_material_eligibility(equipment, referenced_loadout_ids).eligible


def check_protected_consumption(
    equipment: Equipment,
    referenced_loadout_ids: Collection[str],
    *,
    force_record_protected_consumption: bool,
) -> tuple[str, ...]:
    """Validate truthful feedback recording of consuming/dismantling an equipment item.

    Distinct from recommendation filtering (AC-028): if the item carries any protection
    flag or loadout reference and `force_record_protected_consumption` is False, raises
    `ProtectedAssetConsumptionError` so the user must explicitly confirm it already
    happened in-game. When confirmed, returns the overridden protection reasons for audit.
    """
    if equipment.lifecycle_status != LifecycleStatus.IN_INVENTORY:
        raise InvalidEquipmentLifecycleError(
            code="EQUIPMENT_NOT_IN_INVENTORY",
            message=(
                f"Equipment '{equipment.equipment_id}' has lifecycle "
                f"'{equipment.lifecycle_status.value}' and cannot be consumed/dismantled again."
            ),
            details={
                "equipment_id": equipment.equipment_id,
                "lifecycle_status": equipment.lifecycle_status.value,
            },
        )

    reasons: list[str] = []
    if equipment.is_locked:
        reasons.append("IS_LOCKED")
    if equipment.is_protected:
        reasons.append("IS_PROTECTED")
    if equipment.graduated_for_paths:
        reasons.append(f"GRADUATED_FOR_PATHS:{','.join(equipment.graduated_for_paths)}")
    if equipment.reserved_for_paths:
        reasons.append(f"RESERVED_FOR_PATHS:{','.join(equipment.reserved_for_paths)}")
    if referenced_loadout_ids:
        reasons.append(f"REFERENCED_BY_LOADOUTS:{','.join(sorted(referenced_loadout_ids))}")

    if reasons and not force_record_protected_consumption:
        raise ProtectedAssetConsumptionError(
            equipment_id=equipment.equipment_id,
            protection_reasons=tuple(reasons),
            referenced_loadout_ids=tuple(sorted(referenced_loadout_ids)),
        )
    return tuple(reasons)


def validate_loadout_slots(
    slots: Sequence[LoadoutSlot],
    equipments_by_id: Mapping[str, Equipment],
) -> None:
    """Enforce loadout invariants: unique slot_key, unique equipment_id, lifecycle, unlocked set."""
    seen_slot_keys: set[str] = set()
    seen_equipment_ids: set[str] = set()

    for slot in slots:
        key_val = slot.slot_key.value
        if key_val in seen_slot_keys:
            raise DomainError(
                code="DUPLICATE_LOADOUT_SLOT_KEY",
                message=f"Duplicate slot_key '{key_val}' in loadout '{slot.loadout_id}'.",
            )
        seen_slot_keys.add(key_val)

        if slot.equipment_id in seen_equipment_ids:
            raise DuplicateLoadoutEquipmentError(
                code="DUPLICATE_LOADOUT_EQUIPMENT",
                message=(
                    f"Equipment '{slot.equipment_id}' cannot be equipped in multiple slots of "
                    f"loadout '{slot.loadout_id}'."
                ),
                details={"loadout_id": slot.loadout_id, "equipment_id": slot.equipment_id},
            )
        seen_equipment_ids.add(slot.equipment_id)

        equipment = equipments_by_id.get(slot.equipment_id)
        if equipment is None:
            raise EntityNotFoundError(
                code="EQUIPMENT_NOT_FOUND",
                message=f"Equipment '{slot.equipment_id}' does not exist.",
            )

        if equipment.lifecycle_status != LifecycleStatus.IN_INVENTORY:
            raise InvalidEquipmentLifecycleError(
                code="EQUIPMENT_NOT_EQUIPPABLE",
                message=(
                    f"Equipment '{equipment.equipment_id}' has lifecycle "
                    f"'{equipment.lifecycle_status.value}' and cannot be equipped."
                ),
                details={
                    "equipment_id": equipment.equipment_id,
                    "lifecycle_status": equipment.lifecycle_status.value,
                },
            )

        expected_slot_type = SLOT_TYPE_BY_LOADOUT_KEY[slot.slot_key]
        if equipment.slot_type != expected_slot_type:
            raise DomainError(
                code="SLOT_TYPE_MISMATCH",
                message=(
                    f"Slot '{key_val}' expects equipment slot_type '{expected_slot_type.value}', "
                    f"got '{equipment.slot_type.value}'."
                ),
            )

        if equipment.slot_type in SET_BEARING_SLOT_TYPES:
            if (
                slot.selected_set_id is not None
                and slot.selected_set_id not in equipment.unlocked_set_ids
            ):
                raise InvalidSetSelectionError(
                    code="SET_NOT_UNLOCKED",
                    message=(
                        f"Set '{slot.selected_set_id}' is not unlocked on equipment "
                        f"'{equipment.equipment_id}' "
                        f"(unlocked: {list(equipment.unlocked_set_ids)})."
                    ),
                    details={
                        "equipment_id": equipment.equipment_id,
                        "selected_set_id": slot.selected_set_id,
                        "unlocked_set_ids": list(equipment.unlocked_set_ids),
                    },
                )
        elif slot.selected_set_id is not None:
            raise InvalidSetSelectionError(
                code="AUXILIARY_SLOT_CANNOT_SELECT_SET",
                message=(
                    f"Auxiliary slot '{key_val}' does not participate in unlocked set switching."
                ),
            )


def active_equipped_equipments(
    character: Character,
    loadouts_by_id: Mapping[str, Loadout],
    equipments_by_id: Mapping[str, Equipment],
) -> tuple[Equipment, ...]:
    """Return ONLY equipment actively worn in `character.active_loadout_id` (AC-003).

    Unequipped items (even if marked graduated) are never included in active equipment.
    """
    if character.active_loadout_id is None:
        return ()
    loadout = loadouts_by_id.get(character.active_loadout_id)
    if loadout is None:
        return ()
    result: list[Equipment] = []
    for slot in loadout.slots:
        eq = equipments_by_id.get(slot.equipment_id)
        if eq is not None and eq.lifecycle_status == LifecycleStatus.IN_INVENTORY:
            result.append(eq)
    return tuple(result)


def resolve_session_budget_cap(
    session: CultivationSession | None,
    resource_code: str,
    tier_scope: str,
) -> SessionBudgetCap | None:
    """Single source of truth for session budget lookup priority: specific tier -> ALL.

    Used uniformly by planning, budget breakdown display, and feedback spend booking.
    """
    if session is None:
        return None
    exact = session.get_cap(resource_code, tier_scope)
    if exact is not None:
        return exact
    if tier_scope != "ALL":
        return session.get_cap(resource_code, "ALL")
    return None


def resolve_feedback_budget_tier_scope(
    *,
    resource_code: str,
    stock_tier_scope: str,
    operation_tier_scope: str | None,
    explicit_budget_tier_scope: str | None,
    existing_cap_scopes: Collection[str],
) -> str:
    """Validate and resolve which session budget tier_scope owns a feedback spend.

    Enforces:
    1. Stock source (`stock_tier_scope`), operation applicable tier (`operation_tier_scope`),
       and matched budget entry (`budget_tier_scope`) are strictly validated for compatibility.
    2. Specific tier always takes priority over `ALL` when both exist in the session.
    3. When `stock_tier_scope == "ALL"` without `operation_tier_scope` or explicit
       `budget_tier_scope` while specific-tier caps exist in the session, rejects with
       `BudgetAttributionRequiredError` rather than silently charging another cap or
       creating an unintended `ALL` overspend row.
    """
    cap_set = set(existing_cap_scopes)

    if (
        stock_tier_scope != "ALL"
        and operation_tier_scope is not None
        and stock_tier_scope != operation_tier_scope
    ):
        raise DomainError(
            code="INVALID_BUDGET_ATTRIBUTION_MISMATCH",
            message=(
                f"Stock source '{resource_code}@{stock_tier_scope}' does not match "
                f"operation tier '{operation_tier_scope}'."
            ),
            details={
                "resource_code": resource_code,
                "stock_tier_scope": stock_tier_scope,
                "operation_tier_scope": operation_tier_scope,
            },
        )

    effective_specific = operation_tier_scope or (
        stock_tier_scope if stock_tier_scope != "ALL" else None
    )

    if explicit_budget_tier_scope is not None:
        if stock_tier_scope != "ALL" and explicit_budget_tier_scope not in {
            stock_tier_scope,
            "ALL",
        }:
            raise DomainError(
                code="INVALID_BUDGET_ATTRIBUTION_MISMATCH",
                message=(
                    f"Explicit budget_tier_scope '{explicit_budget_tier_scope}' contradicts "
                    f"stock_tier_scope '{stock_tier_scope}' for '{resource_code}'."
                ),
                details={
                    "resource_code": resource_code,
                    "stock_tier_scope": stock_tier_scope,
                    "explicit_budget_tier_scope": explicit_budget_tier_scope,
                },
            )
        if operation_tier_scope is not None and explicit_budget_tier_scope not in {
            operation_tier_scope,
            "ALL",
        }:
            raise DomainError(
                code="INVALID_BUDGET_ATTRIBUTION_MISMATCH",
                message=(
                    f"Explicit budget_tier_scope '{explicit_budget_tier_scope}' does not match "
                    f"operation tier '{operation_tier_scope}' for '{resource_code}'."
                ),
                details={
                    "resource_code": resource_code,
                    "operation_tier_scope": operation_tier_scope,
                    "explicit_budget_tier_scope": explicit_budget_tier_scope,
                },
            )
        if (
            explicit_budget_tier_scope == "ALL"
            and effective_specific is not None
            and effective_specific in cap_set
        ):
            raise DomainError(
                code="BUDGET_PRIORITY_VIOLATION_SPECIFIC_TIER_EXISTS",
                message=(
                    f"Session defines a specific-tier cap '{resource_code}@{effective_specific}' "
                    "which takes priority over 'ALL'; cannot explicitly charge 'ALL'."
                ),
                details={
                    "resource_code": resource_code,
                    "specific_tier_scope": effective_specific,
                    "explicit_budget_tier_scope": explicit_budget_tier_scope,
                },
            )
        if (
            explicit_budget_tier_scope != "ALL"
            and explicit_budget_tier_scope not in cap_set
            and "ALL" in cap_set
        ):
            raise DomainError(
                code="INVALID_BUDGET_ATTRIBUTION_MISMATCH",
                message=(
                    f"Session has no specific cap for "
                    f"'{resource_code}@{explicit_budget_tier_scope}' and routes this spend to "
                    f"'{resource_code}@ALL'; pass budget_tier_scope='ALL' or omit it."
                ),
                details={
                    "resource_code": resource_code,
                    "explicit_budget_tier_scope": explicit_budget_tier_scope,
                    "matched_budget_tier_scope": "ALL",
                },
            )
        return explicit_budget_tier_scope

    if effective_specific is not None:
        if effective_specific in cap_set:
            return effective_specific
        if "ALL" in cap_set:
            return "ALL"
        return effective_specific

    specific_caps = sorted(s for s in cap_set if s != "ALL")
    if specific_caps:
        raise BudgetAttributionRequiredError(
            resource_code=resource_code,
            stock_tier_scope=stock_tier_scope,
            candidate_budget_scopes=tuple(sorted(cap_set)),
        )
    return "ALL"


def effective_available_resource(
    balance: ResourceBalance,
    budget_cap: SessionBudgetCap | None,
) -> int:
    """Compute effective spendable resource under stock, safety_floor, and session budget."""
    stock_available = max(0, balance.quantity - balance.safety_floor)
    if budget_cap is None:
        return stock_available
    return min(stock_available, budget_cap.remaining_budget)


def validate_quote_binding_invariants(quote: ActionCostQuote) -> None:
    """Validate structural binding invariants before persisting an ActionCostQuote."""
    if not quote.costs or any(amount < 0 for amount in quote.costs.values()):
        raise QuoteBindingError(
            code="INVALID_QUOTE_COSTS",
            message="ActionCostQuote must provide non-empty non-negative costs.",
        )
    if quote.source == CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE:
        if not quote.equipment_id or not quote.applicable_equipment_revision_id:
            raise QuoteBindingError(
                code="PLAYER_QUOTE_MISSING_EQUIPMENT_BINDING",
                message=(
                    "PLAYER_CONFIRMED_IN_GAME_QUOTE must bind to both equipment_id and "
                    "applicable_equipment_revision_id (AC-053)."
                ),
            )
    elif quote.source == CostQuoteSource.VERIFIED_RULE_TABLE and not quote.rule_id:
        raise QuoteBindingError(
            code="RULE_TABLE_QUOTE_MISSING_RULE_ID",
            message="VERIFIED_RULE_TABLE quote must specify rule_id.",
        )


def evaluate_quote_applicability(
    quote: ActionCostQuote,
    equipment: Equipment,
    *,
    server: str,
    game_version: str,
    operation_type: FeedbackActionType,
    target_slot_index: int | None,
) -> tuple[bool, str | None]:
    """Check whether a stored quote applies to an equipment's current state (AC-053).

    - PLAYER_CONFIRMED_IN_GAME_QUOTE requires exact equipment_id AND current revision_id match.
    - VERIFIED_RULE_TABLE matches globally by (server, version, tier, rarity, slot, target_slot).
    """
    if quote.server.upper() != server.upper() or quote.game_version != game_version:
        return False, "QUOTE_VERSION_MISMATCH"
    if quote.operation_type != operation_type:
        return False, "QUOTE_OPERATION_MISMATCH"
    if quote.target_slot_index != target_slot_index:
        return False, "QUOTE_TARGET_SLOT_MISMATCH"

    if quote.source == CostQuoteSource.PLAYER_CONFIRMED_IN_GAME_QUOTE:
        if quote.equipment_id != equipment.equipment_id:
            return False, "QUOTE_EQUIPMENT_ID_MISMATCH"
        if quote.applicable_equipment_revision_id != equipment.revision_id:
            return False, "BLOCKED_COST_QUOTE_STALE"
        return True, None

    if (
        quote.current_tier != equipment.current_tier
        or quote.rarity != equipment.rarity
        or quote.slot_type != equipment.slot_type
    ):
        return False, "RULE_QUOTE_SPEC_MISMATCH"
    return True, None


def equipment_state_affects_quote_or_preview(existing: Equipment, updated: Equipment) -> bool:
    """Return True if any field affecting cost quotes or transmutation previews changed."""
    return (
        existing.slot_type != updated.slot_type
        or existing.weapon_subtype != updated.weapon_subtype
        or existing.rarity != updated.rarity
        or existing.origin_tier != updated.origin_tier
        or existing.current_tier != updated.current_tier
        or existing.is_chengyin != updated.is_chengyin
        or existing.unlocked_set_ids != updated.unlocked_set_ids
        or existing.affixes != updated.affixes
        or existing.tuned_count != updated.tuned_count
        or existing.is_fully_tuned != updated.is_fully_tuned
        or existing.transmute_status != updated.transmute_status
        or existing.transmute_history_completeness != updated.transmute_history_completeness
        or existing.transmuted_slot_index != updated.transmuted_slot_index
        or existing.historical_transmuted_stats != updated.historical_transmuted_stats
        or existing.transmute_history != updated.transmute_history
        or existing.last_transmute_at != updated.last_transmute_at
        or existing.cooldown_evidence != updated.cooldown_evidence
        or existing.last_reset_at != updated.last_reset_at
        or existing.reset_count != updated.reset_count
        or existing.dingyin_reforge_count != updated.dingyin_reforge_count
    )


def canonical_resource_spend_dict(item: ResourceSpendItem) -> dict[str, object]:
    """Serialize ResourceSpendItem while omitting None budget_tier_scope for v1/v2 compatibility."""
    d: dict[str, object] = {
        "resource_code": item.resource_code,
        "tier_scope": item.tier_scope,
        "amount": item.amount,
    }
    if item.budget_tier_scope is not None:
        d["budget_tier_scope"] = item.budget_tier_scope
    return d


def canonical_consumed_equipment_dict(item: ConsumedEquipmentRecord) -> dict[str, object]:
    """Serialize ConsumedEquipmentRecord while omitting None budget_tier_scope for compatibility."""
    d: dict[str, object] = {
        "equipment_id": item.equipment_id,
        "target_lifecycle": item.target_lifecycle,
        "force_record_protected_consumption": item.force_record_protected_consumption,
    }
    if item.budget_tier_scope is not None:
        d["budget_tier_scope"] = item.budget_tier_scope
    return d


def compute_feedback_fingerprint(request: ActionFeedbackRequest) -> str:
    """Compute a deterministic SHA-256 fingerprint over all substantial feedback fields.

    Used to distinguish true idempotent retries (same character + same operation) from
    conflicting idempotency_key reuse by another character or different operation.
    Preserves exact historical v1/v2 fingerprint compatibility when optional newer fields
    (`append_affixes`, `budget_tier_scope`) are unset.
    """
    mut_dict = (
        asdict(request.target_equipment_mutation)
        if request.target_equipment_mutation is not None
        else None
    )
    if mut_dict is not None and not mut_dict.get("append_affixes"):
        mut_dict.pop("append_affixes", None)

    canonical_payload = {
        "character_id": request.character_id,
        "action_type": request.action_type.value,
        "attribution_mode": request.attribution_mode.value,
        "target_session_id": request.target_session_id,
        "plan_id": request.plan_id,
        "target_equipment_mutation": mut_dict,
        "consumed_equipments": [
            canonical_consumed_equipment_dict(c) for c in request.consumed_equipments
        ],
        "resource_spends": [canonical_resource_spend_dict(s) for s in request.resource_spends],
    }
    encoded = json.dumps(canonical_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()

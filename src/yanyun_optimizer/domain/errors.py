"""Domain exception hierarchy (pure stdlib, zero external dependencies)."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """Base error for domain invariant violations."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: dict[str, Any] = details or {}


class EntityNotFoundError(DomainError):
    """Raised when a referenced domain entity does not exist."""


class InvalidSetSelectionError(DomainError):
    """Raised when a loadout slot selects a set not in equipment.unlocked_set_ids."""


class DuplicateLoadoutEquipmentError(DomainError):
    """Raised when a single loadout attempts to reference the same equipment_id twice."""


class InvalidEquipmentLifecycleError(DomainError):
    """Raised when an operation violates equipment lifecycle constraints."""


class ProtectedAssetConsumptionError(DomainError):
    """Raised when feedback tries to consume/dismantle protected gear without strong confirm."""

    def __init__(
        self,
        *,
        equipment_id: str,
        protection_reasons: tuple[str, ...],
        referenced_loadout_ids: tuple[str, ...],
    ) -> None:
        msg = (
            f"Equipment '{equipment_id}' has active protections {list(protection_reasons)} "
            f"and loadout references {list(referenced_loadout_ids)}. "
            "Pass force_record_protected_consumption=True only after confirming the "
            "consumption already occurred in-game."
        )
        super().__init__(
            code="PROTECTED_ASSET_CONFIRMATION_REQUIRED",
            message=msg,
            details={
                "equipment_id": equipment_id,
                "protection_reasons": list(protection_reasons),
                "referenced_loadout_ids": list(referenced_loadout_ids),
            },
        )
        self.equipment_id = equipment_id
        self.protection_reasons = protection_reasons
        self.referenced_loadout_ids = referenced_loadout_ids


class SessionAttributionRequiredError(DomainError):
    """Raised when delayed or ambiguous feedback cannot automatically pick a session_id."""

    def __init__(
        self,
        *,
        message: str,
        candidate_session_ids: tuple[str, ...],
        active_session_id: str | None,
    ) -> None:
        super().__init__(
            code="SESSION_ATTRIBUTION_REQUIRED",
            message=message,
            details={
                "candidate_session_ids": list(candidate_session_ids),
                "active_session_id": active_session_id,
            },
        )
        self.candidate_session_ids = candidate_session_ids
        self.active_session_id = active_session_id


class BudgetAttributionRequiredError(DomainError):
    """Raised when a spend cannot unambiguously determine which session budget entry owns it."""

    def __init__(
        self,
        *,
        resource_code: str,
        stock_tier_scope: str,
        candidate_budget_scopes: tuple[str, ...],
        message: str | None = None,
    ) -> None:
        msg = message or (
            f"Cannot unambiguously determine which session budget entry owns spend for "
            f"'{resource_code}' (stock_tier_scope='{stock_tier_scope}'); session defines "
            f"budget scopes {list(candidate_budget_scopes)}. Specify explicit budget_tier_scope "
            "or bind the feedback to a target equipment."
        )
        super().__init__(
            code="BUDGET_ATTRIBUTION_REQUIRED",
            message=msg,
            details={
                "resource_code": resource_code,
                "stock_tier_scope": stock_tier_scope,
                "candidate_budget_scopes": list(candidate_budget_scopes),
            },
        )
        self.resource_code = resource_code
        self.stock_tier_scope = stock_tier_scope
        self.candidate_budget_scopes = candidate_budget_scopes


class InsufficientResourceStockError(DomainError):
    """Raised when actual spend exceeds locally recorded inventory quantity."""

    def __init__(
        self,
        *,
        resource_code: str,
        tier_scope: str,
        available: int,
        required: int,
    ) -> None:
        super().__init__(
            code="INSUFFICIENT_RESOURCE_STOCK",
            message=(
                f"Local inventory for '{resource_code}' (tier_scope='{tier_scope}') is "
                f"{available}, less than reported spend {required}. Reconcile local inventory "
                "before recording feedback."
            ),
            details={
                "resource_code": resource_code,
                "tier_scope": tier_scope,
                "available": available,
                "required": required,
            },
        )
        self.resource_code = resource_code
        self.tier_scope = tier_scope
        self.available = available
        self.required = required


class SessionAlreadyActiveError(DomainError):
    """Raised when opening a new active session while another active session is open."""


class QuoteBindingError(DomainError):
    """Raised when a player-confirmed cost quote violates entity/revision binding rules."""


class BackupRestoreAcknowledgementError(DomainError):
    """Raised when restoring a backup without acknowledge_local_only=True."""


class CrossCharacterOwnershipError(DomainError):
    """Raised when an operation attempts to access or overwrite another character's entity."""


class EquipmentStateConflictError(DomainError):
    """Raised when delayed/stale feedback conflicts with newer confirmed equipment state."""


class IdempotencyConflictError(DomainError):
    """Raised when an idempotency_key is reused by another character or different operation."""


class InvalidTimestampError(DomainError):
    """Raised when a timestamp is malformed or lacks an explicit timezone offset."""

"""Core domain enumerations (pure Python stdlib, zero external dependencies)."""

from __future__ import annotations

from enum import StrEnum


class LifecycleStatus(StrEnum):
    """Mutually exclusive physical lifecycle status of an equipment entity."""

    IN_INVENTORY = "IN_INVENTORY"
    CONSUMED_AS_MATERIAL = "CONSUMED_AS_MATERIAL"
    STORED_IN_ARMORY = "STORED_IN_ARMORY"
    DISMANTLED = "DISMANTLED"


class SlotType(StrEnum):
    """Physical equipment slot category."""

    WEAPON = "weapon"
    RING = "ring"
    PENDANT = "pendant"
    HEAD = "head"
    CHEST = "chest"
    LEG = "leg"
    WRIST = "wrist"
    BOW = "bow"
    THUMB_RING = "thumb_ring"


class LoadoutSlotKey(StrEnum):
    """The 10 slots of a character loadout (4 left attack + 4 right armor + 2 auxiliary)."""

    MAIN_WEAPON = "main_weapon"
    SUB_WEAPON = "sub_weapon"
    RING = "ring"
    PENDANT = "pendant"
    HEAD = "head"
    CHEST = "chest"
    LEG = "leg"
    WRIST = "wrist"
    BOW = "bow"
    THUMB_RING = "thumb_ring"


SLOT_TYPE_BY_LOADOUT_KEY: dict[LoadoutSlotKey, SlotType] = {
    LoadoutSlotKey.MAIN_WEAPON: SlotType.WEAPON,
    LoadoutSlotKey.SUB_WEAPON: SlotType.WEAPON,
    LoadoutSlotKey.RING: SlotType.RING,
    LoadoutSlotKey.PENDANT: SlotType.PENDANT,
    LoadoutSlotKey.HEAD: SlotType.HEAD,
    LoadoutSlotKey.CHEST: SlotType.CHEST,
    LoadoutSlotKey.LEG: SlotType.LEG,
    LoadoutSlotKey.WRIST: SlotType.WRIST,
    LoadoutSlotKey.BOW: SlotType.BOW,
    LoadoutSlotKey.THUMB_RING: SlotType.THUMB_RING,
}

SET_BEARING_SLOT_TYPES: frozenset[SlotType] = frozenset(
    {
        SlotType.WEAPON,
        SlotType.RING,
        SlotType.PENDANT,
        SlotType.HEAD,
        SlotType.CHEST,
        SlotType.LEG,
        SlotType.WRIST,
    }
)


class Rarity(StrEnum):
    GOLD = "gold"
    PURPLE = "purple"
    BLUE = "blue"


class AffixPositionKind(StrEnum):
    BASE_STAT = "BASE_STAT"
    INITIAL = "INITIAL"
    TUNED = "TUNED"
    DINGYIN = "DINGYIN"


class TransmuteStatus(StrEnum):
    """Tri-state transmutation status separating confirmed never-transmuted from unknown."""

    CONFIRMED_NEVER_TRANSMUTED = "CONFIRMED_NEVER_TRANSMUTED"
    TRANSMUTED = "TRANSMUTED"
    UNKNOWN = "UNKNOWN"


class TransmuteHistoryCompleteness(StrEnum):
    NOT_APPLICABLE = "NOT_APPLICABLE"
    COMPLETE = "COMPLETE"
    PARTIAL_OR_UNKNOWN = "PARTIAL_OR_UNKNOWN"


class CooldownEvidence(StrEnum):
    KNOWN_TIMESTAMP = "KNOWN_TIMESTAMP"
    USER_CONFIRMED_READY = "USER_CONFIRMED_READY"
    UNKNOWN = "UNKNOWN"


class BaselineMode(StrEnum):
    DERIVED_BASE = "DERIVED_BASE"
    PARTIAL_BASELINE = "PARTIAL_BASELINE"
    DELTA_ONLY = "DELTA_ONLY"


class CostQuoteSource(StrEnum):
    VERIFIED_RULE_TABLE = "VERIFIED_RULE_TABLE"
    PLAYER_CONFIRMED_IN_GAME_QUOTE = "PLAYER_CONFIRMED_IN_GAME_QUOTE"


class SessionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class PlanStatus(StrEnum):
    ACTIVE = "ACTIVE"
    STALE = "STALE"
    SUPERSEDED = "SUPERSEDED"


class SceneType(StrEnum):
    PVE_RAID = "PVE_RAID"
    PVE_SOLO = "PVE_SOLO"
    PVP_ZHIGE = "PVP_ZHIGE"


class FeedbackActionType(StrEnum):
    TUNE_NEXT_SLOT = "TUNE_NEXT_SLOT"
    FIRST_TRANSMUTE = "FIRST_TRANSMUTE"
    TRANSMUTE_CORRECTION = "TRANSMUTE_CORRECTION"
    POST_CHENGYIN_TRANSMUTE = "POST_CHENGYIN_TRANSMUTE"
    TUNING_RESET = "TUNING_RESET"
    CHENGYIN_UPGRADE = "CHENGYIN_UPGRADE"
    CHUANLV_UPGRADE = "CHUANLV_UPGRADE"
    DINGYIN_APPLY = "DINGYIN_APPLY"
    DINGYIN_REFORGE = "DINGYIN_REFORGE"
    DINGYIN_SWAP = "DINGYIN_SWAP"
    DISMANTLE_EQUIPMENT = "DISMANTLE_EQUIPMENT"
    CONSUME_EQUIPMENT_AS_MATERIAL = "CONSUME_EQUIPMENT_AS_MATERIAL"
    UNLOCK_SET = "UNLOCK_SET"
    MANUAL_ADJUSTMENT = "MANUAL_ADJUSTMENT"


class SessionAttributionMode(StrEnum):
    """How a feedback transaction attributes actual spend to a cultivation session."""

    EXPLICIT_SESSION = "EXPLICIT_SESSION"
    OUT_OF_SESSION_BACKFILL = "OUT_OF_SESSION_BACKFILL"

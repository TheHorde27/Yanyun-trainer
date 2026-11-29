"""Data structures and provider protocol for passive local equipment screenshot OCR."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class OcrTextBox:
    """Single OCR text detection with pixel bounding box (x1, y1, x2, y2)."""

    text: str
    bbox: tuple[float, float, float, float]
    confidence: float = 1.0

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2.0

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2.0

    @property
    def height(self) -> float:
        return max(1.0, self.bbox[3] - self.bbox[1])


@dataclass(frozen=True)
class OcrEngineStatus:
    """Availability report for a local OCR provider."""

    available: bool
    provider_name: str
    reason: str = ""


@dataclass(frozen=True)
class OcrRawResult:
    """Raw output returned by a local OCR provider before structured game-domain parsing."""

    ocr_available: bool
    provider_name: str
    provider_reason: str
    boxes: tuple[OcrTextBox, ...] = ()
    raw_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedAffixDraft:
    """Editable affix entry parsed from a passive equipment detail screenshot."""

    position_kind: str
    slot_index: int
    stat_id: str
    value: float
    unit: str
    is_transmuted: bool
    raw_label: str
    raw_text: str
    confidence: float
    corrected_from: str | None = None


@dataclass(frozen=True)
class EquipmentImportDraft:
    """Pending-confirmation draft returned to UI (never auto-written to SQLite)."""

    draft_id: str
    image_sha256: str | None
    filename: str | None
    ocr_available: bool
    provider_name: str
    provider_reason: str
    name: str
    slot_type: str
    weapon_subtype: str | None
    rarity: str
    origin_tier: int | None
    current_tier: int
    is_chengyin: bool
    initial_set_id: str | None
    unlocked_set_ids: tuple[str, ...]
    craft_score: int
    affixes: tuple[ParsedAffixDraft, ...]
    tuned_count: int
    is_fully_tuned: bool
    transmute_status: str
    transmute_history_completeness: str
    transmuted_slot_index: int | None
    cooldown_evidence: str
    raw_lines: tuple[str, ...]
    unparsed_lines: tuple[str, ...]
    warnings: tuple[str, ...]
    confidence: float


class OcrProvider(Protocol):
    """Pluggable passive local OCR provider interface (zero network, zero screen capture)."""

    def status(self) -> OcrEngineStatus: ...

    def recognize_image(self, image_bytes: bytes) -> OcrRawResult: ...

"""Passive local OCR ingestion adapter (isolated outside pure core packages)."""

from yanyun_optimizer.adapters.ocr.models import (
    EquipmentImportDraft,
    OcrEngineStatus,
    OcrProvider,
    OcrRawResult,
    OcrTextBox,
    ParsedAffixDraft,
)
from yanyun_optimizer.adapters.ocr.parser import (
    fuzzy_match_stat_label,
    pair_oblique_text_boxes,
    parse_ocr_result_to_draft,
)
from yanyun_optimizer.adapters.ocr.providers import (
    CompositeOcrProvider,
    DisabledOcrProvider,
    RapidOcrProvider,
    WindowsOcrProvider,
    create_ocr_provider,
)
from yanyun_optimizer.adapters.ocr.service import (
    parse_equipment_screenshot,
    validate_and_normalize_image_bytes,
)

__all__ = [
    "CompositeOcrProvider",
    "DisabledOcrProvider",
    "EquipmentImportDraft",
    "OcrEngineStatus",
    "OcrProvider",
    "OcrRawResult",
    "OcrTextBox",
    "ParsedAffixDraft",
    "RapidOcrProvider",
    "WindowsOcrProvider",
    "create_ocr_provider",
    "fuzzy_match_stat_label",
    "pair_oblique_text_boxes",
    "parse_equipment_screenshot",
    "parse_ocr_result_to_draft",
    "validate_and_normalize_image_bytes",
]

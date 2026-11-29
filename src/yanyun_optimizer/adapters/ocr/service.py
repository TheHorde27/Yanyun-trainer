"""Passive equipment screenshot ingestion entry point (validates image, never writes DB)."""

from __future__ import annotations

import hashlib
import io

from PIL import Image, UnidentifiedImageError

from yanyun_optimizer.adapters.ocr.models import EquipmentImportDraft, OcrProvider
from yanyun_optimizer.adapters.ocr.parser import parse_ocr_result_to_draft
from yanyun_optimizer.adapters.ocr.providers import create_ocr_provider
from yanyun_optimizer.domain import DomainError

MAX_IMAGE_BYTES = 16 * 1024 * 1024


def validate_and_normalize_image_bytes(image_bytes: bytes) -> bytes:
    """Verify uploaded/pasted bytes are a valid raster image and normalize to PNG bytes."""
    if not image_bytes:
        raise DomainError(code="EMPTY_IMAGE_UPLOAD", message="Uploaded screenshot is empty.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise DomainError(
            code="IMAGE_TOO_LARGE",
            message=f"Screenshot exceeds max size of {MAX_IMAGE_BYTES // (1024 * 1024)} MB.",
        )
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(image_bytes)) as img2:
            rgb = img2.convert("RGB")
            out = io.BytesIO()
            rgb.save(out, format="PNG")
            return out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise DomainError(
            code="INVALID_IMAGE_FORMAT",
            message=f"Uploaded file is not a valid image ({type(exc).__name__}).",
        ) from exc


def parse_equipment_screenshot(
    image_bytes: bytes,
    *,
    filename: str | None = None,
    provider: OcrProvider | None = None,
) -> EquipmentImportDraft:
    """Passively parse a user-uploaded/pasted equipment screenshot into a reviewable draft.

    Never writes to SQLite and never touches game windows or screen capture APIs.
    """
    normalized_png = validate_and_normalize_image_bytes(image_bytes)
    img_sha = hashlib.sha256(image_bytes).hexdigest()
    eff_provider = provider if provider is not None else create_ocr_provider()
    raw_res = eff_provider.recognize_image(normalized_png)
    return parse_ocr_result_to_draft(raw_res, image_sha256=img_sha, filename=filename)

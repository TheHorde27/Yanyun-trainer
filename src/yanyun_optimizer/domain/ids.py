"""Pure stdlib RFC 9562 UUIDv7 generator and UTC timestamp helpers."""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from datetime import UTC, datetime

from yanyun_optimizer.domain.errors import InvalidTimestampError

_LOCK = threading.Lock()
_LAST_MS = 0
_SEQ = 0


def new_uuid7() -> str:
    """Generate a monotonically ordered RFC 9562 UUIDv7 string using only Python stdlib."""
    global _LAST_MS, _SEQ
    with _LOCK:
        now_ms = time.time_ns() // 1_000_000
        if now_ms == _LAST_MS:
            _SEQ = (_SEQ + 1) & 0x0FFF
            if _SEQ == 0:
                now_ms += 1
                _LAST_MS = now_ms
        else:
            _LAST_MS = now_ms
            _SEQ = secrets.randbits(12)
        rand_a = _SEQ
        timestamp_ms = now_ms

    rand_b = secrets.randbits(62)
    value = ((timestamp_ms & 0xFFFFFFFFFFFF) << 80) | (0x7 << 76) | (rand_a << 64)
    value |= (0b10 << 62) | rand_b
    return str(uuid.UUID(int=value))


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).isoformat()


def parse_utc_timestamp(raw: str, *, field_name: str = "timestamp") -> datetime:
    """Parse an ISO-8601 timestamp with an explicit timezone offset and normalize to UTC."""
    if not isinstance(raw, str) or not raw.strip():
        raise InvalidTimestampError(
            code="INVALID_TIMESTAMP",
            message=f"Field '{field_name}' must be a non-empty ISO-8601 timestamp string.",
        )
    text = raw.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise InvalidTimestampError(
            code="INVALID_TIMESTAMP",
            message=f"Field '{field_name}' is not a valid ISO-8601 timestamp: {raw!r}.",
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidTimestampError(
            code="MISSING_TIMEZONE_OFFSET",
            message=(
                f"Field '{field_name}' must include an explicit timezone offset "
                f"(e.g. 'Z', '+00:00', '+08:00'): {raw!r}."
            ),
        )
    return parsed.astimezone(UTC)


def format_utc_timestamp(dt: datetime) -> str:
    """Format an aware datetime as canonical UTC ISO-8601."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise InvalidTimestampError(
            code="MISSING_TIMEZONE_OFFSET",
            message="Cannot format naive datetime without timezone offset.",
        )
    return dt.astimezone(UTC).isoformat()

"""Pure stdlib RFC 9562 UUIDv7 generator and UTC timestamp helpers."""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from datetime import UTC, datetime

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

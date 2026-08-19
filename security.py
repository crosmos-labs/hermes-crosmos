from __future__ import annotations

import re
from typing import Any

_CROSMOS_KEY_RE = re.compile(r"\bcsk_[A-Za-z0-9_-]+\b")
_BEARER_TOKEN_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")


def redact_secrets(value: Any) -> str:
    text = _CROSMOS_KEY_RE.sub("csk_[REDACTED]", str(value))
    return _BEARER_TOKEN_RE.sub("Bearer [REDACTED]", text)

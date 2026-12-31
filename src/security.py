from __future__ import annotations

import os
import re
import secrets

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

# Regex patterns for common & Indian financial PII
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")),
    ("PHONE", re.compile(r"(?:\+91[\-\s]?)?[6-9]\d{9}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[\s\-]?\d{4}[\s\-]?\d{4}\b")),
]


def _load_tenant_keys() -> dict[str, str]:
    """Load tenant -> API key mapping from env vars (with local dev defaults)."""
    return {
        "deal_alpha": os.getenv("API_KEY_DEAL_ALPHA", "ak_alpha_dev_secret"),
        "deal_beta": os.getenv("API_KEY_DEAL_BETA", "ak_beta_dev_secret"),
    }


def verify_tenant_api_key(api_key: str | None = Security(api_key_header)) -> str:
    """Validate X-API-Key in constant time and return the authorized tenant_id."""
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header.",
        )

    for tenant_id, expected_key in _load_tenant_keys().items():
        if secrets.compare_digest(api_key, expected_key):
            return tenant_id

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Invalid API key.",
    )


def redact_pii(text: str) -> tuple[str, int]:
    """Replace sensitive PII patterns with typed placeholders; return (cleaned, count)."""
    redacted = text
    total_hits = 0
    for label, pattern in PII_PATTERNS:
        redacted, hits = pattern.subn(f"[REDACTED_{label}]", redacted)
        total_hits += hits
    return redacted, total_hits
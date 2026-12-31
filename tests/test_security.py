import pytest
from fastapi import HTTPException

from src.security import redact_pii, verify_tenant_api_key


def test_missing_api_key_returns_401() -> None:
    with pytest.raises(HTTPException) as exc:
        verify_tenant_api_key(None)
    assert exc.value.status_code == 401


def test_invalid_api_key_returns_403() -> None:
    with pytest.raises(HTTPException) as exc:
        verify_tenant_api_key("wrong_key_123")
    assert exc.value.status_code == 403


def test_valid_api_key_derives_correct_tenant() -> None:
    assert verify_tenant_api_key("ak_alpha_dev_secret") == "deal_alpha"
    assert verify_tenant_api_key("ak_beta_dev_secret") == "deal_beta"


def test_redact_pii_scrubs_sensitive_fields() -> None:
    raw = "Contact fazil@example.com or +91-9876543210, PAN ABCDE1234F."
    cleaned, count = redact_pii(raw)

    assert count == 3
    assert "fazil@example.com" not in cleaned
    assert "9876543210" not in cleaned
    assert "ABCDE1234F" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
    assert "[REDACTED_PHONE]" in cleaned
    assert "[REDACTED_PAN]" in cleaned
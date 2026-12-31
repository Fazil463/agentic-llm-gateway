from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx

from src.tools import search_audit_docs


def test_search_audit_docs_live_rag_mapping() -> None:
    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "tenant_id": "deal_alpha",
        "answer": "Rampura Agucha targets 7 Mtpa.",
        "refused": False,
        "cache_hit": True,
        "citations": [
            {
                "doc_name": "Integrated-Annual-Report-2025-26.pdf",
                "page_number": 75,
                "snippet": "RAMPURA AGUCHA MINE 7 Mtpa Targeted...",
            }
        ],
    }

    with patch("src.tools.httpx.post", return_value=fake_resp) as mock_post:
        result = search_audit_docs.invoke(
            {"query": "Rampura Agucha", "tenant_id": "deal_alpha", "top_k": 3}
        )

    mock_post.assert_called_once()
    assert result["mode"] == "live_rag"
    assert result["chunks"][0]["chunk_id"] == "Integrated-Annual-Report-2025-26.pdf:p75"
    assert "7 Mtpa" in result["chunks"][0]["text"]


def test_search_audit_docs_failover_on_connection_error() -> None:
    with patch("src.tools.httpx.post", side_effect=httpx.ConnectError("RAG offline")):
        result = search_audit_docs.invoke(
            {"query": "Rampura Agucha", "tenant_id": "deal_alpha", "top_k": 3}
        )

    assert result["mode"] == "stub_fallback"
    assert result["chunks"][0]["chunk_id"] == "hzl_fy26_stub_01"


def test_search_audit_docs_failover_on_timeout() -> None:
    with patch("src.tools.httpx.post", side_effect=httpx.ReadTimeout("Timed out")):
        result = search_audit_docs.invoke(
            {"query": "Rampura Agucha", "tenant_id": "deal_alpha", "top_k": 3}
        )

    assert result["mode"] == "stub_fallback"
    assert result["chunks"][0]["chunk_id"] == "hzl_fy26_stub_01"
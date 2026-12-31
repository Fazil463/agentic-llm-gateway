from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.app import app
from src.tools import calculate_metric, safe_calculate

client = TestClient(app)


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("(1500 - 1200) / 1200 * 100", 25.0),
        ("2 ** 10 + 5", 1029.0),
        ("-45.5 + 10.5", -35.0),
    ],
)
def test_safe_calculate_valid_math(expr: str, expected: float) -> None:
    assert safe_calculate(expr) == expected


@pytest.mark.parametrize(
    "malicious_expr",
    [
        "__import__('os').system('echo hacked')",
        "open('/etc/passwd').read()",
        "eval('1+1')",
        "[x for x in range(10)]",
    ],
)
def test_safe_calculate_blocks_code_injection(malicious_expr: str) -> None:
    with pytest.raises((ValueError, SyntaxError)):
        safe_calculate(malicious_expr)


def test_calculate_metric_tool_output() -> None:
    out = calculate_metric.invoke({"expression": "100 / 4", "unit": "INR Cr"})
    assert out["result"] == 25.0
    assert out["unit"] == "INR Cr"


    
def test_agent_run_rejects_missing_question() -> None:
    resp = client.post(
        "/agent/run",
        json={"tenant_id": "deal_alpha"},
        headers={"X-API-Key": "ak_alpha_dev_secret"},
    )
    assert resp.status_code == 422
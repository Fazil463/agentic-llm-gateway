from __future__ import annotations

import ast
import operator
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

# Allowed math operators only — blocks any code execution (safe alternative to eval)
_ALLOWED_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
_ALLOWED_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_ast_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BIN_OPS:
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        return float(_ALLOWED_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARY_OPS:
        return float(_ALLOWED_UNARY_OPS[type(node.op)](_eval_ast_node(node.operand)))
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


def safe_calculate(expression: str) -> float:
    """Deterministically evaluate a basic arithmetic expression via AST."""
    tree = ast.parse(expression.strip(), mode="eval")
    return round(_eval_ast_node(tree.body), 6)


# --- Typed Input Schemas ---


class CalculateMetricInput(BaseModel):
    expression: str = Field(
        ...,
        description=(
            "Arithmetic expression using numbers and + - * / ** ( ). "
            "Example: '(1500 - 1200) / 1200 * 100'"
        ),
    )
    unit: str = Field(
        default="",
        description="Optional unit label such as '%', 'INR Cr', or 'kt'.",
    )


class SearchAuditDocsInput(BaseModel):
    query: str = Field(..., description="Search query for financial audit filings.")
    tenant_id: str = Field(default="deal_alpha", description="Tenant isolation ID.")
    top_k: int = Field(default=3, ge=1, le=10, description="Number of chunks to retrieve.")


# --- LangChain Typed Tools ---


@tool("calculate_metric", args_schema=CalculateMetricInput)
def calculate_metric(expression: str, unit: str = "") -> dict[str, Any]:
    """Compute an exact numeric metric safely using a deterministic Python AST evaluator."""
    value = safe_calculate(expression)
    return {
        "expression": expression,
        "result": value,
        "unit": unit,
    }


@tool("search_audit_docs", args_schema=SearchAuditDocsInput)
def search_audit_docs(query: str, tenant_id: str = "deal_alpha", top_k: int = 3) -> dict[str, Any]:
    """Search tenant-isolated audit filings (stubbed for Day 2; connects to Project #1 on Day 3)."""
    return {
        "tenant_id": tenant_id,
        "query": query,
        "top_k": top_k,
        "chunks": [
            {
                "chunk_id": "hzl_fy26_stub_01",
                "text": (
                    "Hindustan Zinc FY 2025-26 placeholder snippet for Day 2 tool contract test."
                ),
            }
        ],
    }


AGENT_TOOLS = [calculate_metric, search_audit_docs]

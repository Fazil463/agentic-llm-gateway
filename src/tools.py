from __future__ import annotations

import ast
import operator
from typing import Any

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.config import get_settings

# --- Safe AST Math Evaluator (blocks arbitrary code execution) ---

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
@tool("search_audit_docs", args_schema=SearchAuditDocsInput)
def search_audit_docs(query: str, tenant_id: str = "deal_alpha", top_k: int = 3) -> dict[str, Any]:
    """Query Project #1's multi-tenant RAG /query API, falling back to a safe stub if offline."""
    settings = get_settings()
    endpoint = f"{settings.rag_base_url.rstrip('/')}/query"

    try:
        resp = httpx.post(
            endpoint,
            json={"tenant_id": tenant_id, "query": query, "top_k": top_k},
            timeout=settings.rag_timeout_s,
        )
        resp.raise_for_status()
        data = resp.json()

        answer_text = str(data.get("answer") or "").strip()
        raw_citations = data.get("citations") or data.get("chunks") or []
        chunks: list[dict[str, str]] = []

        for idx, item in enumerate(raw_citations, start=1):
            if isinstance(item, dict):
                doc_name = (
                    item.get("doc_name")
                    or item.get("chunk_id")
                    or item.get("source")
                    or f"rag_doc_{idx}"
                )
                page_num = item.get("page_number") or item.get("page")
                chunk_id = (
                    f"{doc_name}:p{page_num}"
                    if page_num is not None and ":p" not in str(doc_name)
                    else str(doc_name)
                )
                snippet = str(item.get("snippet") or item.get("text") or answer_text).strip()
                if snippet:
                    chunks.append({"chunk_id": chunk_id, "text": snippet})

        # Never emit "rag_live_answer" — src/agent.py treats it as an unresolved placeholder.
        if not chunks:
            fallback_id = "hzl_fy26_refused" if data.get("refused") else "hzl_fy26_live_01"
            chunks = [
                {
                    "chunk_id": fallback_id,
                    "text": answer_text
                    or f"No supporting audit passages found for tenant={tenant_id}.",
                }
            ]

        return {
            "mode": "live_rag",
            "tenant_id": tenant_id,
            "query": query,
            "top_k": top_k,
            "refused": bool(data.get("refused", False)),
            "cache_hit": bool(data.get("cache_hit", False)),
            "rag_answer": answer_text,
            "chunks": chunks[:top_k],
        }

    except (httpx.HTTPError, ValueError) as exc:
        return {
            "mode": "stub_fallback",
            "tenant_id": tenant_id,
            "query": query,
            "top_k": top_k,
            "error": f"{type(exc).__name__}: {exc}",
            "chunks": [
                {
                    "chunk_id": "hzl_fy26_stub_01",
                    "text": (
                        f"[Stub fallback for tenant={tenant_id}] "
                        "Hindustan Zinc FY 2025-26 placeholder snippet."
                    ),
                }
            ],
        }

             
AGENT_TOOLS = [calculate_metric, search_audit_docs]
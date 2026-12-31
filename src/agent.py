from __future__ import annotations

import json
import re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from src.gateway import LLMGateway
from src.schemas import ChatMessage, LLMRequest
from src.structured import generate_structured
from src.tools import calculate_metric, search_audit_docs


class RouteDecision(BaseModel):
    action: Literal["calculate_metric", "search_audit_docs", "direct_answer"] = Field(
        ...,
        description="Choose calculate_metric for math, search_audit_docs for filings, else direct.",
    )
    expression: str = Field(
        default="",
        description="Math expression if action is calculate_metric.",
    )
    unit: str = Field(default="", description="Optional unit like '%' or 'INR Cr'.")
    query: str = Field(
        default="",
        description="Search query if action is search_audit_docs.",
    )


class AgentState(TypedDict):
    question: str
    tenant_id: str
    step_count: int
    max_steps: int
    decision: dict[str, Any]
    tool_results: list[dict[str, Any]]
    draft_answer: str
    final_answer: str
    verified: bool
    verification_notes: list[str]
    trace: list[str]


def build_agent_graph(gateway: LLMGateway):
    """Compile a bounded LangGraph agent with router, tool, synthesizer, and verifier nodes."""

    async def router_node(state: AgentState) -> dict[str, Any]:
        if state["step_count"] >= state["max_steps"]:
            return {
                "decision": {"action": "direct_answer"},
                "trace": [*state["trace"], "router:max_steps_reached->synthesizer"],
            }

        decision, _ = await generate_structured(
            gateway=gateway,
            messages=[
                ChatMessage(
                    role="user",
                    content=(
                        f"User question: {state['question']}\n"
                        "Decide whether to call calculate_metric, search_audit_docs, "
                        "or direct_answer."
                    ),
                )
            ],
            schema=RouteDecision,
            temperature=0.0,
        )
        return {
            "decision": decision.model_dump(),
            "trace": [*state["trace"], f"router:{decision.action}"],
        }

    def route_edge(state: AgentState) -> Literal["tool_node", "synthesizer_node"]:
        action = state["decision"].get("action", "direct_answer")
        if action in ("calculate_metric", "search_audit_docs"):
            return "tool_node"
        return "synthesizer_node"

    async def tool_node(state: AgentState) -> dict[str, Any]:
        decision = state["decision"]
        action = decision["action"]

        if action == "calculate_metric":
            output = calculate_metric.invoke(
                {
                    "expression": decision.get("expression", ""),
                    "unit": decision.get("unit", ""),
                }
            )
        else:
            output = search_audit_docs.invoke(
                {
                    "query": state["question"],
                    "tenant_id": state["tenant_id"],
                    "top_k": 3,
                }
            )

        record = {"tool": action, "output": output}
        return {
            "step_count": state["step_count"] + 1,
            "tool_results": [*state["tool_results"], record],
            "trace": [*state["trace"], f"tool:{action}"],
        }

    async def synthesizer_node(state: AgentState) -> dict[str, Any]:
        context_json = json.dumps(state["tool_results"], indent=2)
        user_content = f"Question: {state['question']}\n\nTool Results:\n{context_json}"

        # If looping back from a failed verification, inject exact error feedback
        if not state.get("verified", True) and state.get("verification_notes"):
            errors = "; ".join(state["verification_notes"])
            user_content += (
                f"\n\nPrevious draft failed verification: {errors}\n"
                f"Previous draft: {state.get('draft_answer', '')}\n"
                "Fix these exact issues in your revised answer."
            )

        req = LLMRequest(
            messages=[
                ChatMessage(
                    role="system",
                    content=(
                        "Answer the question concisely in 1-3 complete sentences using ONLY "
                        "the provided tool results (use rag_answer and chunk text). "
                        "Always include the actual facts, and cite the exact chunk_id in "
                        "square brackets, e.g. [Integrated-Annual-Report-2025-26 copy.pdf:p60]. "
                        "Do NOT abbreviate or group citations like [Page 60, 10, 114]. "
                        "Never reply with only a bracketed ID. "
                        "If a calculation result is present, include the exact number."
                    ),
                ),
                ChatMessage(role="user", content=user_content),
            ],
            temperature=0.0,
            max_tokens=300,
        )
        res = await gateway.generate(req)
        return {
            "draft_answer": res.content.strip(),
            "trace": [*state["trace"], f"synthesizer:{res.provider}"],
        }

    async def verifier_node(state: AgentState) -> dict[str, Any]:
        """Deterministic Python verifier — zero LLM calls."""
        draft = state["draft_answer"]
        notes: list[str] = []
        verified = True

        if not draft or "[rag_live_answer]" in draft:
            verified = False
            notes.append("Draft is empty or contains unresolved [rag_live_answer] placeholder.")

        for item in state["tool_results"]:
            tool_name = item["tool"]
            out = item["output"]

            if tool_name == "calculate_metric":
                expected = str(out["result"])
                expected_int = expected.removesuffix(".0")
                if expected not in draft and expected_int not in draft:
                    verified = False
                    msg = f"Missing exact calculated value: {expected} {out['unit']}".strip()
                    notes.append(msg)

            elif tool_name == "search_audit_docs":
                chunks = out.get("chunks", [])
                chunk_ids = [c["chunk_id"] for c in chunks]
                if chunk_ids:
                    has_exact = any(cid in draft for cid in chunk_ids)
                    valid_pages = {
                        m.group(1)
                        for cid in chunk_ids
                        if (m := re.search(r":p(\d+)$", cid))
                    }
                    has_page_ref = bool(
                        valid_pages
                        and re.search(
                            r"\[[^\]]*\b(?:" + "|".join(sorted(valid_pages)) + r")\b[^\]]*\]",
                            draft,
                        )
                    )
                    if not (has_exact or has_page_ref):
                        verified = False
                        notes.append(f"Missing citation from {chunk_ids}")

        if verified:
            notes.append("All deterministic checks passed.")
            return {
                "final_answer": draft,
                "verified": True,
                "verification_notes": notes,
                "trace": [*state["trace"], "verifier:passed=True"],
            }

        next_step = state["step_count"] + 1
        return {
            "step_count": next_step,
            "final_answer": draft,
            "verified": False,
            "verification_notes": notes,
            "trace": [*state["trace"], f"verifier:passed=False(step={next_step})"],
        }

    def verifier_edge(state: AgentState) -> Literal["synthesizer_node", "__end__"]:
        if state["verified"]:
            return END
        if state["step_count"] >= state["max_steps"]:
            return END
        return "synthesizer_node"

    graph = StateGraph(AgentState)
    graph.add_node("router_node", router_node)
    graph.add_node("tool_node", tool_node)
    graph.add_node("synthesizer_node", synthesizer_node)
    graph.add_node("verifier_node", verifier_node)

    graph.add_edge(START, "router_node")
    graph.add_conditional_edges("router_node", route_edge)
    graph.add_edge("tool_node", "synthesizer_node")
    graph.add_edge("synthesizer_node", "verifier_node")
    graph.add_conditional_edges(
        "verifier_node",
        verifier_edge,
        {"synthesizer_node": "synthesizer_node", END: END},
    )

    return graph.compile()
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.agent import RouteDecision, build_agent_graph


class AlwaysBadGateway:
    """Always returns an unverified placeholder draft."""

    def __init__(self) -> None:
        self.call_count = 0

    async def generate(self, req):
        self.call_count += 1
        return SimpleNamespace(content="[rag_live_answer]", provider="mock")


def test_max_steps_clean_termination() -> None:
    """HD-002: Agent terminates cleanly at max_steps=3 when verifier never passes."""
    gateway = AlwaysBadGateway()
    graph = build_agent_graph(gateway)

    initial_state = {
        "question": "What is the Rampura Agucha target?",
        "tenant_id": "deal_alpha",
        "step_count": 0,
        "max_steps": 3,
        "decision": {},
        "tool_results": [],
        "draft_answer": "",
        "final_answer": "",
        "verified": False,
        "verification_notes": [],
        "trace": [],
    }

    fake_decision = RouteDecision(action="search_audit_docs", query="Rampura Agucha")
    fake_rag_output = {
        "mode": "live",
        "chunks": [{"chunk_id": "hzl_p75", "text": "Rampura Agucha targets 7 Mtpa."}],
    }

    with (
        patch(
            "src.agent.generate_structured",
            new=AsyncMock(return_value=(fake_decision, None)),
        ),
        patch("src.agent.search_audit_docs") as mock_rag_tool,
    ):
        mock_rag_tool.invoke.return_value = fake_rag_output
        result = asyncio.run(graph.ainvoke(initial_state))

    assert result["verified"] is False
    assert result["step_count"] == 3
    assert gateway.call_count == 2  # Step 1: tool_node; Steps 2-3: 2 synthesizer attempts
    assert result["trace"][-1] == "verifier:passed=False(step=3)"
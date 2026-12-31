import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.agent import RouteDecision, build_agent_graph


class FakeRepairGateway:
    """Returns a bad draft on call 1, then a repaired draft on call 2."""

    def __init__(self) -> None:
        self.prompts_seen: list[str] = []

    async def generate(self, req):
        self.prompts_seen.append(req.messages[-1].content)
        if len(self.prompts_seen) == 1:
            return SimpleNamespace(
                content="Rampura Agucha has a strong production target.",
                provider="mock",
            )
        return SimpleNamespace(
            content="Rampura Agucha targets 7 Mtpa [hzl_p75].",
            provider="mock",
        )


def test_numeric_and_citation_self_correction() -> None:
    """HD-001: Verifier catches missing citation on attempt 1 and repairs on attempt 2."""
    gateway = FakeRepairGateway()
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

    assert result["verified"] is True
    assert "[hzl_p75]" in result["final_answer"]
    assert len(gateway.prompts_seen) == 2
    assert "Previous draft failed verification:" in gateway.prompts_seen[1]
    assert "Missing citation from ['hzl_p75']" in gateway.prompts_seen[1]
    assert "verifier:passed=True" in result["trace"]
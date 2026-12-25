import asyncio

from src.agent import build_agent_graph
from src.config import get_settings
from src.gateway import LLMGateway, build_http_client


async def run_case(agent, title: str, question: str) -> None:
    print(f"\n=== {title} ===")
    result = await agent.ainvoke(
        {
            "question": question,
            "tenant_id": "deal_alpha",
            "step_count": 0,
            "max_steps": 2,
            "decision": {},
            "tool_results": [],
            "draft_answer": "",
            "final_answer": "",
            "verified": False,
            "verification_notes": [],
            "trace": [],
        }
    )
    print("Trace:       ", " -> ".join(result["trace"]))
    print("Verified:    ", result["verified"], "|", result["verification_notes"])
    print("Final Answer:", result["final_answer"])


async def main() -> None:
    settings = get_settings()
    async with build_http_client(settings) as client:
        gateway = LLMGateway.from_client(client, settings)
        agent = build_agent_graph(gateway)

        await run_case(
            agent,
            "Case 1: Deterministic Math Route",
            "Revenue grew from 1200 INR Cr to 1500 INR Cr. What is the exact percentage growth?",
        )
        await run_case(
            agent,
            "Case 2: Audit Filing Search Route",
            "What does the Hindustan Zinc FY 2025-26 filing say about Rampura Agucha?",
        )


if __name__ == "__main__":
    asyncio.run(main())
import asyncio

from src.config import get_settings
from src.gateway import LLMGateway, build_http_client
from src.schemas import ChatMessage, LLMRequest


async def main() -> None:
    settings = get_settings()
    async with build_http_client(settings) as client:
        gateway = LLMGateway.from_client(client, settings)

        print("\n--- Provider Readiness ---")
        for health in await gateway.check_readiness("text"):
            print(health.model_dump())

        print("\n--- Live Gateway Smoke Call ---")
        req = LLMRequest(
            messages=[
                ChatMessage(role="system", content="Reply in one short sentence."),
                ChatMessage(role="user", content="What is 2 + 2?"),
            ],
            max_tokens=64,
        )
        res = await gateway.generate(req)
        print(
            {
                "provider": res.provider,
                "model": res.model,
                "fallback_used": res.fallback_used,
                "attempts": res.attempts,
                "latency_ms": res.latency_ms,
                "content": res.content,
            }
        )


if __name__ == "__main__":
    asyncio.run(main())

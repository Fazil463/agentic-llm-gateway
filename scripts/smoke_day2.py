import asyncio

from pydantic import BaseModel, Field

from src.config import get_settings
from src.gateway import LLMGateway, build_http_client
from src.schemas import ChatMessage
from src.structured import generate_structured
from src.tools import calculate_metric, search_audit_docs


class AuditSummary(BaseModel):
    metric_name: str = Field(..., description="Short name of the financial metric.")
    value: float = Field(..., description="Numeric value only.")
    unit: str = Field(..., description="Unit such as '%' or 'INR Cr'.")
    confidence: str = Field(..., pattern="^(high|medium|low)$")


async def main() -> None:
    print("\n--- 1. Testing Safe AST Calculator Tool ---")
    calc_out = calculate_metric.invoke(
        {"expression": "(1500 - 1200) / 1200 * 100", "unit": "%"}
    )
    print("Valid math:", calc_out)

    try:
        calculate_metric.invoke({"expression": "__import__('os').system('echo hacked')"})
    except ValueError as err:
        print("Security block worked:", err)

    print("\n--- 2. Testing Typed Audit Search Tool ---")
    print(search_audit_docs.invoke({"query": "Rampura Agucha", "tenant_id": "deal_alpha"}))

    print("\n--- 3. Testing Structured Output + 1x Repair ---")
    settings = get_settings()
    async with build_http_client(settings) as client:
        gateway = LLMGateway.from_client(client, settings)
        result, repair_used = await generate_structured(
            gateway=gateway,
            messages=[
              ChatMessage(
                    role="user",
                    content=(
                        "Revenue grew from 1200 INR Cr to 1500 INR Cr (25% growth). "
                        "Extract the growth percentage."
                    ),
                )
            ],
            schema=AuditSummary,
        )
        print("Validated Pydantic Object:", result.model_dump())
        print("Repair used:", repair_used)


if __name__ == "__main__":
    asyncio.run(main())
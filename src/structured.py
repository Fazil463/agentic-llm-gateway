from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from src.gateway import LLMGateway
from src.schemas import ChatMessage, LLMRequest

T = TypeVar("T", bound=BaseModel)


class StructuredOutputError(Exception):
    """Raised when the LLM fails schema validation even after 1x repair."""


def _extract_json_text(raw: str) -> str:
    """Strip markdown ```json ... ``` fences if the model wrapped its output."""
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if fenced:
        return fenced.group(1).strip()
    return text


async def generate_structured(
    gateway: LLMGateway,
    messages: list[ChatMessage],
    schema: type[T],
    max_tokens: int = 512,
    temperature: float = 0.0,
) -> tuple[T, bool]:
    """
    Call LLMGateway and validate output against `schema`.
    If validation fails, performs exactly ONE validation-guided repair call.
    Returns: (validated_model, repair_used)
    """
    schema_json = json.dumps(schema.model_json_schema(), indent=2)
    system_contract = ChatMessage(
        role="system",
        content=(
            "You MUST respond with ONLY a valid JSON object matching this exact "
            f"JSON Schema. No prose, no markdown fences.\n\n{schema_json}"
        ),
    )
    full_messages = [system_contract, *messages]

    # Attempt 1: Normal generation
    req = LLMRequest(
        messages=full_messages,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    res = await gateway.generate(req)

    try:
        cleaned = _extract_json_text(res.content)
        return schema.model_validate_json(cleaned), False
    except (ValidationError, ValueError) as first_err:
        # Attempt 2: Exactly 1x validation-guided JSON repair (HD-001)
        repair_messages = [
            *full_messages,
            ChatMessage(role="assistant", content=res.content),
            ChatMessage(
                role="user",
                content=(
                    "Your previous response failed JSON/schema validation with this error:\n"
                    f"{first_err}\n\n"
                    "Fix it and return ONLY the corrected valid JSON object."
                ),
            ),
        ]
        repair_req = LLMRequest(
            messages=repair_messages,
            max_tokens=max_tokens,
            temperature=0.0,
        )
        repair_res = await gateway.generate(repair_req)

        try:
            cleaned_repair = _extract_json_text(repair_res.content)
            return schema.model_validate_json(cleaned_repair), True
        except (ValidationError, ValueError) as second_err:
            raise StructuredOutputError(
                f"Failed to validate {schema.__name__} after 1x repair: {second_err}"
            ) from second_err

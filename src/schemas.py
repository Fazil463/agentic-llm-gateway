from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(..., min_length=1)


class LLMRequest(BaseModel):
    request_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    messages: list[ChatMessage] = Field(..., min_length=1)
    modality: Literal["text", "vision"] = "text"
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=1, le=8192)
    json_mode: bool = False
    local_only: bool = False


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class LLMResponse(BaseModel):
    request_id: str
    content: str
    provider: str
    model: str
    usage: TokenUsage = Field(default_factory=TokenUsage)
    latency_ms: float
    attempts: int = 1
    fallback_used: bool = False


class ProviderHealth(BaseModel):
    provider: str
    ready: bool
    model: str
    detail: str

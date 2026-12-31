import time
from typing import Any, Protocol

import httpx

from src.config import Settings
from src.schemas import LLMRequest, LLMResponse, ProviderHealth, TokenUsage

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


class ProviderError(Exception):
    """Typed error raised by LLM providers so the gateway can decide retry vs fallback."""

    def __init__(
        self,
        *,
        provider: str,
        error_code: str,
        detail: str,
        retryable: bool,
        status_code: int | None = None,
    ) -> None:
        super().__init__(f"[{provider}] {error_code}: {detail}")
        self.provider = provider
        self.error_code = error_code
        self.detail = detail
        self.retryable = retryable
        self.status_code = status_code


class LLMProvider(Protocol):
    """Thin structural contract for any cloud or local LLM backend."""

    provider_name: str

    async def generate(self, request: LLMRequest) -> LLMResponse: ...

    async def check_ready(self, modality: str = "text") -> ProviderHealth: ...


class GroqProvider:
    """Async Groq adapter using Groq's OpenAI-compatible Chat Completions endpoint."""

    provider_name = "groq"

    def __init__(self, client: httpx.AsyncClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    def _model_for(self, modality: str) -> str:
        return (
            self._settings.groq_vision_model
            if modality == "vision"
            else self._settings.groq_text_model
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        if not self._settings.has_groq_key or self._settings.groq_api_key is None:
            raise ProviderError(
                provider=self.provider_name,
                error_code="MISSING_API_KEY",
                detail="GROQ_API_KEY is not configured.",
                retryable=False,
            )

        model = self._model_for(request.modality)
        url = f"{self._settings.groq_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._settings.groq_api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
            "max_completion_tokens": request.max_tokens,
        }
        if request.json_mode:
            payload["response_format"] = {"type": "json_object"}

        start = time.perf_counter()
        try:
            response = await self._client.post(
                url,
                headers=headers,
                json=payload,
                timeout=self._settings.llm_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                provider=self.provider_name,
                error_code="TIMEOUT",
                detail=f"Groq request timed out after {self._settings.llm_timeout_seconds}s.",
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                provider=self.provider_name,
                error_code="NETWORK_ERROR",
                detail=f"Network error contacting Groq: {type(exc).__name__}",
                retryable=True,
            ) from exc

        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        if response.status_code != 200:
            retryable = response.status_code in RETRYABLE_STATUS_CODES
            raise ProviderError(
                provider=self.provider_name,
                error_code=f"HTTP_{response.status_code}",
                detail=response.text[:300],
                retryable=retryable,
                status_code=response.status_code,
            )

        data = response.json()
        choices = data.get("choices") or []
        if not choices or not choices[0].get("message", {}).get("content"):
            raise ProviderError(
                provider=self.provider_name,
                error_code="EMPTY_RESPONSE",
                detail="Groq returned no message content.",
                retryable=True,
            )

        raw_usage = data.get("usage") or {}
        usage = TokenUsage(
            prompt_tokens=int(raw_usage.get("prompt_tokens", 0)),
            completion_tokens=int(raw_usage.get("completion_tokens", 0)),
            total_tokens=int(raw_usage.get("total_tokens", 0)),
        )
        return LLMResponse(
            request_id=request.request_id,
            content=choices[0]["message"]["content"],
            provider=self.provider_name,
            model=model,
            usage=usage,
            latency_ms=latency_ms,
        )

    async def check_ready(self, modality: str = "text") -> ProviderHealth:
        model = self._model_for(modality)
        if not self._settings.has_groq_key:
            return ProviderHealth(
                provider=self.provider_name,
                ready=False,
                model=model,
                detail="GROQ_API_KEY is not set.",
            )
        return ProviderHealth(
            provider=self.provider_name,
            ready=True,
            model=model,
            detail="API key configured.",
        )


class OllamaProvider:
    """Async local Ollama adapter with explicit model-pulled verification."""

    provider_name = "ollama"

    def __init__(self, client: httpx.AsyncClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    def _model_for(self, modality: str) -> str:
        return (
            self._settings.ollama_vision_model
            if modality == "vision"
            else self._settings.ollama_text_model
        )

    @staticmethod
    def _normalize_tag(model_name: str) -> str:
        return model_name if ":" in model_name else f"{model_name}:latest"

    async def is_model_pulled(self, model_name: str) -> tuple[bool, str]:
        """Verify Ollama is reachable AND the target model exists locally."""
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/tags"
        try:
            response = await self._client.get(url, timeout=5.0)
        except httpx.RequestError as exc:
            return False, f"Ollama unreachable ({type(exc).__name__})."

        if response.status_code != 200:
            return False, f"Ollama /api/tags returned HTTP {response.status_code}."

        models = response.json().get("models") or []
        installed = {self._normalize_tag(m.get("name", "")) for m in models}
        target = self._normalize_tag(model_name)

        if target in installed:
            return True, f"Model '{model_name}' is pulled and ready."
        return False, f"Model '{model_name}' is not pulled locally (found: {sorted(installed)})."

    async def check_ready(self, modality: str = "text") -> ProviderHealth:
        model = self._model_for(modality)
        ok, detail = await self.is_model_pulled(model)
        return ProviderHealth(
            provider=self.provider_name,
            ready=ok,
            model=model,
            detail=detail,
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        model = self._model_for(request.modality)
        ok, detail = await self.is_model_pulled(model)
        if not ok:
            raise ProviderError(
                provider=self.provider_name,
                error_code="MODEL_NOT_PULLED",
                detail=detail,
                retryable=False,
            )

        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.model_dump() for m in request.messages],
            "stream": False,
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }
        if request.json_mode:
            payload["format"] = "json"

        start = time.perf_counter()
        try:
            response = await self._client.post(
                url,
                json=payload,
                timeout=self._settings.ollama_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                provider=self.provider_name,
                error_code="TIMEOUT",
                detail=f"Ollama timed out after {self._settings.ollama_timeout_seconds}s.",
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                provider=self.provider_name,
                error_code="NETWORK_ERROR",
                detail=f"Network error contacting Ollama: {type(exc).__name__}",
                retryable=True,
            ) from exc

        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        if response.status_code != 200:
            raise ProviderError(
                provider=self.provider_name,
                error_code=f"HTTP_{response.status_code}",
                detail=response.text[:300],
                retryable=response.status_code in RETRYABLE_STATUS_CODES,
                status_code=response.status_code,
            )

        data = response.json()
        content = (data.get("message") or {}).get("content", "")
        if not content:
            raise ProviderError(
                provider=self.provider_name,
                error_code="EMPTY_RESPONSE",
                detail="Ollama returned empty content.",
                retryable=True,
            )

        prompt_tokens = int(data.get("prompt_eval_count", 0))
        completion_tokens = int(data.get("eval_count", 0))
        usage = TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )
        return LLMResponse(
            request_id=request.request_id,
            content=content,
            provider=self.provider_name,
            model=model,
            usage=usage,
            latency_ms=latency_ms,
        )

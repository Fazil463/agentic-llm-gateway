import asyncio
import json
import logging
import random
from datetime import UTC, datetime
from typing import Any

import httpx

from src.config import Settings
from src.providers import GroqProvider, LLMProvider, OllamaProvider, ProviderError
from src.schemas import LLMRequest, LLMResponse, ProviderHealth
from src.security import redact_pii


class JsonLogFormatter(logging.Formatter):
    """Formats every log record as a single-line JSON object for log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_fields = getattr(record, "structured", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("agentic_llm_gateway")
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def build_http_client(settings: Settings) -> httpx.AsyncClient:
    """Creates one pooled AsyncClient to share across the FastAPI app lifespan."""
    return httpx.AsyncClient(
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        timeout=httpx.Timeout(settings.llm_timeout_seconds),
    )


class GatewayExhaustedError(Exception):
    """Raised when both primary and fallback providers fail."""

    def __init__(self, primary_error: ProviderError, fallback_error: ProviderError | None = None):
        self.primary_error = primary_error
        self.fallback_error = fallback_error
        msg = f"Primary failed ({primary_error})"
        if fallback_error:
            msg += f"; Fallback failed ({fallback_error})"
        super().__init__(msg)


class LLMGateway:
    """Resilient dual-model gateway with semaphore throttling, retries, and local fallback."""

    def __init__(
        self,
        *,
        primary: LLMProvider,
        fallback: LLMProvider | None,
        settings: Settings,
        logger: logging.Logger | None = None,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._settings = settings
        self._semaphore = asyncio.Semaphore(settings.llm_max_concurrency)
        self._logger = logger or configure_logging(settings.log_level)

    @classmethod
    def from_client(cls, client: httpx.AsyncClient, settings: Settings) -> "LLMGateway":
        primary = GroqProvider(client=client, settings=settings)
        fallback = (
            OllamaProvider(client=client, settings=settings)
            if settings.enable_ollama_fallback
            else None
        )
        return cls(primary=primary, fallback=fallback, settings=settings)

    def _log(self, level: int, message: str, **fields: Any) -> None:
        self._logger.log(level, message, extra={"structured": fields})

    def _redact_request_for_cloud(self, request: LLMRequest) -> tuple[LLMRequest, int]:
        """Return an immutable copy of request with PII scrubbed from all message contents."""
        total_hits = 0
        sanitized_messages = []
        for msg in request.messages:
            cleaned, hits = redact_pii(msg.content)
            total_hits += hits
            sanitized_messages.append(msg.model_copy(update={"content": cleaned}))
        return request.model_copy(update={"messages": sanitized_messages}), total_hits

    async def _call_with_retry(
        self, provider: LLMProvider, request: LLMRequest
    ) -> tuple[LLMResponse, int]:
        max_attempts = self._settings.llm_max_retries + 1
        last_error: ProviderError | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                response = await provider.generate(request)
                response.attempts = attempt
                return response, attempt
            except ProviderError as exc:
                last_error = exc
                self._log(
                    logging.WARNING,
                    "provider_attempt_failed",
                    request_id=request.request_id,
                    provider=provider.provider_name,
                    attempt=attempt,
                    max_attempts=max_attempts,
                    error_code=exc.error_code,
                    retryable=exc.retryable,
                )
                if not exc.retryable or attempt >= max_attempts:
                    raise

                # Exponential backoff with small random jitter to prevent thundering herd
                base = self._settings.llm_retry_base_delay_seconds
                delay = (base * (2 ** (attempt - 1))) + random.uniform(0.0, 0.25)
                await asyncio.sleep(delay)

        assert last_error is not None
        raise last_error

    async def generate(self, request: LLMRequest) -> LLMResponse:
        async with self._semaphore:
            # Privacy / local-only override (no cloud egress, so no redaction needed)
            if request.local_only:
                if self._fallback is None:
                    raise ProviderError(
                        provider="ollama",
                        error_code="LOCAL_PROVIDER_DISABLED",
                        detail="local_only requested but Ollama fallback is disabled.",
                        retryable=False,
                    )
                response, _ = await self._call_with_retry(self._fallback, request)
                self._log(
                    logging.INFO,
                    "llm_call_succeeded",
                    request_id=request.request_id,
                    provider=response.provider,
                    model=response.model,
                    latency_ms=response.latency_ms,
                    attempts=response.attempts,
                    fallback_used=False,
                    local_only=True,
                )
                return response

            cloud_request, pii_hits = self._redact_request_for_cloud(request)
            if pii_hits > 0:
                self._log(
                    logging.INFO,
                    "cloud_pii_redacted",
                    request_id=request.request_id,
                    provider=self._primary.provider_name,
                    pii_redacted_count=pii_hits,
                )

            try:
                response, _ = await self._call_with_retry(self._primary, cloud_request)
                self._log(
                    logging.INFO,
                    "llm_call_succeeded",
                    request_id=request.request_id,
                    provider=response.provider,
                    model=response.model,
                    latency_ms=response.latency_ms,
                    attempts=response.attempts,
                    fallback_used=False,
                    pii_redacted_count=pii_hits,
                )
                return response
            except ProviderError as primary_err:
                if self._fallback is None:
                    raise GatewayExhaustedError(primary_err) from primary_err

                self._log(
                    logging.WARNING,
                    "triggering_local_fallback",
                    request_id=request.request_id,
                    primary_provider=self._primary.provider_name,
                    primary_error_code=primary_err.error_code,
                    fallback_provider=self._fallback.provider_name,
                )

                try:
                    fallback_response, _ = await self._call_with_retry(self._fallback, request)
                    fallback_response.fallback_used = True
                    self._log(
                        logging.INFO,
                        "llm_call_succeeded",
                        request_id=request.request_id,
                        provider=fallback_response.provider,
                        model=fallback_response.model,
                        latency_ms=fallback_response.latency_ms,
                        attempts=fallback_response.attempts,
                        fallback_used=True,
                    )
                    return fallback_response
                except ProviderError as fallback_err:
                    self._log(
                        logging.ERROR,
                        "gateway_exhausted",
                        request_id=request.request_id,
                        primary_error_code=primary_err.error_code,
                        fallback_error_code=fallback_err.error_code,
                    )
                    raise GatewayExhaustedError(primary_err, fallback_err) from fallback_err

    async def check_readiness(self, modality: str = "text") -> list[ProviderHealth]:
        checks = [self._primary.check_ready(modality)]
        if self._fallback is not None:
            checks.append(self._fallback.check_ready(modality))
        return list(await asyncio.gather(*checks))
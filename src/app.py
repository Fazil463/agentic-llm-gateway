from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field

from src.agent import build_agent_graph
from src.config import get_settings
from src.gateway import LLMGateway, build_http_client
from src.security import verify_tenant_api_key

logger = logging.getLogger("agentic_llm_gateway")


class AgentQueryRequest(BaseModel):
    question: str = Field(..., min_length=3, description="User question for the bounded agent.")
    tenant_id: str | None = Field(default=None, description="Optional tenant isolation ID.")
    max_steps: int = Field(default=3, ge=1, le=5, description="Hard ceiling on tool steps.")


class AgentQueryResponse(BaseModel):
    request_id: str
    tenant_id: str
    final_answer: str
    verified: bool
    verification_notes: list[str]
    trace: list[str]
    latency_ms: float


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize shared HTTP pool, gateway, and compiled graph once at startup."""
    settings = get_settings()
    async with build_http_client(settings) as client:
        gateway = LLMGateway.from_client(client, settings)
        app.state.settings = settings
        app.state.gateway = gateway
        app.state.agent = build_agent_graph(gateway)
        logger.info(json.dumps({"event": "app_started", "status": "ready"}))
        yield
        logger.info(json.dumps({"event": "app_shutdown", "status": "closed"}))


app = FastAPI(
    title="Agentic LLM Gateway",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/agent/run", response_model=AgentQueryResponse)
async def run_agent(
    payload: AgentQueryRequest,
    request: Request,
    auth_tenant_id: str = Depends(verify_tenant_api_key),
) -> AgentQueryResponse:
    if payload.tenant_id and payload.tenant_id != auth_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key is not authorized for the requested tenant_id.",
        )

    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    agent = request.app.state.agent

    try:
        result: dict[str, Any] = await agent.ainvoke(
            {
                "question": payload.question,
                "tenant_id": auth_tenant_id,
                "step_count": 0,
                "max_steps": payload.max_steps,
                "decision": {},
                "tool_results": [],
                "draft_answer": "",
                "final_answer": "",
                "verified": False,
                "verification_notes": [],
                "trace": [],
            }
        )
    except Exception as exc:
        logger.error(
            json.dumps(
                {
                    "event": "agent_run_failed",
                    "request_id": request_id,
                    "tenant_id": auth_tenant_id,
                    "error": str(exc),
                }
            )
        )
        raise HTTPException(status_code=500, detail="Agent execution failed.") from exc

    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    logger.info(
        json.dumps(
            {
                "event": "agent_run_completed",
                "request_id": request_id,
                "tenant_id": auth_tenant_id,
                "verified": result["verified"],
                "latency_ms": latency_ms,
                "trace": result["trace"],
            }
        )
    )

    return AgentQueryResponse(
        request_id=request_id,
        tenant_id=auth_tenant_id,
        final_answer=result["final_answer"],
        verified=result["verified"],
        verification_notes=result["verification_notes"],
        trace=result["trace"],
        latency_ms=latency_ms,
    )
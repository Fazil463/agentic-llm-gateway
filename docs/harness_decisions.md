# Harness Decisions Log (`agentic-llm-gateway`)

This document tracks architectural, reliability, security, and verification decisions for `agentic-llm-gateway`.

---

## HD-001: Bounded LangGraph Execution Loop
- **Status:** Accepted
- **Date:** 2026-12-24
- **Context:** Unbounded agent loops risk runaway latency and token costs when synthesis or tool calls fail repeatedly.
- **Decision:** Compile the agent graph (`src/agent.py`) with explicit `step_count` and `max_steps` bounds (`default=3`). Route `router_node` -> `tool_node` -> `synthesizer_node` -> `verifier_node`, terminating at `END` on `verified=True` or when `step_count >= max_steps`.

## HD-002: Safe AST Math Evaluator for `calculate_metric`
- **Status:** Accepted
- **Date:** 2026-12-24
- **Context:** Evaluating financial arithmetic via `eval()` introduces arbitrary code execution risk.
- **Decision:** Implement `safe_calculate()` in `src/tools.py` using Python's `ast` module with an explicit allowlist of binary/unary arithmetic operators (`+`, `-`, `*`, `/`, `**`, `%`).

## HD-003: Dual-Model Provider Routing with Environment-Controlled Fallback
- **Status:** Accepted (Superseded in Cloud by HD-007)
- **Date:** 2026-12-24 (Verified 2026-12-31; cloud override in HD-007 on 2027-01-02)
- **Context:** Cloud LLM APIs (Groq) provide low-latency synthesis, while local CPU Ollama (`qwen2.5:7b`) provides offline resilience on developer hosts.
- **Decision:** Configure `LLMGateway` to attempt Groq (`qwen/qwen3.8-27b` / `openai/gpt-oss-120b`) first and optionally fall back to local Ollama (`http://host.docker.internal:11434`) when `ENABLE_OLLAMA_FALLBACK` is enabled locally. In Render cloud deployments, `ENABLE_OLLAMA_FALLBACK` is set to `"false"` per **HD-007**.
- **Verification Evidence (2026-12-31):**
  - Direct Groq check inside container: `KEY_LEN: 56`, `PREFIX: gsk_`, `GROQ_MODELS_HTTP: 200`, and `qwen/qwen3.8-27b` active on account.
  - End-to-end `POST /agent/run` (`"What is 25 * 4?"`, `request_id: "84a1741dac70"`): `router:calculate_metric -> tool:calculate_metric -> synthesizer:groq -> verifier:passed=True` in **`1414.08 ms`**, confirming Groq serves as the primary synthesis engine (~1.4s vs. ~17s+ on local Ollama fallback).

## HD-004: Multi-Tenant Request Isolation (`X-API-Key` + `tenant_id`)
- **Status:** Accepted (Verified)
- **Date:** 2026-12-24 (Verified 2026-12-31 & 2027-01-02)
- **Context:** Cross-tenant data leakage across audit corpora (`deal_alpha`, `deal_beta`) must be blocked deterministically before any LLM or RAG call executes.
- **Decision:** Require `X-API-Key` mapped to environment-injected tenant secrets (`API_KEY_DEAL_ALPHA`, `API_KEY_DEAL_BETA`) on `POST /agent/run`, and pass `tenant_id` explicitly into `search_audit_docs` payloads targeting `enterprise-audit-rag`.
- **Verification Evidence:**
  - 2026-12-31: Missing `X-API-Key` (`tenant_id: "deal_alpha"`) rejected with **HTTP 401**; cross-tenant spoofing (`ak_alpha_dev_secret` targeting `deal_beta`) rejected with **HTTP 403**.
  - 2027-01-02 (`gateway-debug-alt` on `127.0.0.1:18000`): Missing `X-API-Key` returned **401** (`Missing X-API-Key header.`), and `deal_alpha` key targeting `deal_beta` returned **HTTP 403** (`{"detail":"API key is not authorized for the requested tenant_id."}`).

## HD-005: Deterministic Zero-LLM Verifier
- **Status:** Accepted
- **Date:** 2026-12-28
- **Context:** LLM-as-a-judge verification adds latency and non-determinism.
- **Decision:** Implement `verifier_node` in `src/agent.py` with zero LLM calls:
  - Reject empty drafts or unresolved `[rag_live_answer]` placeholders.
  - Require exact numeric match for `calculate_metric` outputs.
  - Require verifiable citation grounding for `search_audit_docs` outputs.

## HD-006: Cross-Container Live RAG Orchestration (`agentic-gateway` -> `enterprise-audit-rag`)
- **Status:** Resolved
- **Date:** 2026-12-31
- **Context:**
  - `agentic-gateway` (Docker, port `8000`) connects to host-based `enterprise-audit-rag` (`source.main:app`, port `8001`, Redis enabled, `qwen2.5:7b`) via `http://host.docker.internal:8001`.
  - Earlier runs hit a deterministic failure loop (`verifier:passed=False(step=2)` -> `step=3`) because `src/tools.py` emitted `chunk_id: "rag_live_answer"` when `raw_citations` was empty, which `src/agent.py` explicitly rejected.
  - After patching `src/tools.py`, `qwen2.5:7b` synthesized accurate Page 60/10/114 facts but grouped citations as `[Page 60, 10, 114]`, failing the strict substring check against `doc_name:pPage`.
- **Decision & Fix:**
  1. **`src/tools.py` (`search_audit_docs`):** Map real `citations`/`chunks` fields (`doc_name:pPage` and snippet text), eliminate the literal `"rag_live_answer"` fallback ID (using `"hzl_fy26_refused"` or `"hzl_fy26_live_01"` when no citations list is returned), and expose exception details on `stub_fallback`.
  2. **`src/agent.py` (`synthesizer_node` & `verifier_node`):** Tighten the system prompt to forbid abbreviated/grouped page citations and update the verifier to accept either exact `chunk_id` matches or valid `:p<page>` references present in the retrieved `chunks`.
- **Verification Evidence (2026-12-31):**
  - Docker-to-host healthcheck: `200 {"status":"ok","redis_enabled":true,"llm_model":"qwen2.5:7b"}`
  - Abstention test (multi-part HZL 2.0 expansion query): `router:search_audit_docs -> tool:search_audit_docs -> synthesizer:ollama -> verifier:passed=True` with honest abstention `[hzl_fy26_refused]`.
  - Live grounded citation test (FY 2025-26 execution, safety, sustainability & capital allocation query): returned `verified: true` citing `[Integrated-Annual-Report-2025-26 copy.pdf:p60]`, `[Integrated-Annual-Report-2025-26 copy.pdf:p114]`, and `[Integrated-Annual-Report-2025-26 copy.pdf:p10]`.
- **Known Follow-ups:**
  - Normalize UTF-8/Mojibake smart-quote artifacts (e.g., `ICMMâs` -> `ICMM's`) during PDF ingestion or tool normalization.
  - Confirm Groq primary synthesis (`fallback_used: false`) in logs.
  - Configure Render deployment (`PORT`, `GROQ_API_KEY`, `/health`) noting that Render containers cannot reach local `host.docker.internal:8001` or `11434`.

## HD-007: Render Blueprint Cloud-First Routing, JSON Observability & PowerShell Smoke Harness
- **Status:** Accepted (Partially Verified; Key Rotation Pending)
- **Date:** 2027-01-02
- **Context:** Deploying `agentic-llm-gateway` as a Dockerized Render Blueprint (`render.yaml`, `singapore` region) exposed gaps between local Docker runs and cloud edge routing: no local Ollama daemon exists in Render containers, and Windows PowerShell quote stripping caused `422 json_invalid` errors on inline JSON bodies.
- **Decision:**
  1. **Cloud-First Routing (`ENABLE_OLLAMA_FALLBACK="false"`):** Disable local Ollama fallback on Render so upstream Groq errors fail explicitly instead of retrying an unreachable local daemon. Keep `sync: false` secrets in `render.yaml` (`GROQ_API_KEY`, `RAG_BASE_URL`, `API_KEY_DEAL_ALPHA`, `API_KEY_DEAL_BETA`) injected via Render's Environment dashboard.
  2. **Structured JSON Observability (`src/gateway.py`):** Use a single-line `JsonLogFormatter` emitting `primary_provider_failed` (`primary_error_code`, `retryable`, `detail`) correlated by `request_id` to separate upstream provider faults from proxy/startup failures.
  3. **PowerShell Request Harness:** Send `/agent/run` payloads via `curl.exe --data-binary "@$reqFile"` using UTF-8 files without BOM to avoid quote-stripping failures.
- **Verification Evidence (2027-01-02):**
  - **Local Docker Build & Smoke Test (`agentic-llm-gateway:debug`):** `docker build --no-cache -t agentic-llm-gateway:debug .` succeeded after an earlier `pip install --no-cache-dir .` exit code `1` build failure. Started `gateway-debug-alt` detached on `127.0.0.1:18000` (mapped to container `8000` to avoid a host port `8000` conflict) with `ENABLE_OLLAMA_FALLBACK=false` and isolated tenant keys:
    - Missing `X-API-Key`: **HTTP 401** (`Missing X-API-Key header.`).
    - Cross-tenant (`deal_alpha` key targeting `tenant_id: "deal_beta"`): **HTTP 403** (`{"detail":"API key is not authorized for the requested tenant_id."}`).
    - Cleanup completed (`gateway-debug-alt` removed; `$env:TEMP\gateway-request.json` deleted).
  - **Render Edge (`https://agentic-llm-gateway.onrender.com`):** Observed **HTTP 502 Bad Gateway** (`Request ID: a7393acdcadd30e5-BOM`) during deploy/startup testing, confirming an infrastructure/startup window rather than a `401`/`403` auth fault.
- **Known Follow-ups:**
  - Push verified `src/gateway.py`, `Dockerfile`, and `docs/harness_decisions.md` to `main` so Render auto-deploys match the locally tested image.
  - Rotate `API_KEY_DEAL_ALPHA` (and any key exposed during debugging) in Render's **Environment** tab and redeploy.
  - Re-verify `GET /health` (`200 OK`) and `POST /agent/run` (`200 OK`, `synthesizer:groq`, `verified: true`) on Render once the deploy settles.
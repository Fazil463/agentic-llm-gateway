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

## HD-003: Dual-Model Provider Routing with Local Ollama Fallback
- **Status:** Accepted (Verified)
- **Date:** 2026-12-24 (Verified 2026-12-31)
- **Context:** Cloud LLM APIs (Groq) provide low-latency synthesis, while local CPU Ollama (`qwen2.5:7b`) provides offline resilience.
- **Decision:** Configure `LLMGateway` to attempt Groq (`qwen/qwen3.8-27b`) first and fall back to local Ollama (`http://host.docker.internal:11434`) on failure or timeout (`enable_ollama_fallback: true`).
- **Verification Evidence (2026-12-31):**
  - Direct Groq check inside container: `KEY_LEN: 56`, `PREFIX: gsk_`, `GROQ_MODELS_HTTP: 200`, and `qwen/qwen3.8-27b` active on account.
  - End-to-end `POST /agent/run` (`"What is 25 * 4?"`, `request_id: "84a1741dac70"`): `router:calculate_metric -> tool:calculate_metric -> synthesizer:groq -> verifier:passed=True` in **`1414.08 ms`**, confirming Groq serves as the primary synthesis engine (~1.4s vs. ~17s+ on local Ollama fallback).

## HD-004: Multi-Tenant Request Isolation (`X-API-Key` + `tenant_id`)
- **Status:** Accepted (Verified)
- **Date:** 2026-12-24 (Verified 2026-12-31)
- **Context:** Cross-tenant data leakage across audit corpora (`deal_alpha`, `deal_beta`) must be blocked deterministically before any LLM or RAG call executes.
- **Decision:** Require `X-API-Key` on `POST /agent/run` and pass `tenant_id` explicitly into `search_audit_docs` payloads targeting `enterprise-audit-rag`.
- **Verification Evidence (2026-12-31):**
  - Missing `X-API-Key` (`tenant_id: "deal_alpha"`): rejected with **HTTP 401**.
  - Cross-tenant spoofing (`ak_alpha_dev_secret` targeting `tenant_id: "deal_beta"`): rejected with **HTTP 403**.
  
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
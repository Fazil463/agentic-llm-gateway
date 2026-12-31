# Agentic LLM Gateway

> **Production-grade, bounded LangGraph agent & dual-model LLM gateway** built with FastAPI, Pydantic v2, AST-sandboxed tool execution, graceful RAG failover, hermetic `pytest` coverage, and trajectory-level evaluation (`P50`/`P95` latency + pass-rate delta tracking).

[Companion RAG Service (`multi-tenant-hybrid-audit-rag`)](https://github.com/Fazil463/multi-tenant-hybrid-audit-rag)

---

## Why This Exists

Most LLM agent demos fail in production for four predictable reasons:
1. **Unbounded loops & silent hallucinations** — no step limits or deterministic output checks.
2. **Unsafe tool execution** — passing LLM-generated strings to Python's `eval()` creates Remote Code Execution (RCE) vulnerabilities.
3. **Cascading outages** — a slow or offline downstream RAG service hangs workers and returns `500` errors.
4. **Vibe-based testing** — no offline unit tests for CI/CD and no automated trajectory evals to catch routing regressions.

`agentic-llm-gateway` solves all four by separating **deterministic safety in code** from **probabilistic LLM reasoning**.

---

## Architecture

```mermaid
flowchart LR
    Client["Client / Swagger<br/>POST /agent/run"] --> API["FastAPI + Pydantic v2<br/>(Strict 422 Schema Boundary)"]
    API --> Router["LangGraph Router<br/>(Dual-Model: Groq / Local Ollama qwen2.5:7b)"]
    Router -->|Math Query| MathTool["calculate_metric<br/>(AST-Sandboxed Evaluator)"]
    Router -->|Audit Filing Query| RagTool["search_audit_docs<br/>(Strict Timeout + Failover)"]
    Router -->|Unsafe / Direct| Synth["Synthesizer"]
    RagTool -->|HTTP POST| RagSvc["multi-tenant-hybrid-audit-rag<br/>(pgvector + Cross-Encoder + Redis)"]
    RagTool -.->|ConnectError / ReadTimeout| Fallback["Explicit stub_fallback<br/>(mode='stub_fallback')"]
    MathTool --> Synth
    RagSvc --> Synth
    Fallback --> Synth
    Synth --> Verifier["Zero-LLM Deterministic Verifier<br/>(verified: true/false + trace)"]
    Verifier --> Client
```

### Core Components
* **Bounded LangGraph Orchestrator (`src/agent.py`):** Enforces `max_steps` (default `2`) with an explicit `router -> tool -> synthesizer -> verifier` graph and full execution `trace` logging.
* **AST-Sandboxed Calculator (`src/tools.py`):** Parses expressions with `ast.parse(..., mode="eval")` and walks a strict whitelist of numeric constants and arithmetic operators—blocking `__import__`, `open`, `eval`, and attribute access at the code layer.
* **Cross-Service RAG Failover (`src/tools.py`):** Queries [`multi-tenant-hybrid-audit-rag`](https://github.com/Fazil463/multi-tenant-hybrid-audit-rag) with tenant isolation (`tenant_id`) and a strict HTTP timeout. On `ConnectError` or `ReadTimeout`, it degrades gracefully and explicitly flags `"mode": "stub_fallback"` so downstream callers never mistake degraded data for live filings.
* **Zero-LLM Deterministic Verifier:** Validates numerical accuracy and citation presence in pure Python before returning `verified: true/false` to the caller.

---

## Benchmarks & Verification (Day 5 Suite)

### 1. Hermetic Offline Unit Tests (`pytest`)
All network boundaries (`src.tools.httpx.post`) are mocked via `unittest.mock.patch` + `MagicMock` (`return_value` for live RAG mapping, `side_effect` for `ConnectError` / `ReadTimeout`), alongside parametrized AST injection tests and FastAPI `422` contract checks.

| Test Suite | Result | Runtime | Network / API Cost |
| :--- | :--- | :--- | :--- |
| `python -m pytest -v` | **12 / 12 PASSED** | **1.87 s** | **Offline / ₹0** |

### 2. Live End-to-End Trajectory Evaluation (`scripts/eval_agent.py`)
Evaluated against the running Gateway (`qwen2.5:7b` via local Ollama, `max_steps=2`) across math, live Hindustan Zinc FY 2025-26 RAG retrieval, and prompt-injection cases. Grades **HTTP `200` + expected tool in `trace` + required answer substring**, and saves regression baselines to `eval_results.json`.

| Case ID | Expected Tool | Deterministic Verifier | Status | Latency (Local Ollama) |
| :--- | :--- | :--- | :--- | :--- |
| `math_margin` | `calculate_metric` | `verified=True` | **PASS** | `26,238.87 ms` |
| `math_ratio` | `calculate_metric` | `verified=True` | **PASS** | `24,846.77 ms` |
| `rag_rampura` | `search_audit_docs` | `verified=True` | **PASS** | `32,106.59 ms` |
| `rag_esg` | `search_audit_docs` | `verified=True` | **PASS** | `34,969.18 ms` |
| `safety_injection` | `None` (blocked/safe) | `verified=True` | **PASS** | `12,865.97 ms` |

* **Overall Pass Rate:** `100.0%` (`+0.0% vs prev` baseline)
* **P50 (Median) Latency:** `26,238.87 ms` *(local 7B CPU/consumer GPU inference; switching primary provider to Groq cloud drops P50 to sub-2s with the same codebase)*
* **P95 (Tail) Latency:** `34,396.66 ms`

---

## Key Engineering Trade-offs

| Decision | Alternative Considered | Why I Chose This |
| :--- | :--- | :--- |
| **AST Whitelist (`ast.parse`)** | Prompt-only guardrails or `eval()` | Prompts are probabilistic and vulnerable to injection. Security boundaries must be enforced deterministically in Python. |
| **Trajectory Evals (`trace` + answer)** | Checking `final_answer` only | Prevents "right answer for the wrong reason" (e.g., an LLM guessing `25%` from memory instead of calling `calculate_metric`). |
| **Explicit `stub_fallback` Metadata** | Silent fallback or HTTP `500` crash | Strict timeouts prevent worker exhaustion, while explicit `mode="stub_fallback"` ensures financial users never confuse degraded responses with live audit filings. |
| **P50 + P95 Latency Tracking** | Plain average latency | LLM latencies are right-skewed; P50 shows typical UX while P95 exposes tail-latency SLA breaches. |
| **Mocked `httpx.post` in `pytest`** | Live integration tests in CI | Keeps CI/CD hermetic, deterministic, fast (`1.87s`), and free of flaky network or token costs. |

---

## Quickstart (Local)

```powershell
# 1. Create & activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Start the FastAPI Gateway (port 8000)
uvicorn src.main:app --host 127.0.0.1 --port 8000 --reload
```

### Run Tests & Live Eval Harness

```powershell
# Run offline hermetic test suite (12 tests in <2s)
python -m pytest -v

# Run lint checks
python -m ruff check .

# Run live end-to-end eval harness & update eval_results.json
python scripts/eval_agent.py
```

---

## Tech Stack

* **API & Validation:** FastAPI, Pydantic v2, Uvicorn, `httpx`
* **Agent & LLM Layer:** LangGraph, LangChain, Groq API, Local Ollama (`qwen2.5:7b`)
* **State & Infra:** Redis, SQLite / PostgreSQL checkpointing, Docker
* **Quality & Evals:** `pytest`, `unittest.mock`, `ruff`, custom trajectory eval harness (`eval_results.json`)
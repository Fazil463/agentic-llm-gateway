# Agentic LLM Gateway

A production-ready **dual-model LLM gateway** and **bounded LangGraph agent** built with FastAPI, Pydantic v2, `httpx` connection pooling, and Docker. Designed to eliminate silent agent loops, unsafe `eval()` execution, and unverified LLM hallucinations in enterprise workflows.

---

## Architecture

```mermaid
flowchart LR
    A[Client] -->|POST /agent/run| B[FastAPI + Lifespan Pool]
    B --> C[router_node<br/>Structured Output + 1x Repair]
    C -->|max_steps check| D{route_edge<br/>Pure Python}
    D -->|Math / Search| E[tool_node<br/>AST Calculator / Tenant Search]
    D -->|Direct| F[synthesizer_node]
    E --> F
    F --> G[verifier_node<br/>0ms Deterministic Python Gate]
    G --> H[Structured JSON Response + Trace]

    C -.-> I[LLMGateway<br/>Groq Primary → Ollama Fallback]
    F -.-> I
```

---

## Key Engineering Features

* **Dual-Model Failover & Connection Pooling:** Uses a single shared `httpx.AsyncClient` managed via FastAPI `lifespan` (zero per-request socket churn). Routes primary inference to **Groq** with automatic fallback to local **Ollama (`qwen2.5:7b`)** on timeout or provider failure.
* **Bounded LangGraph State Machine:** Enforces a strict `step_count >= max_steps` ceiling before LLM routing, guaranteeing zero infinite tool loops or runaway API costs.
* **Provider-Agnostic Structured Routing:** Uses Pydantic `Literal` schemas with a bounded 1x JSON repair loop instead of vendor-locked native tool calling, ensuring seamless failover across providers.
* **Safe AST Math & Tenant Isolation:** Evaluates financial/metric expressions using Python's `ast` module (blocking `eval()` injection) and scopes document retrieval strictly by `tenant_id`.
* **Zero-Latency Deterministic Verifier:** A pure-Python compliance gate (`0` LLM calls, `$0` cost) verifies that exact calculated numbers and retrieved `chunk_id` citations appear in the final draft before returning.
* **Production Observability & Packaging:** Emits machine-readable structured JSON logs with unique `request_id` correlation, execution `trace`, and `latency_ms`. Packaged in a non-root `python:3.11-slim` Docker image using `pyproject.toml`.

---

## Project Structure

```text
agentic-llm-gateway/
├── src/
│   ├── app.py          # FastAPI server, lifespan pooling, /health & /agent/run
│   ├── agent.py        # Bounded LangGraph StateGraph + deterministic verifier
│   ├── gateway.py      # Async Groq -> Ollama failover gateway + pooled httpx
│   ├── structured.py   # Pydantic structured output + 1x JSON repair wrapper
│   ├── tools.py        # AST-safe calculate_metric & tenant-scoped search_audit_docs
│   └── config.py       # Pydantic Settings environment configuration
├── scripts/            # Day-by-day end-to-end smoke tests
├── pyproject.toml      # Dependencies & Ruff linter config
├── Dockerfile          # Non-root production container with exec-form CMD
└── .dockerignore
```

---

## Quickstart

### 1. Configure Environment
Create a `.env` file in the project root:
```env
GROQ_API_KEY=your_groq_api_key_here
OLLAMA_BASE_URL=http://localhost:11434
```

### 2. Run with Docker (Recommended)
```bash
docker build -t agentic-llm-gateway:v1 .
docker run --rm -p 8000:8000 --env-file .env \
  -e OLLAMA_BASE_URL=[http://host.docker.internal:11434](http://host.docker.internal:11434) \
  agentic-llm-gateway:v1
```

### 3. Run Locally (Python 3.11+)
```bash
pip install -e ".[dev]"
uvicorn src.app:app --reload --port 8000
```

Interactive Swagger docs are available at **`http://127.0.0.1:8000/docs`**.

---

## Live Verified Output (`POST /agent/run`)

**Request:**
```json
{
  "question": "Revenue grew from 1200 INR Cr to 1500 INR Cr. What is the exact percentage growth?",
  "tenant_id": "deal_alpha",
  "max_steps": 2
}
```

**Response (`200 OK` — 942.62 ms end-to-end):**
```json
{
  "request_id": "57f834d510bb",
  "tenant_id": "deal_alpha",
  "final_answer": "The revenue grew by **25.0 %**【calculate_metric】.",
  "verified": true,
  "verification_notes": [
    "All deterministic checks passed."
  ],
  "trace": [
    "router:calculate_metric",
    "tool:calculate_metric",
    "synthesizer:groq",
    "verifier:passed=True"
  ],
  "latency_ms": 942.62
}
```

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **API & Async Runtime** | FastAPI, Uvicorn, `httpx.AsyncClient` |
| **Agent Orchestration** | LangGraph (`StateGraph`), LangChain Core |
| **Validation & Security** | Pydantic v2, Python `ast` safe evaluator |
| **LLM Inference** | Groq API (primary), Ollama `qwen2.5:7b` (local fallback) |
| **Packaging & Quality** | Docker (`python:3.11-slim`), `pyproject.toml`, Ruff |
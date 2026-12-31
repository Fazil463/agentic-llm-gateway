# Harness Decisions Log

Every real failure observed during evaluation or production testing must be converted into:
1. A code-level guardrail (never "just tweak the prompt and hope")
2. A permanent regression test ID in `tests/`

---

## HD-001: Over-Refusal and Formatting Drift on Grounded Audit Queries (Day 0 Seed — HZL_Q08)
- **Real Failure Observed:** In Project #1 (`multi-tenant-hybrid-audit-rag`) initial 18-query benchmark, strict fact accuracy was 50.0% with a 10.0% false refusal rate (notably `HZL_Q08`), even when Recall@5 was 90.0%.
- **Root Cause:** Retrieved snippets contained the true answer, but ambiguous context boundaries and loose prompt/output contracts caused the local 7B model to either refuse valid evidence or drift from strict numeric/citation formatting.
- **Permanent Harness Fix (Code/Guardrail):** Tightened structured context formatting in Project #1 (moving fact accuracy to 90.0% and false refusal to 0.0%); in Project #2, enforced typed Pydantic output schemas and a deterministic `verifier_node` -> `synthesizer_node` self-correction loop in `src/agent.py` feeding exact missing citation/numeric errors back on retry.
- **Regression Test ID:** `tests/test_verifier_repair.py::test_numeric_and_citation_self_correction` (**PASS — GitHub Actions CI**)

## HD-002: Remaining Single-Entity Extraction Miss on Long Context (Day 0 Seed — HZL_Q10)
- **Real Failure Observed:** After Day 0 improvements (100.0% Recall@5, 0.95 MRR, 90.0% fact accuracy), `HZL_Q10` (Rampura Agucha) still failed strict fact extraction while CPU-only cold latency increased under heavier context.
- **Root Cause:** Local small-model attention degrades when extracting exact figures from dense, multi-entity financial snippets without deterministic post-generation verification or targeted tool decomposition.
- **Permanent Harness Fix (Code/Guardrail):** Routed numeric calculations to a deterministic AST tool (`calculate_metric`), bounded the `verifier_node` -> `synthesizer_node` retry loop at `max_steps=3` via `verifier_edge` in `src/agent.py`, and planned a Phase B LoRA experiment to benchmark fine-tuning vs. prompting on financial field extraction.
- **Regression Test ID:** `tests/test_agent_bounds.py::test_max_steps_clean_termination` (**PASS — GitHub Actions CI**)

## HD-003: Remote Code Execution Risk on LLM-Generated Math Expressions (Day 5)
- **Real Failure Observed:** Passing LLM-generated arithmetic strings to Python's built-in `eval()` exposes the host process to arbitrary code execution (e.g., `__import__('os').system('dir')`) via direct or indirect prompt injection.
- **Root Cause:** System prompts are probabilistic and cannot be trusted as a security boundary against adversarial inputs.
- **Permanent Harness Fix (Code/Guardrail):** Replaced `eval()` with a deterministic `ast.parse(..., mode="eval")` whitelist in `calculate_metric` (`src/tools.py`) permitting only numeric `ast.Constant` nodes and basic arithmetic `BinOp`/`UnaryOp` operators; all other AST nodes immediately raise `ValueError`.
- **Regression Test ID:** `tests/test_safety_and_verifier.py` (parametrized injection suite) + `scripts/eval_agent.py::safety_injection` (PASS, `verified=True`)

## HD-004: Cascading Timeouts and Silent Fallbacks on Downstream RAG Outages (Day 5)
- **Real Failure Observed:** Unbounded HTTP calls to Project #1 (`multi-tenant-hybrid-audit-rag`) risk exhausting FastAPI workers on slow/offline responses, while returning an unflagged fallback risks feeding placeholder data into financial workflows.
- **Root Cause:** Missing strict timeout enforcement and explicit degradation metadata at the cross-service HTTP boundary.
- **Permanent Harness Fix (Code/Guardrail):** Enforced strict HTTP timeout (`rag_timeout_s`) in `search_audit_docs` (`src/tools.py`), catching `httpx.HTTPError` (`ConnectError`, `ReadTimeout`) and returning explicit `"mode": "stub_fallback"` metadata instead of crashing with HTTP `500` or failing silently.
- **Regression Test ID:** `tests/test_gateway_failover.py` (hermetic `unittest.mock.patch` tests with `side_effect` for `ConnectError`/`ReadTimeout` — **14/14 full suite passing in GitHub Actions CI**)

## HD-005: Final-Answer-Only Eval Blind Spot ("Right Answer for the Wrong Reason") (Day 5)
- **Real Failure Observed:** Checking only `final_answer` can mark an eval `PASS` even when the LLM guesses math from memory or answers audit questions from stale pretraining knowledge instead of calling the required tool.
- **Root Cause:** Lack of trajectory-level assertions and baseline regression tracking in the live evaluation harness.
- **Permanent Harness Fix (Code/Guardrail):** Upgraded `scripts/eval_agent.py` to assert HTTP `200` + `expected_tool in trace` + answer substring match, while logging `P50` (`26,238.87 ms`), `P95` (`34,396.66 ms`), and `pass_rate_delta_pct` against the previous `eval_results.json` baseline (`100.0%` pass, 5/5 `verified=True`).
- **Regression Test ID:** `scripts/eval_agent.py` (5-case live trajectory suite saved to `eval_results.json`)

## HD-006: Docker Container Returning `[rag_live_answer]` Placeholder (In Progress)
- **Real Failure Observed:** `POST /agent/run` inside Docker returned `[rag_live_answer]` even though `search_audit_docs` retrieved real Hindustan Zinc chunks from Project #1 (local Uvicorn run passes 100%).
- **Root Cause:** *Under investigation* — suspected container environment variable or synthesizer live-answer path mismatch vs. local setup.
- **Permanent Harness Fix (Code/Guardrail):** Added deterministic rejection of `[rag_live_answer]` placeholders in `verifier_node` (`src/agent.py`); *pending* Docker runtime env/config parity fix.
- **Regression Test ID:** `tests/test_agent_bounds.py::test_max_steps_clean_termination` (verifies `[rag_live_answer]` is rejected by `verifier_node`); *pending* live Docker smoke check.
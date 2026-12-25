# Harness Decisions Log

Every real failure observed during evaluation or production testing must be converted into:
1. A code-level guardrail (never "just tweak the prompt and hope")
2. A permanent regression test ID in `tests/`

---

## HD-001: Over-Refusal and Formatting Drift on Grounded Audit Queries (Day 0 Seed — HZL_Q08)
- **Real Failure Observed:** In Project #1 (`multi-tenant-hybrid-audit-rag`) initial 18-query benchmark, strict fact accuracy was 50.0% with a 10.0% false refusal rate (notably `HZL_Q08`), even when Recall@5 was 90.0%.
- **Root Cause:** Retrieved snippets contained the true answer, but ambiguous context boundaries and loose prompt/output contracts caused the local 7B model to either refuse valid evidence or drift from strict numeric/citation formatting.
- **Permanent Harness Fix (Code/Guardrail):** Tightened structured context formatting in Project #1 (moving fact accuracy to 90.0% and false refusal to 0.0%); in Project #2, enforce typed Pydantic output schemas + 1x validation-guided JSON repair (Day 2) and deterministic AST numeric/unit + chunk-ID verification in the LangGraph `verifier` node (Day 3).
- **Regression Test ID:** `tests/test_verifier_repair.py::test_numeric_and_citation_self_correction` (scheduled Day 5)

## HD-002: Remaining Single-Entity Extraction Miss on Long Context (Day 0 Seed — HZL_Q10)
- **Real Failure Observed:** After Day 0 improvements (100.0% Recall@5, 0.95 MRR, 90.0% fact accuracy), `HZL_Q10` (Rampura Agucha) still failed strict fact extraction while CPU-only cold latency increased under heavier context.
- **Root Cause:** Local small-model attention degrades when extracting exact figures from dense, multi-entity financial snippets without deterministic post-generation verification or targeted tool decomposition.
- **Permanent Harness Fix (Code/Guardrail):** Route numeric calculations to a deterministic AST tool (`calculate_metric`, Day 2), verify every synthesized figure/unit against retrieved tool payloads with bounded `verifier` to `synthesizer` error feedback (`max_steps=3`, Day 3), and evaluate whether a small LoRA extractor beats prompting on financial field extraction (Phase B, Days 7–9).
- **Regression Test ID:** `tests/test_agent_bounds.py::test_max_steps_clean_termination` (scheduled Day 5)
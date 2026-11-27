# Phase 5 Evaluation Report — Rank-Guided RAG Synthesis Model

**Evaluated Date:** November 26, 2026  
**Environment:** Kaggle GPU (Tesla T4, 4-bit NF4)  
**Test Set:** 53 samples (`50` held-out `test.jsonl` + `3` curated RAG conflict/citation cases)  
**Models Compared:**
- **A (`A_base_ordinary`):** `Qwen/Qwen2.5-1.5B-Instruct` with ordinary query-only prompting
- **B (`B_base_rank_guided`):** `Qwen/Qwen2.5-1.5B-Instruct` with structured rank-guided RAG prompt
- **C (`C_finetuned_rank_guided`):** `Qwen/Qwen2.5-1.5B-Instruct` + QLoRA adapter (`kaushik39/qwen2.5-1.5b-rank-guided-synthesis`)

---

## Quantitative A / B / C Comparison

| Metric | A (Base Ordinary) | B (Base + Rank-Guided) | C (Fine-Tuned Adapter) | Direction |
|---|---:|---:|---:|---|
| `query_relevance` | 0.5561 | **0.6331** | 0.5427 | Higher is better |
| `rougeL` | 0.2298 | 0.2718 | **0.3240** | Higher is better |
| `token_f1` | 0.2767 | 0.3038 | **0.3611** | Higher is better |
| `completeness` | 0.4760 | **0.4904** | 0.4068 | Higher is better |
| `evidence_grounding` | 0.3833 | 0.6286 | **0.7222** | Higher is better |
| `citation_correctness` | 0.9434 | 0.9434 | 0.9434 | Higher is better |
| `conflict_resolution` | 0.2962 | 0.4501 | **0.5473** | Higher is better |
| `rank_adherence` | 0.2417 | **0.3593** | 0.3301 | Higher is better |
| `redundancy` | 0.0139 | 0.0129 | **0.0083** | Lower is better |
| `hallucination_rate` | 0.1067 | 0.0934 | **0.0497** | Lower is better |
| `latency_ms` | 6684.18 | **5841.22** | 6251.71 | Lower is better |

---

## Key Observations (Verified from Actual Outputs)

1. **Improvements in C (Fine-Tuned Adapter):**
   - **Reference Alignment:** `rougeL` improved from `0.2298` (A) and `0.2718` (B) to **`0.3240`** (C), and `token_f1` improved to **`0.3611`**.
   - **Evidence Grounding & Conflict Resolution:** `evidence_grounding` rose to **`0.7222`** (vs. `0.6286` for B) and `conflict_resolution` rose to **`0.5473`** (vs. `0.4501` for B).
   - **Lower Hallucination & Redundancy:** `hallucination_rate` dropped by nearly half from `0.0934` (B) to **`0.0497`** (C), with the lowest `redundancy` (`0.0083`).
2. **Observed Tradeoffs:**
   - **Conciseness vs. Completeness:** Fine-tuning on Mix-Instruct targets trained C to produce shorter, more direct answers, which lowered lexical `completeness` (`0.4068` vs. `0.4904` for B) and `query_relevance` (`0.5427` vs. `0.6331` for B).
   - **Citation Correctness:** Tied at `0.9434` across all three conditions.

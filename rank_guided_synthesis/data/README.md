---
language:
- en
license: mit
task_categories:
- text-generation
tags:
- rank-guided-synthesis
- multi-llm
- rag-synthesis
- mix-instruct
- sft
size_categories:
- 10K<n<100K
---

# Rank-Guided RAG Synthesis Dataset

## Dataset Description

This dataset is a processed, validated, and chat-template formatted derivative of [`llm-blender/mix-instruct`](https://huggingface.co/datasets/llm-blender/mix-instruct) prepared for **Rank-Guided Multi-LLM Response Synthesis** fine-tuning (`Qwen/Qwen2.5-1.5B-Instruct` via QLoRA).

## Source Dataset & Attribution

- **Source:** `llm-blender/mix-instruct` (MIT License)
- **Splits:** Derived directly from the official `train`, `validation`, and `test` splits with cross-split query-hash deduplication (`test` and `validation` processed first) to guarantee zero data leakage.

## Schema & Transformations

Each JSONL line contains:
- `id`: Unique source identifier (`mix_instruct:<original_id>`)
- `query`: Combined `instruction` and `input` user prompt
- `ranked_responses`: Top 4 non-duplicate candidate responses ordered by rank (`1..4`), including `model`, `rank`, `score`, `score_method`, and `response`
- `retrieved_evidence`: `[]` (kept empty for Mix-Instruct rows; no RAG passages or citations are fabricated)
- `conflicts`: `[]`
- `target_answer`: Ground-truth reference `output` from Mix-Instruct
- `messages`: Ready-to-train chat format (`system`, `user`, `assistant`)
- `source_metadata`: Provenance tracking (`source_dataset`, `source_split`, `original_id`, `ranking_method`, `has_rag_evidence`)

## Transparency & Limitations

1. **Derived Ranking Method:** Candidate ranks and scores (`0.0`–`1.0`) are derived transparently from Mix-Instruct's evaluation metrics (`0.7 * bertscore + 0.3 * rougeL` against the reference output) and labeled `derived_bertscore_rougeL`. They are not human-annotated preference labels.
2. **No Native RAG Passages:** Because `llm-blender/mix-instruct` does not include external retrieved documents, `retrieved_evidence` is empty (`[]`) in these records. Evidence-grounded RAG synthesis examples with ChromaDB passages and citations should be blended or evaluated separately.
3. **Length Filtering:** Examples exceeding character bounds (~3,600 total prompt+target chars) and generic AI refusal boilerplate were filtered so examples fit cleanly within `max_seq_length=1024` during QLoRA SFT.

## Intended Use

Academic research and supervised fine-tuning of compact instruction-tuned LLMs (such as `Qwen/Qwen2.5-1.5B-Instruct`) to synthesize coherent, non-redundant responses from ranked multi-LLM candidates.

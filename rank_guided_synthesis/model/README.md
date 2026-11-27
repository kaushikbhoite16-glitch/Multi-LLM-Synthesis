---
language:
- en
license: apache-2.0
base_model: Qwen/Qwen2.5-1.5B-Instruct
datasets:
- kaushik39/rank-guided-rag-synthesis-dataset
tags:
- peft
- lora
- qlora
- sft
- rank-guided-synthesis
- rag
- multi-llm
library_name: peft
---

# Qwen2.5-1.5B-Instruct — Rank-Guided RAG Synthesis (QLoRA Adapter)

## Model Description

This repository hosts a **PEFT LoRA adapter** fine-tuned on top of [`Qwen/Qwen2.5-1.5B-Instruct`](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct) for **Rank-Guided Multi-LLM Response Synthesis**.

Given a user query, ranked candidate responses from multiple LLMs (with rank numbers and scores), retrieved knowledge-base evidence, and detected conflicts, the adapter synthesizes a single coherent, non-redundant, evidence-grounded response.

## Training Dataset

- **Dataset:** `kaushik39/rank-guided-rag-synthesis-dataset` (private derivative of [`llm-blender/mix-instruct`](https://huggingface.co/datasets/llm-blender/mix-instruct), MIT license)
- **Training Subset Used:** `2,000` training examples, `300` validation examples (out of 10,000 / 1,000 / 1,000 prepared splits)

## Training Configuration (Kaggle Tesla T4 GPU)

- **Method:** Supervised Fine-Tuning (SFT) with 4-bit NF4 QLoRA (`double_quant=True`, `float16` compute)
- **LoRA Config:** `r=8`, `lora_alpha=16`, `lora_dropout=0.05`, target modules `["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]`
- **Trainable Parameters:** `9,232,384 / 1,552,946,688` (`0.5945%`)
- **Hyperparameters:** `max_seq_length=1024`, `per_device_train_batch_size=1`, `gradient_accumulation_steps=8`, `epochs=2`, `learning_rate=1e-4`, `cosine` scheduler, `paged_adamw_8bit`
- **Training Loss Progression:** `0.8807` (step 50) $\to$ `0.7711` (step 500)
- **Validation Loss Progression:** `0.8493` (step 50) $\to$ `0.7718` (step 500)

## Evaluation Summary (Held-Out Test Set + RAG Cases, n=53)

| Metric | A (Base Ordinary) | B (Base + Rank-Guided) | C (Fine-Tuned Adapter) |
|---|---:|---:|---:|
| `rougeL` | 0.2298 | 0.2718 | **0.3240** |
| `token_f1` | 0.2767 | 0.3038 | **0.3611** |
| `evidence_grounding` | 0.3833 | 0.6286 | **0.7222** |
| `conflict_resolution` | 0.2962 | 0.4501 | **0.5473** |
| `hallucination_rate` *(lower better)* | 0.1067 | 0.0934 | **0.0497** |
| `redundancy` *(lower better)* | 0.0139 | 0.0129 | **0.0083** |

## Intended Use & Limitations

- **Intended Use:** Academic research and integration as the synthesis stage in a Multi-LLM Evaluation + Hybrid RAG pipeline (without replacing upstream ranking or ChromaDB retrieval).
- **Limitations:**
  - Trained on a 2,000-example Mix-Instruct subset where `retrieved_evidence` was empty; complex multi-document RAG citation behavior relies on the base model's instruction-following combined with structured prompting.
  - Because Mix-Instruct reference targets are concise, outputs may be shorter than verbose zero-shot base responses.
  - Requires `Qwen/Qwen2.5-1.5B-Instruct` as the base model (`peft` adapter weights only; not merged).

## Usage (PEFT)

```python
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

base_id = "Qwen/Qwen2.5-1.5B-Instruct"
adapter_id = "kaushik39/qwen2.5-1.5b-rank-guided-synthesis"

tokenizer = AutoTokenizer.from_pretrained(adapter_id)
base_model = AutoModelForCausalLM.from_pretrained(base_id, device_map="auto")
model = PeftModel.from_pretrained(base_model, adapter_id)
```

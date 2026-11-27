"""
Phase 5: Reproducible A/B/C Evaluation Runner for Rank-Guided RAG Synthesis.

Compares:
  A. Base model without fine-tuning (ordinary query-only prompt)
  B. Base model with Rank-Guided RAG structured prompt
  C. Fine-tuned QLoRA adapter (`kaushik39/qwen2.5-1.5b-rank-guided-synthesis`)

Supports:
  --mode hf_local          Runs 4-bit inference on GPU (for Kaggle)
  --mode from_predictions  Scores an existing predictions JSON file locally
"""

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List

from evaluation.comparison_report import generate_comparison_report
from evaluation.metrics import evaluate_prediction


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TEST_FILE = BASE_DIR / "data" / "test.jsonl"
DEFAULT_RAG_EVAL_FILE = BASE_DIR / "data" / "rag_eval_cases.jsonl"
DEFAULT_OUTPUT_DIR = BASE_DIR / "evaluation" / "results"

SYSTEM_PROMPT = (
    "You are a Rank-Guided RAG Synthesis Assistant. Your task is to synthesize one "
    "accurate, coherent, non-redundant final response to the user query.\n"
    "Rules:\n"
    "1. Use the Rank 1 response as your primary foundation when it is accurate.\n"
    "2. Incorporate useful, complementary facts from lower-ranked responses.\n"
    "3. When retrieved knowledge-base evidence is provided, verify claims against it "
    "and resolve contradictions using the evidence rather than blindly trusting rankings.\n"
    "4. Preserve valid source citations if present; NEVER fabricate facts or citations.\n"
    "5. Remove duplicate, irrelevant, and unsupported content."
)


def load_jsonl(path: Path, limit: int = 0) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.exists():
        return rows
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
            if limit > 0 and len(rows) >= limit:
                break
    return rows


def build_ordinary_messages(record: Dict[str, Any]) -> List[Dict[str, str]]:
    return [
        {"role": "system", "content": "You are a helpful AI assistant. Answer the user query clearly and accurately."},
        {"role": "user", "content": record["query"]},
    ]


def build_rank_guided_messages(record: Dict[str, Any]) -> List[Dict[str, str]]:
    if "messages" in record and len(record["messages"]) >= 2:
        return record["messages"][:2]

    parts = [f"### User Query\n{record['query']}\n", "### Ranked Candidate Responses"]
    for item in record.get("ranked_responses", []):
        parts.append(
            f"[Rank {item['rank']} | Model: {item['model']} | Score: {item['score']:.4f}]\n"
            f"{item['response']}\n"
        )
    evidence = record.get("retrieved_evidence", [])
    if evidence:
        parts.append("### Retrieved Evidence")
        for ev in evidence:
            parts.append(f"[{ev['source_id']}] {ev['content']}")
    else:
        parts.append("### Retrieved Evidence\nNone provided for this example.")

    conflicts = record.get("conflicts", [])
    if conflicts:
        parts.append("### Detected Conflicts\n" + "\n".join(f"- {c}" for c in conflicts))
    else:
        parts.append("### Detected Conflicts\nNone explicitly flagged.")

    parts.append(
        "\n### Task\nSynthesize one clear, accurate, non-redundant final response "
        "grounded in the ranked candidates and any available evidence."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(parts)},
    ]


def run_hf_local_evaluation(
    records: List[Dict[str, Any]],
    base_model_name: str,
    adapter_repo: str,
    max_new_tokens: int = 220,
) -> Dict[str, List[Dict[str, Any]]]:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    hf_token = os.getenv("HF_TOKEN")
    tokenizer = AutoTokenizer.from_pretrained(base_model_name, token=hf_token)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.float16,
    )
    base_model = AutoModelForCausalLM.from_pretrained(
        base_model_name,
        quantization_config=bnb_config,
        device_map="auto",
        token=hf_token,
    )
    base_model.eval()

    def generate_text(mdl: Any, messages: List[Dict[str, str]]) -> tuple[str, float]:
        prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=1024).to(mdl.device)
        t0 = time.perf_counter()
        with torch.no_grad():
            out = mdl.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id,
            )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        text = tokenizer.decode(out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True).strip()
        return text, elapsed_ms

    results: Dict[str, List[Dict[str, Any]]] = {
        "A_base_ordinary": [],
        "B_base_rank_guided": [],
        "C_finetuned_rank_guided": [],
    }

    print(f"Running Condition A & B on base model ({len(records)} samples)...")
    for rec in records:
        pred_a, lat_a = generate_text(base_model, build_ordinary_messages(rec))
        results["A_base_ordinary"].append(
            {
                "id": rec["id"],
                "query": rec["query"],
                "target_answer": rec["target_answer"],
                "prediction": pred_a,
                "metrics": evaluate_prediction(pred_a, rec, latency_ms=lat_a),
            }
        )

        pred_b, lat_b = generate_text(base_model, build_rank_guided_messages(rec))
        results["B_base_rank_guided"].append(
            {
                "id": rec["id"],
                "query": rec["query"],
                "target_answer": rec["target_answer"],
                "prediction": pred_b,
                "metrics": evaluate_prediction(pred_b, rec, latency_ms=lat_b),
            }
        )

    print(f"Attaching fine-tuned LoRA adapter: {adapter_repo} ...")
    ft_model = PeftModel.from_pretrained(base_model, adapter_repo, token=hf_token)
    ft_model.eval()

    print(f"Running Condition C on fine-tuned model ({len(records)} samples)...")
    for rec in records:
        pred_c, lat_c = generate_text(ft_model, build_rank_guided_messages(rec))
        results["C_finetuned_rank_guided"].append(
            {
                "id": rec["id"],
                "query": rec["query"],
                "target_answer": rec["target_answer"],
                "prediction": pred_c,
                "metrics": evaluate_prediction(pred_c, rec, latency_ms=lat_c),
            }
        )

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate A/B/C Rank-Guided RAG Synthesis models.")
    parser.add_argument("--mode", choices=["hf_local", "from_predictions"], default="hf_local")
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-1.5B-Instruct")
    parser.add_argument("--adapter-repo", default="kaushik39/qwen2.5-1.5b-rank-guided-synthesis")
    parser.add_argument("--test-limit", type=int, default=50, help="Number of test.jsonl rows to evaluate (0=all)")
    parser.add_argument("--include-rag-cases", action="store_true", default=True)
    parser.add_argument("--predictions-file", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    if args.mode == "from_predictions":
        if not args.predictions_file or not args.predictions_file.exists():
            raise FileNotFoundError("Provide a valid --predictions-file for from_predictions mode.")
        raw_preds = json.loads(args.predictions_file.read_text(encoding="utf-8"))
        aggregated = generate_comparison_report(raw_preds, args.output_dir)
        print("Report regenerated from predictions:", json.dumps(aggregated, indent=2))
        return

    records = load_jsonl(DEFAULT_TEST_FILE, limit=args.test_limit)
    if args.include_rag_cases:
        records.extend(load_jsonl(DEFAULT_RAG_EVAL_FILE))

    if not records:
        raise RuntimeError("No evaluation records found.")

    results = run_hf_local_evaluation(
        records=records,
        base_model_name=args.base_model,
        adapter_repo=args.adapter_repo,
    )
    aggregated = generate_comparison_report(results, args.output_dir)
    print("\n=== Evaluation Complete ===")
    print(json.dumps(aggregated, indent=2))
    print(f"Reports saved to: {args.output_dir}")


if __name__ == "__main__":
    main()

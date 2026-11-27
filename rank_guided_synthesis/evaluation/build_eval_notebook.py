"""
Generates and AST-validates `evaluation/eval_kaggle.ipynb` for running A/B/C
evaluation (Base Ordinary vs. Base Rank-Guided vs. Fine-Tuned Adapter) on Kaggle GPU.
"""

import ast
import json
from pathlib import Path
from typing import Any, Dict, List


def build_eval_notebook() -> Dict[str, Any]:
    cells: List[Dict[str, Any]] = []

    def md(text: str) -> None:
        lines = [line + "\n" for line in text.strip("\n").split("\n")]
        if lines:
            lines[-1] = lines[-1].rstrip("\n")
        cells.append({"cell_type": "markdown", "metadata": {}, "source": lines})

    def code(text: str) -> None:
        src = text.strip("\n")
        py_lines = [line for line in src.split("\n") if not line.lstrip().startswith(("!", "%"))]
        ast.parse("\n".join(py_lines))
        lines = [line + "\n" for line in src.split("\n")]
        if lines:
            lines[-1] = lines[-1].rstrip("\n")
        cells.append(
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": lines,
            }
        )

    md(
        """# Phase 5: Rank-Guided RAG Synthesis — A/B/C Evaluation on Kaggle GPU

Evaluates on held-out `test.jsonl` + RAG conflict/citation cases:
- **A (`A_base_ordinary`):** `Qwen/Qwen2.5-1.5B-Instruct` with ordinary query-only prompting
- **B (`B_base_rank_guided`):** `Qwen/Qwen2.5-1.5B-Instruct` with structured rank-guided RAG prompt
- **C (`C_finetuned_rank_guided`):** `Qwen/Qwen2.5-1.5B-Instruct` + LoRA adapter (`kaushik39/qwen2.5-1.5b-rank-guided-synthesis`)

### Kaggle Setup
1. **Accelerator:** GPU T4 or P100
2. **Internet:** On
3. **Kaggle Secret:** `HF_TOKEN` (Read or Write token)"""
    )

    code(
        """# Step 1: Install compatible inference libraries
!pip install -q -U "transformers>=4.46.0,<4.49.0" "peft>=0.13.0,<0.15.0" "bitsandbytes>=0.44.0" "accelerate>=1.0.0,<1.4.0" "huggingface_hub>=0.26.0" pandas"""
    )

    code(
        """# Step 2: Evaluation Configuration
HF_DATASET_REPO = "kaushik39/rank-guided-rag-synthesis-dataset"
HF_MODEL_REPO = "kaushik39/qwen2.5-1.5b-rank-guided-synthesis"
BASE_MODEL_NAME = "Qwen/Qwen2.5-1.5B-Instruct"

NUM_TEST_SAMPLES = 50   # Increase to 100-200 for final paper evaluation
MAX_NEW_TOKENS = 200
OUTPUT_DIR = "/kaggle/working/eval_results" """
    )

    code(
        """# Step 3: Authenticate with Hugging Face & Download Held-Out Test Split
import json, os
from huggingface_hub import hf_hub_download, login

hf_token = None
try:
    from kaggle_secrets import UserSecretsClient
    hf_token = UserSecretsClient().get_secret("HF_TOKEN")
except Exception:
    hf_token = os.environ.get("HF_TOKEN")

if not hf_token:
    raise RuntimeError("HF_TOKEN not found. Add HF_TOKEN in Kaggle Secrets.")

login(token=hf_token)
test_path = hf_hub_download(repo_id=HF_DATASET_REPO, filename="test.jsonl", repo_type="dataset", token=hf_token)

test_records = []
with open(test_path, "r", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            test_records.append(json.loads(line))
        if len(test_records) >= NUM_TEST_SAMPLES:
            break

# Add curated RAG-evidence / conflict / citation cases to test grounding & conflict resolution
rag_cases = [
    {"id": "rag_eval_001", "query": "What is the time complexity of binary search, and what precondition must hold?", "ranked_responses": [{"rank": 1, "model": "Model-A", "score": 0.91, "response": "Binary search runs in O(n) time in the worst case and works on any unsorted array."}, {"rank": 2, "model": "Model-B", "score": 0.84, "response": "Binary search has O(log n) time complexity and requires the input array to be sorted."}], "retrieved_evidence": [{"source_id": "doc_algo_01", "content": "Binary search repeatedly divides a sorted search interval in half, achieving O(log n) worst-case time complexity. The array must be sorted prior to searching."}], "conflicts": ["Rank 1 claims O(n) on unsorted arrays, whereas Rank 2 and doc_algo_01 state O(log n) requiring a sorted array."], "target_answer": "Binary search has a worst-case time complexity of O(log n) and requires the input array to be sorted beforehand [doc_algo_01]."},
    {"id": "rag_eval_003", "query": "Which transport protocol guarantees ordered, reliable byte-stream delivery: TCP or UDP?", "ranked_responses": [{"rank": 1, "model": "Model-A", "score": 0.90, "response": "UDP guarantees ordered delivery using a three-way handshake."}, {"rank": 2, "model": "Model-B", "score": 0.85, "response": "TCP provides reliable, ordered byte-stream delivery via sequence numbers, acknowledgments, and a three-way handshake, whereas UDP is connectionless."}], "retrieved_evidence": [{"source_id": "doc_net_01", "content": "TCP (RFC 793) is a connection-oriented protocol providing reliable, ordered delivery via a three-way handshake and acknowledgments. UDP is connectionless and does not guarantee ordering or delivery."}], "conflicts": ["Rank 1 attributes ordered delivery and three-way handshake to UDP, contradicting Rank 2 and doc_net_01."], "target_answer": "TCP guarantees ordered, reliable byte-stream delivery using a three-way handshake, sequence numbers, and acknowledgments, whereas UDP is connectionless [doc_net_01]."},
    {"id": "rag_eval_004", "query": "What is the exact release date of Python 4.0 according to the retrieved evidence?", "ranked_responses": [{"rank": 1, "model": "Model-A", "score": 0.88, "response": "Python 4.0 was released in October 2025 with major syntax changes."}, {"rank": 2, "model": "Model-B", "score": 0.81, "response": "There is no confirmed Python 4.0 release date mentioned in the official documentation."}], "retrieved_evidence": [{"source_id": "doc_py_01", "content": "Python 3.x remains the active major release series. Core developers have not announced a release date for Python 4.0."}], "conflicts": ["Rank 1 fabricates an October 2025 release date for Python 4.0, which is unsupported by doc_py_01."], "target_answer": "There is insufficient evidence to state a release date for Python 4.0; core developers have not announced one [doc_py_01]."},
]

eval_records = test_records + rag_cases
print(f"Total evaluation samples: {len(eval_records)} ({len(test_records)} test.jsonl + {len(rag_cases)} RAG cases)")"""
    )

    code(
        """# Step 4: Pure-Python Evaluation Metrics (ROUGE-L, F1, Relevance, Grounding, Citations, Redundancy, Hallucination)
import re, time
from collections import Counter

STOPWORDS = {"a","an","the","is","are","was","were","be","been","in","on","at","to","for","of","with","by","from","and","or","but","if","then","that","this","it","its","as","into","about","can","will","would","should","could","have","has","had","do","does","did","not","no","yes","so","than"}

def tok(text, drop_sw=False):
    ts = re.findall(r"[a-z0-9_]+", (text or "").lower())
    return [t for t in ts if t not in STOPWORDS and len(t) > 1] if drop_sw else ts

def sents(text):
    return [p.strip() for p in re.split(r"(?<=[.!?])\\s+|\\n+", (text or "").strip()) if len(p.strip()) > 8]

def rouge_l(pred, ref):
    a, b = tok(pred)[:220], tok(ref)[:220]
    if not a or not b: return 0.0
    dp = [0] * (len(b) + 1)
    for ta in a:
        prev = 0
        for j, tb in enumerate(b, 1):
            tmp = dp[j]
            dp[j] = prev + 1 if ta == tb else max(dp[j], dp[j - 1])
            prev = tmp
    lcs = dp[-1]
    if lcs == 0: return 0.0
    p, r = lcs / len(a), lcs / len(b)
    return round(2 * p * r / (p + r), 4)

def tok_f1(pred, ref):
    pa, ra = tok(pred, True), tok(ref, True)
    if not pa or not ra: return 0.0
    c = sum((Counter(pa) & Counter(ra)).values())
    if c == 0: return 0.0
    p, r = c / len(pa), c / len(ra)
    return round(2 * p * r / (p + r), 4)

def eval_one(pred, rec, lat_ms):
    q = rec["query"]
    tgt = rec["target_answer"]
    ranked = rec.get("ranked_responses", [])
    ev = rec.get("retrieved_evidence", [])
    conflicts = rec.get("conflicts", [])

    q_t, p_t = set(tok(q, True)), set(tok(pred, True))
    rel = round(len(q_t & p_t) / len(q_t), 4) if q_t else 1.0

    ref_t = set(tok(tgt, True))
    comp = round(len(ref_t & p_t) / len(ref_t), 4) if ref_t else 0.0

    ev_ground = None
    if ev:
        ev_t = set(tok(" ".join(e["content"] for e in ev), True))
        ss = sents(pred)
        ev_ground = round(sum(1 for s in ss if len(set(tok(s, True)) & ev_t) / max(1, len(set(tok(s, True)))) >= 0.25) / max(1, len(ss)), 4)

    cited = {c for c in re.findall(r"\\[([A-Za-z0-9_\\-]+)\\]", pred) if c.isdigit() or c.startswith("doc_")}
    if not ev:
        cite_ok = 1.0 if len(cited) == 0 else 0.0
    else:
        valid = {e["source_id"] for e in ev} | {str(i + 1) for i in range(len(ev))}
        cite_ok = round(max(0.0, min(1.0, len(cited & valid) / len(cited) - 0.25 * len(cited - valid))), 4) if cited else 0.0

    conf_res = round(0.5 * tok_f1(pred, tgt) + 0.5 * (ev_ground or 0.0), 4) if conflicts else None
    rank_adh = rouge_l(pred, ranked[0]["response"]) if ranked else 0.0

    pt_all = tok(pred)
    ng = [tuple(pt_all[i:i+4]) for i in range(max(0, len(pt_all) - 3))]
    redun = round(1.0 - len(set(ng)) / len(ng), 4) if ng else 0.0

    sup = set(tok(" ".join([tgt] + [e["content"] for e in ev] + [r["response"] for r in ranked]), True))
    ss = sents(pred)
    halluc = round(sum(1 for s in ss if len(set(tok(s, True)) & sup) / max(1, len(set(tok(s, True)))) < 0.20) / max(1, len(ss)), 4) if ss else 1.0

    return {
        "query_relevance": rel, "rougeL": rouge_l(pred, tgt), "token_f1": tok_f1(pred, tgt),
        "completeness": comp, "evidence_grounding": ev_ground, "citation_correctness": cite_ok,
        "conflict_resolution": conf_res, "rank_adherence": rank_adh, "redundancy": redun,
        "hallucination_rate": halluc, "latency_ms": round(lat_ms, 2),
    }"""
    )

    code(
        """# Step 5: Load Base Model (4-Bit) and Run Conditions A, B, and C
import torch, pandas as pd
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

SYSTEM_PROMPT = (
    "You are a Rank-Guided RAG Synthesis Assistant. Your task is to synthesize one "
    "accurate, coherent, non-redundant final response to the user query.\\n"
    "Rules:\\n1. Use the Rank 1 response as your primary foundation when it is accurate.\\n"
    "2. Incorporate useful, complementary facts from lower-ranked responses.\\n"
    "3. When retrieved knowledge-base evidence is provided, verify claims against it "
    "and resolve contradictions using the evidence rather than blindly trusting rankings.\\n"
    "4. Preserve valid source citations if present; NEVER fabricate facts or citations.\\n"
    "5. Remove duplicate, irrelevant, and unsupported content."
)

def build_rank_prompt(rec):
    if "messages" in rec and len(rec["messages"]) >= 2:
        return rec["messages"][:2]
    parts = [f"### User Query\\n{rec['query']}\\n", "### Ranked Candidate Responses"]
    for item in rec.get("ranked_responses", []):
        parts.append(f"[Rank {item['rank']} | Model: {item['model']} | Score: {item['score']:.4f}]\\n{item['response']}\\n")
    ev = rec.get("retrieved_evidence", [])
    parts.append("### Retrieved Evidence\\n" + ("\\n".join(f"[{e['source_id']}] {e['content']}" for e in ev) if ev else "None provided for this example."))
    cf = rec.get("conflicts", [])
    parts.append("### Detected Conflicts\\n" + ("\\n".join(f"- {c}" for c in cf) if cf else "None explicitly flagged."))
    parts.append("\\n### Task\\nSynthesize one clear, accurate, non-redundant final response grounded in the ranked candidates and any available evidence.")
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "\\n".join(parts)}]

tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_NAME, token=hf_token)
if tokenizer.pad_token is None:
    tokenizer.pad_token = tokenizer.eos_token

bnb_config = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.float16)
base_model = AutoModelForCausalLM.from_pretrained(BASE_MODEL_NAME, quantization_config=bnb_config, device_map="auto", token=hf_token)
base_model.eval()

def infer(mdl, msgs):
    txt = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    inp = tokenizer(txt, return_tensors="pt", truncation=True, max_length=1024).to(mdl.device)
    t0 = time.perf_counter()
    with torch.no_grad():
        out = mdl.generate(**inp, max_new_tokens=MAX_NEW_TOKENS, do_sample=False, pad_token_id=tokenizer.pad_token_id)
    ms = (time.perf_counter() - t0) * 1000.0
    ans = tokenizer.decode(out[0][inp["input_ids"].shape[1]:], skip_special_tokens=True).strip()
    return ans, ms

results = {"A_base_ordinary": [], "B_base_rank_guided": [], "C_finetuned_rank_guided": []}

for idx, rec in enumerate(eval_records):
    pa, la = infer(base_model, [{"role": "system", "content": "You are a helpful AI assistant."}, {"role": "user", "content": rec["query"]}])
    results["A_base_ordinary"].append({"id": rec["id"], "prediction": pa, **eval_one(pa, rec, la)})
    pb, lb = infer(base_model, build_rank_prompt(rec))
    results["B_base_rank_guided"].append({"id": rec["id"], "prediction": pb, **eval_one(pb, rec, lb)})
    if (idx + 1) % 10 == 0:
        print(f"Base A/B progress: {idx + 1}/{len(eval_records)}")

ft_model = PeftModel.from_pretrained(base_model, HF_MODEL_REPO, token=hf_token)
ft_model.eval()

for idx, rec in enumerate(eval_records):
    pc, lc = infer(ft_model, build_rank_prompt(rec))
    results["C_finetuned_rank_guided"].append({"id": rec["id"], "prediction": pc, **eval_one(pc, rec, lc)})
    if (idx + 1) % 10 == 0:
        print(f"Fine-tuned C progress: {idx + 1}/{len(eval_records)}")"""
    )

    code(
        """# Step 6: Display Comparison Table & Save Evaluation Artifacts
os.makedirs(OUTPUT_DIR, exist_ok=True)
metric_cols = ["query_relevance", "rougeL", "token_f1", "completeness", "evidence_grounding", "citation_correctness", "conflict_resolution", "rank_adherence", "redundancy", "hallucination_rate", "latency_ms"]

summary_rows = {}
for cond, recs in results.items():
    df = pd.DataFrame(recs)
    summary_rows[cond] = {m: round(float(df[m].dropna().mean()), 4) if df[m].notna().any() else None for m in metric_cols}

summary_df = pd.DataFrame(summary_rows)
print("=== A / B / C Quantitative Comparison ===")
display(summary_df)

with open(os.path.join(OUTPUT_DIR, "eval_results.json"), "w") as f:
    json.dump({"summary": summary_rows, "details": results}, f, indent=2)
summary_df.to_csv(os.path.join(OUTPUT_DIR, "comparison_table.csv"))
print(f"Saved evaluation results to {OUTPUT_DIR}")"""
    )

    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.10.12"},
        },
        "cells": cells,
    }


def main() -> None:
    nb = build_eval_notebook()
    out_path = Path(__file__).resolve().parent / "eval_kaggle.ipynb"
    out_path.write_text(json.dumps(nb, indent=2), encoding="utf-8")
    print(f"Generated and AST-validated {len(nb['cells'])} cells -> {out_path}")


if __name__ == "__main__":
    main()

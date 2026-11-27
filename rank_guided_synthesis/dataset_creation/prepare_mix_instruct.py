"""
Phase 2 - Step 2: Convert `llm-blender/mix-instruct` into Rank-Guided RAG
Synthesis JSONL datasets (`train.jsonl`, `validation.jsonl`, `test.jsonl`).

Transparency & Grounding Rules:
- Candidate rankings are derived from genuine Mix-Instruct evaluation metrics
  (`bertscore` and `rougeL` against the reference output) and explicitly tagged
  with `score_method = "derived_bertscore_rougeL"`.
- Mix-Instruct does not contain retrieved RAG evidence or source IDs, so
  `retrieved_evidence` is kept as `[]` and NO citations or RAG passages are
  fabricated.
- Cross-split deduplication processes `test` and `validation` first so zero
  test/validation queries can ever leak into `train`.
"""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx


DATASET_ID = "llm-blender/mix-instruct"
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STATS_PATH = DATA_DIR / "processed" / "dataset_stats.json"

SPLIT_URLS = {
    "test": f"https://huggingface.co/datasets/{DATASET_ID}/resolve/main/test_data_prepared.jsonl",
    "validation": f"https://huggingface.co/datasets/{DATASET_ID}/resolve/main/val_data_prepared.jsonl",
    "train": f"https://huggingface.co/datasets/{DATASET_ID}/resolve/main/train_data_prepared.jsonl",
}

TARGET_COUNTS = {
    "test": 1000,
    "validation": 1000,
    "train": 10000,
}

MAX_CANDIDATES_PER_EXAMPLE = 4
MAX_CANDIDATE_CHARS = 650
MAX_QUERY_CHARS = 700
MAX_TARGET_CHARS = 1300
MAX_TOTAL_PROMPT_CHARS = 3600  # Keeps total example comfortably within ~1024 tokens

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

REFUSAL_PATTERNS = (
    "as an ai language model",
    "as a large language model",
    "i am an ai language model",
)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def query_hash(query: str) -> str:
    return hashlib.sha256(normalize_text(query).encode("utf-8")).hexdigest()


def truncate_clean(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit(" ", 1)[0]
    return (cut if cut else text[:max_chars]) + "..."


def build_query(row: Dict[str, Any]) -> str:
    instruction = str(row.get("instruction") or "").strip()
    inp = str(row.get("input") or "").strip()
    if instruction and inp:
        return f"{instruction}\n\n{inp}"
    return instruction or inp


def compute_candidate_score(cand: Dict[str, Any]) -> Optional[float]:
    """
    Computes a normalized [0.0, 1.0] score from genuine Mix-Instruct metrics.
    Uses 0.7 * bertscore + 0.3 * rougeL when available.
    """
    scores = cand.get("scores")
    if not isinstance(scores, dict):
        return None
    bert = scores.get("bertscore")
    rouge_l = scores.get("rougeL")
    if isinstance(bert, (int, float)) and isinstance(rouge_l, (int, float)):
        val = 0.7 * float(bert) + 0.3 * float(rouge_l)
        return round(max(0.0, min(1.0, val)), 4)
    if isinstance(bert, (int, float)):
        return round(max(0.0, min(1.0, float(bert))), 4)
    if isinstance(rouge_l, (int, float)):
        return round(max(0.0, min(1.0, float(rouge_l))), 4)
    return None


def format_user_prompt(
    query: str,
    ranked_responses: List[Dict[str, Any]],
    retrieved_evidence: List[Dict[str, Any]],
    conflicts: List[str],
) -> str:
    parts = [f"### User Query\n{query}\n", "### Ranked Candidate Responses"]
    for item in ranked_responses:
        parts.append(
            f"[Rank {item['rank']} | Model: {item['model']} | Score: {item['score']:.4f}]\n"
            f"{item['response']}\n"
        )

    if retrieved_evidence:
        parts.append("### Retrieved Evidence")
        for ev in retrieved_evidence:
            parts.append(f"[{ev['source_id']}] {ev['content']}")
    else:
        parts.append("### Retrieved Evidence\nNone provided for this example.")

    if conflicts:
        parts.append("### Detected Conflicts\n" + "\n".join(f"- {c}" for c in conflicts))
    else:
        parts.append("### Detected Conflicts\nNone explicitly flagged.")

    parts.append(
        "\n### Task\nSynthesize one clear, accurate, non-redundant final response "
        "grounded in the ranked candidates and any available evidence."
    )
    return "\n".join(parts)


def convert_row(
    row: Dict[str, Any],
    split_name: str,
    seen_queries: Set[str],
    counters: Dict[str, int],
) -> Optional[Dict[str, Any]]:
    raw_id = str(row.get("id") or "").strip()
    query = build_query(row)
    target = str(row.get("output") or "").strip()
    candidates = row.get("candidates")

    if not raw_id or len(query) < 10 or len(target) < 15:
        counters["filtered_empty_or_short"] += 1
        return None

    if len(query) > MAX_QUERY_CHARS or len(target) > MAX_TARGET_CHARS:
        counters["filtered_too_long"] += 1
        return None

    target_lower = target.lower()
    if any(pat in target_lower for pat in REFUSAL_PATTERNS):
        counters["filtered_refusal_boilerplate"] += 1
        return None

    qhash = query_hash(query)
    if qhash in seen_queries:
        counters["filtered_duplicate_or_leakage"] += 1
        return None

    if not isinstance(candidates, list) or len(candidates) < 3:
        counters["filtered_insufficient_candidates"] += 1
        return None

    scored_cands: List[Tuple[float, str, str]] = []
    seen_cand_texts: Set[str] = set()
    for c in candidates:
        if not isinstance(c, dict):
            continue
        ctext = str(c.get("text") or "").strip()
        cmodel = str(c.get("model") or "unknown").strip()
        cscore = compute_candidate_score(c)
        if len(ctext) < 10 or cscore is None:
            continue
        norm_c = normalize_text(ctext)
        if norm_c in seen_cand_texts:
            continue
        seen_cand_texts.add(norm_c)
        scored_cands.append((cscore, cmodel, truncate_clean(ctext, MAX_CANDIDATE_CHARS)))

    if len(scored_cands) < 3:
        counters["filtered_insufficient_candidates"] += 1
        return None

    scored_cands.sort(key=lambda x: x[0], reverse=True)
    top_cands = scored_cands[:MAX_CANDIDATES_PER_EXAMPLE]

    ranked_responses = [
        {
            "rank": idx + 1,
            "model": model,
            "score": score,
            "score_method": "derived_bertscore_rougeL",
            "response": text,
        }
        for idx, (score, model, text) in enumerate(top_cands)
    ]

    retrieved_evidence: List[Dict[str, Any]] = []
    conflicts: List[str] = []

    user_prompt = format_user_prompt(query, ranked_responses, retrieved_evidence, conflicts)
    if len(user_prompt) + len(target) > MAX_TOTAL_PROMPT_CHARS:
        counters["filtered_too_long"] += 1
        return None

    seen_queries.add(qhash)
    counters["kept"] += 1

    return {
        "id": f"mix_instruct:{raw_id}",
        "query": query,
        "ranked_responses": ranked_responses,
        "retrieved_evidence": retrieved_evidence,
        "conflicts": conflicts,
        "target_answer": target,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
            {"role": "assistant", "content": target},
        ],
        "source_metadata": {
            "source_dataset": DATASET_ID,
            "source_split": split_name,
            "original_id": raw_id,
            "ranking_method": "derived_bertscore_rougeL",
            "has_rag_evidence": False,
        },
    }


def process_split(
    split_name: str,
    url: str,
    target_count: int,
    output_path: Path,
    seen_queries: Set[str],
) -> Dict[str, int]:
    counters = {
        "streamed": 0,
        "kept": 0,
        "filtered_empty_or_short": 0,
        "filtered_too_long": 0,
        "filtered_refusal_boilerplate": 0,
        "filtered_duplicate_or_leakage": 0,
        "filtered_insufficient_candidates": 0,
        "filtered_json_error": 0,
    }

    print(f"\nProcessing split '{split_name}' (target={target_count})...")
    os.makedirs(output_path.parent, exist_ok=True)

    with (
        open(output_path, "w", encoding="utf-8") as out_f,
        httpx.Client(timeout=90.0, follow_redirects=True) as client,
    ):
        with client.stream("GET", url) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                line_str = line.strip()
                if not line_str:
                    continue
                counters["streamed"] += 1
                try:
                    raw_row = json.loads(line_str)
                except json.JSONDecodeError:
                    counters["filtered_json_error"] += 1
                    continue

                converted = convert_row(raw_row, split_name, seen_queries, counters)
                if converted is not None:
                    out_f.write(json.dumps(converted, ensure_ascii=False) + "\n")
                    if counters["kept"] >= target_count:
                        break

    print(f"  Completed '{split_name}': {counters}")
    return counters


def main() -> None:
    os.makedirs(DATA_DIR / "processed", exist_ok=True)
    seen_queries: Set[str] = set()
    all_stats: Dict[str, Any] = {}

    # Process test & validation BEFORE train to guarantee zero leakage into train
    for split_name in ("test", "validation", "train"):
        out_file = DATA_DIR / f"{split_name}.jsonl"
        all_stats[split_name] = process_split(
            split_name=split_name,
            url=SPLIT_URLS[split_name],
            target_count=TARGET_COUNTS[split_name],
            output_path=out_file,
            seen_queries=seen_queries,
        )

    with open(STATS_PATH, "w", encoding="utf-8") as f:
        json.dump(all_stats, f, indent=2)

    print(f"\nSaved dataset preparation statistics to: {STATS_PATH}")


if __name__ == "__main__":
    main()

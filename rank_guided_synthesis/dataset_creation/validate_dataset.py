"""
Phase 2 - Step 3: Validate generated JSONL dataset splits (`train.jsonl`,
`validation.jsonl`, `test.jsonl`) for schema integrity, chat formatting,
rank ordering, length distribution, duplicates, and cross-split leakage.
"""

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Set


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
VALIDATION_REPORT_PATH = DATA_DIR / "processed" / "validation_report.json"

REQUIRED_KEYS = {
    "id",
    "query",
    "ranked_responses",
    "retrieved_evidence",
    "conflicts",
    "target_answer",
    "messages",
    "source_metadata",
}


def query_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def validate_split(path: Path, split_name: str) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Missing dataset split file: {path}")

    ids: Set[str] = set()
    qhashes: Set[str] = set()
    errors: List[str] = []
    char_lengths: List[int] = []
    cand_counts: List[int] = []
    row_count = 0

    with open(path, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f, start=1):
            line_str = line.strip()
            if not line_str:
                errors.append(f"{split_name}:{line_num}: Blank line found")
                continue

            try:
                rec = json.loads(line_str)
            except json.JSONDecodeError as e:
                errors.append(f"{split_name}:{line_num}: Invalid JSON ({e})")
                continue

            row_count += 1
            missing = REQUIRED_KEYS - set(rec.keys())
            if missing:
                errors.append(f"{split_name}:{line_num}: Missing keys {missing}")
                continue

            rid = rec["id"]
            if rid in ids:
                errors.append(f"{split_name}:{line_num}: Duplicate ID {rid}")
            ids.add(rid)

            qh = query_hash(rec["query"])
            if qh in qhashes:
                errors.append(f"{split_name}:{line_num}: Duplicate query hash")
            qhashes.add(qh)

            if not rec["query"].strip() or not rec["target_answer"].strip():
                errors.append(f"{split_name}:{line_num}: Empty query or target_answer")

            ranked = rec["ranked_responses"]
            if not isinstance(ranked, list) or len(ranked) < 2:
                errors.append(f"{split_name}:{line_num}: Fewer than 2 ranked responses")
            else:
                expected_ranks = list(range(1, len(ranked) + 1))
                actual_ranks = [r.get("rank") for r in ranked]
                if actual_ranks != expected_ranks:
                    errors.append(f"{split_name}:{line_num}: Non-sequential ranks {actual_ranks}")
                cand_counts.append(len(ranked))

            msgs = rec["messages"]
            roles = [m.get("role") for m in msgs] if isinstance(msgs, list) else []
            if roles != ["system", "user", "assistant"]:
                errors.append(f"{split_name}:{line_num}: Invalid chat roles {roles}")
            else:
                total_chars = sum(len(m.get("content", "")) for m in msgs)
                char_lengths.append(total_chars)

    return {
        "split": split_name,
        "row_count": row_count,
        "error_count": len(errors),
        "sample_errors": errors[:10],
        "avg_total_chars": round(sum(char_lengths) / max(1, len(char_lengths)), 1),
        "max_total_chars": max(char_lengths) if char_lengths else 0,
        "avg_candidates": round(sum(cand_counts) / max(1, len(cand_counts)), 2),
        "query_hashes": qhashes,
        "ids": ids,
    }


def main() -> None:
    splits = ["train", "validation", "test"]
    results: Dict[str, Any] = {}
    total_errors = 0

    for sp in splits:
        res = validate_split(DATA_DIR / f"{sp}.jsonl", sp)
        results[sp] = res
        total_errors += res["error_count"]

    # Cross-split leakage checks
    train_val_overlap = len(results["train"]["query_hashes"] & results["validation"]["query_hashes"])
    train_test_overlap = len(results["train"]["query_hashes"] & results["test"]["query_hashes"])
    val_test_overlap = len(results["validation"]["query_hashes"] & results["test"]["query_hashes"])

    leakage = {
        "train_validation_query_overlap": train_val_overlap,
        "train_test_query_overlap": train_test_overlap,
        "validation_test_query_overlap": val_test_overlap,
    }
    total_errors += train_val_overlap + train_test_overlap + val_test_overlap

    summary = {
        "splits": {
            sp: {k: v for k, v in res.items() if k not in ("query_hashes", "ids")}
            for sp, res in results.items()
        },
        "leakage_checks": leakage,
        "passed": total_errors == 0,
    }

    with open(VALIDATION_REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("=== Dataset Validation Report ===")
    print(json.dumps(summary, indent=2))

    if total_errors > 0:
        print(f"\nVALIDATION FAILED with {total_errors} total errors/overlaps.")
        sys.exit(1)

    print("\nVALIDATION PASSED: All splits valid with zero cross-split leakage!")


if __name__ == "__main__":
    main()

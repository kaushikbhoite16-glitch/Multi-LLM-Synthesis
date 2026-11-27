"""
Phase 2 - Step 1: Inspect `llm-blender/mix-instruct` on Hugging Face Hub.
Uses Hugging Face Hub metadata API + streaming HTTP JSONL reading so we can
inspect schema, splits, data types, missing values, and actual samples
without downloading the entire 1.32 GB train file upfront.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, List

import httpx
from huggingface_hub import HfApi


DATASET_ID = "llm-blender/mix-instruct"
BASE_DIR = Path(__file__).resolve().parent.parent
INSPECTION_OUTPUT = BASE_DIR / "data" / "raw" / "mix_instruct_inspection.json"

SPLIT_FILES = {
    "train": "train_data_prepared.jsonl",
    "validation": "val_data_prepared.jsonl",
    "test": "test_data_prepared.jsonl",
}

# Stream up to this many rows per split during inspection (full val/test are ~5k rows each)
MAX_INSPECT_ROWS = {
    "train": 2000,
    "validation": 5000,
    "test": 5000,
}


def summarize_value(val: Any, max_len: int = 220) -> Any:
    """Truncates long strings/lists for readable console and JSON inspection."""
    if isinstance(val, str):
        return val if len(val) <= max_len else val[:max_len] + f"... [len={len(val)}]"
    if isinstance(val, list):
        return [summarize_value(item, max_len=140) for item in val[:3]] + (
            [f"... (+{len(val) - 3} more items)"] if len(val) > 3 else []
        )
    if isinstance(val, dict):
        return {k: summarize_value(v, max_len=140) for k, v in val.items()}
    return val


def stream_jsonl_rows(url: str, max_rows: int) -> List[Dict[str, Any]]:
    """Streams JSONL rows from Hugging Face Hub resolve URL up to max_rows."""
    rows: List[Dict[str, Any]] = []
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        with client.stream("GET", url) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                line_str = line.strip()
                if not line_str:
                    continue
                rows.append(json.loads(line_str))
                if len(rows) >= max_rows:
                    break
    return rows


def main() -> None:
    os.makedirs(INSPECTION_OUTPUT.parent, exist_ok=True)
    print(f"=== Inspecting Hugging Face Dataset: {DATASET_ID} ===")

    api = HfApi()
    ds_info = api.dataset_info(DATASET_ID, files_metadata=True)
    card_data = ds_info.card_data.to_dict() if ds_info.card_data else {}
    file_sizes_mb = {
        s.rfilename: round((s.size or 0) / (1024 * 1024), 2)
        for s in (ds_info.siblings or [])
    }

    print("License:", card_data.get("license"))
    print("File sizes (MB):", file_sizes_mb)

    actual_splits: Dict[str, Any] = {}
    sample_records: Dict[str, Any] = {}
    null_stats: Dict[str, Dict[str, int]] = {}
    first_row_global: Dict[str, Any] = {}

    for split_name, filename in SPLIT_FILES.items():
        url = f"https://huggingface.co/datasets/{DATASET_ID}/resolve/main/{filename}"
        limit = MAX_INSPECT_ROWS[split_name]
        print(f"Streaming up to {limit} rows from {split_name} ({filename})...")
        rows = stream_jsonl_rows(url, max_rows=limit)
        cols = list(rows[0].keys()) if rows else []

        actual_splits[split_name] = {
            "filename": filename,
            "file_size_mb": file_sizes_mb.get(filename),
            "inspected_rows": len(rows),
            "reached_stream_limit": len(rows) == limit,
            "columns": cols,
        }

        split_nulls: Dict[str, int] = {col: 0 for col in cols}
        for row in rows:
            for col in cols:
                val = row.get(col)
                if val is None or (isinstance(val, (str, list, dict)) and len(val) == 0):
                    split_nulls[col] += 1
        null_stats[split_name] = split_nulls

        sample_records[split_name] = [summarize_value(r, max_len=250) for r in rows[:2]]
        if split_name == "train" and rows:
            first_row_global = rows[0]

    detailed_structure: Dict[str, Any] = {}
    for k, v in first_row_global.items():
        if isinstance(v, list) and len(v) > 0:
            detailed_structure[k] = {
                "type": f"list[{type(v[0]).__name__}]",
                "length": len(v),
                "first_element_keys": list(v[0].keys()) if isinstance(v[0], dict) else None,
                "first_element_sample": summarize_value(v[0], max_len=180),
            }
        elif isinstance(v, dict):
            detailed_structure[k] = {
                "type": "dict",
                "keys": list(v.keys()),
                "sample": summarize_value(v, max_len=180),
            }
        else:
            detailed_structure[k] = {
                "type": type(v).__name__,
                "sample": summarize_value(v, max_len=180),
            }

    report = {
        "dataset_id": DATASET_ID,
        "license": card_data.get("license", "Unknown"),
        "language": card_data.get("language", []),
        "task_categories": card_data.get("task_categories", []),
        "file_sizes_mb": file_sizes_mb,
        "actual_splits": actual_splits,
        "null_or_empty_counts_in_inspected": null_stats,
        "first_row_detailed_structure": detailed_structure,
        "sample_records": sample_records,
    }

    with open(INSPECTION_OUTPUT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print("\n--- Split Inspection ---")
    for sp, meta in actual_splits.items():
        print(
            f"  {sp}: {meta['inspected_rows']} inspected rows "
            f"(file={meta['file_size_mb']} MB, limit_hit={meta['reached_stream_limit']}) | cols={meta['columns']}"
        )
    print(f"\n--- Null / Empty Counts ---\n{json.dumps(null_stats, indent=2)}")
    print(f"\n--- First Row Detailed Structure ---\n{json.dumps(detailed_structure, indent=2)}")
    print(f"\nSaved full inspection report to: {INSPECTION_OUTPUT}")


if __name__ == "__main__":
    main()

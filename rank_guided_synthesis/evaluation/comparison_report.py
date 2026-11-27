"""
Phase 5: Aggregates per-example evaluation metrics into comparison tables
(`EVALUATION_REPORT.md`, `eval_results.json`) and exports a blinded
`human_preference_sheet.csv` for human evaluation.
"""

import csv
import json
from pathlib import Path
from typing import Any, Dict, List


METRIC_KEYS = [
    "query_relevance",
    "factual_correctness_rougeL",
    "factual_correctness_f1",
    "completeness",
    "evidence_grounding",
    "citation_correctness",
    "conflict_resolution",
    "rank_adherence",
    "redundancy",
    "hallucination_rate",
    "coherence",
    "latency_ms",
]


def aggregate_metrics(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    summary: Dict[str, Any] = {"count": len(records)}
    for key in METRIC_KEYS:
        vals = [r["metrics"][key] for r in records if r["metrics"].get(key) is not None]
        summary[key] = round(sum(vals) / len(vals), 4) if vals else None
    return summary


def generate_comparison_report(
    results_by_condition: Dict[str, List[Dict[str, Any]]],
    output_dir: Path,
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    aggregated: Dict[str, Any] = {}
    for cond_name, recs in results_by_condition.items():
        aggregated[cond_name] = aggregate_metrics(recs)

    json_path = output_dir / "eval_results.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(
            {"aggregated": aggregated, "details": results_by_condition},
            f,
            indent=2,
            ensure_ascii=False,
        )

    # Markdown report
    conditions = list(aggregated.keys())
    lines = [
        "# Model Evaluation & A/B/C Comparison Report",
        "",
        "Compares:",
        "- **A (Base Ordinary):** `Qwen/Qwen2.5-1.5B-Instruct` with query-only prompting",
        "- **B (Base + Rank-Guided RAG Prompt):** `Qwen/Qwen2.5-1.5B-Instruct` with structured rank & evidence prompt",
        "- **C (Fine-Tuned Rank-Guided Adapter):** `Qwen/Qwen2.5-1.5B-Instruct` + `kaushik39/qwen2.5-1.5b-rank-guided-synthesis`",
        "",
        "## Quantitative Comparison",
        "",
        "| Metric | " + " | ".join(conditions) + " | Direction |",
        "|---|" + "|".join("---:" for _ in conditions) + "|---|",
    ]

    directions = {
        "query_relevance": "Higher is better",
        "factual_correctness_rougeL": "Higher is better",
        "factual_correctness_f1": "Higher is better",
        "completeness": "Higher is better",
        "evidence_grounding": "Higher is better",
        "citation_correctness": "Higher is better",
        "conflict_resolution": "Higher is better",
        "rank_adherence": "Higher is better (non-conflict)",
        "redundancy": "Lower is better",
        "hallucination_rate": "Lower is better",
        "coherence": "Higher is better",
        "latency_ms": "Lower is better",
    }

    for key in METRIC_KEYS:
        row_vals = []
        for c in conditions:
            v = aggregated[c].get(key)
            row_vals.append(f"{v:.4f}" if isinstance(v, (int, float)) else "N/A")
        lines.append(f"| `{key}` | " + " | ".join(row_vals) + f" | {directions[key]} |")

    counts_summary = ", ".join(f"{c}={aggregated[c]['count']}" for c in conditions)
    lines.extend(["", f"Evaluated samples per condition: {counts_summary}"])

    md_path = output_dir / "EVALUATION_REPORT.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Export blinded human preference review sheet
    csv_path = output_dir / "human_preference_sheet.csv"
    first_cond = conditions[0] if conditions else None
    if first_cond:
        by_id: Dict[str, Dict[str, Any]] = {}
        for cond, recs in results_by_condition.items():
            for r in recs:
                by_id.setdefault(r["id"], {"query": r.get("query", ""), "target_answer": r.get("target_answer", "")})[cond] = r.get("prediction", "")

        with open(csv_path, "w", newline="", encoding="utf-8") as cf:
            writer = csv.writer(cf)
            writer.writerow(["id", "query", "target_answer"] + conditions + ["human_preferred_model (A/B/C)", "notes"])
            for rid, row_data in list(by_id.items())[:50]:
                writer.writerow(
                    [rid, row_data["query"], row_data["target_answer"]]
                    + [row_data.get(c, "") for c in conditions]
                    + ["", ""]
                )

    return aggregated

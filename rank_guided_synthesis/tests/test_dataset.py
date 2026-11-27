"""Unit tests for Phase 2 dataset preparation and validation logic."""

import json
from pathlib import Path

from dataset_creation.prepare_mix_instruct import convert_row, compute_candidate_score
from dataset_creation.validate_dataset import validate_split


def test_compute_candidate_score():
    cand = {"scores": {"bertscore": 0.8, "rougeL": 0.5}}
    assert compute_candidate_score(cand) == round(0.7 * 0.8 + 0.3 * 0.5, 4)
    assert compute_candidate_score({"scores": {}}) is None


def test_convert_row_valid_and_leakage_prevention():
    seen = set()
    counters = {
        "filtered_empty_or_short": 0,
        "filtered_too_long": 0,
        "filtered_refusal_boilerplate": 0,
        "filtered_duplicate_or_leakage": 0,
        "filtered_insufficient_candidates": 0,
        "kept": 0,
    }
    sample = {
        "id": "test/1",
        "instruction": "Explain binary search briefly.",
        "input": "",
        "output": "Binary search finds a target value in a sorted array in O(log n) time.",
        "candidates": [
            {"model": "m1", "text": "Binary search halves the sorted search space each step.", "scores": {"bertscore": 0.85, "rougeL": 0.45}},
            {"model": "m2", "text": "It checks the middle element of a sorted list repeatedly.", "scores": {"bertscore": 0.80, "rougeL": 0.40}},
            {"model": "m3", "text": "Binary search is fast on sorted arrays.", "scores": {"bertscore": 0.72, "rougeL": 0.30}},
        ],
    }

    rec = convert_row(sample, "train", seen, counters)
    assert rec is not None
    assert rec["ranked_responses"][0]["rank"] == 1
    assert rec["ranked_responses"][0]["model"] == "m1"
    assert rec["retrieved_evidence"] == []
    assert [m["role"] for m in rec["messages"]] == ["system", "user", "assistant"]

    # Duplicate query should be blocked to prevent leakage
    dup = convert_row(sample, "train", seen, counters)
    assert dup is None
    assert counters["filtered_duplicate_or_leakage"] == 1


def test_validate_split_roundtrip(tmp_path: Path):
    seen = set()
    counters = {
        "filtered_empty_or_short": 0,
        "filtered_too_long": 0,
        "filtered_refusal_boilerplate": 0,
        "filtered_duplicate_or_leakage": 0,
        "filtered_insufficient_candidates": 0,
        "kept": 0,
    }
    sample = {
        "id": "test/2",
        "instruction": "What is HTTP?",
        "input": "",
        "output": "HTTP is an application-layer protocol for transmitting hypermedia documents.",
        "candidates": [
            {"model": "m1", "text": "HTTP stands for Hypertext Transfer Protocol used on the web.", "scores": {"bertscore": 0.82, "rougeL": 0.50}},
            {"model": "m2", "text": "It is a stateless client-server protocol.", "scores": {"bertscore": 0.78, "rougeL": 0.40}},
            {"model": "m3", "text": "HTTP powers web browsers and servers.", "scores": {"bertscore": 0.70, "rougeL": 0.30}},
        ],
    }
    rec = convert_row(sample, "test", seen, counters)
    p = tmp_path / "test.jsonl"
    p.write_text(json.dumps(rec) + "\n", encoding="utf-8")

    res = validate_split(p, "test")
    assert res["row_count"] == 1
    assert res["error_count"] == 0

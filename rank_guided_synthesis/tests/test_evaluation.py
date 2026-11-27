"""Unit tests for Phase 5 evaluation metrics and comparison report generation."""

from pathlib import Path

from evaluation.comparison_report import generate_comparison_report
from evaluation.metrics import evaluate_prediction


def test_metrics_with_rag_evidence_and_conflict():
    record = {
        "id": "rag_test_1",
        "query": "What is the time complexity of binary search?",
        "ranked_responses": [
            {"rank": 1, "model": "A", "score": 0.9, "response": "Binary search runs in O(n) time."},
            {"rank": 2, "model": "B", "score": 0.8, "response": "Binary search runs in O(log n) on sorted arrays."},
        ],
        "retrieved_evidence": [
            {"source_id": "doc_algo_01", "content": "Binary search achieves O(log n) worst-case time on a sorted array."}
        ],
        "conflicts": ["Rank 1 claims O(n) while doc_algo_01 states O(log n)."],
        "target_answer": "Binary search runs in O(log n) time on sorted arrays [doc_algo_01].",
    }

    good_pred = "Binary search runs in O(log n) worst-case time on a sorted array [doc_algo_01]."
    bad_pred = "Binary search runs in O(n) time [doc_fake_99]."

    m_good = evaluate_prediction(good_pred, record, latency_ms=120.0)
    m_bad = evaluate_prediction(bad_pred, record, latency_ms=150.0)

    assert m_good["citation_correctness"] == 1.0
    assert m_bad["citation_correctness"] == 0.0
    assert m_good["conflict_resolution"] > m_bad["conflict_resolution"]
    assert m_good["evidence_grounding"] >= 0.5


def test_metrics_no_fabricated_citations_when_no_evidence():
    record = {
        "id": "mix_test_1",
        "query": "What is HTTP?",
        "ranked_responses": [{"rank": 1, "model": "A", "score": 0.8, "response": "HTTP is a web protocol."}],
        "retrieved_evidence": [],
        "conflicts": [],
        "target_answer": "HTTP is an application-layer web protocol.",
    }
    clean_pred = "HTTP is an application-layer protocol used on the web."
    halluc_pred = "HTTP is an application-layer protocol [doc_001]."

    assert evaluate_prediction(clean_pred, record)["citation_correctness"] == 1.0
    assert evaluate_prediction(halluc_pred, record)["citation_correctness"] == 0.0


def test_comparison_report_generation(tmp_path: Path):
    results = {
        "A_base_ordinary": [
            {"id": "1", "query": "Q1", "target_answer": "T1", "prediction": "P1", "metrics": {"query_relevance": 0.5, "factual_correctness_rougeL": 0.4, "factual_correctness_f1": 0.4, "completeness": 0.4, "evidence_grounding": None, "citation_correctness": 1.0, "conflict_resolution": None, "rank_adherence": 0.3, "redundancy": 0.0, "hallucination_rate": 0.1, "coherence": 0.9, "latency_ms": 100.0}}
        ],
        "C_finetuned_rank_guided": [
            {"id": "1", "query": "Q1", "target_answer": "T1", "prediction": "P2", "metrics": {"query_relevance": 0.9, "factual_correctness_rougeL": 0.8, "factual_correctness_f1": 0.8, "completeness": 0.8, "evidence_grounding": None, "citation_correctness": 1.0, "conflict_resolution": None, "rank_adherence": 0.7, "redundancy": 0.0, "hallucination_rate": 0.0, "coherence": 0.95, "latency_ms": 110.0}}
        ],
    }
    agg = generate_comparison_report(results, tmp_path)
    assert (tmp_path / "EVALUATION_REPORT.md").exists()
    assert (tmp_path / "eval_results.json").exists()
    assert (tmp_path / "human_preference_sheet.csv").exists()
    assert agg["C_finetuned_rank_guided"]["factual_correctness_rougeL"] == 0.8

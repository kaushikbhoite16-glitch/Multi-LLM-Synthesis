import pytest
from app.services.scoring import ScoringEngine
from app.schemas.pydantic_models import (
    NormalizedResponse,
    EvaluationResult,
    UserPreferenceSchema
)
from app.services.ranking import RankingEngine

def test_min_max_normalization():
    vals = [10.0, 20.0, 30.0]
    norm = ScoringEngine.normalize_min_max(vals)
    assert norm == [0.0, 0.5, 1.0]

    # Edge case: all same values
    same = [5.0, 5.0, 5.0]
    assert ScoringEngine.normalize_min_max(same) == [0.0, 0.0, 0.0]

def test_composite_scoring_quality_first():
    cand1 = NormalizedResponse(
        response_id=1,
        model="model-a",
        provider="prov-a",
        response_text="good answer",
        cost=0.001,
        total_tokens=500,
        latency_ms=1000
    )
    cand2 = NormalizedResponse(
        response_id=2,
        model="model-b",
        provider="prov-b",
        response_text="okay answer",
        cost=0.005,
        total_tokens=1500,
        latency_ms=2500
    )
    ev1 = EvaluationResult(
        response_id=1,
        model="model-a",
        evaluator_model="eval-x",
        relevance=9.0,
        correctness=9.0,
        completeness=9.0,
        clarity=9.0,
        consistency=9.0,
        preference_match=9.0,
        overall_score=9.0,
        reasoning="great"
    )
    ev2 = EvaluationResult(
        response_id=2,
        model="model-b",
        evaluator_model="eval-x",
        relevance=8.0,
        correctness=8.0,
        completeness=8.0,
        clarity=8.0,
        consistency=8.0,
        preference_match=8.0,
        overall_score=8.0,
        reasoning="good"
    )
    pref = UserPreferenceSchema(scoring_mode="quality-first")
    scores = ScoringEngine.calculate_composite_scores([cand1, cand2], [ev1, ev2], pref)
    assert len(scores) == 2
    assert scores[0]["overall_score"] == 9.0
    assert scores[1]["overall_score"] == 8.0


def test_ranking_prioritizes_relevance_over_composite_score():
    candidates = [
        NormalizedResponse(
            response_id=1,
            model="google/gemini",
            provider="Google",
            response_text="An irrelevant but well-formatted response."
        ),
        NormalizedResponse(
            response_id=2,
            model="openai/gpt",
            provider="OpenAI",
            response_text="A relevant response."
        ),
        NormalizedResponse(
            response_id=3,
            model="meta/llama",
            provider="Meta",
            response_text="Another relevant response."
        )
    ]
    evaluations = [
        EvaluationResult(
            response_id=candidate.response_id,
            model=candidate.model,
            evaluator_model="eval",
            relevance=5.0,
            correctness=5.0,
            completeness=5.0,
            clarity=5.0,
            consistency=5.0,
            preference_match=5.0,
            overall_score=8.0,
            reasoning=""
        )
        for candidate in candidates
    ]
    evidence_evaluations = [
        {
            "response_id": 1,
            "model": "google/gemini",
            "final_score": 4.17,
            "breakdown": {"relevance": 2.2}
        },
        {
            "response_id": 2,
            "model": "openai/gpt",
            "final_score": 3.49,
            "breakdown": {"relevance": 3.6}
        },
        {
            "response_id": 3,
            "model": "meta/llama",
            "final_score": 3.37,
            "breakdown": {"relevance": 3.2}
        }
    ]

    ranking = RankingEngine.rank_responses(
        candidates,
        evaluations,
        UserPreferenceSchema(),
        evidence_evaluations=evidence_evaluations
    )

    assert [row.model for row in ranking] == [
        "openai/gpt",
        "meta/llama",
        "google/gemini"
    ]

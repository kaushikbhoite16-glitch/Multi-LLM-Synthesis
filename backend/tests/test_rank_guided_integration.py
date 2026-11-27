import pytest
from unittest.mock import AsyncMock, patch

from app.config import settings
from app.schemas.pydantic_models import ConflictAnalysisResult, ConflictItem, RankedResponse
from app.services.openrouter_service import OpenRouterService
from app.services.rank_guided_client import build_rank_guided_payload
from app.services.synthesizer import SynthesizerService


def _sample_ranked():
    return [
        RankedResponse(
            rank=2,
            response_id=2,
            model="Model B",
            provider="openrouter",
            response_text="Binary search is O(log n) on sorted arrays.",
            overall_score=0.86,
            quality_score=0.88,
            cost=0.0,
            tokens=20,
            latency_ms=100,
            criteria_scores={"relevance": 9.0},
            reasoning="Good",
        ),
        RankedResponse(
            rank=1,
            response_id=1,
            model="Model A",
            provider="openrouter",
            response_text="Binary search runs in O(n) worst-case time.",
            overall_score=0.92,
            quality_score=0.92,
            cost=0.0,
            tokens=20,
            latency_ms=100,
            criteria_scores={"relevance": 9.5},
            reasoning="Top ranked",
        ),
    ]


def test_build_rank_guided_payload_schema():
    conflicts = ConflictAnalysisResult(
        topic="Binary search",
        contradictions=[
            ConflictItem(
                claim_a="O(n)",
                model_a="Model A",
                claim_b="O(log n)",
                model_b="Model B",
                description="Time complexity disagreement",
            )
        ],
    )
    evidence = [{"citation_id": "[doc_001]", "text": "Binary search runs in O(log n) on sorted arrays."}]

    payload = build_rank_guided_payload(
        query="What is binary search complexity?",
        ranked_candidates=_sample_ranked(),
        evidence_chunks=evidence,
        conflicts=conflicts,
    )

    assert payload["query"] == "What is binary search complexity?"
    assert [r["rank"] for r in payload["ranked_responses"]] == [1, 2]
    assert payload["ranked_responses"][0]["model"] == "Model A"
    assert payload["retrieved_evidence"] == [
        {"source_id": "doc_001", "content": "Binary search runs in O(log n) on sorted arrays."}
    ]
    assert len(payload["conflicts"]) == 1


@pytest.mark.asyncio
async def test_synthesizer_uses_rank_guided_endpoint_when_enabled():
    svc = SynthesizerService(OpenRouterService())
    evidence = [{"citation_id": "[1]", "text": "Binary search runs in O(log n) on sorted arrays."}]

    mock_rg = AsyncMock(
        return_value={
            "text": "Binary search runs in O(log n) worst-case time on sorted arrays [1].",
            "model": "kaushik39/qwen2.5-1.5b-rank-guided-synthesis",
            "latency_ms": 140,
            "usage": {"prompt_tokens": 50, "completion_tokens": 15, "total_tokens": 65},
        }
    )

    with (
        patch.object(settings, "RANK_GUIDED_SYNTHESIS_ENABLED", True),
        patch.object(settings, "RANK_GUIDED_SYNTHESIS_URL", "http://127.0.0.1:8001/synthesis/generate"),
        patch("app.services.synthesizer.rank_guided_client.synthesize", mock_rg),
    ):
        res = await svc.synthesize(
            query_id=42,
            query="What is binary search complexity?",
            structured_context="...",
            evidence_chunks=evidence,
            ranked_candidates=_sample_ranked(),
            force_mock=False,
        )

    assert res.status == "success"
    assert res.execution_mode == "live"
    assert res.synthesis_model == "kaushik39/qwen2.5-1.5b-rank-guided-synthesis"
    assert "[1]" in res.final_response
    assert res.factuality_score is not None


@pytest.mark.asyncio
async def test_synthesizer_falls_back_gracefully_when_rank_guided_fails():
    svc = SynthesizerService(OpenRouterService())
    evidence = [{"citation_id": "[1]", "text": "Binary search runs in O(log n) on sorted arrays."}]

    with (
        patch.object(settings, "RANK_GUIDED_SYNTHESIS_ENABLED", True),
        patch.object(settings, "RANK_GUIDED_SYNTHESIS_URL", "http://127.0.0.1:8001/synthesis/generate"),
        patch("app.services.synthesizer.rank_guided_client.synthesize", AsyncMock(side_effect=RuntimeError("offline"))),
        patch.object(svc.openrouter, "has_api_key", return_value=False),
    ):
        res = await svc.synthesize(
            query_id=43,
            query="What is binary search complexity?",
            structured_context="...",
            evidence_chunks=evidence,
            ranked_candidates=_sample_ranked(),
            force_mock=False,
        )

    assert res.status == "success"
    assert "Binary search runs in O(log n)" in res.final_response

"""Unit and FastAPI integration tests for Phase 7 deployment layer."""

from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from deployment.synthesis_api import app, service
from deployment.synthesis_service import EvidenceItem, RankedCandidate, SynthesisRequest


def test_build_messages_orders_candidates_and_includes_evidence():
    req = SynthesisRequest(
        query="What is binary search complexity?",
        ranked_responses=[
            RankedCandidate(model="B", rank=2, score=0.80, response="Requires sorted input."),
            RankedCandidate(model="A", rank=1, score=0.92, response="O(log n) worst case."),
        ],
        retrieved_evidence=[
            EvidenceItem(source_id="doc_001", content="Binary search is O(log n) on sorted arrays.")
        ],
        conflicts=[],
    )
    msgs = service.build_messages(req)
    assert [m["role"] for m in msgs] == ["system", "user"]
    user_txt = msgs[1]["content"]
    assert user_txt.index("[Rank 1 | Model: A") < user_txt.index("[Rank 2 | Model: B")
    assert "[doc_001] Binary search is O(log n) on sorted arrays." in user_txt


@pytest.mark.asyncio
async def test_synthesis_api_health_and_generate():
    mock_result = {
        "text": "Binary search has O(log n) worst-case time complexity on sorted arrays [doc_001].",
        "model": "kaushik39/qwen2.5-1.5b-rank-guided-synthesis",
        "endpoint": "https://router.huggingface.co/v1/chat/completions",
        "latency_ms": 215.5,
        "usage": {"total_tokens": 120},
    }
    original = service.client.generate_chat
    service.client.generate_chat = AsyncMock(return_value=mock_result)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            h = await client.get("/synthesis/health")
            assert h.status_code == 200
            assert h.json()["status"] == "healthy"

            payload = {
                "query": "What is binary search complexity?",
                "ranked_responses": [
                    {"model": "Model A", "rank": 1, "score": 0.92, "response": "O(log n) worst case."},
                    {"model": "Model B", "rank": 2, "score": 0.86, "response": "Requires sorted array."},
                ],
                "retrieved_evidence": [
                    {"source_id": "doc_001", "content": "Binary search runs in O(log n) on sorted arrays."}
                ],
                "conflicts": [],
            }
            res = await client.post("/synthesis/generate", json=payload)
            assert res.status_code == 200
            body = res.json()
            assert "[doc_001]" in body["synthesized_answer"]
            assert body["used_evidence_count"] == 1
    finally:
        service.client.generate_chat = original

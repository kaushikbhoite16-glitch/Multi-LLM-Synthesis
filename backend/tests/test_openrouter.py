import pytest
from app.config import settings
from app.schemas.pydantic_models import NormalizedResponse
from app.services.evaluator import ResponseEvaluator
from app.services.openrouter_service import DECISIONS_ONLY_MODELS, OpenRouterService

@pytest.mark.asyncio
async def test_openrouter_cost_calculation():
    service = OpenRouterService()
    # 1000 input tokens, 1000 output tokens on Gemini 2.0 Flash ($0.10/M in, $0.40/M out)
    cost = service.calculate_cost("google/gemini-2.0-flash-001", 1000, 1000)
    assert cost == pytest.approx(0.0005, rel=1e-3)

def test_free_replacement_models_have_zero_cost():
    service = OpenRouterService()
    for model in (
        "google/gemma-4-31b-it:free",
        "perplexity/pplx-decider-v1.3:free"
    ):
        assert service.calculate_cost(model, 1000, 1000) == 0.0

@pytest.mark.asyncio
async def test_decisions_model_uses_openrouter_decisions_endpoint(monkeypatch):
    service = OpenRouterService()
    service.api_key = "test-key"
    received = {}

    class MockResponse:
        status_code = 200

        def json(self):
            return {"answers": {"relevance": {"type": "score", "score": 8}}}

    class MockAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            return None

        async def post(self, url, headers, json):
            received.update({"url": url, "payload": json})
            return MockResponse()

    monkeypatch.setattr(
        "app.services.openrouter_service.httpx.AsyncClient",
        MockAsyncClient
    )
    result = await service.generate_decisions(
        model="perplexity/pplx-decider-v1.3:free",
        state="Evaluate this candidate response.",
        questions={"relevance": {"type": "score", "criteria": ["0", "1"]}}
    )

    assert received["url"] == "https://openrouter.ai/api/alpha/decisions"
    assert received["payload"]["model"] == "perplexity/pplx-decider-v1.3:free"
    assert result["answers"]["relevance"]["score"] == 8

@pytest.mark.asyncio
async def test_decisions_evaluator_maps_scores_to_evaluation_result(monkeypatch):
    service = OpenRouterService()
    service.api_key = "test-key"
    monkeypatch.setattr(settings, "MOCK_MODE", False)

    async def mock_generate_decisions(model, state, questions):
        assert model == "perplexity/pplx-decider-v1.3:free"
        assert set(questions) == {
            "relevance", "correctness", "completeness", "clarity",
            "consistency", "preference_match", "conciseness", "technical_depth"
        }
        return {
            "answers": {
                criterion: {"type": "score", "score": 8}
                for criterion in questions
            }
        }

    monkeypatch.setattr(service, "generate_decisions", mock_generate_decisions)
    evaluator = ResponseEvaluator(service)
    result = await evaluator.evaluate_single(
        query="Explain a topic",
        preferences=None,
        response=NormalizedResponse(
            response_id=1,
            model="google/gemma-4-31b-it:free",
            provider="Google",
            response_text="A candidate response."
        ),
        evaluator_model="perplexity/pplx-decider-v1.3:free"
    )

    assert result.relevance == 8.0
    assert result.correctness == 8.0
    assert result.overall_score == 8.0
    assert "Decisions API" in result.reasoning

@pytest.mark.asyncio
async def test_decisions_only_model_is_rejected_for_text_generation():
    service = OpenRouterService()
    model = next(iter(DECISIONS_ONLY_MODELS))
    result = await service.generate_response(
        model=model,
        messages=[{"role": "user", "content": "Generate an answer"}],
        force_mock=True
    )

    assert result.status == "error"
    assert "cannot generate text" in result.error_message

@pytest.mark.asyncio
async def test_mock_response_generation():
    service = OpenRouterService()
    messages = [{"role": "user", "content": "Explain virtual memory in operating systems."}]
    res = await service.generate_response(
        model="google/gemini-2.0-flash-001",
        messages=messages,
        max_tokens=500,
        force_mock=True
    )
    assert res.status == "success"
    assert res.total_tokens > 0
    assert res.latency_ms > 0
    assert "virtual memory" in res.response_text.lower()
    assert res.cost > 0

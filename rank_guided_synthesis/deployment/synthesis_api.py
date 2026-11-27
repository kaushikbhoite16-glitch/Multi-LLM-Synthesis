"""
Phase 7: FastAPI Inference Service for Rank-Guided RAG Synthesis.
Run standalone:
  uvicorn deployment.synthesis_api:app --host 0.0.0.0 --port 8001
"""

import json
import logging
import os

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from deployment.model_client import HFModelClientError
from deployment.synthesis_service import (
    RankGuidedSynthesisService,
    SynthesisRequest,
    SynthesisResponse,
)


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

router = APIRouter(prefix="/synthesis", tags=["Rank-Guided Synthesis"])
service = RankGuidedSynthesisService()


@router.get("/health")
async def health() -> dict:
    model_name = getattr(
        service.client,
        "adapter_repo_or_path",
        getattr(service.client, "model_name", "unknown"),
    )
    endpoint = getattr(
        service.client,
        "endpoint_url",
        f"local_peft://{getattr(service.client, '_device', 'cpu')}",
    )
    has_token = bool(getattr(service.client, "hf_token", None) or getattr(service.client, "api_key", None))
    return {
        "status": "healthy",
        "service": "rank-guided-rag-synthesis",
        "mode": getattr(service, "mode", "local_peft"),
        "endpoint": endpoint,
        "model": model_name,
        "has_hf_token": has_token,
    }


@router.post("/generate", response_model=SynthesisResponse)
async def generate_synthesis(payload: SynthesisRequest) -> SynthesisResponse:
    try:
        return await service.synthesize(payload)
    except HFModelClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected synthesis error: {exc}") from exc


@router.post("/stream")
async def stream_synthesis(payload: SynthesisRequest) -> StreamingResponse:
    async def _event_stream():
        try:
            async for event in service.synthesize_stream(payload):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'error': str(exc)})}\n\n"

    return StreamingResponse(_event_stream(), media_type="text/event-stream")


app = FastAPI(
    title="Rank-Guided RAG Synthesis API",
    version="1.0.0",
    description="Hugging Face-backed synthesis API for multi-LLM ranked responses and RAG evidence.",
)
app.include_router(router)


@app.on_event("startup")
async def _warmup_model() -> None:
    """Preload local PEFT model on startup so the first request incurs zero model-load delay."""
    if hasattr(service.client, "_load_sync"):
        import asyncio
        await asyncio.to_thread(service.client._load_sync)

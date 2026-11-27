"""
Phase 7: Rank-Guided RAG Synthesis Service.
Formats structured multi-LLM + RAG evidence payloads into the exact prompt
format expected by the fine-tuned model and delegates inference to HuggingFaceModelClient.
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from deployment.model_client import HuggingFaceModelClient
from model.inference import LocalPeftSynthesizer


SYSTEM_PROMPT = (
    "You are a Rank-Guided RAG Synthesis Assistant. Your task is to synthesize one "
    "accurate, coherent, non-redundant final response to the user query.\n"
    "Rules:\n"
    "1. Use the Rank 1 response as your primary foundation when it is accurate.\n"
    "2. Incorporate useful, complementary facts from lower-ranked responses.\n"
    "3. When retrieved knowledge-base evidence is provided, verify claims against it "
    "and resolve contradictions using the evidence rather than blindly trusting rankings.\n"
    "4. Preserve valid source citations if present; NEVER fabricate facts or citations.\n"
    "5. Remove duplicate, irrelevant, and unsupported content."
)


class RankedCandidate(BaseModel):
    model: str = Field(..., min_length=1)
    rank: int = Field(..., ge=1)
    score: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    response: str = Field(..., min_length=1)


class EvidenceItem(BaseModel):
    source_id: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)


class SynthesisRequest(BaseModel):
    query: str = Field(..., min_length=1)
    ranked_responses: List[RankedCandidate] = Field(..., min_length=1)
    retrieved_evidence: List[EvidenceItem] = Field(default_factory=list)
    conflicts: List[str] = Field(default_factory=list)
    instructions: str = Field(
        default="Synthesize one clear, accurate, non-redundant final response grounded in the ranked candidates and any available evidence."
    )
    max_tokens: int = Field(default=512, ge=32, le=2048)
    temperature: float = Field(default=0.2, ge=0.0, le=1.0)


class SynthesisResponse(BaseModel):
    synthesized_answer: str
    model_used: str
    endpoint: str
    latency_ms: float
    used_evidence_count: int
    conflicts_considered: int
    usage: Dict[str, Any] = Field(default_factory=dict)


class RankGuidedSynthesisService:
    """Orchestrates prompt formatting and local PEFT or remote Hugging Face synthesis."""

    def __init__(self, client: Optional[Any] = None) -> None:
        if client is not None:
            self.client = client
            self.mode = "custom"
            return

        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
        provider = (os.getenv("SYNTHESIS_PROVIDER") or "local_peft").strip().lower()
        hf_endpoint = (os.getenv("HF_ENDPOINT_URL") or "").strip()

        if provider == "local_peft" or (provider == "huggingface" and not hf_endpoint):
            self.client = LocalPeftSynthesizer()
            self.mode = "local_peft"
        else:
            self.client = HuggingFaceModelClient()
            self.mode = "remote_hf"

    @staticmethod
    def build_messages(req: SynthesisRequest) -> List[Dict[str, str]]:
        sorted_cands = sorted(req.ranked_responses, key=lambda c: c.rank)
        parts = [f"### User Query\n{req.query.strip()}\n", "### Ranked Candidate Responses"]
        for cand in sorted_cands:
            score_str = f" | Score: {cand.score:.4f}" if cand.score is not None else ""
            parts.append(f"[Rank {cand.rank} | Model: {cand.model}{score_str}]\n{cand.response.strip()}\n")

        if req.retrieved_evidence:
            parts.append("### Retrieved Evidence")
            for ev in req.retrieved_evidence:
                parts.append(f"[{ev.source_id}] {ev.content.strip()}")
        else:
            parts.append("### Retrieved Evidence\nNone provided for this example.")

        if req.conflicts:
            parts.append("### Detected Conflicts\n" + "\n".join(f"- {c}" for c in req.conflicts))
        else:
            parts.append("### Detected Conflicts\nNone explicitly flagged.")

        parts.append(f"\n### Task\n{req.instructions.strip()}")
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(parts)},
        ]

    async def synthesize_stream(self, req: SynthesisRequest):
        messages = self.build_messages(req)
        if hasattr(self.client, "generate_chat_stream"):
            async for event in self.client.generate_chat_stream(
                messages=messages,
                max_tokens=req.max_tokens,
                temperature=req.temperature,
            ):
                yield event
            return

        result = await self.client.generate_chat(
            messages=messages,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
        )
        yield {"delta": result["text"], "ttft_ms": result["latency_ms"]}
        yield {
            "done": True,
            "text": result["text"],
            "model": result["model"],
            "endpoint": result["endpoint"],
            "latency_ms": result["latency_ms"],
            "ttft_ms": result["latency_ms"],
            "usage": result.get("usage", {}),
        }

    async def synthesize(self, req: SynthesisRequest) -> SynthesisResponse:
        messages = self.build_messages(req)
        result = await self.client.generate_chat(
            messages=messages,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
        )
        return SynthesisResponse(
            synthesized_answer=result["text"],
            model_used=result["model"],
            endpoint=result["endpoint"],
            latency_ms=result["latency_ms"],
            used_evidence_count=len(req.retrieved_evidence),
            conflicts_considered=len(req.conflicts),
            usage=result.get("usage", {}),
        )

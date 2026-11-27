import time
import asyncio
from typing import Optional, List, Dict, Any
from app.config import settings
from app.schemas.pydantic_models import (
    ConflictAnalysisResult,
    RankedResponse,
    SynthesisResult,
    UserPreferenceSchema
)
from app.services.openrouter_service import OpenRouterService
from app.services.rank_guided_client import build_rank_guided_payload, rank_guided_client
from app.rag.claim_extractor import claim_extractor
from app.rag.evidence_verifier import evidence_verifier
from app.utils.logger import log_stage, logger


SYNTHESIZER_SYSTEM_PROMPT = """You are the master synthesis engine of a cutting-edge Multi-LLM research architecture.
Your objective is to produce a single, user-tailored, authoritative, and coherent response based on the structured context provided.
You must adhere strictly to these principles:
- Seamlessly blend the most accurate, high-clarity insights from the candidate outputs.
- Resolve any contradictions or discrepancies using rigorous technical and factual logic.
- Strictly respect user preferences (formatting, conciseness, technical depth).
- Never refer to 'Candidate 1', 'Model B', 'internal ranking', 'scores', or 'synthesis pipeline'.
- Deliver a clear, self-contained, and comprehensive answer directly to the user.
"""

class SynthesizerService:
    def __init__(self, openrouter_service: OpenRouterService):
        self.openrouter = openrouter_service

    async def synthesize(
        self,
        query_id: int,
        query: str,
        structured_context: str,
        synthesis_model: str = "google/gemma-4-31b-it:free",
        preferences: Optional[UserPreferenceSchema] = None,
        evidence_chunks: Optional[List[Dict[str, Any]]] = None,
        force_mock: bool = False,
        ranked_candidates: Optional[List[RankedResponse]] = None,
        conflicts: Optional[ConflictAnalysisResult] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None
    ) -> SynthesisResult:
        """
        Executes final adaptive answer synthesis over the structured multi-candidate context
        grounded with authentic retrieved evidence.
        """
        log_stage("synthesis", f"Starting adaptive synthesis with {synthesis_model}", query_id=query_id)
        start_time = time.perf_counter()

        max_tokens = preferences.max_tokens if preferences and preferences.max_tokens else 2000

        # Cap max_new_tokens sensibly so short/concise answers don't over-generate on CPU
        q_lower = query.lower()
        is_short_query = (
            len(query.split()) <= 16
            or any(k in q_lower for k in ("briefly", "short", "1-2 sentence", "one sentence", "one paragraph", "concise", "what is"))
        )
        rg_max_tokens = min(max_tokens, 200 if is_short_query else 320)

        # Optional Rank-Guided Fine-Tuned Synthesis Model integration (Phase 8)
        if (
            settings.RANK_GUIDED_SYNTHESIS_ENABLED
            and settings.RANK_GUIDED_SYNTHESIS_URL
            and ranked_candidates
            and not force_mock
        ):
            try:
                t_payload = time.perf_counter()
                rg_payload = build_rank_guided_payload(
                    query=query,
                    ranked_candidates=ranked_candidates,
                    evidence_chunks=evidence_chunks,
                    conflicts=conflicts,
                    conversation_history=conversation_history,
                )
                payload_build_ms = round((time.perf_counter() - t_payload) * 1000.0, 2)

                t_api = time.perf_counter()
                rg_res = await rank_guided_client.synthesize(
                    rg_payload,
                    max_tokens=rg_max_tokens,
                )
                synthesis_api_ms = round((time.perf_counter() - t_api) * 1000.0, 2)

                t_verify = time.perf_counter()
                verified_claims = []
                factuality_score = None
                if evidence_chunks:
                    claims = claim_extractor.extract_claims(rg_res["text"])
                    verified_claims = evidence_verifier.verify_claims(claims, evidence_chunks)
                    supported = sum(1 for c in verified_claims if c["status"] == "SUPPORTED")
                    factuality_score = round((supported / max(1, len(verified_claims))) * 10.0, 2)
                post_verification_ms = round((time.perf_counter() - t_verify) * 1000.0, 2)
                total_synth_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

                telemetry = {
                    **(rg_res.get("telemetry") or {}),
                    "payload_build_ms": payload_build_ms,
                    "synthesis_api_ms": synthesis_api_ms,
                    "post_verification_ms": post_verification_ms,
                    "total_synthesis_ms": total_synth_ms,
                }

                return SynthesisResult(
                    query_id=query_id,
                    synthesis_model=rg_res["model"],
                    context=structured_context,
                    final_response=rg_res["text"],
                    input_tokens=int(rg_res.get("usage", {}).get("prompt_tokens", len(structured_context.split()))),
                    output_tokens=int(rg_res.get("usage", {}).get("completion_tokens", len(rg_res["text"].split()))),
                    total_tokens=int(rg_res.get("usage", {}).get("total_tokens", 0)),
                    cost=0.0,
                    latency_ms=rg_res["latency_ms"],
                    status="success",
                    is_fallback=False,
                    execution_mode="live",
                    citations=evidence_chunks or [],
                    verified_claims=verified_claims,
                    factuality_score=factuality_score,
                    telemetry=telemetry,
                )
            except Exception as rg_err:
                logger.warning(f"Rank-Guided synthesis endpoint failed ({type(rg_err).__name__}: {rg_err}). Falling back to primary OpenRouter synthesizer.")

        messages = [
            {"role": "system", "content": SYNTHESIZER_SYSTEM_PROMPT},
            {"role": "user", "content": structured_context}
        ]

        if self.openrouter.has_api_key() and not force_mock:
            try:
                resp = await self.openrouter.generate_response(
                    model=synthesis_model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=0.4,
                    force_mock=force_mock
                )
                if resp.status == "success" and resp.response_text and not resp.is_fallback:
                    log_stage(
                        "synthesis",
                        "Synthesis completed successfully via Live API",
                        tokens=resp.total_tokens,
                        cost=f"${resp.cost:.6f}",
                        latency=f"{resp.latency_ms}ms"
                    )

                    # Post-synthesis evidence verification
                    verified_claims = []
                    factuality_score = None
                    if evidence_chunks:
                        claims = claim_extractor.extract_claims(resp.response_text)
                        verified_claims = evidence_verifier.verify_claims(claims, evidence_chunks)
                        supported = sum(1 for c in verified_claims if c["status"] == "SUPPORTED")
                        factuality_score = round((supported / max(1, len(verified_claims))) * 10.0, 2)

                    return SynthesisResult(
                        query_id=query_id,
                        synthesis_model=synthesis_model,
                        context=structured_context,
                        final_response=resp.response_text,
                        input_tokens=resp.input_tokens,
                        output_tokens=resp.output_tokens,
                        total_tokens=resp.total_tokens,
                        cost=resp.cost,
                        latency_ms=resp.latency_ms,
                        status="success",
                        is_fallback=False,
                        execution_mode="live",
                        citations=evidence_chunks or [],
                        verified_claims=verified_claims,
                        factuality_score=factuality_score
                    )
                elif resp.is_fallback:
                    logger.warning(f"Synthesis model {synthesis_model} fell back to simulation. Generating high-fidelity adaptive synthesis.")
            except Exception as e:
                logger.error(f"Synthesis call failed: {e}. Generating fallback adaptive synthesis.")

        # High-fidelity synthesis fallback
        is_fallback = not force_mock and self.openrouter.has_api_key()
        return await self._fallback_synthesis(
            query_id=query_id,
            query=query,
            structured_context=structured_context,
            synthesis_model=synthesis_model,
            start_time=start_time,
            evidence_chunks=evidence_chunks,
            is_fallback=is_fallback
        )

    async def _fallback_synthesis(
        self,
        query_id: int,
        query: str,
        structured_context: str,
        synthesis_model: str,
        start_time: float,
        evidence_chunks: Optional[List[Dict[str, Any]]] = None,
        is_fallback: bool = False
    ) -> SynthesisResult:
        await asyncio.sleep(0.4)
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        evidence = [ev for ev in evidence_chunks or [] if ev.get("text", "").strip()]

        if evidence:
            answer_lines = [f"### Retrieved evidence for: {query}"]
            for ev in evidence:
                citation_id = ev.get("citation_id", f"[{ev.get('citation_index', 1)}]")
                answer_lines.append(f"{ev['text'].strip()} {citation_id}")
            answer_lines.append("### Sources")
            for ev in evidence:
                citation_id = ev.get("citation_id", f"[{ev.get('citation_index', 1)}]")
                title = ev.get("title", "Evidence Source")
                url = ev.get("url", "")
                source_link = f" - [{url}]({url})" if url else ""
                answer_lines.append(f"- **{citation_id} {title}**{source_link}")
            text = "\n\n".join(answer_lines)
            claims = claim_extractor.extract_claims(text)
            verified_claims = evidence_verifier.verify_claims(claims, evidence)
            supported = sum(1 for claim in verified_claims if claim["status"] == "SUPPORTED")
            factuality_score = round((supported / max(1, len(verified_claims))) * 10.0, 2)
        else:
            text = (
                "I couldn't retrieve supporting sources for this query, so I can't provide a "
                "source-grounded answer in offline mode. Please try again when web retrieval "
                "and a live synthesis model are available."
            )
            verified_claims = []
            factuality_score = None

        input_tokens = len(structured_context.split())
        output_tokens = len(text.split())
        cost = 0.0 if is_fallback else self.openrouter.calculate_cost(
            synthesis_model, input_tokens, output_tokens
        )

        return SynthesisResult(
            query_id=query_id,
            synthesis_model=synthesis_model,
            context=structured_context,
            final_response=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
            cost=cost,
            latency_ms=elapsed_ms,
            status="mock_fallback" if is_fallback else "success",
            is_fallback=is_fallback,
            execution_mode="mock_fallback" if is_fallback else "simulation",
            citations=evidence,
            verified_claims=verified_claims,
            factuality_score=factuality_score
        )

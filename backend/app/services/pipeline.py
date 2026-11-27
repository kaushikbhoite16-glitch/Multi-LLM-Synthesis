import asyncio
import time
import uuid
import os
from typing import List, Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.schemas.pydantic_models import (
    PipelineRunRequest,
    PipelineRunResponse,
    UserPreferenceSchema,
    QueryAnalysisResult,
    NormalizedResponse,
    EvaluationResult,
    RankedResponse,
    ConflictAnalysisResult,
    SynthesisResult,
    FinalEvaluationResult
)
from app.services.openrouter_service import OpenRouterService
from app.services.query_analyzer import QueryAnalyzer
from app.services.evaluator import ResponseEvaluator
from app.services.ranking import RankingEngine
from app.services.conflict_analyzer import ConflictAnalyzer
from app.services.context_builder import ContextBuilder
from app.services.context_window import (
    build_candidate_messages,
    build_retrieval_query,
    format_history_summary,
    trim_context_window,
)
from app.services.synthesizer import SynthesizerService
from app.services.final_evaluator import FinalEvaluator
from app.rag.hybrid_retriever import hybrid_retriever
from app.rag.evidence_scorer import evidence_scorer
from app.models.entities import (
    Query as QueryEntity,
    Preference as PreferenceEntity,
    ModelRun as ModelRunEntity,
    Evaluation as EvaluationEntity,
    Conflict as ConflictEntity,
    SynthesisRun as SynthesisRunEntity,
    FinalEvaluation as FinalEvaluationEntity,
    RetrievalLog as RetrievalLogEntity
)
from app.utils.logger import log_stage, logger


class PipelineOrchestrator:
    def __init__(self, db: Optional[AsyncSession] = None):
        self.db = db
        self.openrouter = OpenRouterService()
        self.query_analyzer = QueryAnalyzer(self.openrouter)
        self.evaluator = ResponseEvaluator(self.openrouter)
        self.conflict_analyzer = ConflictAnalyzer(self.openrouter)
        self.synthesizer = SynthesizerService(self.openrouter)
        self.final_evaluator = FinalEvaluator(self.evaluator)

    async def execute_pipeline(self, req: PipelineRunRequest, user_id: Optional[int] = None) -> PipelineRunResponse:
        total_pipeline_start = time.perf_counter()
        trace_id = f"trace-{uuid.uuid4().hex[:12]}"
        env_name = "production" if "render" in settings.DATABASE_URL or os.getenv("RENDER") else "development"
        
        log_stage(
            "pipeline_trace",
            "Trace initialized",
            trace_id=trace_id,
            env=env_name,
            version="2.1.0",
            query_preview=req.query[:60].strip(),
            req_mode=req.execution_mode or "live"
        )
        
        # Determine mode
        is_simulation = req.execution_mode == "simulation" or not self.openrouter.has_api_key() or settings.MOCK_MODE
        force_mock = is_simulation

        # 1. Models and Preferences Selection
        models = req.models or settings.DEFAULT_CANDIDATE_MODELS
        evaluator_model = req.evaluator_model or settings.DEFAULT_EVALUATOR_MODEL
        synthesis_model = req.synthesis_model or settings.DEFAULT_SYNTHESIS_MODEL
        preferences = req.preferences or UserPreferenceSchema()
        if req.scoring_mode:
            preferences.scoring_mode = req.scoring_mode

        # 1.5. Session Context Window (Multi-turn memory)
        trimmed_history = trim_context_window(req.conversation_history)
        retrieval_query = build_retrieval_query(req.query, trimmed_history)

        # 2 & 2.5. Run Query Analysis and Hybrid RAG Retrieval in parallel
        async def _run_query_analysis():
            t0 = time.perf_counter()
            res = await self.query_analyzer.analyze(
                query=req.query,
                model=synthesis_model,
                force_mock=force_mock
            )
            return res, round((time.perf_counter() - t0) * 1000.0, 2)

        async def _run_rag_retrieval():
            t0 = time.perf_counter()
            chunks = []
            sources_used = []
            if req.enable_rag:
                log_stage("pipeline", "Executing Hybrid RAG Retrieval (General, Academic, Dynamic Web)")
                try:
                    chunks = await hybrid_retriever.retrieve_evidence(
                        query=retrieval_query,
                        sources=req.rag_sources,
                        top_k=settings.RAG_TOP_K_PER_SOURCE
                    )
                    sources_used = list({e["source_type"] for e in chunks})
                except Exception as e:
                    logger.warning(f"Hybrid retrieval stage encountered an issue: {e}")
            return chunks, sources_used, round((time.perf_counter() - t0) * 1000.0, 2)

        (analysis, query_analysis_ms), (evidence_chunks, rag_sources_used, chromadb_retrieval_ms) = await asyncio.gather(
            _run_query_analysis(),
            _run_rag_retrieval(),
        )

        # 3. Parallel Multi-LLM Generation via OpenRouter
        log_stage("pipeline", f"Executing parallel model calls (mode={'simulation' if is_simulation else 'live'})", count=len(models))
        messages = build_candidate_messages(req.query, trimmed_history)
        t_stage = time.perf_counter()
        candidates: List[NormalizedResponse] = await self.openrouter.generate_parallel_responses(
            models=models,
            messages=messages,
            max_tokens=preferences.max_tokens or 1500,
            force_mock=force_mock
        )
        candidate_parallel_ms = round((time.perf_counter() - t_stage) * 1000.0, 2)
        candidate_per_model_ms = {c.model: c.latency_ms for c in candidates}

        # Filter out hard failures for evaluation, but keep valid responses and mock fallbacks
        valid_candidates = [c for c in candidates if c.status in ("success", "mock_fallback") and c.response_text]
        if not valid_candidates:
            raise RuntimeError("All candidate models failed to generate valid responses.")

        # 4 & 6. Run Multi-Criteria Semantic Evaluation and Conflict Analysis in parallel
        log_stage("pipeline", "Evaluating candidate outputs and analyzing conflicts in parallel")

        async def _run_evaluation():
            t0 = time.perf_counter()
            res = await self.evaluator.evaluate_candidates_parallel(
                query=req.query,
                preferences=preferences,
                candidates=valid_candidates,
                evaluator_model=evaluator_model,
                force_mock=force_mock
            )
            return res, round((time.perf_counter() - t0) * 1000.0, 2)

        async def _run_conflict_analysis():
            t0 = time.perf_counter()
            res = await self.conflict_analyzer.analyze_conflicts(
                query=req.query,
                candidates=valid_candidates,
                model=synthesis_model
            )
            return res, round((time.perf_counter() - t0) * 1000.0, 2)

        (evaluations, evaluation_ms), (conflicts, conflict_analysis_ms) = await asyncio.gather(
            _run_evaluation(),
            _run_conflict_analysis(),
        )

        # 5. Multi-Criteria Scoring & Ranking with Evidence Grounding & Resource Penalties
        log_stage("pipeline", "Ranking candidates with evidence-grounded composite scoring")
        t_stage = time.perf_counter()
        evidence_rankings = []
        if evidence_chunks:
            try:
                evidence_rankings = evidence_scorer.rank_candidates(
                    query=req.query,
                    candidates=valid_candidates,
                    evidence_chunks=evidence_chunks
                )
                if any(
                    str(ev.get("source_type", "")).lower() in {
                        "dynamic_web", "dynamic_web_cache", "web"
                    }
                    for ev in evidence_chunks
                ):
                    evidence_by_response = {
                        str(ev.get("response_id")): ev
                        for ev in evidence_rankings
                    }
                    for evaluation in evaluations:
                        evidence_evaluation = evidence_by_response.get(
                            str(evaluation.response_id)
                        )
                        if evidence_evaluation:
                            web_relevance = evidence_evaluation["breakdown"]["relevance"]
                            evaluation.relevance = web_relevance
                            if evaluation.criteria_breakdown is not None:
                                evaluation.criteria_breakdown["relevance"] = web_relevance
            except Exception as e:
                logger.warning(f"Evidence scoring warning: {e}")

        ranked_candidates: List[RankedResponse] = RankingEngine.rank_responses(
            candidates=valid_candidates,
            evaluations=evaluations,
            preferences=preferences,
            evidence_evaluations=evidence_rankings
        )
        ranking_ms = round((time.perf_counter() - t_stage) * 1000.0, 2)

        # 7. Structured Context Formation
        log_stage("pipeline", "Forming structured synthesis context")
        t_stage = time.perf_counter()
        structured_context = ContextBuilder.build_structured_context(
            query=req.query,
            ranked_candidates=ranked_candidates,
            conflicts=conflicts,
            preferences=preferences,
            evidence_chunks=evidence_chunks
        )
        history_block = format_history_summary(trimmed_history)
        if history_block:
            structured_context = f"{history_block}\n\n{structured_context}"
        prompt_construction_ms = round((time.perf_counter() - t_stage) * 1000.0, 2)

        # 8. Adaptive Synthesis via Final LLM with Inline Citations
        query_id_placeholder = int(time.time() * 1000) % 1_000_000
        t_stage = time.perf_counter()
        synthesis: SynthesisResult = await self.synthesizer.synthesize(
            query_id=query_id_placeholder,
            query=req.query,
            structured_context=structured_context,
            synthesis_model=synthesis_model,
            preferences=preferences,
            evidence_chunks=evidence_chunks,
            force_mock=force_mock,
            ranked_candidates=ranked_candidates,
            conflicts=conflicts,
            conversation_history=trimmed_history
        )
        synthesis_total_ms = round((time.perf_counter() - t_stage) * 1000.0, 2)

        # 9. Final Response Evaluation
        t_stage = time.perf_counter()
        final_eval: FinalEvaluationResult = await self.final_evaluator.evaluate_final_response(
            query=req.query,
            synthesis=synthesis,
            ranked_candidates=ranked_candidates,
            preferences=preferences,
            evaluator_model=evaluator_model,
            force_mock=force_mock
        )
        final_evaluation_ms = round((time.perf_counter() - t_stage) * 1000.0, 2)

        # Determine actual execution mode based on model execution status
        any_fallback = any(c.is_fallback or c.execution_mode == "mock_fallback" for c in candidates) or synthesis.is_fallback
        all_fallback = all(c.is_fallback or c.execution_mode in ("mock_fallback", "simulation") for c in candidates) and synthesis.is_fallback

        if is_simulation or all_fallback:
            effective_execution_mode = "simulation"
            is_mock_run = True
        elif any_fallback:
            effective_execution_mode = "partial"
            is_mock_run = False
        else:
            effective_execution_mode = "live"
            is_mock_run = False

        # Construct user-facing API status notice
        api_notice = None
        if effective_execution_mode == "simulation":
            if self.openrouter.has_api_key() and not settings.MOCK_MODE and req.execution_mode != "simulation":
                cand_err = next((c.error_message for c in candidates if c.error_message), "API key expired or invalid (HTTP 401)")
                api_notice = f"Notice: OpenRouter API key failed ({cand_err}). System safely fell back to High-Fidelity Domain Simulation Engine."
            elif not self.openrouter.has_api_key():
                api_notice = "Notice: Running in Simulation Mode (No OpenRouter API key configured in backend .env)."
        elif effective_execution_mode == "partial":
            cand_err = next((c.error_message for c in candidates if c.error_message), "Some API calls encountered limitations")
            api_notice = f"Notice: Partial Live API execution. Some candidate models fell back to simulation ({cand_err})."

        # Total Resource Aggregates
        pipeline_tokens = sum(c.total_tokens for c in candidates) + synthesis.total_tokens
        # In simulation mode, actual API expenditure is $0.00
        if effective_execution_mode == "simulation":
            pipeline_cost = 0.0
        else:
            genuine_cand_cost = sum(c.cost for c in candidates if not c.is_fallback)
            genuine_synth_cost = 0.0 if synthesis.is_fallback else synthesis.cost
            pipeline_cost = round(genuine_cand_cost + genuine_synth_cost, 6)
        total_latency_ms = int((time.perf_counter() - total_pipeline_start) * 1000)
        synth_tel = synthesis.telemetry or {}
        stage_timings = {
            "query_analysis_ms": query_analysis_ms,
            "chromadb_retrieval_ms": chromadb_retrieval_ms,
            "candidate_parallel_ms": candidate_parallel_ms,
            "candidate_per_model_ms": candidate_per_model_ms,
            "evaluation_ms": evaluation_ms,
            "ranking_ms": ranking_ms,
            "conflict_analysis_ms": conflict_analysis_ms,
            "prompt_construction_ms": round(
                prompt_construction_ms + float(synth_tel.get("payload_build_ms", 0.0)), 2
            ),
            "synthesis_api_ms": float(synth_tel.get("synthesis_api_ms", synthesis.latency_ms)),
            "synthesis_ttft_ms": synth_tel.get("ttft_ms"),
            "synthesis_post_verification_ms": float(synth_tel.get("post_verification_ms", 0.0)),
            "synthesis_total_ms": synthesis_total_ms,
            "final_evaluation_ms": final_evaluation_ms,
            "total_pipeline_ms": round((time.perf_counter() - total_pipeline_start) * 1000.0, 2),
            "synthesis_telemetry": synth_tel,
        }
        logger.info(
            "[TIMING_REPORT] trace=%s total_ms=%.2f query_analysis=%.2f rag=%.2f cand_parallel=%.2f "
            "eval=%.2f rank=%.2f conflict=%.2f prompt=%.2f synth_api=%.2f post_verify=%.2f final_eval=%.2f",
            trace_id,
            stage_timings["total_pipeline_ms"],
            query_analysis_ms,
            chromadb_retrieval_ms,
            candidate_parallel_ms,
            evaluation_ms,
            ranking_ms,
            conflict_analysis_ms,
            stage_timings["prompt_construction_ms"],
            stage_timings["synthesis_api_ms"],
            stage_timings["synthesis_post_verification_ms"],
            final_evaluation_ms,
        )

        # 10. Research Storage in Database
        if self.db:
            try:
                # Query Record
                title_preview = req.query.strip().split("\n")[0][:60]
                q_entity = QueryEntity(
                    user_id=user_id,
                    title=title_preview,
                    execution_mode=effective_execution_mode,
                    query_text=req.query,
                    query_type=analysis.query_type,
                    domain=analysis.domain,
                    difficulty=analysis.difficulty,
                    expected_style=analysis.expected_style,
                    recommended_criteria=analysis.recommended_criteria
                )
                self.db.add(q_entity)
                await self.db.flush()

                # Preference Record
                pref_entity = PreferenceEntity(
                    user_id=user_id,
                    relevance_weight=preferences.relevance_weight,
                    correctness_weight=preferences.correctness_weight,
                    completeness_weight=preferences.completeness_weight,
                    clarity_weight=preferences.clarity_weight,
                    consistency_weight=preferences.consistency_weight,
                    preference_match_weight=preferences.preference_match_weight,
                    conciseness_weight=preferences.conciseness_weight,
                    technical_depth_weight=preferences.technical_depth_weight,
                    creativity_weight=preferences.creativity_weight,
                    cost_weight=preferences.cost_weight,
                    token_weight=preferences.token_weight,
                    latency_weight=preferences.latency_weight,
                    scoring_mode=preferences.scoring_mode
                )
                self.db.add(pref_entity)

                # Model Runs and Evaluations
                eval_dict = {e.response_id: e for e in evaluations}
                for c in candidates:
                    m_entity = ModelRunEntity(
                        query_id=q_entity.id,
                        model=c.model,
                        provider=c.provider,
                        response_text=c.response_text,
                        input_tokens=c.input_tokens,
                        output_tokens=c.output_tokens,
                        total_tokens=c.total_tokens,
                        cost=c.cost,
                        latency_ms=c.latency_ms,
                        status=c.status,
                        generation_id=c.generation_id,
                        error_message=c.error_message
                    )
                    self.db.add(m_entity)
                    await self.db.flush()

                    if c.response_id in eval_dict:
                        ev = eval_dict[c.response_id]
                        ev_entity = EvaluationEntity(
                            model_run_id=m_entity.id,
                            evaluator_model=ev.evaluator_model,
                            relevance=ev.relevance,
                            correctness=ev.correctness,
                            completeness=ev.completeness,
                            clarity=ev.clarity,
                            consistency=ev.consistency,
                            preference_match=ev.preference_match,
                            conciseness=ev.conciseness,
                            technical_depth=ev.technical_depth,
                            overall_score=ev.overall_score,
                            reasoning=ev.reasoning
                        )
                        self.db.add(ev_entity)

                # Conflict Record
                conf_entity = ConflictEntity(
                    query_id=q_entity.id,
                    topic=conflicts.topic,
                    description=f"{len(conflicts.contradictions)} contradictions identified. Consensus: {conflicts.consensus_level}",
                    severity="high" if any(c.severity == "high" for c in conflicts.contradictions) else "medium",
                    supporting_responses={"count": len(valid_candidates)},
                    agreement_points=conflicts.shared_information,
                    conflict_points=[c.model_dump() for c in conflicts.contradictions]
                )
                self.db.add(conf_entity)

                # Synthesis Run Record
                synth_entity = SynthesisRunEntity(
                    query_id=q_entity.id,
                    synthesis_model=synthesis.synthesis_model,
                    context=structured_context,
                    final_response=synthesis.final_response,
                    input_tokens=synthesis.input_tokens,
                    output_tokens=synthesis.output_tokens,
                    total_tokens=synthesis.total_tokens,
                    cost=synthesis.cost,
                    latency_ms=synthesis.latency_ms,
                    status=synthesis.status
                )
                self.db.add(synth_entity)
                await self.db.flush()

                # Final Evaluation Record
                fev_entity = FinalEvaluationEntity(
                    synthesis_run_id=synth_entity.id,
                    evaluator_model=final_eval.evaluator_model,
                    relevance=final_eval.relevance,
                    correctness=final_eval.correctness,
                    completeness=final_eval.completeness,
                    clarity=final_eval.clarity,
                    consistency=final_eval.consistency,
                    preference_match=final_eval.preference_match,
                    conciseness=final_eval.conciseness,
                    technical_depth=final_eval.technical_depth,
                    overall_score=final_eval.overall_score,
                    reasoning=final_eval.reasoning,
                    best_candidate_model=final_eval.best_candidate_model,
                    best_candidate_score=final_eval.best_candidate_score,
                    improvement_pct=final_eval.improvement_pct
                )
                self.db.add(fev_entity)
                # Retrieval Logs Record (if RAG was active)
                if evidence_chunks:
                    rlog = RetrievalLogEntity(
                        query_id=q_entity.id,
                        query_text=req.query,
                        selected_sources=rag_sources_used,
                        retrieved_chunk_ids=[ev.get("chunk_id", "") for ev in evidence_chunks],
                        scores=[float(ev.get("relevance_score", 0.0)) for ev in evidence_chunks]
                    )
                    self.db.add(rlog)

                await self.db.commit()

                query_id_placeholder = q_entity.id
            except Exception as e:
                log_stage("pipeline", f"Database persistence note: {e}")
                await self.db.rollback()

        log_stage(
            "pipeline_summary",
            "Pipeline completed",
            trace_id=trace_id,
            query_id=query_id_placeholder,
            mode=effective_execution_mode,
            synthesis_status=synthesis.status,
            relevance=final_eval.relevance,
            overall_score=final_eval.overall_score,
            cost=f"${pipeline_cost:.6f}",
            tokens=pipeline_tokens,
            latency=f"{total_latency_ms}ms"
        )

        return PipelineRunResponse(
            query_id=query_id_placeholder,
            query_text=req.query,
            analysis=analysis,
            candidate_responses=candidates,
            evaluations=evaluations,
            ranking=ranked_candidates,
            conflicts=conflicts,
            structured_context=structured_context,
            synthesis=synthesis,
            final_evaluation=final_eval,
            total_pipeline_tokens=pipeline_tokens,
            total_pipeline_cost=pipeline_cost,
            total_pipeline_latency_ms=total_latency_ms,
            is_mock=is_mock_run,
            execution_mode=effective_execution_mode,
            api_notice=api_notice,
            app_version="2.1.0",
            environment=env_name,
            trace_id=trace_id,
            retrieved_evidence=evidence_chunks,
            rag_sources_used=rag_sources_used,
            stage_timings=stage_timings
        )


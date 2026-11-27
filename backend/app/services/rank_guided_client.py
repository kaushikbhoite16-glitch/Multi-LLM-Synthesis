"""
Phase 8 Integration Client: Bridges the existing Multi-LLM Ranking + ChromaDB RAG
pipeline to our deployed Rank-Guided RAG Synthesis Model endpoint using the
structured JSON payload format.
"""

import json
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.config import settings
from app.schemas.pydantic_models import ConflictAnalysisResult, RankedResponse
from app.utils.logger import logger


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


def _clip(text: str, max_chars: int) -> str:
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    cut = t[:max_chars].rsplit(" ", 1)[0]
    return (cut if cut else t[:max_chars]) + "..."


def build_rank_guided_payload(
    query: str,
    ranked_candidates: List[RankedResponse],
    evidence_chunks: Optional[List[Dict[str, Any]]] = None,
    conflicts: Optional[ConflictAnalysisResult] = None,
    conversation_history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Converts internal pipeline models into a compact, non-redundant Rank-Guided synthesis payload."""
    ranked_list = [
        {
            "model": cand.model,
            "rank": cand.rank,
            "score": round(float(cand.overall_score), 4),
            "response": _clip(cand.response_text, 350),
        }
        for cand in sorted(ranked_candidates, key=lambda c: c.rank)[:2]
    ]

    evidence_list = []
    seen_snippets = set()
    for idx, ev in enumerate((evidence_chunks or []), start=1):
        source_id = str(
            ev.get("citation_id")
            or ev.get("chunk_id")
            or ev.get("document_id")
            or f"doc_{idx:03d}"
        ).strip("[]")
        content = _clip(str(ev.get("text") or ev.get("content") or ""), 260)
        dedup_key = content[:120].lower()
        if content and dedup_key not in seen_snippets:
            seen_snippets.add(dedup_key)
            evidence_list.append({"source_id": source_id, "content": content})
        if len(evidence_list) >= 3:
            break

    conflict_list: List[str] = []
    if conflicts and conflicts.contradictions:
        for item in conflicts.contradictions[:3]:
            conflict_list.append(
                f"{item.model_a} vs {item.model_b}: {_clip(item.description, 160)}"
            )

    history_list = [
        {"role": t["role"], "content": _clip(t["content"], 140)}
        for t in (conversation_history or [])[-6:]
        if t.get("content")
    ]

    return {
        "query": query,
        "ranked_responses": ranked_list,
        "retrieved_evidence": evidence_list,
        "conflicts": conflict_list,
        "conversation_history": history_list,
    }


def _format_chat_messages(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    parts = []
    hist = payload.get("conversation_history") or []
    if hist:
        parts.append("### Prior Conversation Context")
        for turn in hist:
            role_lbl = "User" if turn.get("role") == "user" else "Assistant"
            parts.append(f"- {role_lbl}: {turn.get('content', '')}")
        parts.append("")

    parts.extend([f"### User Query\n{payload['query']}\n", "### Ranked Candidate Responses"])
    for item in payload.get("ranked_responses", []):
        parts.append(
            f"[Rank {item['rank']} | Model: {item['model']} | Score: {item['score']:.4f}]\n"
            f"{item['response']}\n"
        )
    ev = payload.get("retrieved_evidence", [])
    if ev:
        parts.append("### Retrieved Evidence")
        for item in ev:
            parts.append(f"[{item['source_id']}] {item['content']}")
    else:
        parts.append("### Retrieved Evidence\nNone provided for this example.")

    cf = payload.get("conflicts", [])
    if cf:
        parts.append("### Detected Conflicts\n" + "\n".join(f"- {c}" for c in cf))
    else:
        parts.append("### Detected Conflicts\nNone explicitly flagged.")

    parts.append(
        "\n### Task\nSynthesize one clear, accurate, non-redundant final response "
        "grounded in the ranked candidates and any available evidence."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(parts)},
    ]


def _mask_url(raw_url: str) -> str:
    """Masks userinfo or query parameters from an endpoint URL for safe logging."""
    try:
        parsed = urlsplit(raw_url)
        netloc = parsed.hostname or ""
        if parsed.port:
            netloc = f"{netloc}:{parsed.port}"
        return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))
    except Exception:
        return raw_url.split("?")[0]


class RankGuidedSynthesisClient:
    """Persistent async HTTP client for `/synthesis/stream`, `/synthesis/generate`, or HF `/v1/chat/completions`."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=settings.RANK_GUIDED_TIMEOUT_SECONDS,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._client

    async def synthesize(self, payload: Dict[str, Any], max_tokens: int = 350) -> Dict[str, Any]:
        url = settings.RANK_GUIDED_SYNTHESIS_URL.strip()
        if not url:
            raise RuntimeError("RANK_GUIDED_SYNTHESIS_URL is not configured.")

        masked_url = _mask_url(url)
        headers = {"Content-Type": "application/json"}
        if settings.RANK_GUIDED_HF_TOKEN:
            headers["Authorization"] = f"Bearer {settings.RANK_GUIDED_HF_TOKEN.strip()}"

        is_chat_endpoint = url.endswith("/chat/completions")
        body = (
            {
                "model": settings.RANK_GUIDED_SYNTHESIS_MODEL,
                "messages": _format_chat_messages(payload),
                "max_tokens": max_tokens,
                "temperature": 0.2,
            }
            if is_chat_endpoint
            else {**payload, "max_tokens": max_tokens}
        )

        client = self._get_client()
        retry_count = 0
        http_status: Optional[int] = None
        error_details: Optional[str] = None
        ttft_ms: Optional[float] = None
        t0 = time.perf_counter()

        # Prefer SSE streaming on /synthesis/generate -> /synthesis/stream to capture TTFT
        if not is_chat_endpoint and url.endswith("/synthesis/generate"):
            stream_url = url[:-len("/synthesis/generate")] + "/synthesis/stream"
            try:
                async with client.stream("POST", stream_url, headers=headers, json=body) as resp:
                    http_status = resp.status_code
                    if resp.status_code == 200:
                        final_event: Optional[Dict[str, Any]] = None
                        chunks: List[str] = []
                        async for line in resp.aiter_lines():
                            if not line or not line.startswith("data: "):
                                continue
                            event = json.loads(line[6:])
                            if "error" in event:
                                raise RuntimeError(event["error"])
                            if event.get("delta"):
                                if ttft_ms is None:
                                    ttft_ms = float(
                                        event.get("ttft_ms")
                                        or round((time.perf_counter() - t0) * 1000.0, 2)
                                    )
                                chunks.append(event["delta"])
                            if event.get("done"):
                                final_event = event
                        http_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                        text = (
                            (final_event or {}).get("text") or "".join(chunks)
                        ).strip()
                        if not text:
                            raise RuntimeError("Rank-Guided streaming endpoint returned empty text.")
                        usage = (final_event or {}).get("usage", {}) or {}
                        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
                        completion_tokens = int(usage.get("completion_tokens", 0) or 0)
                        model_latency_ms = float((final_event or {}).get("latency_ms", http_ms) or http_ms)
                        model_used = (final_event or {}).get("model", settings.RANK_GUIDED_SYNTHESIS_MODEL)
                        tokens_per_sec = round(
                            completion_tokens / max(0.001, model_latency_ms / 1000.0), 2
                        ) if completion_tokens > 0 else 0.0
                        telemetry = {
                            "endpoint": _mask_url(stream_url),
                            "http_status": http_status,
                            "http_connect_response_ms": http_ms,
                            "model_latency_ms": model_latency_ms,
                            "ttft_ms": ttft_ms,
                            "prompt_tokens": prompt_tokens,
                            "completion_tokens": completion_tokens,
                            "max_new_tokens": max_tokens,
                            "tokens_per_sec": tokens_per_sec,
                            "retry_count": retry_count,
                            "error_details": None,
                        }
                        logger.info(
                            "[HF_SYNTHESIS_TELEMETRY] endpoint=%s status=%s http_ms=%.2f model_ms=%.2f "
                            "ttft_ms=%s prompt_tokens=%d completion_tokens=%d max_new_tokens=%d tok_per_sec=%.2f retries=%d",
                            _mask_url(stream_url),
                            http_status,
                            http_ms,
                            model_latency_ms,
                            ttft_ms,
                            prompt_tokens,
                            completion_tokens,
                            max_tokens,
                            tokens_per_sec,
                            retry_count,
                        )
                        return {
                            "text": text,
                            "model": model_used,
                            "latency_ms": int(http_ms),
                            "usage": usage,
                            "telemetry": telemetry,
                        }
            except Exception as stream_exc:
                if http_status not in (404, 405):
                    http_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    logger.error(
                        "[HF_SYNTHESIS_TELEMETRY] endpoint=%s status=%s http_ms=%.2f max_new_tokens=%d retries=%d error=%s",
                        _mask_url(stream_url),
                        http_status,
                        http_ms,
                        max_tokens,
                        retry_count,
                        f"{type(stream_exc).__name__}: {stream_exc}",
                    )
                    raise

        try:
            resp = await client.post(url, headers=headers, json=body)
            http_status = resp.status_code
        except Exception as exc:
            http_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            error_details = f"{type(exc).__name__}: {exc}"
            logger.error(
                "[HF_SYNTHESIS_TELEMETRY] endpoint=%s status=%s http_ms=%.2f max_new_tokens=%d retries=%d error=%s",
                masked_url,
                http_status,
                http_ms,
                max_tokens,
                retry_count,
                error_details,
            )
            raise

        http_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latency_ms = int(http_ms)

        if resp.status_code >= 400:
            error_details = resp.text[:250]
            logger.error(
                "[HF_SYNTHESIS_TELEMETRY] endpoint=%s status=%d http_ms=%.2f max_new_tokens=%d retries=%d error=%s",
                masked_url,
                resp.status_code,
                http_ms,
                max_tokens,
                retry_count,
                error_details,
            )
            raise RuntimeError(f"Rank-Guided synthesis endpoint HTTP {resp.status_code}: {error_details}")

        data = resp.json()
        if "synthesized_answer" in data:
            text = str(data["synthesized_answer"]).strip()
            model_used = data.get("model_used", settings.RANK_GUIDED_SYNTHESIS_MODEL)
        elif "choices" in data and data["choices"]:
            text = str(data["choices"][0].get("message", {}).get("content", "")).strip()
            model_used = data.get("model", settings.RANK_GUIDED_SYNTHESIS_MODEL)
        else:
            raise RuntimeError(f"Unexpected Rank-Guided response schema: {list(data.keys())}")

        if not text:
            raise RuntimeError("Rank-Guided synthesis endpoint returned empty text.")

        usage = data.get("usage", {}) or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(usage.get("completion_tokens", 0) or 0)
        model_latency_ms = float(data.get("latency_ms", http_ms) or http_ms)
        tokens_per_sec = round(
            completion_tokens / max(0.001, model_latency_ms / 1000.0), 2
        ) if completion_tokens > 0 else 0.0

        telemetry = {
            "endpoint": masked_url,
            "http_status": http_status,
            "http_connect_response_ms": http_ms,
            "model_latency_ms": model_latency_ms,
            "ttft_ms": None,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "max_new_tokens": max_tokens,
            "tokens_per_sec": tokens_per_sec,
            "retry_count": retry_count,
            "error_details": error_details,
        }
        logger.info(
            "[HF_SYNTHESIS_TELEMETRY] endpoint=%s status=%s http_ms=%.2f model_ms=%.2f "
            "prompt_tokens=%d completion_tokens=%d max_new_tokens=%d tok_per_sec=%.2f retries=%d",
            masked_url,
            http_status,
            http_ms,
            model_latency_ms,
            prompt_tokens,
            completion_tokens,
            max_tokens,
            tokens_per_sec,
            retry_count,
        )
        return {
            "text": text,
            "model": model_used,
            "latency_ms": latency_ms,
            "usage": usage,
            "telemetry": telemetry,
        }


rank_guided_client = RankGuidedSynthesisClient()

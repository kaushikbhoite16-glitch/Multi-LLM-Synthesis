"""
Phase 7: Async Hugging Face Inference Client.
Supports:
  1. Custom Hugging Face Space / Dedicated Inference Endpoint (OpenAI-compatible
     `/v1/chat/completions` or `/generate` endpoint) serving our fine-tuned adapter
     `kaushik39/qwen2.5-1.5b-rank-guided-synthesis`.
  2. Hugging Face Router (`https://router.huggingface.co/v1/chat/completions`) for
     serverless development/testing with `HF_TOKEN`.

Never logs API tokens or secret headers.
"""

import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv


logger = logging.getLogger("rank_guided_synthesis.model_client")


class HFModelClientError(RuntimeError):
    """Raised when the Hugging Face inference request fails."""


class HuggingFaceModelClient:
    """Async provider-specific client for Hugging Face Inference & Spaces."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        endpoint_url: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> None:
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
        load_dotenv()
        self.api_key = (api_key or os.getenv("HF_TOKEN") or os.getenv("SYNTHESIS_API_KEY") or "").strip()
        self.endpoint_url = (
            endpoint_url
            or os.getenv("HF_ENDPOINT_URL")
            or os.getenv("SYNTHESIS_API_BASE_URL")
            or "https://router.huggingface.co/v1/chat/completions"
        ).strip()
        self.model_name = (
            model_name
            or os.getenv("SYNTHESIS_MODEL_NAME")
            or "Qwen/Qwen2.5-72B-Instruct"
        ).strip()
        self.timeout_seconds = float(
            timeout_seconds or os.getenv("SYNTHESIS_TIMEOUT_SECONDS") or 45.0
        )
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=self.timeout_seconds,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._client

    def _build_headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def generate_chat(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 512,
        temperature: float = 0.2,
    ) -> Dict[str, Any]:
        """
        Sends an async chat-completion request to the configured Hugging Face endpoint.
        Returns normalized dict: {text, model, endpoint, latency_ms, usage}.
        """
        if not self.api_key:
            raise HFModelClientError(
                "HF_TOKEN / SYNTHESIS_API_KEY is missing. Configure it in .env or environment variables."
            )

        url = self.endpoint_url
        if not url.endswith("/chat/completions") and not url.endswith("/generate"):
            url = url.rstrip("/") + "/chat/completions"

        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        logger.info("Sending synthesis request to Hugging Face endpoint=%s model=%s", url, self.model_name)
        t0 = time.perf_counter()

        try:
            client = self._get_client()
            resp = await client.post(url, headers=self._build_headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise HFModelClientError(f"Hugging Face inference timed out after {self.timeout_seconds}s") from exc
        except httpx.HTTPError as exc:
            raise HFModelClientError(f"HTTP error calling Hugging Face inference: {exc}") from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if resp.status_code >= 400:
            safe_detail = resp.text[:300]
            logger.error("HF inference failed status=%s detail=%s", resp.status_code, safe_detail)
            raise HFModelClientError(f"Hugging Face API returned HTTP {resp.status_code}: {safe_detail}")

        data = resp.json()
        # Handle OpenAI-compatible chat/completions response (HF Router / TGI / vLLM / our Space)
        if "choices" in data and data["choices"]:
            text = (data["choices"][0].get("message", {}).get("content") or "").strip()
        elif "generated_text" in data:
            text = str(data["generated_text"]).strip()
        else:
            raise HFModelClientError(f"Unexpected response schema from Hugging Face endpoint: {list(data.keys())}")

        return {
            "text": text,
            "model": data.get("model", self.model_name),
            "endpoint": url,
            "latency_ms": latency_ms,
            "usage": data.get("usage", {}),
        }

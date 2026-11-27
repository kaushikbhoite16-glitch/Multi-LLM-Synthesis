"""
Local PEFT Inference Runner for Rank-Guided RAG Synthesis.
Loads `Qwen/Qwen2.5-1.5B-Instruct` + your trained LoRA adapter
(`kaushik39/qwen2.5-1.5b-rank-guided-synthesis`) from Hugging Face Hub
(or local `model/adapter/`) and runs inference on CPU or CUDA.
"""

import asyncio
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from dotenv import load_dotenv


logger = logging.getLogger("rank_guided_synthesis.local_inference")
BASE_DIR = Path(__file__).resolve().parent.parent


class LocalPeftSynthesizer:
    """Lazy-loading local PEFT inference engine for Qwen2.5-1.5B + LoRA adapter."""

    def __init__(
        self,
        base_model_name: Optional[str] = None,
        adapter_repo_or_path: Optional[str] = None,
        hf_token: Optional[str] = None,
    ) -> None:
        load_dotenv(BASE_DIR / ".env")
        self.base_model_name = (
            base_model_name
            or os.getenv("BASE_MODEL_NAME")
            or "Qwen/Qwen2.5-1.5B-Instruct"
        ).strip()
        env_synth_model = (os.getenv("SYNTHESIS_MODEL_NAME") or "").strip()
        if env_synth_model == self.base_model_name:
            env_synth_model = ""
        self.adapter_repo_or_path = (
            adapter_repo_or_path
            or os.getenv("HF_MODEL_REPO")
            or env_synth_model
            or "kaushik39/qwen2.5-1.5b-rank-guided-synthesis"
        ).strip()
        if "/" not in self.adapter_repo_or_path and not Path(self.adapter_repo_or_path).exists():
            username = (os.getenv("HF_USERNAME") or "kaushik39").strip()
            self.adapter_repo_or_path = f"{username}/{self.adapter_repo_or_path}"
        self.hf_token = (hf_token or os.getenv("HF_TOKEN") or "").strip() or None

        self._model = None
        self._tokenizer = None
        self._device = "cpu"
        self._lock = asyncio.Lock()

    def _load_sync(self) -> None:
        if self._model is not None and self._tokenizer is not None:
            return

        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        logger.info(
            "Loading local PEFT synthesis model base=%s adapter=%s ...",
            self.base_model_name,
            self.adapter_repo_or_path,
        )

        # Use CUDA only if >= 4.5 GB free VRAM is available; otherwise CPU (safe for 4GB WDDM GPUs)
        use_cuda = False
        if torch.cuda.is_available():
            free_bytes, _ = torch.cuda.mem_get_info(0)
            if free_bytes >= 4.5 * (1024 ** 3):
                use_cuda = True

        self._device = "cuda" if use_cuda else "cpu"
        dtype = torch.float16 if use_cuda else torch.bfloat16

        tokenizer = AutoTokenizer.from_pretrained(
            self.adapter_repo_or_path,
            token=self.hf_token,
        )
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token

        base_model = AutoModelForCausalLM.from_pretrained(
            self.base_model_name,
            torch_dtype=dtype,
            device_map="auto" if use_cuda else None,
            low_cpu_mem_usage=True,
            token=self.hf_token,
        )
        model = PeftModel.from_pretrained(
            base_model,
            self.adapter_repo_or_path,
            token=self.hf_token,
        )
        # Merge LoRA weights into base model once at load time to eliminate per-token LoRA overhead
        model = model.merge_and_unload()
        if not use_cuda:
            model = model.to("cpu")
            torch.set_num_threads(min(8, os.cpu_count() or 4))
        model.eval()

        self._tokenizer = tokenizer
        self._model = model
        logger.info("Local PEFT model loaded on device=%s", self._device)

    def _generate_sync(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> Dict[str, Any]:
        import torch

        self._load_sync()
        assert self._tokenizer is not None and self._model is not None

        prompt = self._tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )
        inputs = self._tokenizer(
            prompt,
            return_tensors="pt",
            truncation=True,
            max_length=768,
        ).to(self._device)

        logger.info("Generating local PEFT synthesis prompt_tokens=%d max_new_tokens=%d ...", int(inputs["input_ids"].shape[1]), max_tokens)
        do_sample = temperature > 0.0
        t0 = time.perf_counter()
        with torch.no_grad():
            outputs = self._model.generate(
                **inputs,
                max_new_tokens=max_tokens,
                do_sample=do_sample,
                temperature=temperature if do_sample else None,
                use_cache=True,
                pad_token_id=self._tokenizer.pad_token_id,
            )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        prompt_len = int(inputs["input_ids"].shape[1])
        total_len = int(outputs.shape[1])
        text = self._tokenizer.decode(
            outputs[0][prompt_len:],
            skip_special_tokens=True,
        ).strip()

        return {
            "text": text,
            "model": self.adapter_repo_or_path,
            "endpoint": f"local_peft://{self._device}",
            "latency_ms": latency_ms,
            "usage": {
                "prompt_tokens": prompt_len,
                "completion_tokens": max(0, total_len - prompt_len),
                "total_tokens": total_len,
            },
        }

    async def generate_chat(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> Dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._generate_sync,
                messages,
                max_tokens,
                temperature,
            )

    async def generate_chat_stream(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Streams generated token chunks using TextIteratorStreamer and reports TTFT."""
        import torch
        from transformers import TextIteratorStreamer

        async with self._lock:
            await asyncio.to_thread(self._load_sync)
            assert self._tokenizer is not None and self._model is not None

            prompt = self._tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
            )
            inputs = self._tokenizer(
                prompt,
                return_tensors="pt",
                truncation=True,
                max_length=768,
            ).to(self._device)
            prompt_len = int(inputs["input_ids"].shape[1])

            streamer = TextIteratorStreamer(
                self._tokenizer,
                skip_prompt=True,
                skip_special_tokens=True,
            )
            do_sample = temperature > 0.0
            gen_kwargs: Dict[str, Any] = {
                **inputs,
                "max_new_tokens": max_tokens,
                "do_sample": do_sample,
                "use_cache": True,
                "pad_token_id": self._tokenizer.pad_token_id,
                "streamer": streamer,
            }
            if do_sample:
                gen_kwargs["temperature"] = temperature

            t0 = time.perf_counter()

            def _run_gen() -> None:
                with torch.no_grad():
                    self._model.generate(**gen_kwargs)

            worker = threading.Thread(target=_run_gen, daemon=True)
            worker.start()

            loop = asyncio.get_running_loop()
            ttft_ms: Optional[float] = None
            chunks: List[str] = []

            def _next_chunk() -> Optional[str]:
                try:
                    return next(streamer)
                except StopIteration:
                    return None

            while True:
                piece = await loop.run_in_executor(None, _next_chunk)
                if piece is None:
                    break
                if piece:
                    if ttft_ms is None:
                        ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    chunks.append(piece)
                    yield {"delta": piece, "ttft_ms": ttft_ms}

            await asyncio.to_thread(worker.join)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            full_text = "".join(chunks).strip()
            completion_tokens = len(
                self._tokenizer.encode(full_text, add_special_tokens=False)
            ) if full_text else 0
            yield {
                "done": True,
                "text": full_text,
                "model": self.adapter_repo_or_path,
                "endpoint": f"local_peft://{self._device}",
                "latency_ms": latency_ms,
                "ttft_ms": ttft_ms,
                "usage": {
                    "prompt_tokens": prompt_len,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_len + completion_tokens,
                },
            }

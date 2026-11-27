"""
Hugging Face Space Server (Free CPU 16GB RAM or ZeroGPU / GPU).
Loads Qwen/Qwen2.5-1.5B-Instruct + private LoRA adapter
`kaushik39/qwen2.5-1.5b-rank-guided-synthesis` and exposes an
OpenAI-compatible `/v1/chat/completions` endpoint on port 7860.
"""

import os
import time
from typing import Any, Dict, List

import torch
from fastapi import FastAPI, HTTPException
from peft import PeftModel
from pydantic import BaseModel
from transformers import AutoModelForCausalLM, AutoTokenizer


BASE_MODEL = os.getenv("BASE_MODEL_NAME", "Qwen/Qwen2.5-1.5B-Instruct")
ADAPTER_REPO = os.getenv("HF_MODEL_REPO", "kaushik39/qwen2.5-1.5b-rank-guided-synthesis")
HF_TOKEN = os.getenv("HF_TOKEN", "")

app = FastAPI(title="Rank-Guided RAG Synthesis HF Space")

device = "cuda" if torch.cuda.is_available() else "cpu"
dtype = torch.float16 if device == "cuda" else torch.float32

tokenizer = AutoTokenizer.from_pretrained(ADAPTER_REPO, token=HF_TOKEN or None)
if tokenizer.pad_token is None:
    tokenizer.pad_token = tokenizer.eos_token

base_model = AutoModelForCausalLM.from_pretrained(
    BASE_MODEL,
    torch_dtype=dtype,
    device_map="auto" if device == "cuda" else None,
    token=HF_TOKEN or None,
)
model = PeftModel.from_pretrained(base_model, ADAPTER_REPO, token=HF_TOKEN or None)
model.eval()


class ChatRequest(BaseModel):
    model: str = ADAPTER_REPO
    messages: List[Dict[str, str]]
    max_tokens: int = 256
    temperature: float = 0.2


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "healthy", "base_model": BASE_MODEL, "adapter": ADAPTER_REPO, "device": device}


@app.post("/v1/chat/completions")
def chat_completions(req: ChatRequest) -> Dict[str, Any]:
    if not req.messages:
        raise HTTPException(status_code=400, detail="messages cannot be empty")
    t0 = time.perf_counter()
    prompt = tokenizer.apply_chat_template(req.messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=1024).to(model.device)
    do_sample = req.temperature > 0.0
    with torch.no_grad():
        out = model.generate(
            **inputs,
            max_new_tokens=req.max_tokens,
            do_sample=do_sample,
            temperature=req.temperature if do_sample else None,
            pad_token_id=tokenizer.pad_token_id,
        )
    text = tokenizer.decode(out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True).strip()
    return {
        "model": ADAPTER_REPO,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": int(inputs["input_ids"].shape[1]),
            "completion_tokens": int(out.shape[1] - inputs["input_ids"].shape[1]),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        },
    }

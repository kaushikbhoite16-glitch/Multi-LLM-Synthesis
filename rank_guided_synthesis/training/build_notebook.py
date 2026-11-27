"""
Generates and AST-validates `training/train_model.ipynb` for Kaggle GPU QLoRA
Supervised Fine-Tuning of `Qwen/Qwen2.5-1.5B-Instruct`.
"""

import ast
import json
from pathlib import Path
from typing import Any, Dict, List


def build_notebook() -> Dict[str, Any]:
    cells: List[Dict[str, Any]] = []

    def md(text: str) -> None:
        lines = [line + "\n" for line in text.strip("\n").split("\n")]
        if lines:
            lines[-1] = lines[-1].rstrip("\n")
        cells.append({"cell_type": "markdown", "metadata": {}, "source": lines})

    def code(text: str) -> None:
        src = text.strip("\n")
        py_lines = [line for line in src.split("\n") if not line.lstrip().startswith(("!", "%"))]
        ast.parse("\n".join(py_lines))
        lines = [line + "\n" for line in src.split("\n")]
        if lines:
            lines[-1] = lines[-1].rstrip("\n")
        cells.append(
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": lines,
            }
        )

    md(
        """# Rank-Guided RAG Synthesis Model — Kaggle QLoRA Fine-Tuning

Fine-tunes **`Qwen/Qwen2.5-1.5B-Instruct`** using **4-bit NF4 QLoRA** (`PEFT` + `TRL SFTTrainer`) on our processed dataset from Hugging Face Hub (`kaushik39/rank-guided-rag-synthesis-dataset`).

### Before Running on Kaggle
1. **Accelerator:** Select **GPU T4 x2** or **GPU P100** (16 GB VRAM).
2. **Internet:** Toggle **Internet On** in Notebook Settings.
3. **Kaggle Secret:** Add a secret named `HF_TOKEN` with your Hugging Face **Write** token (`Add-ons -> Secrets`)."""
    )

    code(
        """# Step 1: Install compatible QLoRA dependencies for Kaggle Linux GPU
!pip install -q -U "transformers>=4.46.0,<4.49.0" "peft>=0.13.0,<0.15.0" "trl>=0.12.0,<0.15.0" "bitsandbytes>=0.44.0" "accelerate>=1.0.0,<1.4.0" "datasets>=3.0.0" "huggingface_hub>=0.26.0" matplotlib"""
    )

    code(
        """# Step 2: Single-Cell Training & QLoRA Configuration
# Adjust any hyperparameter here before running the notebook.

HF_DATASET_REPO = "kaushik39/rank-guided-rag-synthesis-dataset"
HF_MODEL_REPO = "kaushik39/qwen2.5-1.5b-rank-guided-synthesis"
BASE_MODEL_NAME = "Qwen/Qwen2.5-1.5B-Instruct"

# Set to an integer (e.g., 2000) for fast initial experiments, or None for all 10,000 rows
MAX_TRAIN_SAMPLES = 2000
MAX_VAL_SAMPLES = 300

# Toggle True if you encounter GPU OutOfMemoryError on Kaggle
USE_LOW_VRAM_FALLBACK = False

# Conservative initial QLoRA configuration
LORA_R = 4 if USE_LOW_VRAM_FALLBACK else 8
LORA_ALPHA = 8 if USE_LOW_VRAM_FALLBACK else 16
LORA_DROPOUT = 0.05
TARGET_MODULES = (
    ["q_proj", "k_proj", "v_proj", "o_proj"]
    if USE_LOW_VRAM_FALLBACK
    else ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
)

MAX_SEQ_LENGTH = 768 if USE_LOW_VRAM_FALLBACK else 1024
BATCH_SIZE = 1
GRAD_ACCUM_STEPS = 16 if USE_LOW_VRAM_FALLBACK else 8
NUM_EPOCHS = 2
LEARNING_RATE = 1e-4

OUTPUT_DIR = "/kaggle/working/checkpoints"
ADAPTER_OUTPUT_DIR = "/kaggle/working/adapter_output"
RESUME_FROM_CHECKPOINT = "auto"  # "auto", None, or explicit checkpoint path

PUSH_TO_HUB = True
PRIVATE_REPO = True

print(f"Config loaded | Model: {BASE_MODEL_NAME} | SeqLen: {MAX_SEQ_LENGTH} | LoRA r={LORA_R}, alpha={LORA_ALPHA}")"""
    )

    code(
        """# Step 3: Verify GPU Availability & VRAM
import torch

if not torch.cuda.is_available():
    raise RuntimeError("No CUDA GPU detected! Enable GPU T4 or P100 in Kaggle Notebook Settings.")

gpu_name = torch.cuda.get_device_name(0)
vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
print(f"GPU Detected: {gpu_name} | Total VRAM: {vram_gb:.2f} GB | CUDA: {torch.version.cuda}")"""
    )

    code(
        """# Step 4: Authenticate Securely with Hugging Face via Kaggle Secrets
import os
from huggingface_hub import login

hf_token = None
try:
    from kaggle_secrets import UserSecretsClient
    hf_token = UserSecretsClient().get_secret("HF_TOKEN")
except Exception:
    hf_token = os.environ.get("HF_TOKEN")

if not hf_token:
    raise RuntimeError("HF_TOKEN not found. Add HF_TOKEN in Kaggle Add-ons -> Secrets.")

login(token=hf_token)
print("Authenticated with Hugging Face Hub successfully.")"""
    )

    code(
        """# Step 5: Download Processed Dataset Splits from Hugging Face Hub
from datasets import load_dataset
from huggingface_hub import hf_hub_download

train_path = hf_hub_download(repo_id=HF_DATASET_REPO, filename="train.jsonl", repo_type="dataset", token=hf_token)
val_path = hf_hub_download(repo_id=HF_DATASET_REPO, filename="validation.jsonl", repo_type="dataset", token=hf_token)

raw_ds = load_dataset("json", data_files={"train": train_path, "validation": val_path})
train_ds = raw_ds["train"]
val_ds = raw_ds["validation"]

if MAX_TRAIN_SAMPLES is not None and MAX_TRAIN_SAMPLES < len(train_ds):
    train_ds = train_ds.select(range(MAX_TRAIN_SAMPLES))
if MAX_VAL_SAMPLES is not None and MAX_VAL_SAMPLES < len(val_ds):
    val_ds = val_ds.select(range(MAX_VAL_SAMPLES))

print(f"Loaded dataset splits -> Train: {len(train_ds)} rows | Validation: {len(val_ds)} rows")"""
    )

    code(
        """# Step 6: Load Tokenizer & Format Examples with Qwen2.5 Chat Template
from transformers import AutoTokenizer

tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_NAME, token=hf_token, trust_remote_code=False)
if tokenizer.pad_token is None:
    tokenizer.pad_token = tokenizer.eos_token
tokenizer.padding_side = "right"

def format_chat_example(example):
    text = tokenizer.apply_chat_template(
        example["messages"],
        tokenize=False,
        add_generation_prompt=False,
    )
    return {"text": text}

train_formatted = train_ds.map(format_chat_example, remove_columns=train_ds.column_names)
val_formatted = val_ds.map(format_chat_example, remove_columns=val_ds.column_names)

sample_tokens = len(tokenizer(train_formatted[0]["text"])["input_ids"])
print(f"Formatted sample 0 token count: {sample_tokens} (max_seq_length={MAX_SEQ_LENGTH})")
print("--- Formatted Prompt Preview (first 400 chars) ---")
print(train_formatted[0]["text"][:400])"""
    )

    code(
        """# Step 7: Load Base Model with 4-Bit NF4 Quantization & Configure LoRA
from transformers import AutoModelForCausalLM, BitsAndBytesConfig
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training

bnb_config = BitsAndBytesConfig(
    load_in_4bit=True,
    bnb_4bit_quant_type="nf4",
    bnb_4bit_use_double_quant=True,
    bnb_4bit_compute_dtype=torch.float16,
)

model = AutoModelForCausalLM.from_pretrained(
    BASE_MODEL_NAME,
    quantization_config=bnb_config,
    device_map="auto",
    token=hf_token,
    trust_remote_code=False,
)
model.config.use_cache = False

model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)

lora_config = LoraConfig(
    r=LORA_R,
    lora_alpha=LORA_ALPHA,
    lora_dropout=LORA_DROPOUT,
    bias="none",
    task_type="CAUSAL_LM",
    target_modules=TARGET_MODULES,
)

model = get_peft_model(model, lora_config)
model.print_trainable_parameters()"""
    )

    code(
        """# Step 8: Configure SFTTrainer & Run QLoRA Fine-Tuning (with Resume & OOM Guard)
import glob
import gc
from trl import SFTConfig, SFTTrainer

os.makedirs(OUTPUT_DIR, exist_ok=True)

sft_config = SFTConfig(
    output_dir=OUTPUT_DIR,
    dataset_text_field="text",
    max_seq_length=MAX_SEQ_LENGTH,
    per_device_train_batch_size=BATCH_SIZE,
    per_device_eval_batch_size=BATCH_SIZE,
    gradient_accumulation_steps=GRAD_ACCUM_STEPS,
    num_train_epochs=NUM_EPOCHS,
    learning_rate=LEARNING_RATE,
    lr_scheduler_type="cosine",
    warmup_ratio=0.05,
    weight_decay=0.01,
    max_grad_norm=0.3,
    fp16=True,
    bf16=False,
    optim="paged_adamw_8bit",
    gradient_checkpointing=True,
    gradient_checkpointing_kwargs={"use_reentrant": False},
    logging_steps=10,
    eval_strategy="steps",
    eval_steps=50,
    save_strategy="steps",
    save_steps=50,
    save_total_limit=2,
    report_to="none",
    seed=42,
)

trainer = SFTTrainer(
    model=model,
    args=sft_config,
    train_dataset=train_formatted,
    eval_dataset=val_formatted,
    processing_class=tokenizer,
)

resume_ckpt = None
if RESUME_FROM_CHECKPOINT == "auto":
    ckpts = sorted(glob.glob(os.path.join(OUTPUT_DIR, "checkpoint-*")), key=os.path.getmtime)
    if ckpts:
        resume_ckpt = ckpts[-1]
        print(f"Resuming from latest checkpoint: {resume_ckpt}")
elif isinstance(RESUME_FROM_CHECKPOINT, str) and os.path.exists(RESUME_FROM_CHECKPOINT):
    resume_ckpt = RESUME_FROM_CHECKPOINT

try:
    train_result = trainer.train(resume_from_checkpoint=resume_ckpt)
    print("Training completed:", train_result.metrics)
except torch.cuda.OutOfMemoryError as oom_err:
    torch.cuda.empty_cache()
    gc.collect()
    raise RuntimeError(
        "CUDA OutOfMemoryError encountered! Set USE_LOW_VRAM_FALLBACK = True in Step 2, "
        "restart the kernel, and re-run (reduces MAX_SEQ_LENGTH to 768 and LORA_R to 4)."
    ) from oom_err"""
    )

    code(
        """# Step 9: Track Loss History, Plot Curve, and Save Final Adapter & Tokenizer
import json
import shutil
import matplotlib.pyplot as plt

os.makedirs(ADAPTER_OUTPUT_DIR, exist_ok=True)
trainer.model.save_pretrained(ADAPTER_OUTPUT_DIR)
tokenizer.save_pretrained(ADAPTER_OUTPUT_DIR)

log_history = trainer.state.log_history
with open(os.path.join(ADAPTER_OUTPUT_DIR, "loss_history.json"), "w") as f:
    json.dump(log_history, f, indent=2)

train_steps = [x["step"] for x in log_history if "loss" in x]
train_losses = [x["loss"] for x in log_history if "loss" in x]
eval_steps = [x["step"] for x in log_history if "eval_loss" in x]
eval_losses = [x["eval_loss"] for x in log_history if "eval_loss" in x]

plt.figure(figsize=(8, 4))
if train_steps:
    plt.plot(train_steps, train_losses, label="Training Loss")
if eval_steps:
    plt.plot(eval_steps, eval_losses, label="Validation Loss", marker="o")
plt.xlabel("Step")
plt.ylabel("Loss")
plt.title("QLoRA SFT Training & Validation Loss")
plt.legend()
plt.grid(True, alpha=0.3)
plt.tight_layout()
plt.savefig(os.path.join(ADAPTER_OUTPUT_DIR, "loss_curve.png"), dpi=150)
plt.show()

zip_path = shutil.make_archive("/kaggle/working/rank_guided_adapter", "zip", ADAPTER_OUTPUT_DIR)
print(f"Saved adapter & tokenizer to: {ADAPTER_OUTPUT_DIR}")
print(f"Downloadable archive created: {zip_path}")"""
    )

    code(
        """# Step 10: Quick Inference Sanity Check on Fine-Tuned Adapter
model.config.use_cache = True
model.eval()

sample_messages = val_ds[0]["messages"][:2]  # system + user prompt only
prompt_text = tokenizer.apply_chat_template(sample_messages, tokenize=False, add_generation_prompt=True)
inputs = tokenizer(prompt_text, return_tensors="pt").to(model.device)

with torch.no_grad():
    outputs = model.generate(
        **inputs,
        max_new_tokens=200,
        do_sample=False,
        pad_token_id=tokenizer.pad_token_id,
    )

generated = tokenizer.decode(outputs[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
print("=== Query ===")
print(val_ds[0]["query"])
print("\\n=== Fine-Tuned Model Synthesis ===")
print(generated)
print("\\n=== Reference Target Answer ===")
print(val_ds[0]["target_answer"])"""
    )

    code(
        """# Step 11: Upload Trained LoRA Adapter & Artifacts to Private Hugging Face Model Hub
from huggingface_hub import HfApi

if PUSH_TO_HUB:
    api = HfApi(token=hf_token)
    api.create_repo(
        repo_id=HF_MODEL_REPO,
        repo_type="model",
        private=PRIVATE_REPO,
        exist_ok=True,
    )
    api.upload_folder(
        folder_path=ADAPTER_OUTPUT_DIR,
        repo_id=HF_MODEL_REPO,
        repo_type="model",
        commit_message="Upload QLoRA adapter and training metrics for Qwen2.5-1.5B Rank-Guided Synthesis",
    )
    print(f"Uploaded adapter to private Model Hub repo: https://huggingface.co/{HF_MODEL_REPO}")
else:
    print("PUSH_TO_HUB is False. Download /kaggle/working/rank_guided_adapter.zip manually.")"""
    )

    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.10.12"},
        },
        "cells": cells,
    }


def main() -> None:
    nb = build_notebook()
    out_path = Path(__file__).resolve().parent / "train_model.ipynb"
    out_path.write_text(json.dumps(nb, indent=2), encoding="utf-8")
    print(f"Successfully generated and AST-validated {len(nb['cells'])} cells -> {out_path}")


if __name__ == "__main__":
    main()

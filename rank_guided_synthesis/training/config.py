"""
Centralized configuration for QLoRA Supervised Fine-Tuning (SFT)
of the Rank-Guided RAG Synthesis Model.
"""

from dataclasses import dataclass, field
from typing import List


@dataclass
class QuantizationConfigSettings:
    """4-bit NF4 QLoRA quantization settings."""
    load_in_4bit: bool = True
    bnb_4bit_quant_type: str = "nf4"
    bnb_4bit_use_double_quant: bool = True
    bnb_4bit_compute_dtype: str = "float16"


@dataclass
class LoraConfigSettings:
    """LoRA adapter hyperparameters."""
    r: int = 8
    lora_alpha: int = 16
    lora_dropout: float = 0.05
    bias: str = "none"
    task_type: str = "CAUSAL_LM"
    target_modules: List[str] = field(
        default_factory=lambda: [
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ]
    )


@dataclass
class TrainingConfig:
    """Primary SFT training configuration for Kaggle free T4/P100 GPUs."""
    base_model_name: str = "Qwen/Qwen2.5-1.5B-Instruct"
    fallback_model_name: str = "Qwen/Qwen2.5-0.5B-Instruct"
    output_dir: str = "./outputs/qwen2.5-1.5b-rank-synthesis"
    adapter_save_dir: str = "./model/adapter"

    # Dataset paths
    train_file: str = "./data/train.jsonl"
    validation_file: str = "./data/validation.jsonl"
    test_file: str = "./data/test.jsonl"

    # Training hyperparameters
    max_seq_length: int = 1024
    per_device_train_batch_size: int = 1
    per_device_eval_batch_size: int = 1
    gradient_accumulation_steps: int = 8
    num_train_epochs: int = 2
    learning_rate: float = 1e-4
    lr_scheduler_type: str = "cosine"
    warmup_ratio: float = 0.05
    weight_decay: float = 0.01
    max_grad_norm: float = 0.3

    # Memory & precision
    fp16: bool = True
    bf16: bool = False
    gradient_checkpointing: bool = True
    optim: str = "paged_adamw_8bit"

    # Logging & checkpointing
    logging_steps: int = 5
    eval_steps: int = 25
    save_steps: int = 50
    save_total_limit: int = 2
    seed: int = 42

    quantization: QuantizationConfigSettings = field(default_factory=QuantizationConfigSettings)
    lora: LoraConfigSettings = field(default_factory=LoraConfigSettings)


def get_low_vram_fallback_config() -> TrainingConfig:
    """
    Returns a reduced-memory configuration if the cloud GPU runs out of VRAM.
    Reduces sequence length, LoRA rank, and targets attention projections only.
    """
    cfg = TrainingConfig()
    cfg.max_seq_length = 768
    cfg.lora.r = 4
    cfg.lora.lora_alpha = 8
    cfg.lora.target_modules = ["q_proj", "k_proj", "v_proj", "o_proj"]
    cfg.gradient_accumulation_steps = 16
    return cfg

# Rank-Guided RAG Synthesis Model

A parameter-efficient fine-tuned synthesis module for the **Multi-LLM Response Evaluation and Adaptive Synthesis** platform.

## 1. Objective

This module trains and deploys an instruction-tuned language model (`Qwen/Qwen2.5-1.5B-Instruct`) using **QLoRA (4-bit NF4 + LoRA)** to synthesize one coherent, factual, and well-cited answer from:

1. Original user query
2. Ranked candidate responses from multiple LLMs (with rank numbers & evaluation scores)
3. Primary (Rank 1) response as the structural foundation
4. Complementary non-redundant facts from lower-ranked responses
5. Ground-truth evidence chunks retrieved from ChromaDB
6. Detected contradictions/conflicts between candidate responses

## 2. Hardware Constraints & Training Strategy

- **Local Development Machine:** Windows, 16 GB RAM, NVIDIA RTX 3050 (4 GB VRAM, ~2.5 GB free under Windows WDDM).
- **Why Cloud GPU for Training:** Full fine-tuning or even 4-bit 1.5B QLoRA with 1024-token sequences and optimizer states exceeds a 4 GB WDDM GPU. Therefore:
  - **Local Windows:** Dataset creation, validation, formatting, unit testing, evaluation orchestration, and FastAPI deployment integration.
  - **Free Cloud GPU (Kaggle Notebooks — T4 / P100 16 GB):** QLoRA supervised fine-tuning (`training/train_model.ipynb`), authenticating via Kaggle Secrets.
  - **Hosting & Deployment (Hugging Face Hub & Hugging Face Inference):** Dataset hosting, private LoRA adapter storage, and Hugging Face inference client.

## 3. Project Structure

```text
rank_guided_synthesis/
├── README.md                  # Project overview & setup instructions
├── requirements.txt           # Local Windows / FastAPI / dataset / test dependencies
├── requirements-train.txt     # Linux Cloud GPU QLoRA training dependencies
├── .env.example               # Environment variables template (no secrets)
├── .gitignore                 # Excludes .env, venvs, model weights, and caches
│
├── data/
│   ├── raw/                   # Raw generated or curated candidate examples
│   ├── processed/             # Intermediate formatted/reviewed examples
│   ├── train.jsonl            # Training split (Phase 2)
│   ├── validation.jsonl       # Validation split (Phase 2)
│   └── test.jsonl             # Held-out evaluation split (Phase 2)
│
├── dataset_creation/          # Example generation, formatting, validation, splitting
├── training/
│   ├── config.py              # Centralized QLoRA & SFT hyperparameters + low-VRAM fallback
│   └── train_model.ipynb      # Kaggle/Colab QLoRA training notebook (Phase 3)
├── model/
│   ├── adapter/               # Downloaded LoRA adapter weights
│   └── merged/                # Optional merged weights
├── evaluation/                # Base vs. RAG-prompted vs. Fine-tuned evaluation (Phase 5)
├── deployment/                # Provider-agnostic model client, service & FastAPI router (Phase 6)
└── tests/                     # Automated unit & integration tests
```

## 4. Local Windows Setup (Phase 1)

Create an isolated virtual environment inside `rank_guided_synthesis`:

```powershell
cd C:\LLM\rank_guided_synthesis
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Copy `.env.example` to `.env` when ready for API integration:

```powershell
Copy-Item .env.example .env
```

Verify the training configuration loads cleanly:

```powershell
python -c "from training.config import TrainingConfig, get_low_vram_fallback_config; c = TrainingConfig(); print(c.base_model_name, c.lora.r, c.max_seq_length)"
```

## 5. Development Phases

- **Phase 1 (Complete):** Workspace/hardware audit, folder structure, dependencies, `.env.example`, `.gitignore`, `training/config.py`, `README.md`.
- **Phase 2 (Next):** Dataset generation, chat-template formatting, validation, deduplication, human review flag, and train/val/test splitting.
- **Phase 3:** Cloud GPU QLoRA fine-tuning notebook (`training/train_model.ipynb`).
- **Phase 4:** Base + LoRA adapter inference module (`model/inference.py`).
- **Phase 5:** Evaluation suite comparing Base vs. Base+RAG vs. Fine-tuned.
- **Phase 6:** Provider-agnostic FastAPI deployment & integration with the main `Multi-LLM-Synthesis` backend.
- **Phase 7:** Full test suite verification and final documentation.

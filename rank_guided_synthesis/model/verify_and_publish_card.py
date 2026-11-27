"""
Phase 6: Upload the Model Card (`model/README.md`) to the private Hugging Face
Model Hub repository and verify repository visibility, adapter files,
tokenizer files, and base_model compatibility.
"""

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import HfApi, hf_hub_download


BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_CARD_PATH = BASE_DIR / "model" / "README.md"


def main() -> None:
    load_dotenv(BASE_DIR / ".env")
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

    token = (os.getenv("HF_TOKEN") or "").strip()
    if not token or token == "your_huggingface_token_here":
        print("ERROR: HF_TOKEN is not configured in .env")
        sys.exit(2)

    username = (os.getenv("HF_USERNAME") or "kaushik39").strip()
    model_repo = (os.getenv("HF_MODEL_REPO") or "qwen2.5-1.5b-rank-guided-synthesis").strip()
    repo_id = f"{username}/{model_repo}" if "/" not in model_repo else model_repo

    api = HfApi(token=token)

    # Ensure repository remains private
    info = api.model_info(repo_id)
    print(f"Repository: {repo_id} | Private: {info.private}")
    if not info.private:
        api.update_repo_visibility(repo_id=repo_id, private=True, repo_type="model")
        print("Updated repository visibility to private=True.")

    # Upload Model Card
    api.upload_file(
        path_or_fileobj=str(MODEL_CARD_PATH),
        path_in_repo="README.md",
        repo_id=repo_id,
        repo_type="model",
        commit_message="Add complete Model Card documenting QLoRA config, dataset, and A/B/C evaluation",
    )
    print(f"Uploaded Model Card -> {repo_id}/README.md")

    # Verify files on Hub
    files = api.list_repo_files(repo_id=repo_id, repo_type="model")
    print("Files in Model Hub repository:", files)

    required_files = {"adapter_config.json", "adapter_model.safetensors", "tokenizer_config.json", "README.md"}
    missing = required_files - set(files)
    if missing:
        raise RuntimeError(f"Missing expected model/adapter files on Hub: {missing}")

    # Read back adapter_config.json & verify base model compatibility
    cfg_path = hf_hub_download(repo_id=repo_id, filename="adapter_config.json", repo_type="model", token=token, force_download=True)
    adapter_cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8"))
    print(
        f"Verified adapter_config.json -> base_model={adapter_cfg.get('base_model_name_or_path')}, "
        f"r={adapter_cfg.get('r')}, lora_alpha={adapter_cfg.get('lora_alpha')}, peft_type={adapter_cfg.get('peft_type')}"
    )
    assert adapter_cfg.get("base_model_name_or_path") == "Qwen/Qwen2.5-1.5B-Instruct"

    print(f"\nSUCCESS: Model hosting verified at https://huggingface.co/{repo_id} (private={api.model_info(repo_id).private})")


if __name__ == "__main__":
    main()

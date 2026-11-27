"""
Phase 3: Upload the processed, validated dataset (`train.jsonl`, `validation.jsonl`,
`test.jsonl`, and `README.md`) to a private Hugging Face Dataset repository and
verify read-back from the Hub.
"""

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import HfApi, hf_hub_download


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

FILES_TO_UPLOAD = [
    ("README.md", DATA_DIR / "README.md"),
    ("train.jsonl", DATA_DIR / "train.jsonl"),
    ("validation.jsonl", DATA_DIR / "validation.jsonl"),
    ("test.jsonl", DATA_DIR / "test.jsonl"),
]


def main() -> None:
    load_dotenv(BASE_DIR / ".env")
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

    token = (os.getenv("HF_TOKEN") or "").strip()
    if not token or token == "your_huggingface_token_here":
        print(
            "ERROR: HF_TOKEN is not configured.\n"
            "To upload the dataset to Hugging Face Hub:\n"
            "  1. Create a Write-scoped token at https://huggingface.co/settings/tokens\n"
            "  2. Set HF_TOKEN in C:\\LLM\\rank_guided_synthesis\\.env (or $env:HF_TOKEN)\n"
            "  3. Re-run: python dataset_creation/upload_to_hf.py"
        )
        sys.exit(2)

    repo_name = (os.getenv("HF_DATASET_REPO") or "rank-guided-rag-synthesis-dataset").strip()
    api = HfApi(token=token)
    user_info = api.whoami()
    username = (os.getenv("HF_USERNAME") or user_info.get("name") or "").strip()
    if not username:
        raise RuntimeError("Could not determine Hugging Face username from HF_TOKEN.")

    repo_id = f"{username}/{repo_name}"
    print(f"Creating/verifying private dataset repository: {repo_id}")
    api.create_repo(
        repo_id=repo_id,
        repo_type="dataset",
        private=True,
        exist_ok=True,
    )

    for path_in_repo, local_path in FILES_TO_UPLOAD:
        if not local_path.exists():
            raise FileNotFoundError(f"Missing required file for upload: {local_path}")
        print(f"Uploading {local_path.name} -> {repo_id}/{path_in_repo} ...")
        api.upload_file(
            path_or_fileobj=str(local_path),
            path_in_repo=path_in_repo,
            repo_id=repo_id,
            repo_type="dataset",
            commit_message=f"Upload {path_in_repo} for Rank-Guided RAG Synthesis",
        )

    # Verify read-back from Hugging Face Hub
    repo_files = api.list_repo_files(repo_id=repo_id, repo_type="dataset")
    print("Files present in HF repository:", repo_files)

    verify_path = hf_hub_download(
        repo_id=repo_id,
        filename="test.jsonl",
        repo_type="dataset",
        token=token,
        force_download=True,
    )
    with open(verify_path, "r", encoding="utf-8") as f:
        first_line = f.readline().strip()
        parsed = json.loads(first_line)
        print(f"Verified read-back of test.jsonl[0]: id={parsed['id']}, query={parsed['query'][:80]}...")

    print(f"\nSUCCESS: Private dataset repository ready at https://huggingface.co/datasets/{repo_id}")


if __name__ == "__main__":
    main()

import os
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _extract_sslmode(url: str) -> Tuple[str, Optional[str]]:
    """
    Normalizes DATABASE_URL for SQLAlchemy asyncpg and strips libpq-only query
    parameters (such as `sslmode` and `channel_binding`) that asyncpg rejects.
    Returns (normalized_url, sslmode).
    """
    if not url:
        return url, None
    cleaned = url.strip().strip('"').strip("'")
    if cleaned.startswith("postgres://"):
        cleaned = cleaned.replace("postgres://", "postgresql+asyncpg://", 1)
    elif cleaned.startswith("postgresql://"):
        cleaned = cleaned.replace("postgresql://", "postgresql+asyncpg://", 1)

    if not cleaned.startswith("postgresql+asyncpg://"):
        return cleaned, None

    parsed = urlsplit(cleaned)
    query_params = parse_qs(parsed.query, keep_blank_values=True)
    sslmode_vals = query_params.pop("sslmode", None)
    query_params.pop("channel_binding", None)
    sslmode = sslmode_vals[0].lower() if sslmode_vals else None

    new_query = urlencode(query_params, doseq=True)
    normalized = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment))
    return normalized, sslmode


def _normalize_database_url(url: str) -> str:
    """Normalizes DATABASE_URL to use `postgresql+asyncpg://` without unsupported libpq params."""
    normalized, _ = _extract_sslmode(url)
    return normalized


def get_database_connect_args(raw_url: str) -> Dict[str, Any]:
    """Builds driver-appropriate connect_args (including asyncpg SSL for Render External DBs)."""
    normalized, sslmode = _extract_sslmode(raw_url)
    if "sqlite" in normalized:
        return {"check_same_thread": False}
    if normalized.startswith("postgresql+asyncpg://"):
        parsed = urlsplit(normalized)
        host = (parsed.hostname or "").lower()
        connect_args: Dict[str, Any] = {"timeout": 15}
        if sslmode in ("require", "verify-ca", "verify-full") or host.endswith(".render.com"):
            connect_args["ssl"] = "require"
        elif sslmode == "disable":
            connect_args["ssl"] = False
        return connect_args
    return {}


def mask_database_url(url: str) -> str:
    """Returns a secret-free representation of DATABASE_URL for startup diagnostics."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        return f"{parsed.scheme}://{host}{port}{parsed.path}"
    except Exception:
        return "<database-url>"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="allow")

    PROJECT_NAME: str = "Multi-LLM Response Evaluation and Adaptive Answer Synthesis"
    API_V1_STR: str = "/api"

    # LLM Gateway
    OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "")
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"

    # Database
    # Default to local SQLite. When DATABASE_URL is set in environment (e.g. on Render),
    # the field_validator normalizes postgres:// or postgresql:// to postgresql+asyncpg://
    DATABASE_URL: str = "sqlite+aiosqlite:///./multi_llm.db"

    @field_validator("DATABASE_URL", mode="after")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        return _normalize_database_url(v)
    
    # Defaults
    DEFAULT_EVALUATOR_MODEL: str = os.getenv("DEFAULT_EVALUATOR_MODEL", "perplexity/pplx-decider-v1.3:free")
    DEFAULT_SYNTHESIS_MODEL: str = os.getenv("DEFAULT_SYNTHESIS_MODEL", "google/gemma-4-31b-it:free")
    DEFAULT_CANDIDATE_MODELS: List[str] = [
        "google/gemma-4-31b-it:free",
        "meta-llama/llama-3.1-8b-instruct"
    ]
    
    # Resource Limits
    MAX_COST_PER_QUERY: float = float(os.getenv("MAX_COST_PER_QUERY", "0.50"))
    MAX_TOKENS_PER_QUERY: int = int(os.getenv("MAX_TOKENS_PER_QUERY", "16000"))
    REQUEST_TIMEOUT_SECONDS: float = 60.0
    
    # Environment
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    MOCK_MODE: bool = os.getenv("MOCK_MODE", "false").lower() in ("true", "1", "yes")

    # Authentication & Security
    # IMPORTANT: JWT_SECRET_KEY MUST be set as a secret environment variable in
    # production (Render → Environment Variables). The default below is a dev-only
    # fallback — tokens signed with it are easily forged by anyone who can read
    # this repository. Any production deployment without this env var set is insecure.
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "dev-only-insecure-key-CHANGE-IN-PRODUCTION")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Google OAuth
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "")

    # Administrator Initial Account
    # Set ADMIN_EMAIL and ADMIN_PASSWORD as environment variables in production.
    # The defaults below are acceptable fallbacks for local development only.
    ADMIN_EMAIL: str = os.getenv("ADMIN_EMAIL", "admin@multilllm.ai")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "Admin@SecurePass2025!")

    # Email Delivery Configuration (Resend HTTPS API / SMTP compatibility)
    RESEND_API_KEY: str = os.getenv("RESEND_API_KEY", "")
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM_EMAIL: str = os.getenv("SMTP_FROM_EMAIL", "")
    SMTP_TLS: bool = os.getenv("SMTP_TLS", "true").lower() in ("true", "1", "yes")

    @property
    def effective_resend_api_key(self) -> str:
        """Returns RESEND_API_KEY if provided, falling back to SMTP_PASSWORD for backward compatibility."""
        return (self.RESEND_API_KEY or self.SMTP_PASSWORD or "").strip()

    # Application Frontend URL (used for password reset links)
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "https://multi-llm-synthesis-web.vercel.app")

    # Testing flag: allows test suite to inspect reset tokens without mock bypasses
    TESTING: bool = os.getenv("TESTING", "false").lower() in ("true", "1", "yes")

    # Hybrid RAG & Vector Database Configuration
    CHROMA_PERSIST_DIR: str = (
        os.getenv("CHROMA_PERSIST_DIRECTORY")
        or os.getenv("CHROMA_PERSIST_DIR")
        or os.path.join(os.path.dirname(os.path.dirname(__file__)), "chroma_db")
    )
    EMBEDDING_MODEL_NAME: str = os.getenv("EMBEDDING_MODEL_NAME", "all-MiniLM-L6-v2")
    RAG_CHUNK_SIZE: int = int(os.getenv("RAG_CHUNK_SIZE", "500"))
    RAG_CHUNK_OVERLAP: int = int(os.getenv("RAG_CHUNK_OVERLAP", "75"))
    RAG_TOP_K_PER_SOURCE: int = int(os.getenv("RAG_TOP_K_PER_SOURCE", "5"))
    RAG_RRF_K: int = int(os.getenv("RAG_RRF_K", "60"))
    RAG_ENABLED: bool = os.getenv("RAG_ENABLED", "true").lower() in ("true", "1", "yes")
    RAG_ENABLE_RERANKER: bool = os.getenv("RAG_ENABLE_RERANKER", "true").lower() in ("true", "1", "yes")
    RERANKER_MODEL_NAME: str = os.getenv("RERANKER_MODEL_NAME", "cross-encoder/ms-marco-MiniLM-L-6-v2")
    TAVILY_API_KEY: str = os.getenv("TAVILY_API_KEY", "")

    DYNAMIC_WEB_EXPIRATION_HOURS: int = int(os.getenv("DYNAMIC_WEB_EXPIRATION_HOURS", "24"))
    DOCUMENT_STORAGE_DIR: str = (
        os.getenv("UPLOAD_DIRECTORY")
        or os.getenv("DOCUMENT_STORAGE_DIR")
        or os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "documents")
    )

    # Rank-Guided RAG Synthesis Model Integration (Phase 8)
    RANK_GUIDED_SYNTHESIS_ENABLED: bool = os.getenv("RANK_GUIDED_SYNTHESIS_ENABLED", "false").lower() in ("true", "1", "yes")
    RANK_GUIDED_SYNTHESIS_URL: str = os.getenv("RANK_GUIDED_SYNTHESIS_URL", "")
    RANK_GUIDED_HF_TOKEN: str = os.getenv("HF_TOKEN", "")
    RANK_GUIDED_SYNTHESIS_MODEL: str = os.getenv("RANK_GUIDED_SYNTHESIS_MODEL", "kaushik39/qwen2.5-1.5b-rank-guided-synthesis")
    RANK_GUIDED_TIMEOUT_SECONDS: float = float(os.getenv("RANK_GUIDED_TIMEOUT_SECONDS", "360.0"))

settings = Settings()


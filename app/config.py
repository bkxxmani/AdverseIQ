import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))

if IS_VERCEL:
    UPLOAD_DIR = Path("/tmp/uploads")
    RULES_DIR = Path("/tmp/regulatory_library")
    DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:////tmp/adversiq.db")
else:
    UPLOAD_DIR = BASE_DIR / "uploads"
    RULES_DIR = BASE_DIR / "regulatory_library"
    DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{BASE_DIR}/adversiq.db")

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
RULES_DIR.mkdir(parents=True, exist_ok=True)

# Pharmacopeial Default Thresholds (USP / Ph. Eur / IP)
DEFAULT_SYSTEM_SUITABILITY = {
    "min_theoretical_plates": 2000.0,
    "max_tailing_factor": 2.0,
    "max_rsd_percentage": 2.0,
    "min_resolution": 1.5
}

# AI & Knowledge-Base Configuration (Local RTX 2050 Ollama or Cloud OpenAI-Compatible API)
AI_MODE = os.environ.get("AI_MODE", "hybrid").lower()  # "ai", "hybrid", "deterministic"
AI_BASE_URL = os.environ.get("AI_BASE_URL", "http://127.0.0.1:11434/v1").rstrip("/")
AI_API_KEY = os.environ.get("AI_API_KEY", "ollama")
AI_MODEL = os.environ.get("AI_MODEL", "qwen2.5:3b")
AI_NUM_CTX = int(os.environ.get("AI_NUM_CTX", "3072"))
AI_MAX_CONCURRENCY = int(os.environ.get("AI_MAX_CONCURRENCY", "1" if not IS_VERCEL else "5"))
AI_TIMEOUT_SECONDS = float(os.environ.get("AI_TIMEOUT_SECONDS", "90.0"))

# Embeddings & Vector Knowledge Base
EMBEDDING_PROVIDER = os.environ.get("EMBEDDING_PROVIDER", "api" if IS_VERCEL else "local").lower()
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
EMBEDDING_BASE_URL = os.environ.get("EMBEDDING_BASE_URL", AI_BASE_URL).rstrip("/")
EMBEDDING_API_KEY = os.environ.get("EMBEDDING_API_KEY", AI_API_KEY)
VECTOR_INDEX_PATH = Path("/tmp/vector_index.npz") if IS_VERCEL else (RULES_DIR / "vector_index.npz")
SOURCE_RULES_DIR = BASE_DIR / "Rules"

# Security, Auth & Remote Connectivity Configuration
JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "adversiq-local-dev-secret-change-in-prod-2026")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = int(os.environ.get("JWT_EXPIRE_MINUTES", "480"))
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(15 * 1024 * 1024)))  # 15 MB
RATE_LIMIT_RPM = int(os.environ.get("RATE_LIMIT_RPM", "30"))
PUBLIC_AI_API_URL = os.environ.get("PUBLIC_AI_API_URL") or os.environ.get("NEXT_PUBLIC_AI_API_URL") or ""

_default_origins = "http://127.0.0.1:8000,http://localhost:8000,https://adverseiq.vercel.app"
ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get("ALLOWED_ORIGINS", _default_origins).split(",") if o.strip()
]

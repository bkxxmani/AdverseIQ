from typing import List
import httpx
import numpy as np

from app.config import EMBEDDING_PROVIDER, EMBEDDING_MODEL, EMBEDDING_BASE_URL, EMBEDDING_API_KEY

_local_model = None


def _get_local_embedder():
    global _local_model
    if _local_model is None:
        from sentence_transformers import SentenceTransformer
        # Always run embeddings on CPU so 100% of RTX 2050 4GB VRAM stays free for local 3B LLM
        try:
            _local_model = SentenceTransformer(EMBEDDING_MODEL, device="cpu", local_files_only=True)
        except Exception:
            _local_model = SentenceTransformer(EMBEDDING_MODEL, device="cpu")
    return _local_model


def embed_texts(texts: List[str]) -> np.ndarray:
    """
    Generate L2-normalized float32 embeddings for a list of strings.
    Supports both local CPU sentence-transformers and cloud OpenAI-compatible /v1/embeddings.
    """
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)

    if EMBEDDING_PROVIDER == "api":
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {EMBEDDING_API_KEY}"
        }
        trust_env = not ("127.0.0.1" in EMBEDDING_BASE_URL.lower() or "localhost" in EMBEDDING_BASE_URL.lower())
        with httpx.Client(trust_env=trust_env, timeout=30.0) as client:
            resp = client.post(
                f"{EMBEDDING_BASE_URL}/embeddings",
                headers=headers,
                json={"model": EMBEDDING_MODEL, "input": texts},
            )
        resp.raise_for_status()
        vectors = [item["embedding"] for item in resp.json()["data"]]
        arr = np.array(vectors, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms

    model = _get_local_embedder()
    arr = model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)
    return np.asarray(arr, dtype=np.float32)

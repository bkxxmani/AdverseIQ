import json
import re
from typing import Type, TypeVar, Optional, Dict, Any
import httpx
from pydantic import BaseModel

from app.config import AI_BASE_URL, AI_API_KEY, AI_MODEL, AI_NUM_CTX, AI_TIMEOUT_SECONDS

T = TypeVar("T", bound=BaseModel)


def _extract_json_text(raw: str) -> str:
    """Strip Qwen3 <think> blocks and markdown code fences if a model wraps JSON."""
    text = re.sub(r"<think>[\s\S]*?</think>", "", raw, flags=re.IGNORECASE).strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    return text


def _should_trust_env(url: str) -> bool:
    """Bypass system HTTP proxies when targeting local Ollama/LLM endpoints."""
    lower = (url or "").lower()
    return not ("127.0.0.1" in lower or "localhost" in lower or "::1" in lower)


def is_ai_available(timeout: float = 2.0) -> Dict[str, Any]:
    """Check whether the configured OpenAI-compatible LLM endpoint (Ollama or Cloud) is reachable."""
    headers = {"Authorization": f"Bearer {AI_API_KEY}"} if AI_API_KEY else {}
    try:
        with httpx.Client(trust_env=_should_trust_env(AI_BASE_URL), timeout=timeout) as client:
            r = client.get(f"{AI_BASE_URL}/models", headers=headers)
        if r.status_code == 200:
            data = r.json()
            models = [m.get("id", "") for m in data.get("data", [])]
            has_target = any(AI_MODEL in m for m in models) if models else True
            return {
                "available": True,
                "base_url": AI_BASE_URL,
                "configured_model": AI_MODEL,
                "model_present": has_target,
                "models_loaded": models[:10]
            }
        return {"available": False, "base_url": AI_BASE_URL, "error": f"HTTP {r.status_code}"}
    except Exception as exc:
        return {"available": False, "base_url": AI_BASE_URL, "error": str(exc)}


def _build_payload(
    system_prompt: str,
    user_prompt: str,
    schema_model: Type[T],
    use_json_schema: bool = True
) -> Dict[str, Any]:
    schema = schema_model.model_json_schema()
    response_format: Dict[str, Any]
    if use_json_schema:
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": schema_model.__name__,
                "strict": True,
                "schema": schema
            }
        }
    else:
        response_format = {"type": "json_object"}

    effective_sys = system_prompt
    if "qwen3" in AI_MODEL.lower() and not effective_sys.lstrip().startswith("/no_think"):
        effective_sys = f"/no_think\n{effective_sys}"

    payload: Dict[str, Any] = {
        "model": AI_MODEL,
        "messages": [
            {"role": "system", "content": effective_sys},
            {"role": "user", "content": user_prompt}
        ],
        "temperature": 0.0,
        "max_tokens": 800,
        "response_format": response_format
    }

    # Ollama-specific context cap to protect 4 GB VRAM
    if "11434" in AI_BASE_URL or AI_API_KEY == "ollama":
        payload["options"] = {"num_ctx": AI_NUM_CTX, "num_predict": 800, "temperature": 0.0}

    return payload


def chat_json(
    system_prompt: str,
    user_prompt: str,
    schema_model: Type[T],
    max_retries: int = 1
) -> Optional[T]:
    """Synchronous structured JSON call to Ollama or any OpenAI-compatible cloud API."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {AI_API_KEY}"
    }
    url = f"{AI_BASE_URL}/chat/completions"

    with httpx.Client(trust_env=_should_trust_env(url), timeout=AI_TIMEOUT_SECONDS) as client:
        for attempt in range(max_retries + 1):
            use_schema = (attempt == 0)
            payload = _build_payload(system_prompt, user_prompt, schema_model, use_json_schema=use_schema)
            try:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code >= 400 and use_schema:
                    continue
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                cleaned = _extract_json_text(content)
                return schema_model.model_validate_json(cleaned)
            except Exception:
                if attempt >= max_retries:
                    return None
    return None


async def async_chat_json(
    system_prompt: str,
    user_prompt: str,
    schema_model: Type[T],
    max_retries: int = 1
) -> Optional[T]:
    """Async structured JSON call for concurrent cloud or local page processing."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {AI_API_KEY}"
    }
    url = f"{AI_BASE_URL}/chat/completions"

    async with httpx.AsyncClient(trust_env=_should_trust_env(url), timeout=AI_TIMEOUT_SECONDS) as client:
        for attempt in range(max_retries + 1):
            use_schema = (attempt == 0)
            payload = _build_payload(system_prompt, user_prompt, schema_model, use_json_schema=use_schema)
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code >= 400 and use_schema:
                    continue
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                cleaned = _extract_json_text(content)
                return schema_model.model_validate_json(cleaned)
            except Exception:
                if attempt >= max_retries:
                    return None
    return None

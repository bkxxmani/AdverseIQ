import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Optional

# Serializes GPU inference on 4 GB VRAM RTX 2050 so concurrent remote users never OOM
_gpu_semaphore = asyncio.Semaphore(1)
_jobs: Dict[str, Dict[str, Any]] = {}
_queue_depth = 0


def get_queue_depth() -> int:
    return _queue_depth


async def run_serialized(coro_fn: Callable[[], Awaitable[Any]]) -> Any:
    """Serialize any GPU/LLM task through the single-GPU semaphore."""
    global _queue_depth
    _queue_depth += 1
    try:
        async with _gpu_semaphore:
            return await coro_fn()
    finally:
        _queue_depth = max(0, _queue_depth - 1)


def create_async_job(
    owner: str,
    filename: str,
    task_fn: Callable[[], Awaitable[Any]]
) -> Dict[str, Any]:
    """Schedules a serialized background AI job and returns job metadata for polling."""
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    _jobs[job_id] = {
        "job_id": job_id,
        "owner": owner,
        "file_name": filename,
        "status": "QUEUED",
        "position": _queue_depth + 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "result": None,
        "error": None,
    }

    async def _runner():
        global _queue_depth
        _queue_depth += 1
        try:
            async with _gpu_semaphore:
                _jobs[job_id]["status"] = "PROCESSING"
                res = await task_fn()
                _jobs[job_id]["status"] = "COMPLETED"
                _jobs[job_id]["result"] = res
        except Exception as exc:
            _jobs[job_id]["status"] = "FAILED"
            _jobs[job_id]["error"] = str(exc)
        finally:
            _queue_depth = max(0, _queue_depth - 1)

    asyncio.create_task(_runner())
    return {
        "job_id": job_id,
        "status": "QUEUED",
        "position": _jobs[job_id]["position"],
        "poll_url": f"/jobs/{job_id}",
    }


def get_job_status(job_id: str, requester: str, role: str = "user") -> Optional[Dict[str, Any]]:
    job = _jobs.get(job_id)
    if not job:
        return None
    if job["owner"] != requester and role != "admin":
        return {"forbidden": True}
    return job

import time
import uuid
import email
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import AI_MODEL, AI_NUM_CTX, MAX_UPLOAD_BYTES
from app.database import get_db
from app.engines.knowledge_base import get_knowledge_stats, retrieve_relevant_clauses
from app.engines.llm_client import async_chat_json, is_ai_available
from app.engines.rule_learner import get_learned_rules
from app.engines.job_queue import create_async_job, get_job_status, get_queue_depth, run_serialized
from app.security import check_rate_limit, require_auth

router = APIRouter(tags=["gateway"])


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=6000)
    jurisdiction: str = Field(default="CDSCO")


class GenerateOutput(BaseModel):
    answer: str
    referenced_clauses: list[str] = Field(default_factory=list)


@router.get("/health")
def gateway_health():
    """Public health check returning backend and local LLM service status separately."""
    llm_info = is_ai_available(timeout=1.5)
    kb = get_knowledge_stats()
    return {
        "backend_status": "online",
        "llm_service_status": "online" if llm_info.get("available") else "offline",
        "model": AI_MODEL,
        "queue_depth": get_queue_depth(),
        "knowledge_chunks": kb.get("chunk_count", 0),
    }


@router.get("/model/status")
def model_status(user: dict = Depends(require_auth)):
    """Authenticated endpoint returning local model availability and configuration."""
    llm_info = is_ai_available(timeout=2.0)
    jur_rules_cdsco = len(get_learned_rules("CDSCO"))
    return {
        "model": AI_MODEL,
        "available": llm_info.get("available", False),
        "model_present": llm_info.get("model_present", False),
        "context_window": AI_NUM_CTX,
        "queue_depth": get_queue_depth(),
        "learned_rules": {"CDSCO": jur_rules_cdsco},
        "requested_by": user.get("sub"),
    }


@router.post("/generate")
async def generate_ai_response(
    req: GenerateRequest,
    request: Request,
    user: dict = Depends(require_auth),
):
    """Authenticated, rate-limited, GPU-serialized general AI generation grounded in RAG."""
    check_rate_limit(request)
    t0 = time.time()
    jur = req.jurisdiction.upper()
    clauses = retrieve_relevant_clauses(req.prompt, jurisdiction=jur, top_k=4)
    rag_ctx = "\n".join([f"[{c['source']} P.{c['page_number']}] {c['text'][:300]}" for c in clauses])
    sys_prompt = f"You are AdversIQ Pharmaceutical Regulatory AI ({jur}). Answer concisely using the provided regulatory context."
    user_prompt = f"QUESTION: {req.prompt}\n\nREGULATORY CONTEXT:\n{rag_ctx}"

    async def _task():
        return await async_chat_json(sys_prompt, user_prompt, GenerateOutput)

    res = await run_serialized(_task)
    if not res:
        raise HTTPException(status_code=503, detail="Local LLM inference service unavailable or timed out.")

    return {
        "request_id": f"req_{uuid.uuid4().hex[:10]}",
        "model": AI_MODEL,
        "output": res.answer,
        "referenced_clauses": res.referenced_clauses,
        "latency_ms": round((time.time() - t0) * 1000),
    }


@router.post("/operations")
async def execute_ai_operation(
    request: Request,
    db: Session = Depends(get_db),
    user: dict = Depends(require_auth),
):
    """
    Authenticated document verification operation endpoint.
    Supports async_mode=true (returns 202 + job_id for polling over Cloudflare Tunnel)
    or synchronous execution.
    """
    check_rate_limit(request)
    content_type = request.headers.get("content-type", "")
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File exceeds maximum allowed size ({MAX_UPLOAD_BYTES // (1024*1024)} MB).")

    header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    msg = email.message_from_bytes(header_bytes + body)

    case_id = None
    document_type = "AUTO"
    jurisdiction = "CDSCO"
    module_domain = None
    async_mode = True
    filename = "uploaded_document.pdf"
    contents = b""

    for part in msg.get_payload():
        if isinstance(part, str):
            continue
        field_name = part.get_param("name", header="content-disposition")
        if field_name == "case_id":
            case_id = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or None
        elif field_name == "document_type":
            document_type = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "AUTO"
        elif field_name == "jurisdiction":
            jurisdiction = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip().upper() or "CDSCO"
        elif field_name == "module_domain":
            module_domain = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip().upper() or None
        elif field_name == "async_mode":
            val = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip().lower()
            async_mode = val in ("true", "1", "yes")
        elif field_name == "file":
            filename = part.get_filename() or "uploaded_document.pdf"
            contents = part.get_payload(decode=True) or b""

    if not contents:
        raise HTTPException(status_code=400, detail="No file content provided.")

    from app.api.documents import ingest_file_bytes_async

    if async_mode:
        async def _job_task():
            # Create a fresh DB session inside background task
            from app.database import SessionLocal
            job_db = SessionLocal()
            try:
                return await ingest_file_bytes_async(
                    filename, contents, document_type, case_id, job_db,
                    jurisdiction=jurisdiction, module_domain=module_domain
                )
            finally:
                job_db.close()

        meta = create_async_job(owner=user.get("sub", "user"), filename=filename, task_fn=_job_task)
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=meta)

    return await run_serialized(
        lambda: ingest_file_bytes_async(
            filename, contents, document_type, case_id, db,
            jurisdiction=jurisdiction, module_domain=module_domain
        )
    )


@router.get("/jobs/{job_id}")
def poll_operation_job(job_id: str, user: dict = Depends(require_auth)):
    """Poll status/result of an async verification job (isolated by user)."""
    job = get_job_status(job_id, requester=user.get("sub", ""), role=user.get("role", "user"))
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.get("forbidden"):
        raise HTTPException(status_code=403, detail="Access denied to another user's job.")
    return job

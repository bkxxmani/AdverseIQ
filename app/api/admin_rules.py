import os
import hashlib
import email
import base64
from fastapi import APIRouter, Request, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel

from app.config import RULES_DIR
from app.database import get_db
from app.models import RegulatoryBook, RuleChunk, RegulatoryRule, AuditLog
from app.engines.chunking_engine import chunk_regulatory_pdf

router = APIRouter(prefix="/admin/rules", tags=["admin-rules"])

class RuleCreateRequest(BaseModel):
    book_id: Optional[str] = None
    chunk_id: Optional[str] = None
    authority: str = "US FDA"
    regulation_code: str
    title: str
    section: str = "General"
    document_type_applied: str = "ALL"
    requirement_text: str
    rule_type: str = "COMPLETENESS" # COMPLETENESS, BOUNDARY, FORMULA
    mandatory_fields: Optional[List[str]] = None
    parameter_target: Optional[str] = None
    operator: Optional[str] = None
    threshold_value: Optional[float] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    severity_if_missing: str = "MAJOR"
    source_page_number: Optional[int] = 1

class LoginRequest(BaseModel):
    role: str = "user" # user or admin
    username: Optional[str] = None
    password: Optional[str] = None

# -------------------------------------------------------------
# 1. ALL-IN-ONE: INGEST, CHUNK & ACTIVATE RULES (1-CLICK)
# -------------------------------------------------------------
@router.post("/process-book-all-in-one")
async def process_regulatory_book_all_in_one(
    request: Request,
    db: Session = Depends(get_db)
):
    """
    1-Click All-in-One Engine:
    1. Computes SHA-256 and saves rule PDF to disk.
    2. Runs layout-aware section chunking with 100% page coverage.
    3. Bulk stores all chunks in rule_chunks.
    4. Automatically extracts and promotes all detected regulatory rules
       straight into the active regulatory catalog (regulatory_rules).
    5. Returns structured summary of all operations.
    """
    content_type = request.headers.get("content-type", "")
    filename = "regulatory_guideline.pdf"
    title = "Regulatory Guideline"
    authority = "US FDA"
    regulation_code = "21 CFR"
    contents = b""

    if "application/json" in content_type:
        payload = await request.json()
        filename = payload.get("file_name", "regulatory_guideline.pdf")
        contents = base64.b64decode(payload.get("file_base64", ""))
        title = payload.get("title", filename)
        authority = payload.get("authority", "US FDA")
        regulation_code = payload.get("regulation_code", "21 CFR")
    else:
        body = await request.body()
        header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
        msg = email.message_from_bytes(header_bytes + body)

        for part in msg.get_payload():
            if isinstance(part, str):
                continue
            field_name = part.get_param("name", header="content-disposition")
            if field_name == "title":
                title = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "Regulatory Guideline"
            elif field_name == "authority":
                authority = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "US FDA"
            elif field_name == "regulation_code":
                regulation_code = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "21 CFR"
            elif field_name == "file":
                filename = part.get_filename() or "regulatory_guideline.pdf"
                contents = part.get_payload(decode=True) or b""

    if not contents:
        raise HTTPException(status_code=400, detail="No file content uploaded.")

    file_hash = hashlib.sha256(contents).hexdigest()
    saved_filename = f"{file_hash[:12]}_{filename}"
    saved_path = RULES_DIR / saved_filename

    with open(saved_path, "wb") as f:
        f.write(contents)

    # Compute page count using pypdf
    page_count = 1
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(saved_path))
        page_count = len(reader.pages)
    except Exception:
        page_count = 1

    book = RegulatoryBook(
        file_name=filename,
        title=title,
        authority=authority,
        regulation_code=regulation_code,
        file_path=str(saved_path),
        file_hash_sha256=file_hash,
        page_count=page_count,
        status="PROCESSING"
    )
    db.add(book)
    db.commit()
    db.refresh(book)

    # 2. Run Layout Chunking Engine
    try:
        chunks_data = chunk_regulatory_pdf(str(saved_path))
    except Exception as e:
        book.status = "FAILED"
        db.commit()
        raise HTTPException(status_code=500, detail=f"Chunking error: {str(e)}")

    # 3. Bulk Insert All Chunks
    chunk_objs = []
    rules_to_promote = []
    completeness_count = 0
    boundary_count = 0

    for item in chunks_data:
        cand = item.get("detected_rule_candidate") or {}
        has_rule = cand.get("rule_type") is not None
        
        chunk_obj = RuleChunk(
            book_id=book.id,
            chunk_index=item["chunk_index"],
            page_number=item["page_number"],
            section_header=item.get("section_header", "General"),
            content_text=item["content_text"],
            chunk_type=item.get("chunk_type", "GENERAL"),
            detected_rule_candidate=cand,
            is_promoted_to_rule=has_rule
        )
        chunk_objs.append(chunk_obj)

        # 4. Automatically Promote Detected Candidate Rules
        if has_rule:
            r_type = cand.get("rule_type") or "COMPLETENESS"
            if r_type == "BOUNDARY":
                boundary_count += 1
            else:
                completeness_count += 1

            rules_to_promote.append(RegulatoryRule(
                book_id=book.id,
                authority=book.authority,
                regulation_code=book.regulation_code or "Statutory Guideline",
                title=item.get("section_header") or f"Clause at Page {item['page_number']}",
                section=f"Page {item['page_number']}",
                document_type_applied=cand.get("target_document", "ALL"),
                requirement_text=item["content_text"][:500],
                rule_type=r_type,
                mandatory_fields=cand.get("mandatory_fields", ["batch_number", "testing_date"]),
                parameter_target=cand.get("parameter_target"),
                operator=cand.get("operator"),
                threshold_value=cand.get("threshold_value"),
                min_value=cand.get("min_value"),
                max_value=cand.get("max_value"),
                severity_if_missing=cand.get("severity", "MAJOR"),
                source_page_number=item["page_number"],
                is_active=True
            ))

    db.bulk_save_objects(chunk_objs)
    db.add_all(rules_to_promote)

    book.chunk_count = len(chunks_data)
    book.status = "CHUNKED"
    db.commit()

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="ALL_IN_ONE_RULE_INGESTION_AND_ACTIVATION",
        entity_name="RegulatoryBook",
        entity_id=book.id,
        new_value={
            "book": book.title,
            "pages": book.page_count,
            "chunks_saved": len(chunks_data),
            "rules_activated": len(rules_to_promote)
        },
        justification_reason=f"Admin 1-Click Ingest, Chunk & Activation executed on {book.title} ({len(chunks_data)} chunks, {len(rules_to_promote)} active rules enforced)."
    ))
    db.commit()

    return {
        "status": "success",
        "book_id": book.id,
        "title": book.title,
        "authority": book.authority,
        "regulation_code": book.regulation_code,
        "pages_processed": book.page_count,
        "total_chunks_saved": len(chunks_data),
        "active_rules_promoted": len(rules_to_promote),
        "rules_breakdown": {
            "completeness_checks": completeness_count,
            "numerical_bounds": boundary_count
        },
        "sha256": file_hash
    }

# -------------------------------------------------------------
# 1. UPLOAD REGULATORY RULE BOOK
# -------------------------------------------------------------
@router.post("/upload-book")
async def upload_regulatory_book(
    request: Request,
    db: Session = Depends(get_db)
):
    content_type = request.headers.get("content-type", "")
    filename = "regulatory_guideline.pdf"
    title = "Regulatory Guideline"
    authority = "US FDA"
    regulation_code = "21 CFR"
    contents = b""

    if "application/json" in content_type:
        payload = await request.json()
        filename = payload.get("file_name", "regulatory_guideline.pdf")
        contents = base64.b64decode(payload.get("file_base64", ""))
        title = payload.get("title", filename)
        authority = payload.get("authority", "US FDA")
        regulation_code = payload.get("regulation_code", "21 CFR")
    else:
        body = await request.body()
        header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
        msg = email.message_from_bytes(header_bytes + body)

        for part in msg.get_payload():
            if isinstance(part, str):
                continue
            field_name = part.get_param("name", header="content-disposition")
            if field_name == "title":
                title = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "Regulatory Guideline"
            elif field_name == "authority":
                authority = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "US FDA"
            elif field_name == "regulation_code":
                regulation_code = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "21 CFR"
            elif field_name == "file":
                filename = part.get_filename() or "regulatory_guideline.pdf"
                contents = part.get_payload(decode=True) or b""

    if not contents:
        raise HTTPException(status_code=400, detail="No file content uploaded.")

    file_hash = hashlib.sha256(contents).hexdigest()
    saved_filename = f"{file_hash[:12]}_{filename}"
    saved_path = RULES_DIR / saved_filename

    with open(saved_path, "wb") as f:
        f.write(contents)

    # Compute page count using pypdf
    page_count = 1
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(saved_path))
        page_count = len(reader.pages)
    except Exception:
        page_count = 1

    book = RegulatoryBook(
        file_name=filename,
        title=title,
        authority=authority,
        regulation_code=regulation_code,
        file_path=str(saved_path),
        file_hash_sha256=file_hash,
        page_count=page_count,
        status="UPLOADED"
    )
    db.add(book)
    db.commit()
    db.refresh(book)

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="UPLOAD_REGULATORY_RULE_BOOK",
        entity_name="RegulatoryBook",
        entity_id=book.id,
        new_value={"title": book.title, "authority": book.authority, "pages": book.page_count, "sha256": file_hash},
        justification_reason=f"Admin uploaded regulatory rule book: {book.title}"
    ))
    db.commit()

    return {
        "status": "success",
        "book_id": book.id,
        "title": book.title,
        "authority": book.authority,
        "regulation_code": book.regulation_code,
        "page_count": book.page_count,
        "sha256": file_hash
    }

# -------------------------------------------------------------
# 2. LIST REGULATORY RULE BOOKS
# -------------------------------------------------------------
@router.get("/books")
def list_regulatory_books(db: Session = Depends(get_db)):
    books = db.query(RegulatoryBook).order_by(RegulatoryBook.created_at.desc()).all()
    return [{
        "id": b.id,
        "file_name": b.file_name,
        "title": b.title,
        "authority": b.authority,
        "regulation_code": b.regulation_code,
        "page_count": b.page_count,
        "chunk_count": b.chunk_count,
        "status": b.status,
        "sha256": b.file_hash_sha256,
        "created_at": b.created_at.isoformat()
    } for b in books]

# -------------------------------------------------------------
# 3. TRIGGER CHUNKING FOR A RULE BOOK
# -------------------------------------------------------------
@router.post("/books/{book_id}/chunk")
def execute_book_chunking(book_id: str, db: Session = Depends(get_db)):
    book = db.query(RegulatoryBook).filter(RegulatoryBook.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Regulatory Book not found.")

    if not os.path.exists(book.file_path):
        raise HTTPException(status_code=400, detail="Rule book PDF file not found on disk.")

    # Remove previous chunks if re-chunking
    db.query(RuleChunk).filter(RuleChunk.book_id == book_id).delete()

    try:
        chunks_data = chunk_regulatory_pdf(book.file_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Chunking error: {str(e)}")

    # Bulk insert chunks in batches for high performance
    chunk_objs = []
    rules_to_promote = []
    completeness_count = 0
    boundary_count = 0

    for item in chunks_data:
        cand = item.get("detected_rule_candidate") or {}
        has_rule = cand.get("rule_type") is not None
        chunk_objs.append(RuleChunk(
            book_id=book.id,
            chunk_index=item["chunk_index"],
            page_number=item["page_number"],
            section_header=item.get("section_header", "General"),
            content_text=item["content_text"],
            chunk_type=item.get("chunk_type", "GENERAL"),
            detected_rule_candidate=cand,
            is_promoted_to_rule=has_rule
        ))

        if has_rule:
            r_type = cand.get("rule_type") or "COMPLETENESS"
            if r_type == "BOUNDARY":
                boundary_count += 1
            else:
                completeness_count += 1

            rules_to_promote.append(RegulatoryRule(
                book_id=book.id,
                authority=book.authority,
                regulation_code=book.regulation_code or "Statutory Guideline",
                title=item.get("section_header") or f"Clause at Page {item['page_number']}",
                section=f"Page {item['page_number']}",
                document_type_applied=cand.get("target_document", "ALL"),
                requirement_text=item["content_text"][:500],
                rule_type=r_type,
                mandatory_fields=cand.get("mandatory_fields", ["batch_number", "testing_date"]),
                parameter_target=cand.get("parameter_target"),
                operator=cand.get("operator"),
                threshold_value=cand.get("threshold_value"),
                min_value=cand.get("min_value"),
                max_value=cand.get("max_value"),
                severity_if_missing=cand.get("severity", "MAJOR"),
                source_page_number=item["page_number"],
                is_active=True
            ))

    db.bulk_save_objects(chunk_objs)

    # Auto-promote candidate rules if none exist yet for this book
    existing_rule_count = db.query(RegulatoryRule).filter(RegulatoryRule.book_id == book_id).count()
    if existing_rule_count == 0 and rules_to_promote:
        db.add_all(rules_to_promote)

    book.chunk_count = len(chunks_data)
    book.status = "CHUNKED"
    db.commit()

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="CHUNK_REGULATORY_BOOK",
        entity_name="RegulatoryBook",
        entity_id=book.id,
        new_value={"chunk_count": len(chunks_data)},
        justification_reason=f"Layout-aware section chunking executed on {book.title} ({len(chunks_data)} chunks produced)."
    ))
    db.commit()

    return {
        "status": "success",
        "book_id": book.id,
        "total_chunks": len(chunks_data),
        "rule_candidates_found": sum(1 for c in chunks_data if c.get("detected_rule_candidate", {}).get("rule_type") is not None)
    }

# -------------------------------------------------------------
# 4. GET CHUNKS FOR A RULE BOOK
# -------------------------------------------------------------
@router.get("/books/{book_id}/chunks")
def get_book_chunks(
    book_id: str,
    q: Optional[str] = None,
    candidates_only: bool = False,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db)
):
    raise HTTPException(
        status_code=403,
        detail="Regulatory source documents are private and cannot be displayed.",
    )
    query = db.query(RuleChunk).filter(RuleChunk.book_id == book_id)
    if q:
        query = query.filter(RuleChunk.content_text.ilike(f"%{q}%"))
    if candidates_only:
        query = query.filter(RuleChunk.chunk_type != "GENERAL")

    total = query.count()
    chunks = query.order_by(RuleChunk.chunk_index.asc()).offset(offset).limit(limit).all()

    # Calculate page coverage
    from sqlalchemy import func
    stats = db.query(
        func.min(RuleChunk.page_number),
        func.max(RuleChunk.page_number),
        func.count(func.distinct(RuleChunk.page_number))
    ).filter(RuleChunk.book_id == book_id).first()

    min_p = stats[0] or 1
    max_p = stats[1] or 1
    distinct_p = stats[2] or 0
    total_pages = book.page_count if book else max_p
    coverage_pct = round((distinct_p / total_pages * 100), 1) if total_pages > 0 else 100.0

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "coverage": {
            "min_page": min_p,
            "max_page": max_p,
            "unique_pages_covered": distinct_p,
            "total_book_pages": total_pages,
            "coverage_percentage": coverage_pct
        },
        "chunks": [{
            "id": c.id,
            "chunk_index": c.chunk_index,
            "page_number": c.page_number,
            "section_header": c.section_header,
            "content_text": c.content_text,
            "chunk_type": c.chunk_type,
            "detected_rule_candidate": c.detected_rule_candidate,
            "is_promoted_to_rule": c.is_promoted_to_rule
        } for c in chunks]
    }

@router.post("/books/{book_id}/batch-promote-candidates")
def batch_promote_candidate_rules(book_id: str, db: Session = Depends(get_db)):
    book = db.query(RegulatoryBook).filter(RegulatoryBook.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Regulatory Book not found.")

    candidate_chunks = db.query(RuleChunk).filter(
        RuleChunk.book_id == book_id,
        RuleChunk.chunk_type != "GENERAL",
        RuleChunk.is_promoted_to_rule == False
    ).all()

    promoted_count = 0
    for chunk in candidate_chunks:
        cand = chunk.detected_rule_candidate or {}
        r_type = cand.get("rule_type") or "COMPLETENESS"
        
        rule = RegulatoryRule(
            book_id=book.id,
            authority=book.authority,
            regulation_code=book.regulation_code or "Drugs Rules 1945",
            title=chunk.section_header or f"Clause at Page {chunk.page_number}",
            section=f"Page {chunk.page_number}",
            document_type_applied=cand.get("target_document", "ALL"),
            requirement_text=chunk.content_text,
            rule_type=r_type,
            mandatory_fields=cand.get("mandatory_fields", ["batch_number", "testing_date"]),
            parameter_target=cand.get("parameter_target"),
            operator=cand.get("operator"),
            threshold_value=cand.get("threshold_value"),
            min_value=cand.get("min_value"),
            max_value=cand.get("max_value"),
            severity_if_missing=cand.get("severity", "MAJOR"),
            source_page_number=chunk.page_number,
            is_active=True
        )
        db.add(rule)
        chunk.is_promoted_to_rule = True
        promoted_count += 1

    db.commit()

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="BATCH_PROMOTE_REGULATORY_RULES",
        entity_name="RegulatoryRule",
        entity_id=book.id,
        new_value={"promoted_count": promoted_count},
        justification_reason=f"Admin batch-promoted {promoted_count} detected regulatory candidate rules from {book.title}."
    ))
    db.commit()

    return {
        "status": "success",
        "book_id": book.id,
        "promoted_rules_count": promoted_count
    }

# -------------------------------------------------------------
# 5. CREATE OR PROMOTE ACTIVE REGULATORY RULE
# -------------------------------------------------------------
@router.post("/create-rule")
def create_regulatory_rule(req: RuleCreateRequest, db: Session = Depends(get_db)):
    rule = RegulatoryRule(
        book_id=req.book_id,
        authority=req.authority,
        regulation_code=req.regulation_code,
        title=req.title,
        section=req.section,
        document_type_applied=req.document_type_applied,
        requirement_text=req.requirement_text,
        rule_type=req.rule_type,
        mandatory_fields=req.mandatory_fields,
        parameter_target=req.parameter_target,
        operator=req.operator,
        threshold_value=req.threshold_value,
        min_value=req.min_value,
        max_value=req.max_value,
        severity_if_missing=req.severity_if_missing,
        source_page_number=req.source_page_number,
        is_active=True
    )
    db.add(rule)

    if req.chunk_id:
        chunk = db.query(RuleChunk).filter(RuleChunk.id == req.chunk_id).first()
        if chunk:
            chunk.is_promoted_to_rule = True

    db.commit()
    db.refresh(rule)

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="CREATE_REGULATORY_RULE",
        entity_name="RegulatoryRule",
        entity_id=rule.id,
        new_value={"code": rule.regulation_code, "title": rule.title, "rule_type": rule.rule_type},
        justification_reason=f"Admin added active regulatory rule: {rule.regulation_code} ({rule.title})"
    ))
    db.commit()

    return {
        "status": "success",
        "rule_id": rule.id,
        "regulation_code": rule.regulation_code,
        "title": rule.title
    }

# -------------------------------------------------------------
# 6. TOGGLE RULE STATUS
# -------------------------------------------------------------
@router.put("/{rule_id}/toggle")
def toggle_rule_status(rule_id: str, db: Session = Depends(get_db)):
    rule = db.query(RegulatoryRule).filter(RegulatoryRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")

    rule.is_active = not rule.is_active
    db.commit()

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="TOGGLE_REGULATORY_RULE",
        entity_name="RegulatoryRule",
        entity_id=rule.id,
        new_value={"is_active": rule.is_active},
        justification_reason=f"Admin toggled rule {rule.regulation_code} to {'ACTIVE' if rule.is_active else 'INACTIVE'}"
    ))
    db.commit()

    return {"status": "success", "rule_id": rule.id, "is_active": rule.is_active}

# -------------------------------------------------------------
# 7. DELETE RULE
# -------------------------------------------------------------
@router.delete("/{rule_id}")
def delete_regulatory_rule(rule_id: str, db: Session = Depends(get_db)):
    rule = db.query(RegulatoryRule).filter(RegulatoryRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")

    db.delete(rule)
    db.commit()

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="DELETE_REGULATORY_RULE",
        entity_name="RegulatoryRule",
        entity_id=rule_id,
        justification_reason=f"Admin removed regulatory rule {rule_id}"
    ))
    db.commit()

    return {"status": "success", "message": "Rule removed successfully"}

# -------------------------------------------------------------
# 8. DELETE RULE BOOK
# -------------------------------------------------------------
@router.delete("/books/{book_id}")
def delete_regulatory_book(book_id: str, db: Session = Depends(get_db)):
    book = db.query(RegulatoryBook).filter(RegulatoryBook.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found.")

    try:
        if os.path.exists(book.file_path):
            os.remove(book.file_path)
    except Exception:
        pass

    db.delete(book)
    db.commit()

    db.add(AuditLog(
        user_email="admin_regulatory_lead@adversiq.local",
        action="DELETE_REGULATORY_BOOK",
        entity_name="RegulatoryBook",
        entity_id=book_id,
        justification_reason=f"Admin deleted rule book {book_id}"
    ))
    db.commit()

    return {"status": "success", "message": "Regulatory book and associated chunks removed."}

# -------------------------------------------------------------
# 9. SIMPLE LOGIN / ROLE SWITCHER
# -------------------------------------------------------------
@router.post("/auth/login")
def login_or_switch_role(req: LoginRequest, request: Request):
    from app.security import authenticate_user, check_rate_limit, create_access_token
    from app.config import JWT_EXPIRE_MINUTES

    check_rate_limit(request, limit_rpm=15)
    username = (req.username or req.role or "").strip()
    password = req.password or ""

    user_info = authenticate_user(username, password)
    if not user_info:
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    token = create_access_token(user_info)
    role = user_info["role"]
    return {
        "status": "success",
        "access_token": token,
        "token_type": "bearer",
        "expires_in": JWT_EXPIRE_MINUTES * 60,
        "role": role,
        "username": user_info["username"],
        "user_email": user_info["email"],
        "permissions": {
            "can_upload_rule_books": role == "admin",
            "can_chunk_rules": role == "admin",
            "can_modify_rules": role == "admin",
            "can_upload_reports": True,
            "can_run_checks": True,
            "can_review_findings": True,
        },
    }


# -------------------------------------------------------------
# 10. REBUILD AI RAG KNOWLEDGE INDEX (Rules/ + DB Chunks)
# -------------------------------------------------------------
@router.post("/reindex-knowledge")
def reindex_regulatory_knowledge(db: Session = Depends(get_db)):
    """Indexes all uploaded rule books and Rules/ PDFs into the vector knowledge base."""
    from app.engines.knowledge_base import build_knowledge_index
    result = build_knowledge_index(db, include_source_rules_dir=True)
    return {"status": "success", **result}


@router.post("/learn-from-pdfs")
def learn_rules_endpoint():
    """Distills concrete verifiable rules from Rules/ PDFs into learned_rules.json using AI."""
    from app.engines.rule_learner import learn_rules_from_pdfs
    return learn_rules_from_pdfs(max_chunks_per_small_pdf=6)

import email
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, Document, ExtractedParameter, ChromatogramPeak, TLCRecord, Finding, VerificationCase, GMPMatrixItem
from app.engines.suite_engines import (
    analyze_stability_oot,
    compare_validation_protocol_report,
    extract_validation_clauses_from_bytes,
    get_default_gmp_matrix,
    get_suite_overview_payload,
    parse_stability_dataset,
)
from app.engines.rule_learner import get_learned_rules, review_learned_rule
from app.engines.knowledge_base import retrieve_relevant_clauses
from app.engines.cross_doc_engine import compare_case_documents
from app.extractors.pdf_extractor import extract_pdf_data
from app.engines.normalizer import normalize_field
from app.security import require_auth

router = APIRouter(prefix="/suite", tags=["suite"])

# In-memory GMP qualification register (persisted per session; easily backed by DB table)
_gmp_matrix_state = get_default_gmp_matrix()


class StabilityRequest(BaseModel):
    months: List[float]
    values: List[float]
    spec_limit: float = 0.5
    limit_type: str = "NMT"
    historical_values: Optional[List[float]] = None


class ValidationCompareRequest(BaseModel):
    protocol_clauses: List[dict]
    report_clauses: List[dict]


class GMPUpdateItem(BaseModel):
    requirement: str
    site: str
    sop: str
    records: str
    owner: str
    due_date: str
    evidence_ref: Optional[str] = None
    document_id: Optional[str] = None


class RuleReviewRequest(BaseModel):
    approval_status: str  # APPROVED, REJECTED, PENDING_REVIEW
    note: str = ""


class QualityEventRequest(BaseModel):
    event_type: str  # CAPA, CHANGE_CONTROL, DEVIATION
    title: str
    batch_number: str = ""
    severity: str = "MAJOR"
    owner: str = "QA Lead"
    description: str = ""
    module_domain: str = "BATCHING"


def _norm_domain(module_domain: Optional[str]) -> Optional[str]:
    if not module_domain:
        return None
    md = module_domain.strip().upper()
    if md in ("BATCH", "BATCHING"):
        return "BATCHING"
    if md == "ANDA":
        return "ANDA"
    if md in ("REGULATORY", "CDSCO"):
        return "CDSCO"
    return None


@router.get("/overview")
def suite_overview(module_domain: Optional[str] = None, db: Session = Depends(get_db)):
    dom = _norm_domain(module_domain)
    q_cases = db.query(VerificationCase)
    q_docs = db.query(Document)
    q_findings = db.query(Finding)
    q_logs = db.query(AuditLog).filter(AuditLog.action == "AI_DOCUMENT_VERIFICATION")
    if dom:
        q_cases = q_cases.filter(VerificationCase.module_domain == dom)
        q_docs = q_docs.filter(Document.module_domain == dom)
        q_findings = q_findings.filter(Finding.module_domain == dom)
        q_logs = q_logs.filter(AuditLog.module_domain == dom)

    cases_count = q_cases.count()
    docs_count = q_docs.count()
    total_findings = q_findings.count()
    critical_findings = q_findings.filter(Finding.severity == "CRITICAL").count()

    # Pull real verification runs logged in AuditLog (zero static/dummy data)
    recent_logs = q_logs.order_by(AuditLog.timestamp.desc()).limit(15).all()
    recent_docs = []
    for l in recent_logs:
        nv = l.new_value or {}
        recent_docs.append({
            "file_name": nv.get("file_name", "Document"),
            "document_type": nv.get("document_type", "COA"),
            "verdict": nv.get("verdict", "PASS"),
            "error_count": nv.get("error_count", 0),
            "ai_model": nv.get("ai_model", "qwen2.5:3b"),
            "timestamp": l.timestamp.isoformat(),
        })

    recent_findings_rows = q_findings.order_by(Finding.created_at.desc()).limit(8).all()
    recent_findings = [
        {"severity": f.severity, "text": f.description, "time": f.created_at.strftime("%Y-%m-%d %H:%M")}
        for f in recent_findings_rows
    ]

    return get_suite_overview_payload({
        "cases_count": cases_count,
        "docs_count": max(docs_count, len(recent_docs)),
        "total_findings": total_findings,
        "critical_findings": critical_findings,
        "recent_docs": recent_docs,
        "recent_findings": recent_findings,
    })


@router.post("/stability/analyze")
def stability_analyze(req: StabilityRequest):
    return analyze_stability_oot(
        time_points_months=req.months,
        values=req.values,
        spec_limit=req.spec_limit,
        limit_type=req.limit_type,
        historical_values=req.historical_values,
    )


@router.post("/validation/compare")
def validation_compare(req: ValidationCompareRequest):
    return compare_validation_protocol_report(req.protocol_clauses, req.report_clauses)


@router.get("/gmp/matrix")
def get_gmp_matrix(db: Session = Depends(get_db)):
    rows = db.query(GMPMatrixItem).order_by(GMPMatrixItem.requirement.asc()).all()
    if not rows:
        for item in get_default_gmp_matrix():
            db.add(GMPMatrixItem(**item))
        db.commit()
        rows = db.query(GMPMatrixItem).order_by(GMPMatrixItem.requirement.asc()).all()
    return {
        "items": [
            {
                "requirement": r.requirement,
                "site": r.site,
                "sop": r.sop,
                "records": r.records,
                "owner": r.owner,
                "due_date": r.due_date,
                "evidence_ref": r.evidence_ref,
                "document_id": r.document_id,
            }
            for r in rows
        ]
    }


@router.post("/gmp/matrix")
def update_gmp_item(item: GMPUpdateItem, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    payload = item.model_dump()
    existing = db.query(GMPMatrixItem).filter(GMPMatrixItem.requirement.ilike(item.requirement)).first()
    if existing:
        for k, v in payload.items():
            setattr(existing, k, v)
        action = "GMP_MATRIX_UPDATE"
        reason = item.evidence_ref or "Evidence-linked GMP matrix update"
    else:
        db.add(GMPMatrixItem(**payload))
        action = "GMP_MATRIX_ADD"
        reason = item.evidence_ref or "Evidence-linked GMP matrix item added"

    db.add(AuditLog(
        user_email=user.get("sub", "qa_analyst@adversiq.local"),
        action=action,
        entity_name="GMPMatrix",
        entity_id=item.requirement[:64],
        new_value=payload,
        justification_reason=reason,
    ))
    db.commit()
    return {"status": "updated" if existing else "added", "items": get_gmp_matrix(db)["items"]}


@router.get("/integrity/versions")
def get_integrity_versions(module_domain: Optional[str] = None, db: Session = Depends(get_db)):
    dom = _norm_domain(module_domain)
    q_docs = db.query(Document)
    q_logs = db.query(AuditLog)
    if dom:
        q_docs = q_docs.filter(Document.module_domain == dom)
        q_logs = q_logs.filter(AuditLog.module_domain == dom)
    docs = q_docs.order_by(Document.created_at.desc()).limit(50).all()
    logs = q_logs.order_by(AuditLog.timestamp.desc()).limit(50).all()
    return {
        "documents": [
            {
                "id": d.id,
                "file_name": d.file_name,
                "document_type": d.document_type,
                "version_number": d.version_number,
                "sha256": d.file_hash_sha256,
                "status": d.processing_status,
                "created_at": d.created_at.isoformat(),
            }
            for d in docs
        ],
        "audit_logs": [
            {
                "id": l.id,
                "user_email": l.user_email,
                "action": l.action,
                "entity_name": l.entity_name,
                "entity_id": l.entity_id,
                "justification_reason": l.justification_reason,
                "timestamp": l.timestamp.isoformat(),
            }
            for l in logs
        ],
    }


@router.get("/rules/search")
def search_rules_and_monographs(q: str = "", jurisdiction: str = "CDSCO", include_unapproved: bool = True):
    all_rules = get_learned_rules("CDSCO", include_unapproved=include_unapproved)
    q_low = q.strip().lower()
    if q_low:
        filtered = [
            r for r in all_rules
            if q_low in r.get("title", "").lower()
            or q_low in r.get("requirement", "").lower()
            or q_low in r.get("clause_citation", "").lower()
            or q_low in r.get("source_file", "").lower()
        ]
    else:
        filtered = all_rules

    verified_rules = [r for r in filtered if r.get("verification_status") == "VERIFIED"]
    inferred_rules = [r for r in filtered if r.get("verification_status") != "VERIFIED"]
    rag_hits = retrieve_relevant_clauses(q or "Assay monograph specification", jurisdiction="CDSCO", top_k=5) if q_low else []
    return {
        "jurisdiction": "CDSCO",
        "total_learned": len(all_rules),
        "counts": {
            "total": len(all_rules),
            "verified": sum(1 for r in all_rules if r.get("verification_status") == "VERIFIED"),
            "inferred": sum(1 for r in all_rules if r.get("verification_status") != "VERIFIED"),
            "approved": sum(1 for r in all_rules if r.get("approval_status") == "APPROVED"),
            "pending": sum(1 for r in all_rules if r.get("approval_status") == "PENDING_REVIEW"),
        },
        "matches": filtered[:40],
        "verified_rules": verified_rules[:30],
        "inferred_rules": inferred_rules[:30],
        "rag_passages": rag_hits,
    }


@router.post("/rules/{rule_id}/review")
def review_rule_endpoint(rule_id: str, req: RuleReviewRequest, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    updated = review_learned_rule(
        rule_id=rule_id,
        approval_status=req.approval_status,
        reviewer=user.get("sub", "qa_reviewer"),
        note=req.note,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Rule not found.")
    db.add(AuditLog(
        user_email=user.get("sub", "qa_reviewer"),
        action="RULE_GOVERNANCE_REVIEW",
        entity_name="LearnedRule",
        entity_id=rule_id,
        new_value={"approval_status": updated["approval_status"], "note": req.note},
        justification_reason=req.note or f"Rule {req.approval_status}",
    ))
    db.commit()
    return {"status": "success", "rule": updated}


@router.get("/batches")
def list_batch_workspaces(module_domain: Optional[str] = None, db: Session = Depends(get_db)):
    dom = _norm_domain(module_domain)
    q_cases = db.query(VerificationCase)
    if dom:
        q_cases = q_cases.filter(VerificationCase.module_domain == dom)
    cases = q_cases.order_by(VerificationCase.created_at.desc()).limit(50).all()
    out = []
    for c in cases:
        doc_cnt = db.query(Document).filter(Document.case_id == c.id).count()
        f_cnt = db.query(Finding).filter(Finding.case_id == c.id).count()
        out.append({
            "id": c.id,
            "case_number": c.case_number,
            "product_name": c.product_name,
            "batch_number": c.batch_number,
            "status": c.status,
            "doc_count": doc_cnt,
            "finding_count": f_cnt,
            "created_at": c.created_at.isoformat(),
        })
    return {"batches": out}


@router.get("/batch/{case_id}/workspace")
def get_batch_workspace(case_id: str, db: Session = Depends(get_db)):
    c = db.query(VerificationCase).filter(VerificationCase.id == case_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Batch workspace not found.")
    docs = db.query(Document).filter(Document.case_id == c.id).order_by(Document.created_at.desc()).all()
    doc_ids = [d.id for d in docs]
    params = db.query(ExtractedParameter).filter(ExtractedParameter.document_id.in_(doc_ids)).all() if doc_ids else []
    peaks = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id.in_(doc_ids)).all() if doc_ids else []
    findings = db.query(Finding).filter(Finding.case_id == c.id).order_by(Finding.created_at.desc()).all()

    return {
        "batch": {
            "id": c.id,
            "case_number": c.case_number,
            "product_name": c.product_name,
            "batch_number": c.batch_number,
            "status": c.status,
            "created_at": c.created_at.isoformat(),
        },
        "files": [
            {
                "id": d.id,
                "file_name": d.file_name,
                "document_type": d.document_type,
                "file_format": d.file_format,
                "page_count": d.page_count,
                "sha256": d.file_hash_sha256,
                "status": d.processing_status,
                "created_at": d.created_at.isoformat(),
            }
            for d in docs
        ],
        "extracted": [
            {
                "document_id": p.document_id,
                "canonical_key": p.canonical_key,
                "raw_key": p.raw_key,
                "raw_value": p.raw_value,
                "numeric_value": p.normalized_numeric_value,
                "unit": p.unit,
                "page_number": p.page_number,
            }
            for p in params[:120]
        ],
        "peaks_count": len(peaks),
        "findings": [
            {
                "finding_id": f.id,
                "check": f.rule_id,
                "category": f.category,
                "observed": f.value_a or f.description[:100],
                "criterion_source": f.value_b or "CDSCO / Schedule M",
                "status": f.status,
                "severity": f.severity,
                "doc_name": f.doc_a_name,
                "page": f.doc_a_page,
                "reasoning": f.decision_impact or f.description,
                "reviewer_comment": f.reviewer_comment,
            }
            for f in findings
        ],
    }


@router.post("/batch/{case_id}/cross-doc")
def run_batch_cross_doc(case_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    docs = db.query(Document).filter(Document.case_id == case_id).all()
    if len(docs) < 2:
        raise HTTPException(status_code=400, detail="Batch workspace needs at least 2 uploaded documents for cross-document comparison.")
    docs_payload = []
    for d in docs:
        params = db.query(ExtractedParameter).filter(ExtractedParameter.document_id == d.id).all()
        peaks = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id == d.id).all()
        tlcs = db.query(TLCRecord).filter(TLCRecord.document_id == d.id).all()
        docs_payload.append({
            "id": d.id,
            "file_name": d.file_name,
            "document_type": d.document_type,
            "parameters": [
                {
                    "canonical_key": p.canonical_key,
                    "raw_key": p.raw_key,
                    "raw_value": p.raw_value,
                    "normalized_numeric_value": p.normalized_numeric_value,
                    "unit": p.unit,
                    "page_number": p.page_number,
                }
                for p in params
            ],
            "peaks": [{"peak_name": pk.peak_name, "peak_area": pk.peak_area, "retention_time": pk.retention_time} for pk in peaks],
            "tlc_records": [{"calculated_rf": t.calculated_rf, "reported_rf": t.reported_rf} for t in tlcs],
        })
    findings = compare_case_documents(docs_payload, jurisdiction="CDSCO")
    return {
        "documents_compared": [{"file_name": d["file_name"], "document_type": d["document_type"], "params": len(d["parameters"])} for d in docs_payload],
        "conflict_count": len(findings),
        "findings": findings,
    }


@router.post("/stability/import")
async def stability_import_dataset(request: Request, spec_limit: float = 0.5, limit_type: str = "NMT", user: dict = Depends(require_auth)):
    content_type = request.headers.get("content-type", "")
    body = await request.body()
    header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    msg = email.message_from_bytes(header_bytes + body)
    fname = "stability.csv"
    contents = b""
    for part in msg.get_payload():
        if isinstance(part, str):
            continue
        if part.get_filename():
            fname = part.get_filename()
            contents = part.get_payload(decode=True) or b""
            break
    if not contents:
        raise HTTPException(status_code=400, detail="No CSV/XLSX dataset file provided.")
    parsed = parse_stability_dataset(contents, fname)
    if parsed["row_count"] < 2:
        raise HTTPException(status_code=400, detail="Dataset must contain at least 2 rows with (Month, Value).")
    analysis = analyze_stability_oot(parsed["months"], parsed["values"], spec_limit=spec_limit, limit_type=limit_type)
    analysis["imported_file"] = fname
    return analysis


@router.post("/validation/upload-compare")
async def validation_upload_compare(request: Request, user: dict = Depends(require_auth)):
    import asyncio
    content_type = request.headers.get("content-type", "")
    body = await request.body()
    header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    msg = email.message_from_bytes(header_bytes + body)
    proto_bytes, proto_name = b"", "protocol.pdf"
    rep_bytes, rep_name = b"", "report.pdf"
    for part in msg.get_payload():
        if isinstance(part, str):
            continue
        field = part.get_param("name", header="content-disposition")
        if field == "protocol_file" and part.get_filename():
            proto_name = part.get_filename()
            proto_bytes = part.get_payload(decode=True) or b""
        elif field == "report_file" and part.get_filename():
            rep_name = part.get_filename()
            rep_bytes = part.get_payload(decode=True) or b""
    if not proto_bytes or not rep_bytes:
        raise HTTPException(status_code=400, detail="Upload both protocol_file and report_file.")
    proto_clauses = await asyncio.to_thread(extract_validation_clauses_from_bytes, proto_bytes, proto_name)
    rep_clauses = await asyncio.to_thread(extract_validation_clauses_from_bytes, rep_bytes, rep_name)
    res = compare_validation_protocol_report(proto_clauses, rep_clauses)
    res["protocol_file"] = proto_name
    res["report_file"] = rep_name
    return res


@router.get("/quality/events")
def list_quality_events(event_type: str = "", module_domain: Optional[str] = None, db: Session = Depends(get_db)):
    dom = _norm_domain(module_domain)
    q = db.query(AuditLog).filter(AuditLog.entity_name == "QualityEvent")
    if dom:
        q = q.filter(AuditLog.module_domain == dom)
    logs = q.order_by(AuditLog.timestamp.desc()).limit(50).all()
    items = []
    for l in logs:
        nv = l.new_value or {}
        et = nv.get("event_type", "DEVIATION")
        if event_type and et.upper() != event_type.upper():
            continue
        items.append({
            "id": l.entity_id,
            "event_type": et,
            "title": nv.get("title", l.justification_reason or ""),
            "batch_number": nv.get("batch_number", ""),
            "severity": nv.get("severity", "MAJOR"),
            "owner": nv.get("owner", l.user_email),
            "status": nv.get("status", "OPEN"),
            "timestamp": l.timestamp.isoformat(),
        })
    return {"items": items}


@router.post("/quality/events")
def create_quality_event(req: QualityEventRequest, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    import uuid
    eid = f"{req.event_type[:3].upper()}-{uuid.uuid4().hex[:6].upper()}"
    payload = {
        "event_type": req.event_type.upper(),
        "title": req.title,
        "batch_number": req.batch_number,
        "severity": req.severity,
        "owner": req.owner,
        "status": "OPEN",
        "description": req.description,
    }
    dom = _norm_domain(req.module_domain) or "BATCHING"
    db.add(AuditLog(
        user_email=user.get("sub", "qa_analyst@adversiq.local"),
        module_domain=dom,
        action=f"QUALITY_{req.event_type.upper()}_CREATED",
        entity_name="QualityEvent",
        entity_id=eid,
        new_value=payload,
        justification_reason=req.description or req.title,
    ))
    db.commit()
    return {"status": "created", "id": eid, **payload}


@router.post("/cross-doc/compare")
async def cross_document_compare(request: Request, jurisdiction: str = "CDSCO", user: dict = Depends(require_auth)):
    """
    Accepts 2+ multipart files (e.g., COA + HPLC + BMR), extracts parameters deterministically,
    and runs cross_doc_engine.compare_case_documents across them.
    """
    import asyncio
    import os
    import tempfile

    content_type = request.headers.get("content-type", "")
    body = await request.body()
    header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    msg = email.message_from_bytes(header_bytes + body)

    docs_payload = []
    idx = 0
    for part in msg.get_payload():
        if isinstance(part, str):
            continue
        fname = part.get_filename()
        if not fname:
            continue
        idx += 1
        contents = part.get_payload(decode=True) or b""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            tmp.write(contents)
            tmp_path = tmp.name
        try:
            ext = await asyncio.to_thread(extract_pdf_data, tmp_path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        norm_params = []
        for p in ext.get("parameters", []):
            norm = normalize_field(p["raw_key"], p["raw_value"])
            norm_params.append({**p, **norm})

        doc_type = "HPLC_REPORT" if "hplc" in fname.lower() else ("BMR" if "bmr" in fname.lower() else "COA")
        docs_payload.append({
            "id": f"doc_{idx}",
            "file_name": fname,
            "document_type": doc_type,
            "parameters": norm_params,
            "peaks": ext.get("peaks", []),
            "tlc_records": ext.get("tlc_records", []),
        })

    if len(docs_payload) < 2:
        raise HTTPException(status_code=400, detail="Upload at least 2 documents to run cross-document reconciliation.")

    findings = await asyncio.to_thread(compare_case_documents, docs_payload, jurisdiction)
    return {
        "documents_compared": [{"file_name": d["file_name"], "document_type": d["document_type"], "params": len(d["parameters"])} for d in docs_payload],
        "conflict_count": len(findings),
        "findings": findings,
    }

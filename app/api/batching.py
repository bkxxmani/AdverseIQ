import csv
import hashlib
import io
import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from fpdf import FPDF
from openpyxl import Workbook
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.documents import ingest_file_bytes_async
from app.database import get_db
from app.engines.batch_verification_engine import (
    TEN_BATCH_MODULES,
    compute_yield_reconciliation,
    run_ten_module_batch_evaluation,
)
from app.engines.ai_explainer import explain_findings_sync
from app.models import (
    AuditLog,
    BatchModuleDocument,
    BatchProductProject,
    BatchRegistration,
    ChromatogramPeak,
    Document,
    ExtractedParameter,
    TLCRecord,
)
from app.security import authenticate_user, require_admin, require_auth

router = APIRouter(prefix="/batching", tags=["batching"])


class CustomProductRule(BaseModel):
    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=200)
    parameter: str = Field(..., min_length=1, max_length=100)
    operator: str = Field(default="RANGE")
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    threshold_value: Optional[float] = None
    text_requirement: Optional[str] = None
    severity: str = Field(default="CRITICAL")


class BatchProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    product_code: Optional[str] = None
    dosage_form: str = Field(default="Tablet")
    strength: Optional[str] = None
    master_formula_ref: Optional[str] = None
    description: Optional[str] = None
    custom_rules: List[CustomProductRule] = Field(default_factory=list)


class BatchProjectRulesUpdate(BaseModel):
    custom_rules: List[CustomProductRule]


class BatchRegistrationCreate(BaseModel):
    batch_number: str = Field(..., min_length=1, max_length=100)
    batch_size: Optional[str] = None
    mfg_date: Optional[str] = None
    expiry_date: Optional[str] = None
    mfg_site: Optional[str] = None
    master_formula_ref: Optional[str] = None


class ReconciliationUpdate(BaseModel):
    theoretical_yield: float = 0.0
    actual_yield: float = 0.0
    rejected_quantity: float = 0.0
    recorded_losses: float = 0.0
    material_consumption: str = ""
    packaging_material_reconciliation: str = ""


class QADispositionRequest(BaseModel):
    final_disposition: str  # "Approved for Release" | "Rejected" | "On Hold"
    qa_comments: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


def _normalize_rules(rules: List[CustomProductRule]) -> List[Dict[str, Any]]:
    out = []
    for r in rules:
        d = r.model_dump()
        if not d.get("id"):
            d["id"] = f"PR-{uuid.uuid4().hex[:8].upper()}"
        out.append(d)
    return out


def _init_module_states() -> List[Dict[str, Any]]:
    return [
        {
            "module_code": m["code"],
            "module_name": m["name"],
            "documents_received": [],
            "checks_performed": 0,
            "passed": 0,
            "failed": 0,
            "review_required": 0,
            "missing_records": 0,
            "verification_status": "Not Started",
            "assigned_reviewer": "-",
            "completion_date": "-",
        }
        for m in TEN_BATCH_MODULES
    ]


def _assemble_batch_dashboard(batch: BatchRegistration, db: Session) -> Dict[str, Any]:
    docs = db.query(BatchModuleDocument).filter(BatchModuleDocument.batch_id == batch.id).order_by(BatchModuleDocument.created_at.asc()).all()
    doc_ids = [d.document_id for d in docs]

    params_rows = db.query(ExtractedParameter).filter(ExtractedParameter.document_id.in_(doc_ids)).all() if doc_ids else []
    peaks_rows = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id.in_(doc_ids)).all() if doc_ids else []
    tlc_rows = db.query(TLCRecord).filter(TLCRecord.document_id.in_(doc_ids)).all() if doc_ids else []

    doc_name_map = {d.document_id: d.file_name for d in docs}
    analytical_results = []
    for pk in peaks_rows:
        suit_ok = (pk.theoretical_plates or 2500) >= 2000 and (pk.tailing_factor or 1.0) <= 2.0
        analytical_results.append({
            "sample_id": pk.peak_name,
            "test_name": "HPLC Assay / System Suitability",
            "method_reference": "USP <621> / IP",
            "specification": "N >= 2000, T <= 2.0",
            "actual_result": f"Area={pk.peak_area}, RT={pk.retention_time} min",
            "unit": "uV*s / min",
            "instrument_id": "HPLC-SYS-01",
            "analyst_details": batch.registered_by,
            "system_suitability": f"N={pk.theoretical_plates}, T={pk.tailing_factor} ({'PASS' if suit_ok else 'FAIL'})",
            "original_report": doc_name_map.get(pk.document_id, "-"),
            "raw_instrument_ref": f"DOC-{pk.document_id[:8]}",
            "reviewer_comments": "",
            "final_test_status": "Passed" if suit_ok else "Failed",
        })
    for t in tlc_rows:
        tlc_ok = (t.delta_rf or 0.0) <= 0.01
        analytical_results.append({
            "sample_id": t.sample_id or batch.batch_number,
            "test_name": "TLC / HPTLC Rf Verification",
            "method_reference": "IP / Schedule M TLC",
            "specification": "Delta Rf <= 0.01",
            "actual_result": f"Calc Rf={t.calculated_rf}, Rep Rf={t.reported_rf}",
            "unit": "Rf",
            "instrument_id": "TLC-CAM-01",
            "analyst_details": batch.registered_by,
            "system_suitability": f"Solvent front {t.solvent_front_distance_mm} mm",
            "original_report": doc_name_map.get(t.document_id, "-"),
            "raw_instrument_ref": f"DOC-{t.document_id[:8]}",
            "reviewer_comments": "",
            "final_test_status": "Passed" if tlc_ok else "Failed",
        })

    # Pull quality events (CAPA / Deviation / OOS) linked to this batch_number
    q_logs = (
        db.query(AuditLog)
        .filter(AuditLog.action == "QUALITY_EVENT_CREATED")
        .order_by(AuditLog.timestamp.desc())
        .all()
    )
    investigations = []
    for ql in q_logs:
        nv = ql.new_value or {}
        if (nv.get("batch_number") or "").strip().lower() == batch.batch_number.strip().lower():
            investigations.append({
                "event_id": ql.entity_id,
                "event_type": nv.get("event_type", "DEVIATION"),
                "title": nv.get("title", ""),
                "investigation_status": nv.get("status", "OPEN"),
                "root_cause": nv.get("description", ""),
                "capa_reference": ql.entity_id if nv.get("event_type") == "CAPA" else "-",
                "responsible_person": nv.get("owner", "QA Lead"),
                "due_date": "-",
                "effectiveness_verification": "Pending",
                "qa_approval_status": "QA Approval Pending",
            })

    # Collect detailed findings from module evaluation or latest snapshot
    findings = []
    for d in docs:
        for idx, f in enumerate(d.findings_snapshot or [], 1):
            findings.append({
                "finding_id": f.get("finding_id") or f"F-{d.module_code}-{idx}",
                "batch_id": batch.batch_number,
                "module_name": f"{d.module_code}: {d.module_name}",
                "document_name": d.file_name,
                "document_id": d.document_id,
                "page_number": f.get("doc_a_page", 1),
                "bbox": f.get("bbox"),
                "block_id": f.get("block_id"),
                "field_checked": f.get("sub_index") or f.get("category", "Compliance"),
                "expected": f.get("value_b") or "Requirement",
                "actual": f.get("value_a") or f.get("description", ""),
                "difference": f.get("reason") or f.get("description", ""),
                "severity": f.get("severity", "MAJOR"),
                "evidence_reference": f.get("rule_clause") or f.get("rule_id", ""),
                "ai_confidence": 0.9 if str(f.get("rule_id", "")).startswith("AI_") else None,
                "source_type": f.get("source_type", "DETERMINISTIC_RULE"),
                "recommended_action": f.get("rectification") or "Attach supporting evidence.",
                "responsible_person": batch.registered_by,
                "review_status": "Review Required",
            })

    reconciliation = batch.reconciliation_data or compute_yield_reconciliation({})
    module_states = batch.module_states or _init_module_states()
    missing_docs = [m["module_name"] for m in module_states if m.get("verification_status") == "Missing Information"]
    critical_unresolved = sum(1 for f in findings if f.get("severity") == "CRITICAL")

    qa_signoff = batch.qa_signoff or {
        "overall_verification_status": batch.overall_status,
        "critical_unresolved_findings": critical_unresolved,
        "open_investigations": len([i for i in investigations if i["investigation_status"] != "CLOSED"]),
        "pending_capas": len([i for i in investigations if i["event_type"] == "CAPA" and i["investigation_status"] != "CLOSED"]),
        "missing_mandatory_documents": missing_docs,
        "qa_reviewer_comments": "",
        "final_disposition": batch.overall_status,
        "authorized_qa_signatory": None,
        "e_signature_hash": None,
        "signed_at": None,
    }

    return {
        "identification": {
            "id": batch.id,
            "project_id": batch.project_id,
            "batch_number": batch.batch_number,
            "product_name": batch.product_name,
            "product_code": batch.product_code,
            "dosage_form": batch.dosage_form,
            "strength": batch.strength,
            "batch_size": batch.batch_size,
            "mfg_date": batch.mfg_date,
            "expiry_date": batch.expiry_date,
            "mfg_site": batch.mfg_site,
            "master_formula_ref": batch.master_formula_ref,
            "registered_by": batch.registered_by,
            "created_at": batch.created_at.isoformat(),
            "overall_status": batch.overall_status,
        },
        "module_summary": module_states,
        "detailed_findings": findings,
        "analytical_results": analytical_results,
        "investigations": investigations,
        "reconciliation": reconciliation,
        "qa_assessment": qa_signoff,
        "documents": [
            {
                "id": d.id,
                "document_id": d.document_id,
                "module_code": d.module_code,
                "module_name": d.module_name,
                "file_name": d.file_name,
                "sha256": d.file_hash_sha256,
                "uploaded_by": d.uploaded_by,
                "created_at": d.created_at.isoformat(),
            }
            for d in docs
        ],
        "notice": "Verification support only. Final batch release remains the responsibility of the authorized QA function.",
    }


@router.get("/projects")
def list_projects(db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    projs = db.query(BatchProductProject).order_by(BatchProductProject.created_at.desc()).all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "product_code": p.product_code,
            "dosage_form": p.dosage_form,
            "strength": p.strength,
            "master_formula_ref": p.master_formula_ref,
            "description": p.description,
            "custom_rules": p.custom_rules or [],
            "batch_count": len(p.batches or []),
            "created_at": p.created_at.isoformat(),
        }
        for p in projs
    ]


@router.post("/projects")
def create_project(req: BatchProjectCreate, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    proj = BatchProductProject(
        name=req.name.strip(),
        product_code=req.product_code,
        dosage_form=req.dosage_form,
        strength=req.strength,
        master_formula_ref=req.master_formula_ref,
        description=req.description,
        custom_rules=_normalize_rules(req.custom_rules),
        created_by=user.get("sub", "analyst"),
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="BATCHING",
        action="CREATE_BATCH_PROJECT",
        entity_name="BatchProductProject",
        entity_id=proj.id,
        new_value={"name": proj.name, "rules": len(proj.custom_rules or [])},
        justification_reason="Created modular product batching project",
    ))
    db.commit()
    return {
        "id": proj.id,
        "name": proj.name,
        "product_code": proj.product_code,
        "dosage_form": proj.dosage_form,
        "strength": proj.strength,
        "master_formula_ref": proj.master_formula_ref,
        "custom_rules": proj.custom_rules or [],
        "batches": [],
    }


@router.put("/projects/{project_id}/rules")
def update_project_rules(project_id: str, req: BatchProjectRulesUpdate, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    proj = db.query(BatchProductProject).filter(BatchProductProject.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Product project not found")
    old_cnt = len(proj.custom_rules or [])
    new_rules = _normalize_rules(req.custom_rules)
    proj.custom_rules = new_rules
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="BATCHING",
        action="UPDATE_BATCH_PROJECT_RULES",
        entity_name="BatchProductProject",
        entity_id=proj.id,
        previous_value={"rule_count": old_cnt},
        new_value={"rule_count": len(new_rules)},
        justification_reason="Updated custom product rules",
    ))
    db.commit()
    return {"status": "updated", "custom_rules": new_rules}


@router.get("/projects/{project_id}/batches")
def list_project_batches(project_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    proj = db.query(BatchProductProject).filter(BatchProductProject.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Product project not found")
    batches = db.query(BatchRegistration).filter(BatchRegistration.project_id == project_id).order_by(BatchRegistration.created_at.desc()).all()
    return {
        "project": {
            "id": proj.id,
            "name": proj.name,
            "product_code": proj.product_code,
            "dosage_form": proj.dosage_form,
            "strength": proj.strength,
            "master_formula_ref": proj.master_formula_ref,
            "custom_rules": proj.custom_rules or [],
        },
        "batches": [
            {
                "id": b.id,
                "batch_number": b.batch_number,
                "overall_status": b.overall_status,
                "mfg_date": b.mfg_date,
                "expiry_date": b.expiry_date,
                "doc_count": len(b.batch_docs or []),
                "created_at": b.created_at.isoformat(),
            }
            for b in batches
        ],
    }


@router.post("/projects/{project_id}/batches")
def register_batch(project_id: str, req: BatchRegistrationCreate, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    proj = db.query(BatchProductProject).filter(BatchProductProject.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Product project not found")
    existing = db.query(BatchRegistration).filter(BatchRegistration.batch_number == req.batch_number.strip()).first()
    if existing:
        raise HTTPException(status_code=400, detail="Batch number already registered.")

    batch = BatchRegistration(
        project_id=proj.id,
        batch_number=req.batch_number.strip(),
        product_name=proj.name,
        product_code=proj.product_code,
        dosage_form=proj.dosage_form,
        strength=proj.strength,
        batch_size=req.batch_size,
        mfg_date=req.mfg_date,
        expiry_date=req.expiry_date,
        mfg_site=req.mfg_site,
        master_formula_ref=req.master_formula_ref or proj.master_formula_ref,
        registered_by=user.get("sub", "analyst"),
        overall_status="Not Started",
        module_states=_init_module_states(),
        reconciliation_data=compute_yield_reconciliation({}),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)

    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="BATCHING",
        action="REGISTER_BATCH",
        entity_name="BatchRegistration",
        entity_id=batch.id,
        new_value={"batch_number": batch.batch_number, "product": batch.product_name},
        justification_reason="Registered manufacturing batch for 10-module verification",
    ))
    db.commit()
    return _assemble_batch_dashboard(batch, db)


@router.get("/batches/{batch_id}")
def get_batch_dashboard(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    return _assemble_batch_dashboard(batch, db)


@router.post("/batches/{batch_id}/upload")
async def upload_batch_module_document(
    batch_id: str,
    module_code: str = Form(...),
    document_type: str = Form("AUTO"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: dict = Depends(require_auth),
):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")

    mod_meta = next((m for m in TEN_BATCH_MODULES if m["code"] == module_code.upper()), None)
    if not mod_meta:
        raise HTTPException(status_code=400, detail=f"Invalid module code: {module_code}")

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    ingest_res = await ingest_file_bytes_async(
        filename=file.filename or "batch_doc.pdf",
        contents=contents,
        document_type=document_type,
        case_id=None,
        db=db,
        jurisdiction="BATCH",
        module_domain="BATCHING",
    )

    doc_id = ingest_res.get("document_id")
    if not doc_id:
        raise HTTPException(status_code=500, detail="Document persistence failed.")

    bdoc = BatchModuleDocument(
        batch_id=batch.id,
        document_id=doc_id,
        module_code=mod_meta["code"],
        module_name=mod_meta["name"],
        file_name=file.filename or "batch_doc.pdf",
        file_hash_sha256=ingest_res.get("sha256", ""),
        findings_snapshot=ingest_res.get("compiler_diagnostics", {}).get("diagnostics", []),
        uploaded_by=user.get("sub", "analyst"),
    )
    db.add(bdoc)
    batch.overall_status = "In Progress"
    db.commit()

    return {
        "status": "uploaded",
        "batch_id": batch.id,
        "module_code": mod_meta["code"],
        "document_id": doc_id,
        "ingest": ingest_res,
    }


@router.put("/batches/{batch_id}/reconciliation")
def update_batch_reconciliation(
    batch_id: str,
    req: ReconciliationUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(require_auth),
):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")

    old_rec = batch.reconciliation_data or {}
    new_rec = compute_yield_reconciliation(req.model_dump())
    batch.reconciliation_data = new_rec
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="BATCHING",
        action="UPDATE_BATCH_RECONCILIATION",
        entity_name="BatchRegistration",
        entity_id=batch.id,
        previous_value=old_rec,
        new_value=new_rec,
        justification_reason="Updated batch yield and material reconciliation",
    ))
    db.commit()
    return new_rec


@router.post("/batches/{batch_id}/verify")
def verify_batch_all_modules(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    proj = db.query(BatchProductProject).filter(BatchProductProject.id == batch.project_id).first()

    docs = db.query(BatchModuleDocument).filter(BatchModuleDocument.batch_id == batch.id).all()
    doc_ids = [d.document_id for d in docs]
    doc_name_map = {d.document_id: d.file_name for d in docs}

    params = db.query(ExtractedParameter).filter(ExtractedParameter.document_id.in_(doc_ids)).all() if doc_ids else []
    param_dicts = [
        {
            "canonical_key": p.canonical_key,
            "raw_key": p.raw_key,
            "raw_value": p.raw_value,
            "normalized_numeric_value": p.normalized_numeric_value,
            "page_number": p.page_number,
            "document_name": doc_name_map.get(p.document_id, "Document"),
        }
        for p in params
    ]

    q_logs = db.query(AuditLog).filter(AuditLog.action == "QUALITY_EVENT_CREATED").all()
    open_events = [
        {**(ql.new_value or {}), "id": ql.entity_id}
        for ql in q_logs
        if ((ql.new_value or {}).get("batch_number") or "").strip().lower() == batch.batch_number.strip().lower()
    ]

    mod_docs_payload = [
        {
            "module_code": d.module_code,
            "module_name": d.module_name,
            "file_name": d.file_name,
            "findings_snapshot": d.findings_snapshot or [],
        }
        for d in docs
    ]

    result = run_ten_module_batch_evaluation(
        batch_record={
            "batch_number": batch.batch_number,
            "product_name": batch.product_name,
            "mfg_date": batch.mfg_date,
            "expiry_date": batch.expiry_date,
            "mfg_site": batch.mfg_site,
        },
        module_docs=mod_docs_payload,
        custom_rules=(proj.custom_rules or []) if proj else [],
        all_extracted_params=param_dicts,
        reconciliation=batch.reconciliation_data or compute_yield_reconciliation({}),
        open_quality_events=open_events,
        reviewer_name=user.get("sub", "analyst"),
    )

    explained_findings, ai_exec_summary = explain_findings_sync(
        result["detailed_findings"],
        domain="BATCHING",
        context_snippet=f"Product: {batch.product_name}, Batch: {batch.batch_number}, Site: {batch.mfg_site or '-'}",
    )

    batch.module_states = result["module_states"]
    batch.overall_status = result["overall_status"]
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="BATCHING",
        action="RUN_TEN_MODULE_BATCH_VERIFICATION",
        entity_name="BatchRegistration",
        entity_id=batch.id,
        new_value={"overall_status": batch.overall_status, "findings": len(explained_findings)},
        justification_reason="Executed 10-module deterministic batch verification",
    ))
    db.commit()

    dashboard = _assemble_batch_dashboard(batch, db)
    dashboard["detailed_findings"] = explained_findings + dashboard["detailed_findings"]
    dashboard["ai_summary"] = ai_exec_summary
    return dashboard


@router.post("/batches/{batch_id}/dispose")
def qa_dispose_batch(
    batch_id: str,
    req: QADispositionRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Authorized QA E-Signature Gate.
    Requires admin/QA role + password re-authentication.
    Blocks 'Approved for Release' if critical findings, open investigations, or missing mandatory docs exist.
    """
    auth_ok = authenticate_user(user.get("sub", ""), req.password)
    if not auth_ok:
        raise HTTPException(status_code=401, detail="Electronic signature failed: invalid password.")

    allowed = {"Approved for Release", "Rejected", "On Hold"}
    if req.final_disposition not in allowed:
        raise HTTPException(status_code=400, detail=f"Invalid disposition. Choose from {sorted(allowed)}.")

    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")

    dash = _assemble_batch_dashboard(batch, db)
    qa_ctx = dash["qa_assessment"]
    if req.final_disposition == "Approved for Release":
        if qa_ctx["critical_unresolved_findings"] > 0 or qa_ctx["open_investigations"] > 0 or qa_ctx["missing_mandatory_documents"]:
            raise HTTPException(
                status_code=409,
                detail="Cannot approve for release: critical findings, open investigations, or missing mandatory documents remain."
            )

    signed_at = datetime.utcnow().isoformat()
    sig_raw = f"{batch.id}|{batch.batch_number}|{req.final_disposition}|{user.get('sub')}|{signed_at}"
    sig_hash = hashlib.sha256(sig_raw.encode("utf-8")).hexdigest()

    old_status = batch.overall_status
    batch.overall_status = req.final_disposition
    batch.qa_signoff = {
        **qa_ctx,
        "overall_verification_status": req.final_disposition,
        "qa_reviewer_comments": req.qa_comments,
        "final_disposition": req.final_disposition,
        "authorized_qa_signatory": user.get("email") or user.get("sub"),
        "e_signature_hash": sig_hash,
        "signed_at": signed_at,
    }
    db.add(AuditLog(
        user_email=user.get("email", "admin_regulatory_lead@adversiq.local"),
        module_domain="BATCHING",
        action="QA_BATCH_DISPOSITION_ESIGN",
        entity_name="BatchRegistration",
        entity_id=batch.id,
        previous_value={"overall_status": old_status},
        new_value={"overall_status": req.final_disposition, "e_signature_hash": sig_hash},
        justification_reason=req.qa_comments,
    ))
    db.commit()
    return _assemble_batch_dashboard(batch, db)


# =========================================================================
# 6 REQUIRED BATCH REPORT EXPORTS
# =========================================================================

@router.get("/batches/{batch_id}/export/pdf")
def export_batch_consolidated_pdf(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    dash = _assemble_batch_dashboard(batch, db)
    ident = dash["identification"]

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, f"AdversIQ Pro - Consolidated Batch Verification Report", ln=True)
    pdf.set_font("Helvetica", size=10)
    pdf.cell(0, 7, f"Batch ID: {ident['batch_number']} | Product: {ident['product_name']} | Status: {ident['overall_status']}", ln=True)
    pdf.cell(0, 7, f"Mfg Site: {ident.get('mfg_site') or '-'} | Mfg Date: {ident.get('mfg_date') or '-'} | Expiry: {ident.get('expiry_date') or '-'}", ln=True)
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, "10-Module Verification Summary", ln=True)
    pdf.set_font("Helvetica", size=9)
    for m in dash["module_summary"]:
        pdf.cell(0, 6, f"{m['module_code']} {m['module_name']}: {m['verification_status']} (Pass: {m['passed']}, Fail: {m['failed']}, Missing: {m['missing_records']})", ln=True)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, f"Detailed Findings ({len(dash['detailed_findings'])})", ln=True)
    pdf.set_font("Helvetica", size=9)
    for f in dash["detailed_findings"][:30]:
        pdf.multi_cell(0, 5, f"[{f['severity']}] {f['module_name']} | {f['field_checked']}: {f['difference']} -> Action: {f['recommended_action']}")

    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(0, 5, dash["notice"])

    raw_out = pdf.output(dest="S")
    pdf_bytes = raw_out.encode("latin-1") if isinstance(raw_out, str) else bytes(raw_out)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=Batch_Verification_{ident['batch_number']}.pdf"},
    )


@router.get("/batches/{batch_id}/export/excel")
def export_batch_findings_excel(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    dash = _assemble_batch_dashboard(batch, db)

    wb = Workbook()
    ws = wb.active
    ws.title = "Findings Register"
    ws.append([
        "Finding ID", "Batch ID", "Module", "Document", "Page",
        "Field Checked", "Expected", "Actual", "Difference",
        "Severity", "Source", "Recommended Action", "Review Status"
    ])
    for f in dash["detailed_findings"]:
        ws.append([
            f["finding_id"], f["batch_id"], f["module_name"], f["document_name"], f["page_number"],
            f["field_checked"], f["expected"], f["actual"], f["difference"],
            f["severity"], f["source_type"], f["recommended_action"], f["review_status"]
        ])

    ws2 = wb.create_sheet("10-Module Summary")
    ws2.append(["Code", "Module", "Checks", "Passed", "Failed", "Missing", "Status", "Reviewer", "Completed"])
    for m in dash["module_summary"]:
        ws2.append([
            m["module_code"], m["module_name"], m["checks_performed"], m["passed"],
            m["failed"], m["missing_records"], m["verification_status"], m["assigned_reviewer"], m["completion_date"]
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=Batch_Findings_{batch.batch_number}.xlsx"},
    )


@router.get("/batches/{batch_id}/export/csv")
def export_batch_findings_csv(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    dash = _assemble_batch_dashboard(batch, db)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Finding ID", "Batch ID", "Module", "Document", "Page", "Field", "Expected", "Actual", "Severity", "Action"])
    for f in dash["detailed_findings"]:
        w.writerow([f["finding_id"], f["batch_id"], f["module_name"], f["document_name"], f["page_number"], f["field_checked"], f["expected"], f["actual"], f["severity"], f["recommended_action"]])
    return Response(
        content=out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=Batch_Findings_{batch.batch_number}.csv"},
    )


@router.get("/batches/{batch_id}/export/modules")
def export_batch_modules_report(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    dash = _assemble_batch_dashboard(batch, db)
    return {"batch_number": batch.batch_number, "modules": dash["module_summary"], "findings_by_module": dash["detailed_findings"]}


@router.get("/batches/{batch_id}/export/evidence-index")
def export_batch_evidence_index(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    dash = _assemble_batch_dashboard(batch, db)
    return {"batch_number": batch.batch_number, "attachments": dash["documents"]}


@router.get("/batches/{batch_id}/export/audit-trail")
def export_batch_audit_trail(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    logs = db.query(AuditLog).filter(AuditLog.entity_id == batch.id).order_by(AuditLog.timestamp.desc()).all()
    return {
        "batch_number": batch.batch_number,
        "audit_trail": [
            {
                "id": l.id,
                "user": l.user_email,
                "action": l.action,
                "previous_value": l.previous_value,
                "new_value": l.new_value,
                "justification": l.justification_reason,
                "timestamp": l.timestamp.isoformat(),
            }
            for l in logs
        ],
    }


@router.get("/batches/{batch_id}/export/disposition")
def export_batch_disposition_report(batch_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    batch = db.query(BatchRegistration).filter(BatchRegistration.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    dash = _assemble_batch_dashboard(batch, db)
    return {"identification": dash["identification"], "qa_assessment": dash["qa_assessment"], "notice": dash["notice"]}

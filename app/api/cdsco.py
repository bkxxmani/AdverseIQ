import hashlib
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from fpdf import FPDF
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.documents import ingest_file_bytes_async
from app.database import get_db
from app.engines.cdsco_engine import (
    TEN_CDSCO_MODULES,
    evaluate_cdsco_ten_modules,
    init_cdsco_module_states,
)
from app.engines.ai_explainer import explain_findings_sync
from app.models import AuditLog, CDSCOAssessment, CDSCOModuleEvidence
from app.security import authenticate_user, require_admin, require_auth

router = APIRouter(prefix="/cdsco", tags=["cdsco"])

CDSCO_DISCLAIMER = (
    "NOTICE: AdversIQ Pro provides automated CDSCO / Schedule M / Indian Pharmacopoeia verification support. "
    "AdversIQ does not issue CDSCO certification, approve manufacturing licences, or replace an official regulatory inspection."
)


class CDSCOAssessmentCreate(BaseModel):
    application_ref: str = Field(..., min_length=1, max_length=120)
    company_name: str = Field(..., min_length=1, max_length=255)
    site_address: Optional[str] = None
    licence_number: Optional[str] = None
    product_category: str = Field(default="Formulation")
    dosage_form: str = Field(default="Tablet")
    application_type: str = Field(default="Manufacturing / GMP")
    licensing_authority: str = Field(default="CDSCO / State Licensing Authority")
    submission_date: Optional[str] = None
    responsible_officer: Optional[str] = None


class NotApplicableRequest(BaseModel):
    module_code: str
    justification: str = Field(..., min_length=5)


class CDSCOApprovalRequest(BaseModel):
    decision: str = Field(default="Assessment Completed")  # Assessment Completed | Non-Compliant | Review Required
    comments: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


def _assemble_cdsco_dashboard(a: CDSCOAssessment, db: Session) -> Dict[str, Any]:
    evidences = db.query(CDSCOModuleEvidence).filter(CDSCOModuleEvidence.assessment_id == a.id).order_by(CDSCOModuleEvidence.created_at.asc()).all()
    ev_dicts = [
        {
            "id": e.id,
            "document_id": e.document_id,
            "module_code": e.module_code,
            "module_name": e.module_name,
            "file_name": e.file_name,
            "sha256": e.file_hash_sha256,
            "findings_snapshot": e.findings_snapshot or [],
            "uploaded_by": e.uploaded_by,
            "created_at": e.created_at.isoformat(),
        }
        for e in evidences
    ]

    q_logs = db.query(AuditLog).filter(AuditLog.action == "QUALITY_EVENT_CREATED").all()
    open_events = [{**(ql.new_value or {}), "id": ql.entity_id} for ql in q_logs]

    eval_res = evaluate_cdsco_ten_modules(
        assessment_record={
            "company_name": a.company_name,
            "site_address": a.site_address,
            "licence_number": a.licence_number,
            "responsible_officer": a.responsible_officer,
        },
        evidences=ev_dicts,
        not_applicable_justifications=a.not_applicable_justifications or {},
        open_quality_events=open_events,
    )

    return {
        "registration": {
            "id": a.id,
            "application_ref": a.application_ref,
            "company_name": a.company_name,
            "site_address": a.site_address,
            "licence_number": a.licence_number,
            "product_category": a.product_category,
            "dosage_form": a.dosage_form,
            "application_type": a.application_type,
            "licensing_authority": a.licensing_authority,
            "submission_date": a.submission_date,
            "responsible_officer": a.responsible_officer,
            "overall_status": a.overall_status,
            "created_at": a.created_at.isoformat(),
        },
        "module_states": a.module_states or eval_res["module_states"],
        "schedule_m_matrix": a.schedule_m_matrix or eval_res["schedule_m_matrix"],
        "deficiencies": eval_res["deficiencies"],
        "missing_register": eval_res["missing_register"],
        "evidences": ev_dicts,
        "qa_signoff": a.qa_signoff or {},
        "disclaimer": CDSCO_DISCLAIMER,
    }


@router.get("/assessments")
def list_cdsco_assessments(db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    items = db.query(CDSCOAssessment).order_by(CDSCOAssessment.created_at.desc()).all()
    return [
        {
            "id": a.id,
            "application_ref": a.application_ref,
            "company_name": a.company_name,
            "licence_number": a.licence_number,
            "overall_status": a.overall_status,
            "evidence_count": len(a.evidences or []),
            "created_at": a.created_at.isoformat(),
        }
        for a in items
    ]


@router.post("/assessments")
def create_cdsco_assessment(req: CDSCOAssessmentCreate, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    existing = db.query(CDSCOAssessment).filter(CDSCOAssessment.application_ref == req.application_ref.strip()).first()
    if existing:
        raise HTTPException(status_code=400, detail="Application reference already exists.")
    a = CDSCOAssessment(
        application_ref=req.application_ref.strip(),
        company_name=req.company_name.strip(),
        site_address=req.site_address,
        licence_number=req.licence_number,
        product_category=req.product_category,
        dosage_form=req.dosage_form,
        application_type=req.application_type,
        licensing_authority=req.licensing_authority,
        submission_date=req.submission_date,
        responsible_officer=req.responsible_officer,
        overall_status="Not Started",
        module_states=init_cdsco_module_states(),
        created_by=user.get("sub", "analyst"),
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="CDSCO",
        action="CREATE_CDSCO_ASSESSMENT",
        entity_name="CDSCOAssessment",
        entity_id=a.id,
        new_value={"application_ref": a.application_ref, "company": a.company_name},
        justification_reason="Initiated 10-module CDSCO regulatory assessment",
    ))
    db.commit()
    return _assemble_cdsco_dashboard(a, db)


@router.get("/assessments/{assessment_id}")
def get_cdsco_assessment(assessment_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    a = db.query(CDSCOAssessment).filter(CDSCOAssessment.id == assessment_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="CDSCO assessment not found")
    return _assemble_cdsco_dashboard(a, db)


@router.post("/assessments/{assessment_id}/upload")
async def upload_cdsco_evidence(
    assessment_id: str,
    module_code: str = Form(...),
    document_type: str = Form("AUTO"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: dict = Depends(require_auth),
):
    a = db.query(CDSCOAssessment).filter(CDSCOAssessment.id == assessment_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="CDSCO assessment not found")

    mod_meta = next((m for m in TEN_CDSCO_MODULES if m["code"] == module_code.upper()), None)
    if not mod_meta:
        raise HTTPException(status_code=400, detail=f"Invalid CDSCO module code: {module_code}")

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    ingest_res = await ingest_file_bytes_async(
        filename=file.filename or "cdsco_evidence.pdf",
        contents=contents,
        document_type=document_type,
        case_id=None,
        db=db,
        jurisdiction="CDSCO",
    )
    doc_id = ingest_res.get("document_id")
    if not doc_id:
        raise HTTPException(status_code=500, detail="Failed to persist evidence document.")

    ev = CDSCOModuleEvidence(
        assessment_id=a.id,
        document_id=doc_id,
        module_code=mod_meta["code"],
        module_name=mod_meta["name"],
        file_name=file.filename or "cdsco_evidence.pdf",
        file_hash_sha256=ingest_res.get("sha256", ""),
        findings_snapshot=ingest_res.get("compiler_diagnostics", {}).get("diagnostics", []),
        extracted_summary={"param_count": len(ingest_res.get("parameters", []))},
        uploaded_by=user.get("sub", "analyst"),
    )
    db.add(ev)
    a.overall_status = "In Progress"
    db.commit()
    return {"status": "uploaded", "module_code": mod_meta["code"], "document_id": doc_id, "ingest": ingest_res}


@router.post("/assessments/{assessment_id}/not-applicable")
def mark_cdsco_module_not_applicable(
    assessment_id: str,
    req: NotApplicableRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_auth),
):
    """Requires documented justification to mark any CDSCO module Not Applicable."""
    a = db.query(CDSCOAssessment).filter(CDSCOAssessment.id == assessment_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="CDSCO assessment not found")
    code = req.module_code.upper()
    if not any(m["code"] == code for m in TEN_CDSCO_MODULES):
        raise HTTPException(status_code=400, detail=f"Invalid module code: {code}")

    justs = dict(a.not_applicable_justifications or {})
    justs[code] = req.justification.strip()
    a.not_applicable_justifications = justs
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        action="CDSCO_MODULE_NOT_APPLICABLE",
        entity_name="CDSCOAssessment",
        entity_id=a.id,
        new_value={"module_code": code, "justification": req.justification.strip()},
        justification_reason=req.justification.strip(),
    ))
    db.commit()
    return _assemble_cdsco_dashboard(a, db)


@router.post("/assessments/{assessment_id}/verify")
def verify_cdsco_all_modules(assessment_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    a = db.query(CDSCOAssessment).filter(CDSCOAssessment.id == assessment_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="CDSCO assessment not found")

    dash = _assemble_cdsco_dashboard(a, db)
    ev_dicts = dash["evidences"]
    q_logs = db.query(AuditLog).filter(AuditLog.action == "QUALITY_EVENT_CREATED").all()
    open_events = [{**(ql.new_value or {}), "id": ql.entity_id} for ql in q_logs]

    eval_res = evaluate_cdsco_ten_modules(
        assessment_record={
            "company_name": a.company_name,
            "site_address": a.site_address,
            "licence_number": a.licence_number,
            "responsible_officer": a.responsible_officer,
        },
        evidences=ev_dicts,
        not_applicable_justifications=a.not_applicable_justifications or {},
        open_quality_events=open_events,
    )
    explained_defs, ai_exec_summary = explain_findings_sync(
        eval_res["deficiencies"],
        domain="CDSCO",
        context_snippet=f"Application: {a.application_ref}, Company: {a.company_name}, Licence: {a.licence_number or '-'}",
    )
    a.module_states = eval_res["module_states"]
    a.schedule_m_matrix = eval_res["schedule_m_matrix"]
    a.overall_status = eval_res["overall_status"]
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="CDSCO",
        action="RUN_CDSCO_TEN_MODULE_VERIFY",
        entity_name="CDSCOAssessment",
        entity_id=a.id,
        new_value={"overall_status": a.overall_status, "deficiencies": len(explained_defs)},
        justification_reason="Executed 10-module CDSCO Schedule M & IP verification",
    ))
    db.commit()
    out = _assemble_cdsco_dashboard(a, db)
    if explained_defs:
        out["deficiencies"] = explained_defs
    out["ai_summary"] = ai_exec_summary
    return out


@router.post("/assessments/{assessment_id}/approve")
def approve_cdsco_assessment(
    assessment_id: str,
    req: CDSCOApprovalRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(require_admin),
):
    if not authenticate_user(user.get("sub", ""), req.password):
        raise HTTPException(status_code=401, detail="Electronic signature failed: invalid password.")

    a = db.query(CDSCOAssessment).filter(CDSCOAssessment.id == assessment_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="CDSCO assessment not found")

    dash = _assemble_cdsco_dashboard(a, db)
    if req.decision == "Assessment Completed" and dash["missing_register"]:
        raise HTTPException(status_code=409, detail="Cannot complete assessment: missing evidence remains.")

    signed_at = datetime.utcnow().isoformat()
    sig_hash = hashlib.sha256(f"{a.id}|{a.application_ref}|{req.decision}|{user.get('sub')}|{signed_at}".encode()).hexdigest()

    a.overall_status = req.decision
    a.qa_signoff = {
        "decision": req.decision,
        "comments": req.comments,
        "authorized_reviewer": user.get("email") or user.get("sub"),
        "e_signature_hash": sig_hash,
        "signed_at": signed_at,
    }
    db.add(AuditLog(
        user_email=user.get("email", "admin_regulatory_lead@adversiq.local"),
        action="CDSCO_ASSESSMENT_APPROVAL",
        entity_name="CDSCOAssessment",
        entity_id=a.id,
        new_value={"decision": req.decision, "e_signature_hash": sig_hash},
        justification_reason=req.comments,
    ))
    db.commit()
    return _assemble_cdsco_dashboard(a, db)


# =========================================================================
# 10 REQUIRED CDSCO REPORTS
# =========================================================================

@router.get("/assessments/{assessment_id}/export/{report_type}")
def export_cdsco_report(assessment_id: str, report_type: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    a = db.query(CDSCOAssessment).filter(CDSCOAssessment.id == assessment_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="CDSCO assessment not found")
    dash = _assemble_cdsco_dashboard(a, db)

    valid_reports = {
        "assessment-report": "CDSCO Regulatory Compliance Assessment Report",
        "schedule-m": "Schedule M Clause-wise Verification Report",
        "licence": "Manufacturing Licence Verification Report",
        "manufacturing-docs": "Manufacturing Documentation Verification Report",
        "raw-materials": "Raw Material and Supplier Compliance Report",
        "validation": "Process Validation and Qualification Report",
        "qc-analytical": "QC and Analytical Compliance Report",
        "stability": "Stability Assessment Report",
        "deficiencies-capa": "Regulatory Deficiency and CAPA Report",
        "missing-evidence": "Missing Documents and Evidence Register",
    }
    if report_type not in valid_reports:
        raise HTTPException(status_code=400, detail=f"Unknown CDSCO report type: {report_type}")

    if report_type == "assessment-report":
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 10, "CDSCO Regulatory Compliance Assessment Report", ln=True)
        pdf.set_font("Helvetica", size=10)
        reg = dash["registration"]
        pdf.cell(0, 7, f"Ref: {reg['application_ref']} | Company: {reg['company_name']} | Status: {reg['overall_status']}", ln=True)
        pdf.ln(3)
        for m in dash["module_states"]:
            pdf.cell(0, 6, f"{m['module_code']} {m['module_name']} [{m['regulation_version']}]: {m['status']}", ln=True)
        pdf.ln(4)
        pdf.set_font("Helvetica", "I", 8)
        pdf.multi_cell(0, 5, CDSCO_DISCLAIMER)
        raw_out = pdf.output(dest="S")
        pdf_bytes = raw_out.encode("latin-1") if isinstance(raw_out, str) else bytes(raw_out)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename=CDSCO_Assessment_{reg['application_ref']}.pdf"},
        )

    module_filter = {
        "licence": "C02",
        "manufacturing-docs": "C04",
        "raw-materials": "C05",
        "validation": "C06",
        "qc-analytical": "C07",
        "stability": "C08",
    }
    payload: Dict[str, Any] = {
        "report_title": valid_reports[report_type],
        "registration": dash["registration"],
        "disclaimer": CDSCO_DISCLAIMER,
    }
    if report_type == "schedule-m":
        payload["schedule_m_clauses"] = dash["schedule_m_matrix"]
    elif report_type == "deficiencies-capa":
        payload["deficiencies"] = dash["deficiencies"]
    elif report_type == "missing-evidence":
        payload["missing_register"] = dash["missing_register"]
    elif report_type in module_filter:
        code = module_filter[report_type]
        payload["module"] = next((m for m in dash["module_states"] if m["module_code"] == code), None)
        payload["deficiencies"] = [d for d in dash["deficiencies"] if d["module_code"] == code]
        payload["evidences"] = [e for e in dash["evidences"] if e["module_code"] == code]

    return payload

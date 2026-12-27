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
from app.engines.anda_engine import (
    TEN_ANDA_MODULES,
    evaluate_anda_ten_modules,
    init_anda_module_states,
)
from app.engines.ai_explainer import explain_findings_sync
from app.models import ANDAModuleDocument, ANDAProject, AuditLog
from app.security import authenticate_user, require_admin, require_auth

router = APIRouter(prefix="/anda", tags=["anda"])

ANDA_DISCLAIMER = (
    "NOTICE: AdversIQ Pro provides automated ANDA dossier verification support. "
    "AdversIQ does not guarantee FDA ANDA approval, determine patent infringement/validity, or replace official FDA review."
)


class ANDAProjectCreate(BaseModel):
    application_number: str = Field(..., min_length=1, max_length=100)
    generic_product_name: str = Field(..., min_length=1, max_length=255)
    active_ingredient: str = Field(..., min_length=1, max_length=255)
    dosage_form: str = Field(default="Tablet")
    strength: Optional[str] = None
    route_of_administration: str = Field(default="Oral")
    rld_name: Optional[str] = None
    rld_application_number: Optional[str] = None
    rld_manufacturer: Optional[str] = None
    orange_book_ref: Optional[str] = None
    psg_reference: Optional[str] = None
    patent_certification: str = Field(default="Paragraph I")


class LegalReviewRequest(BaseModel):
    legal_review_status: str = Field(default="Legal Approved")  # Legal Approved | Review Required
    patent_certification: Optional[str] = None
    counsel_note: str = Field(..., min_length=3)


class FDACommRequest(BaseModel):
    comm_type: str  # IR | CRL | ACKNOWLEDGEMENT
    reference_id: str
    summary: str
    response_deadline: Optional[str] = None
    status: str = Field(default="Response Pending")


class ANDAApprovalRequest(BaseModel):
    decision: str = Field(default="Dossier Ready for Authorized Submission Review")
    comments: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


def _assemble_anda_dashboard(proj: ANDAProject, db: Session) -> Dict[str, Any]:
    docs = db.query(ANDAModuleDocument).filter(ANDAModuleDocument.project_id == proj.id).order_by(ANDAModuleDocument.created_at.asc()).all()
    doc_dicts = [
        {
            "id": d.id,
            "document_id": d.document_id,
            "module_code": d.module_code,
            "module_name": d.module_name,
            "ectd_sequence": d.ectd_sequence,
            "file_name": d.file_name,
            "sha256": d.file_hash_sha256,
            "pdf_tech_valid": d.pdf_tech_valid,
            "findings_snapshot": d.findings_snapshot or [],
            "uploaded_by": d.uploaded_by,
            "created_at": d.created_at.isoformat(),
        }
        for d in docs
    ]

    proj_dict = {
        "id": proj.id,
        "application_number": proj.application_number,
        "generic_product_name": proj.generic_product_name,
        "active_ingredient": proj.active_ingredient,
        "dosage_form": proj.dosage_form,
        "strength": proj.strength,
        "route_of_administration": proj.route_of_administration,
        "rld_name": proj.rld_name,
        "rld_application_number": proj.rld_application_number,
        "rld_manufacturer": proj.rld_manufacturer,
        "orange_book_ref": proj.orange_book_ref,
        "psg_reference": proj.psg_reference,
        "patent_certification": proj.patent_certification,
        "legal_review_status": proj.legal_review_status,
        "overall_status": proj.overall_status,
        "created_at": proj.created_at.isoformat(),
    }

    eval_res = evaluate_anda_ten_modules(proj_dict, doc_dicts)
    return {
        "project": proj_dict,
        "module_states": proj.module_states or eval_res["module_states"],
        "deficiencies": eval_res["deficiencies"],
        "missing_register": eval_res["missing_register"],
        "fda_communications": proj.fda_communications or [],
        "documents": doc_dicts,
        "qa_signoff": proj.qa_signoff or {},
        "disclaimer": ANDA_DISCLAIMER,
    }


@router.get("/projects")
def list_anda_projects(db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    items = db.query(ANDAProject).order_by(ANDAProject.created_at.desc()).all()
    return [
        {
            "id": p.id,
            "application_number": p.application_number,
            "generic_product_name": p.generic_product_name,
            "rld_name": p.rld_name,
            "overall_status": p.overall_status,
            "doc_count": len(p.documents or []),
            "created_at": p.created_at.isoformat(),
        }
        for p in items
    ]


@router.post("/projects")
def create_anda_project(req: ANDAProjectCreate, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    existing = db.query(ANDAProject).filter(ANDAProject.application_number == req.application_number.strip()).first()
    if existing:
        raise HTTPException(status_code=400, detail="ANDA application number already exists.")
    p = ANDAProject(
        application_number=req.application_number.strip(),
        generic_product_name=req.generic_product_name.strip(),
        active_ingredient=req.active_ingredient.strip(),
        dosage_form=req.dosage_form,
        strength=req.strength,
        route_of_administration=req.route_of_administration,
        rld_name=req.rld_name,
        rld_application_number=req.rld_application_number,
        rld_manufacturer=req.rld_manufacturer,
        orange_book_ref=req.orange_book_ref,
        psg_reference=req.psg_reference,
        patent_certification=req.patent_certification,
        legal_review_status="Review Required",
        overall_status="Not Started",
        module_states=init_anda_module_states(),
        created_by=user.get("sub", "analyst"),
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="ANDA",
        action="CREATE_ANDA_PROJECT",
        entity_name="ANDAProject",
        entity_id=p.id,
        new_value={"application_number": p.application_number, "generic": p.generic_product_name},
        justification_reason="Created 10-module ANDA dossier project",
    ))
    db.commit()
    return _assemble_anda_dashboard(p, db)


@router.get("/projects/{project_id}")
def get_anda_project(project_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    p = db.query(ANDAProject).filter(ANDAProject.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="ANDA project not found")
    return _assemble_anda_dashboard(p, db)


@router.post("/projects/{project_id}/upload")
async def upload_anda_module_doc(
    project_id: str,
    module_code: str = Form(...),
    ectd_sequence: str = Form("0000"),
    document_type: str = Form("AUTO"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: dict = Depends(require_auth),
):
    p = db.query(ANDAProject).filter(ANDAProject.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="ANDA project not found")

    mod_meta = next((m for m in TEN_ANDA_MODULES if m["code"] == module_code.upper()), None)
    if not mod_meta:
        raise HTTPException(status_code=400, detail=f"Invalid ANDA module code: {module_code}")

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    fname = file.filename or "anda_doc.pdf"
    pdf_valid = True
    if fname.lower().endswith(".pdf") and not contents.startswith(b"%PDF"):
        pdf_valid = False

    ingest_res = await ingest_file_bytes_async(
        filename=fname,
        contents=contents,
        document_type=document_type,
        case_id=None,
        db=db,
        jurisdiction="ANDA",
    )
    doc_id = ingest_res.get("document_id")
    if not doc_id:
        raise HTTPException(status_code=500, detail="Failed to persist ANDA document.")

    adoc = ANDAModuleDocument(
        project_id=p.id,
        document_id=doc_id,
        module_code=mod_meta["code"],
        module_name=mod_meta["name"],
        ectd_sequence=ectd_sequence,
        file_name=fname,
        file_hash_sha256=ingest_res.get("sha256", ""),
        pdf_tech_valid=pdf_valid,
        findings_snapshot=ingest_res.get("compiler_diagnostics", {}).get("diagnostics", []),
        uploaded_by=user.get("sub", "analyst"),
    )
    db.add(adoc)
    p.overall_status = "In Progress"
    db.commit()
    return {"status": "uploaded", "module_code": mod_meta["code"], "ectd_sequence": ectd_sequence, "pdf_tech_valid": pdf_valid, "document_id": doc_id}


@router.post("/projects/{project_id}/legal-review")
def update_anda_legal_review(project_id: str, req: LegalReviewRequest, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    p = db.query(ANDAProject).filter(ANDAProject.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="ANDA project not found")
    old_status = p.legal_review_status
    p.legal_review_status = req.legal_review_status
    if req.patent_certification:
        p.patent_certification = req.patent_certification
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        action="ANDA_PATENT_LEGAL_REVIEW",
        entity_name="ANDAProject",
        entity_id=p.id,
        previous_value={"legal_review_status": old_status},
        new_value={"legal_review_status": p.legal_review_status, "patent_certification": p.patent_certification},
        justification_reason=req.counsel_note,
    ))
    db.commit()
    return _assemble_anda_dashboard(p, db)


@router.post("/projects/{project_id}/fda-communications")
def add_fda_communication(project_id: str, req: FDACommRequest, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    p = db.query(ANDAProject).filter(ANDAProject.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="ANDA project not found")
    comms = list(p.fda_communications or [])
    comms.append({**req.model_dump(), "logged_by": user.get("sub", "analyst"), "logged_at": datetime.utcnow().isoformat()})
    p.fda_communications = comms
    db.commit()
    return _assemble_anda_dashboard(p, db)


@router.post("/projects/{project_id}/verify")
def verify_anda_all_modules(project_id: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    p = db.query(ANDAProject).filter(ANDAProject.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="ANDA project not found")
    dash = _assemble_anda_dashboard(p, db)
    eval_res = evaluate_anda_ten_modules(dash["project"], dash["documents"])
    explained_defs, ai_exec_summary = explain_findings_sync(
        eval_res["deficiencies"],
        domain="ANDA",
        context_snippet=f"ANDA: {p.application_number}, Generic: {p.generic_product_name}, RLD: {p.rld_name or '-'}",
    )
    p.module_states = eval_res["module_states"]
    p.overall_status = eval_res["overall_status"]
    db.add(AuditLog(
        user_email=user.get("email", "qa_analyst@adversiq.local"),
        module_domain="ANDA",
        action="RUN_ANDA_TEN_MODULE_VERIFY",
        entity_name="ANDAProject",
        entity_id=p.id,
        new_value={"overall_status": p.overall_status, "deficiencies": len(explained_defs)},
        justification_reason="Executed 10-module ANDA dossier readiness verification",
    ))
    db.commit()
    out = _assemble_anda_dashboard(p, db)
    if explained_defs:
        out["deficiencies"] = explained_defs
    out["ai_summary"] = ai_exec_summary
    return out


@router.post("/projects/{project_id}/approve")
def approve_anda_dossier(project_id: str, req: ANDAApprovalRequest, db: Session = Depends(get_db), user: dict = Depends(require_admin)):
    if not authenticate_user(user.get("sub", ""), req.password):
        raise HTTPException(status_code=401, detail="Electronic signature failed: invalid password.")
    p = db.query(ANDAProject).filter(ANDAProject.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="ANDA project not found")

    dash = _assemble_anda_dashboard(p, db)
    if req.decision in ("Dossier Ready for Authorized Submission Review", "Assessment Completed") and dash["missing_register"]:
        raise HTTPException(status_code=409, detail="Cannot mark dossier ready: missing required ANDA modules/documents remain.")

    signed_at = datetime.utcnow().isoformat()
    sig_hash = hashlib.sha256(f"{p.id}|{p.application_number}|{req.decision}|{user.get('sub')}|{signed_at}".encode()).hexdigest()
    p.overall_status = req.decision
    p.qa_signoff = {
        "decision": req.decision,
        "comments": req.comments,
        "authorized_reviewer": user.get("email") or user.get("sub"),
        "e_signature_hash": sig_hash,
        "signed_at": signed_at,
    }
    db.add(AuditLog(
        user_email=user.get("email", "admin_regulatory_lead@adversiq.local"),
        action="ANDA_DOSSIER_APPROVAL",
        entity_name="ANDAProject",
        entity_id=p.id,
        new_value={"decision": req.decision, "e_signature_hash": sig_hash},
        justification_reason=req.comments,
    ))
    db.commit()
    return _assemble_anda_dashboard(p, db)


# =========================================================================
# 12 REQUIRED ANDA REPORTS
# =========================================================================

@router.get("/projects/{project_id}/export/{report_type}")
def export_anda_report(project_id: str, report_type: str, db: Session = Depends(get_db), user: dict = Depends(require_auth)):
    p = db.query(ANDAProject).filter(ANDAProject.id == project_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="ANDA project not found")
    dash = _assemble_anda_dashboard(p, db)

    valid_reports = {
        "dossier-readiness": "Complete ANDA Dossier Readiness Report",
        "ectd-validation": "Administrative and eCTD Validation Report",
        "rld-equivalence": "RLD and Pharmaceutical Equivalence Report",
        "patent-exclusivity": "Patent and Exclusivity Assessment Report",
        "cmc": "CMC Verification Report",
        "bioequivalence": "Bioequivalence Assessment Report",
        "labeling": "Labeling Comparison Report",
        "stability": "Stability Assessment Report",
        "facility-dmf": "Manufacturing Facility and DMF Assessment Report",
        "fda-deficiencies": "FDA Deficiency and Response Tracking Report",
        "missing-documents": "Missing Documents Register",
        "evidence-index": "Complete Evidence and Reference Index",
    }
    if report_type not in valid_reports:
        raise HTTPException(status_code=400, detail=f"Unknown ANDA report type: {report_type}")

    if report_type == "dossier-readiness":
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 10, "AdversIQ Pro - Complete ANDA Dossier Readiness Report", ln=True)
        pdf.set_font("Helvetica", size=10)
        pr = dash["project"]
        pdf.cell(0, 7, f"ANDA: {pr['application_number']} | Product: {pr['generic_product_name']} | Status: {pr['overall_status']}", ln=True)
        pdf.cell(0, 7, f"RLD: {pr.get('rld_name') or '-'} ({pr.get('rld_application_number') or '-'}) | Patent: {pr.get('patent_certification')}", ln=True)
        pdf.ln(3)
        for m in dash["module_states"]:
            pdf.cell(0, 6, f"{m['module_code']} {m['module_name']}: {m['status']} [{m['binding_regulation']}]", ln=True)
        pdf.ln(4)
        pdf.set_font("Helvetica", "I", 8)
        pdf.multi_cell(0, 5, ANDA_DISCLAIMER)
        raw_out = pdf.output(dest="S")
        pdf_bytes = raw_out.encode("latin-1") if isinstance(raw_out, str) else bytes(raw_out)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename=ANDA_Readiness_{pr['application_number']}.pdf"},
        )

    mod_map = {
        "ectd-validation": "A02",
        "patent-exclusivity": "A03",
        "cmc": "A05",
        "bioequivalence": "A06",
        "labeling": "A07",
        "stability": "A08",
        "facility-dmf": "A09",
    }
    payload: Dict[str, Any] = {
        "report_title": valid_reports[report_type],
        "project": dash["project"],
        "disclaimer": ANDA_DISCLAIMER,
    }
    if report_type == "rld-equivalence":
        payload["modules"] = [m for m in dash["module_states"] if m["module_code"] in ("A01", "A04")]
    elif report_type == "fda-deficiencies":
        payload["deficiencies"] = dash["deficiencies"]
        payload["fda_communications"] = dash["fda_communications"]
    elif report_type == "missing-documents":
        payload["missing_register"] = dash["missing_register"]
    elif report_type == "evidence-index":
        payload["documents"] = dash["documents"]
    elif report_type in mod_map:
        code = mod_map[report_type]
        payload["module"] = next((m for m in dash["module_states"] if m["module_code"] == code), None)
        payload["deficiencies"] = [d for d in dash["deficiencies"] if d["module_code"] == code]
        payload["documents"] = [d for d in dash["documents"] if d["module_code"] == code]

    return payload

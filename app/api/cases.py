from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from app.database import get_db
from app.models import VerificationCase, Document, ExtractedParameter, ChromatogramPeak, TLCRecord, Finding, AuditLog
from app.schemas import VerificationCaseCreate, VerificationCaseResponse
from app.engines.cross_doc_engine import compare_case_documents
from app.engines.compiler_diagnostics import format_compiler_diagnostics

router = APIRouter(prefix="/cases", tags=["cases"])

@router.post("", response_model=VerificationCaseResponse)
def create_case(case_in: VerificationCaseCreate, db: Session = Depends(get_db)):
    existing = db.query(VerificationCase).filter(VerificationCase.case_number == case_in.case_number).first()
    if existing:
        raise HTTPException(status_code=400, detail="Case number already exists")

    case = VerificationCase(
        case_number=case_in.case_number,
        product_name=case_in.product_name,
        batch_number=case_in.batch_number,
        description=case_in.description
    )
    db.add(case)
    db.commit()
    db.refresh(case)

    db.add(AuditLog(
        action="CREATE_VERIFICATION_CASE",
        entity_name="VerificationCase",
        entity_id=case.id,
        new_value={"case_number": case.case_number, "product": case.product_name, "batch": case.batch_number},
        justification_reason="Initiated verification case project"
    ))
    db.commit()
    return case

@router.get("", response_model=List[VerificationCaseResponse])
def list_cases(module_domain: str = None, db: Session = Depends(get_db)):
    q = db.query(VerificationCase)
    if module_domain:
        md = module_domain.strip().upper()
        md = "BATCHING" if md in ("BATCH", "BATCHING") else ("ANDA" if md == "ANDA" else "CDSCO")
        q = q.filter(VerificationCase.module_domain == md)
    cases = q.order_by(VerificationCase.created_at.desc()).all()
    results = []
    for c in cases:
        doc_count = db.query(Document).filter(Document.case_id == c.id).count()
        findings_count = db.query(Finding).filter(Finding.case_id == c.id).count()
        res = VerificationCaseResponse(
            id=c.id,
            case_number=c.case_number,
            product_name=c.product_name,
            batch_number=c.batch_number,
            status=c.status,
            description=c.description,
            created_at=c.created_at,
            document_count=doc_count,
            findings_count=findings_count
        )
        results.append(res)
    return results

@router.get("/{case_id}")
def get_case_details(case_id: str, db: Session = Depends(get_db)):
    case = db.query(VerificationCase).filter(VerificationCase.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    docs = db.query(Document).filter(Document.case_id == case_id).all()
    findings = db.query(Finding).filter(Finding.case_id == case_id).order_by(Finding.created_at.desc()).all()

    doc_summaries = []
    for d in docs:
        params_count = db.query(ExtractedParameter).filter(ExtractedParameter.document_id == d.id).count()
        peaks_count = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id == d.id).count()
        tlc_count = db.query(TLCRecord).filter(TLCRecord.document_id == d.id).count()
        doc_summaries.append({
            "id": d.id,
            "file_name": d.file_name,
            "document_type": d.document_type,
            "file_format": d.file_format,
            "sha256": d.file_hash_sha256,
            "page_count": d.page_count,
            "status": d.processing_status,
            "parameters_count": params_count,
            "peaks_count": peaks_count,
            "tlc_count": tlc_count
        })

    findings_data = [{
        "id": f.id,
        "rule_id": f.rule_id,
        "category": f.category,
        "severity": f.severity,
        "status": f.status,
        "description": f.description,
        "decision_impact": f.decision_impact,
        "doc_a_name": f.doc_a_name,
        "doc_a_page": f.doc_a_page,
        "value_a": f.value_a,
        "doc_b_name": f.doc_b_name,
        "doc_b_page": f.doc_b_page,
        "value_b": f.value_b,
        "reviewer_comment": f.reviewer_comment,
        "created_at": f.created_at.isoformat()
    } for f in findings]

    diag_report = format_compiler_diagnostics(findings_data, batch_id=case.batch_number or case.case_number)

    return {
        "case": {
            "id": case.id,
            "case_number": case.case_number,
            "product_name": case.product_name,
            "batch_number": case.batch_number,
            "status": case.status,
            "description": case.description,
            "created_at": case.created_at.isoformat()
        },
        "documents": doc_summaries,
        "findings": findings_data,
        "compiler_diagnostics": diag_report
    }

@router.post("/{case_id}/verify")
def run_case_verification(case_id: str, jurisdiction: str = "FDA", db: Session = Depends(get_db)):
    case = db.query(VerificationCase).filter(VerificationCase.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    docs = db.query(Document).filter(Document.case_id == case_id).all()
    if not docs:
        raise HTTPException(status_code=400, detail="Cannot run verification: No documents uploaded to this case.")

    # Prepare document structure for comparison engine
    case_doc_payloads = []
    for d in docs:
        params = db.query(ExtractedParameter).filter(ExtractedParameter.document_id == d.id).all()
        peaks = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id == d.id).all()
        tlc = db.query(TLCRecord).filter(TLCRecord.document_id == d.id).all()
        case_doc_payloads.append({
            "id": d.id,
            "file_name": d.file_name,
            "document_type": d.document_type,
            "parameters": [{
                "canonical_key": p.canonical_key,
                "raw_key": p.raw_key,
                "raw_value": p.raw_value,
                "normalized_numeric_value": p.normalized_numeric_value,
                "unit": p.unit,
                "page_number": p.page_number
            } for p in params],
            "peaks": [{
                "peak_number": pk.peak_number,
                "peak_name": pk.peak_name,
                "peak_area": pk.peak_area,
                "tailing_factor": pk.tailing_factor,
                "theoretical_plates": pk.theoretical_plates,
                "page_number": pk.page_number
            } for pk in peaks],
            "tlc_records": [{
                "substance_distance_mm": t.substance_distance_mm,
                "solvent_front_distance_mm": t.solvent_front_distance_mm,
                "calculated_rf": t.calculated_rf,
                "reported_rf": t.reported_rf,
                "page_number": t.page_number
            } for t in tlc]
        })

    # Clear previous findings
    db.query(Finding).filter(Finding.case_id == case_id).delete()

    # Load active regulatory rules from database filtered by chosen jurisdiction
    from app.models import RegulatoryRule
    active_rules = db.query(RegulatoryRule).filter(RegulatoryRule.is_active == True).all()

    jur_upper = jurisdiction.upper()
    if jur_upper == "CDSCO":
        scoped_rules = [
            r for r in active_rules 
            if any(k in ((r.authority or "") + " " + (r.regulation_code or "")).upper() for k in ["CDSCO", "SCHEDULE M", "INDIAN PHARMACOPOEIA", " IP "])
        ]
    else:
        scoped_rules = [
            r for r in active_rules 
            if not any(k in ((r.authority or "") + " " + (r.regulation_code or "")).upper() for k in ["CDSCO", "SCHEDULE M", "INDIAN PHARMACOPOEIA", " IP "])
        ]

    # Run Cross-Document Verification Engine strictly enforcing selected jurisdiction
    discrepancies = compare_case_documents(case_doc_payloads, rules_catalog=scoped_rules, jurisdiction=jur_upper)

    for item in discrepancies:
        db.add(Finding(
            case_id=case_id,
            rule_id=item["rule_id"],
            category=item["category"],
            severity=item["severity"],
            status="NEW",
            description=item["description"],
            decision_impact=item["decision_impact"],
            doc_a_id=item.get("doc_a_id"),
            doc_a_name=item.get("doc_a_name"),
            doc_a_page=item.get("doc_a_page"),
            value_a=item.get("value_a"),
            doc_b_id=item.get("doc_b_id"),
            doc_b_name=item.get("doc_b_name"),
            doc_b_page=item.get("doc_b_page"),
            value_b=item.get("value_b")
        ))

    case.status = "REVIEW_REQUIRED" if discrepancies else "VERIFIED"
    db.commit()

    db.add(AuditLog(
        action="RUN_CASE_VERIFICATION",
        entity_name="VerificationCase",
        entity_id=case_id,
        new_value={"findings_count": len(discrepancies)},
        justification_reason="Executed automated cross-document verification and regulatory checks"
    ))
    db.commit()

    # Generate Compiler-style Diagnostics
    diag_report = format_compiler_diagnostics(discrepancies, batch_id=case.batch_number or case.case_number)

    return {
        "status": "success",
        "case_status": case.status,
        "verdict": diag_report["verdict"],
        "error_count": diag_report["error_count"],
        "warning_count": diag_report["warning_count"],
        "category_counts": diag_report["category_counts"],
        "raw_compiler_output": diag_report["raw_compiler_output"],
        "diagnostics": diag_report["diagnostics"],
        "total_findings": len(discrepancies),
        "critical_count": sum(1 for d in discrepancies if d["severity"] == "CRITICAL"),
        "major_count": sum(1 for d in discrepancies if d["severity"] == "MAJOR")
    }

@router.get("/{case_id}/compiler-diagnostics")
def get_case_compiler_diagnostics(case_id: str, db: Session = Depends(get_db)):
    case = db.query(VerificationCase).filter(VerificationCase.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    findings = db.query(Finding).filter(Finding.case_id == case_id).order_by(Finding.created_at.desc()).all()
    diag_report = format_compiler_diagnostics(findings, batch_id=case.batch_number or case.case_number)
    return diag_report



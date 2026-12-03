import os
import re
import asyncio
import shutil
import tempfile
import hashlib
import email
import base64
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.config import UPLOAD_DIR, AI_MODEL
from app.database import get_db
from app.models import Document, ExtractedParameter, ChromatogramPeak, TLCRecord, AuditLog, VerificationCase, RegulatoryRule
from app.extractors.pdf_extractor import extract_pdf_data
from app.extractors.excel_csv_extractor import extract_excel_data, extract_csv_data
from app.extractors.docx_extractor import extract_docx_data
from app.engines.normalizer import normalize_field
from app.engines.regulatory_engine import verify_document_against_regulatory_rules
from app.engines.compiler_diagnostics import format_compiler_diagnostics
from app.engines.ai_extractor import extract_pdf_with_ai_async
from app.engines.ai_compliance_engine import evaluate_compliance_with_ai
from app.engines.knowledge_base import get_knowledge_stats

router = APIRouter(prefix="/documents", tags=["documents"])

async def ingest_file_bytes_async(
    filename: str,
    contents: bytes,
    document_type: str = "COA",
    case_id: str = None,
    db: Session = None,
    jurisdiction: str = "FDA"
) -> dict:
    """
    Stateless AI-powered extraction & RAG-grounded verification with deterministic math.
    Uses local Ollama (Phi-4-mini) or cloud OpenAI-compatible API when available,
    falling back seamlessly to deterministic extraction if offline.
    """
    if not contents:
        raise HTTPException(status_code=400, detail="No file content provided.")

    file_hash = hashlib.sha256(contents).hexdigest()
    file_ext = filename.split(".")[-1].upper() if "." in filename else "PDF"

    # Temporary file processing: extracted in-memory / temporary file, then immediately removed
    suffix = f".{file_ext.lower()}"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
        tmp_file.write(contents)
        temp_path = tmp_file.name

    try:
        if file_ext == "PDF":
            extracted = await extract_pdf_with_ai_async(temp_path)
        elif file_ext in ["XLSX", "XLS"]:
            extracted = extract_excel_data(temp_path)
        elif file_ext == "CSV":
            extracted = extract_csv_data(temp_path)
        elif file_ext == "DOCX":
            extracted = extract_docx_data(temp_path)
        else:
            extracted = {"page_count": 1, "parameters": [], "peaks": [], "tlc_records": []}
    finally:
        # Guarantee no file is kept on disk
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass

    # Extract keys and normalized parameters
    extracted_keys = []
    normalized_params_list = []
    extracted_numeric = {}

    for p in extracted.get("parameters", []):
        if "canonical_key" in p and "normalized_numeric_value" in p:
            norm = {
                "canonical_key": p["canonical_key"],
                "normalized_numeric_value": p.get("normalized_numeric_value"),
                "unit": p.get("unit")
            }
        else:
            norm = normalize_field(p["raw_key"], p["raw_value"])
        extracted_keys.append(norm["canonical_key"])
        if norm.get("normalized_numeric_value") is not None:
            extracted_numeric[norm["canonical_key"]] = norm["normalized_numeric_value"]
        normalized_params_list.append({
            "canonical_key": norm["canonical_key"],
            "raw_key": p["raw_key"],
            "raw_value": p["raw_value"],
            "normalized_numeric_value": norm["normalized_numeric_value"],
            "unit": norm["unit"],
            "page_number": p.get("page_number", 1),
            "bbox": p.get("bbox", (0.05, 0.1, 0.95, 0.15)),
            "confidence": p.get("confidence", 0.95)
        })

    # Chromatogram Peaks
    peaks_list = extracted.get("peaks", [])
    if peaks_list:
        primary_pk = max(peaks_list, key=lambda pk: pk.get("peak_area", 0))
        if primary_pk.get("tailing_factor"):
            extracted_numeric["tailing_factor"] = primary_pk["tailing_factor"]
        if primary_pk.get("theoretical_plates"):
            extracted_numeric["theoretical_plates"] = primary_pk["theoretical_plates"]
        if primary_pk.get("resolution"):
            extracted_numeric["resolution"] = primary_pk["resolution"]

    # TLC records
    tlc_list = extracted.get("tlc_records", [])
    if tlc_list:
        extracted_numeric["calculated_rf"] = tlc_list[0].get("calculated_rf")

    jur_upper = jurisdiction.upper()
    extraction_engine = extracted.get("extraction_engine", "deterministic")
    findings = []

    # 1. AI RAG-Grounded Compliance Evaluation (when local/cloud LLM is active)
    if extraction_engine == "ai_local_or_cloud":
        ai_findings = await evaluate_compliance_with_ai(
            filename=filename,
            document_type=document_type,
            jurisdiction=jur_upper,
            extracted_data=extracted,
            db=db
        )
        findings.extend(ai_findings)
    else:
        # Fallback: Deterministic Regulatory Rules
        active_rules = db.query(RegulatoryRule).filter(RegulatoryRule.is_active == True).all() if db else []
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

        raw_findings = verify_document_against_regulatory_rules(
            document_type=document_type,
            extracted_canonical_keys=extracted_keys,
            extracted_numeric_params=extracted_numeric,
            rules_catalog=scoped_rules,
            jurisdiction=jur_upper
        )

        seen_keys = set()
        for rf in raw_findings:
            dedup_sig = (rf["rule_id"], tuple(sorted(rf.get("missing_fields", []))))
            if dedup_sig in seen_keys:
                continue
            seen_keys.add(dedup_sig)

            missing_list = rf.get("missing_fields", [])
            reason_text = (
                f"Fields [{', '.join(missing_list)}] were NOT detected in {filename}. "
                f"These are mandatory under {rf['authority']} {rf['regulation_code']}."
            ) if missing_list else rf.get("description", "")

            findings.append({
                "rule_id": rf["rule_id"],
                "category": rf.get("category", "REGULATORY_COMPLIANCE"),
                "severity": rf["severity"],
                "description": rf["description"],
                "reason": reason_text,
                "decision_impact": f"Non-conformance to {rf['authority']} regulatory guideline ({rf['regulation_code']}). Audit observation risk.",
                "doc_a_name": filename,
                "doc_a_page": 1,
                "sub_index": rf.get("sub_index", "Mandatory Records Section"),
                "value_a": f"Missing: {', '.join(missing_list)}" if missing_list else "Requirement Not Met",
                "value_b": f"Required by: {rf['authority']} {rf['regulation_code']}"
            })

    # Deterministic HPLC assay verification if applicable
    if document_type == "HPLC_REPORT":
        s_area = extracted_numeric.get("sample_area")
        std_area = extracted_numeric.get("standard_area")
        s_weight = extracted_numeric.get("sample_weight")
        std_weight = extracted_numeric.get("standard_weight")
        rep_assay = extracted_numeric.get("assay_percentage")
        if not s_area and peaks_list:
            s_area = max(peaks_list, key=lambda p: p.get("peak_area", 0)).get("peak_area")
        if s_area and std_area and s_weight and std_weight and rep_assay:
            from app.engines.hplc_calculator import calculate_hplc_assay
            calc = calculate_hplc_assay(
                sample_area=s_area,
                std_area=std_area,
                std_weight=std_weight,
                std_dilution=100.0,
                sample_weight=s_weight,
                sample_dilution=100.0,
                std_purity=99.8
            )
            if calc.get("success"):
                calc_val = calc["calculated_assay"]
                delta = abs(calc_val - rep_assay)
                if delta > 0.1:
                    findings.append({
                        "rule_id": "RULE_HPLC_ASSAY_CALCULATION_DISCREPANCY",
                        "category": "CALCULATION_ERROR",
                        "severity": "CRITICAL" if delta > 1.0 else "MAJOR",
                        "description": f"HPLC Assay Mismatch: Calculated {calc_val}% vs Reported {rep_assay}%",
                        "reason": f"Recalculated assay ({calc_val}%) differs from reported ({rep_assay}%) by {delta:.2f}%.",
                        "doc_a_name": filename,
                        "doc_a_page": 1,
                        "recalculated_formula": "(Sample_Area / Std_Area) * (Std_Weight / Sample_Weight) * Purity * 100",
                        "value_a": f"Recalculated: {calc_val}%",
                        "value_b": f"Reported: {rep_assay}%"
                    })

    # Deterministic TLC Rf verification if applicable
    for tlc in tlc_list:
        if tlc.get("reported_rf") is not None:
            calc_rf = tlc.get("calculated_rf")
            rep_rf = tlc.get("reported_rf")
            delta = abs(calc_rf - rep_rf)
            if delta > 0.01:
                findings.append({
                    "rule_id": "RULE_TLC_RF_CALCULATION_ERROR",
                    "category": "CALCULATION_ERROR",
                    "severity": "CRITICAL" if delta > 0.05 else "MAJOR",
                    "description": f"TLC Rf Calculation Error: Distance travelled ({tlc['substance_distance_mm']} mm) / Solvent front ({tlc['solvent_front_distance_mm']} mm) = {calc_rf:.4f}, but reported Rf is {rep_rf:.4f}.",
                    "reason": f"Calculated Rf {calc_rf:.4f} != Reported Rf {rep_rf:.4f} (Delta: {delta:.4f})",
                    "doc_a_name": filename,
                    "doc_a_page": tlc.get("page_number", 1),
                    "recalculated_formula": "Rf = Distance_Substance / Distance_Solvent_Front",
                    "value_a": f"Recalculated: {calc_rf:.4f}",
                    "value_b": f"Reported: {rep_rf:.4f}"
                })

    # Format into Apple-grade diagnostics
    batch_title = filename.split(".")[0].upper()
    diag_report = format_compiler_diagnostics(findings, batch_id=batch_title)

    return {
        "file_name": filename,
        "document_type": document_type,
        "sha256": file_hash,
        "page_count": extracted.get("page_count", 1),
        "parameters": normalized_params_list,
        "peaks": peaks_list,
        "tlc_records": tlc_list,
        "detected_sections": extracted.get("detected_sections", [document_type]),
        "ai_engine": {
            "mode": extraction_engine,
            "model": AI_MODEL if extraction_engine == "ai_local_or_cloud" else "deterministic",
            "knowledge_base": get_knowledge_stats()
        },
        "compiler_diagnostics": diag_report,
        # Direct pass of diagnostic report fields
        "verdict": diag_report["verdict"],
        "error_count": diag_report["error_count"],
        "warning_count": diag_report["warning_count"],
        "category_counts": diag_report["category_counts"],
        "raw_compiler_output": diag_report["raw_compiler_output"],
        "diagnostics": diag_report["diagnostics"],
        "total_findings": len(findings)
    }


def ingest_file_bytes(
    filename: str,
    contents: bytes,
    document_type: str = "COA",
    case_id: str = None,
    db: Session = None,
    jurisdiction: str = "FDA"
) -> dict:
    """Synchronous compatibility wrapper for tests/scripts."""
    return asyncio.run(ingest_file_bytes_async(filename, contents, document_type, case_id, db, jurisdiction))


@router.post("/upload")
async def upload_document(
    request: Request,
    db: Session = Depends(get_db)
):
    content_type = request.headers.get("content-type", "")
    
    # Support JSON base64 upload
    if "application/json" in content_type:
        payload = await request.json()
        filename = payload.get("file_name", "document.pdf")
        contents = base64.b64decode(payload.get("file_base64", ""))
        document_type = payload.get("document_type", "COA")
        case_id = payload.get("case_id")
        jurisdiction = payload.get("jurisdiction", "FDA")
        return await ingest_file_bytes_async(filename, contents, document_type, case_id, db, jurisdiction=jurisdiction)

    # Support multipart/form-data
    body = await request.body()
    header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    msg = email.message_from_bytes(header_bytes + body)

    case_id = None
    document_type = "COA"
    jurisdiction = "FDA"
    filename = "uploaded_document.pdf"
    contents = b""

    for part in msg.get_payload():
        if isinstance(part, str):
            continue
        field_name = part.get_param("name", header="content-disposition")
        if field_name == "case_id":
            case_id = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or None
        elif field_name == "document_type":
            document_type = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "COA"
        elif field_name == "jurisdiction":
            jurisdiction = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "FDA"
        elif field_name == "file":
            filename = part.get_filename() or "uploaded_document.pdf"
            contents = part.get_payload(decode=True) or b""

    return await ingest_file_bytes_async(filename, contents, document_type, case_id, db, jurisdiction=jurisdiction)

@router.get("")
def list_documents(case_id: str = None, db: Session = Depends(get_db)):
    q = db.query(Document)
    if case_id:
        q = q.filter(Document.case_id == case_id)
    docs = q.order_by(Document.created_at.desc()).all()
    return [{
        "id": d.id,
        "case_id": d.case_id,
        "file_name": d.file_name,
        "document_type": d.document_type,
        "file_format": d.file_format,
        "sha256": d.file_hash_sha256,
        "processing_status": d.processing_status,
        "page_count": d.page_count,
        "created_at": d.created_at.isoformat()
    } for d in docs]

@router.get("/{document_id}")
def get_document_details(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    params = db.query(ExtractedParameter).filter(ExtractedParameter.document_id == document_id).all()
    peaks = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id == document_id).all()
    tlc = db.query(TLCRecord).filter(TLCRecord.document_id == document_id).all()

    return {
        "document": {
            "id": doc.id,
            "case_id": doc.case_id,
            "file_name": doc.file_name,
            "document_type": doc.document_type,
            "file_format": doc.file_format,
            "sha256": doc.file_hash_sha256,
            "page_count": doc.page_count,
            "status": doc.processing_status
        },
        "parameters": [{
            "id": p.id,
            "canonical_key": p.canonical_key,
            "raw_key": p.raw_key,
            "raw_value": p.raw_value,
            "normalized_numeric_value": p.normalized_numeric_value,
            "unit": p.unit,
            "page_number": p.page_number,
            "bbox": [p.bbox_x1, p.bbox_y1, p.bbox_x2, p.bbox_y2],
            "confidence": p.confidence,
            "is_confirmed": p.is_confirmed,
            "analyst_corrected_value": p.analyst_corrected_value
        } for p in params],
        "peaks": [{
            "id": pk.id,
            "peak_number": pk.peak_number,
            "peak_name": pk.peak_name,
            "retention_time": pk.retention_time,
            "peak_area": pk.peak_area,
            "peak_height": pk.peak_height,
            "tailing_factor": pk.tailing_factor,
            "theoretical_plates": pk.theoretical_plates,
            "resolution": pk.resolution,
            "area_percent": pk.area_percent,
            "page_number": pk.page_number
        } for pk in peaks],
        "tlc_records": [{
            "id": t.id,
            "sample_id": t.sample_id,
            "solvent_system": t.solvent_system,
            "stationary_phase": t.stationary_phase,
            "substance_distance_mm": t.substance_distance_mm,
            "solvent_front_distance_mm": t.solvent_front_distance_mm,
            "calculated_rf": t.calculated_rf,
            "reported_rf": t.reported_rf,
            "delta_rf": t.delta_rf,
            "spot_count": t.spot_count,
            "page_number": t.page_number
        } for t in tlc]
    }

@router.get("/{document_id}/download")
def download_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc or not os.path.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(doc.file_path, filename=doc.file_name)

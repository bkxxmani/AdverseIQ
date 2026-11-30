import os
import shutil
import hashlib
import email
import base64
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.config import UPLOAD_DIR
from app.database import get_db
from app.models import Document, ExtractedParameter, ChromatogramPeak, TLCRecord, AuditLog, VerificationCase
from app.extractors.pdf_extractor import extract_pdf_data
from app.extractors.excel_csv_extractor import extract_excel_data, extract_csv_data
from app.extractors.docx_extractor import extract_docx_data
from app.engines.normalizer import normalize_field

router = APIRouter(prefix="/documents", tags=["documents"])

def ingest_file_bytes(
    filename: str,
    contents: bytes,
    document_type: str = "COA",
    case_id: str = None,
    db: Session = None,
    jurisdiction: str = "FDA"
) -> dict:
    """Core file ingestion, SHA-256 integrity hashing, extraction, and verification triggering."""
    if not contents:
        raise HTTPException(status_code=400, detail="No file content provided.")

    file_hash = hashlib.sha256(contents).hexdigest()
    file_ext = filename.split(".")[-1].upper() if "." in filename else "PDF"

    # Save to uploads directory
    saved_filename = f"{file_hash[:12]}_{filename}"
    saved_path = UPLOAD_DIR / saved_filename
    with open(saved_path, "wb") as f:
        f.write(contents)

    doc = Document(
        case_id=case_id,
        file_name=filename,
        file_path=str(saved_path),
        file_hash_sha256=file_hash,
        file_format=file_ext,
        document_type=document_type,
        processing_status="EXTRACTING"
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    # Execute Extractor based on file format
    try:
        extracted = {}
        if file_ext == "PDF":
            extracted = extract_pdf_data(str(saved_path))
        elif file_ext in ["XLSX", "XLS"]:
            extracted = extract_excel_data(str(saved_path))
        elif file_ext == "CSV":
            extracted = extract_csv_data(str(saved_path))
        elif file_ext == "DOCX":
            extracted = extract_docx_data(str(saved_path))
        else:
            extracted = {"page_count": 1, "parameters": [], "peaks": [], "tlc_records": []}

        doc.page_count = extracted.get("page_count", 1)

        # Store Extracted Parameters
        for p in extracted.get("parameters", []):
            norm = normalize_field(p["raw_key"], p["raw_value"])
            bbox = p.get("bbox", (0.05, 0.1, 0.95, 0.15))
            db.add(ExtractedParameter(
                document_id=doc.id,
                canonical_key=norm["canonical_key"],
                raw_key=p["raw_key"],
                raw_value=p["raw_value"],
                normalized_numeric_value=norm["normalized_numeric_value"],
                unit=norm["unit"],
                page_number=p.get("page_number", 1),
                bbox_x1=bbox[0],
                bbox_y1=bbox[1],
                bbox_x2=bbox[2],
                bbox_y2=bbox[3],
                confidence=p.get("confidence", 0.95)
            ))

        # Store Chromatogram Peaks
        for pk in extracted.get("peaks", []):
            db.add(ChromatogramPeak(
                document_id=doc.id,
                peak_number=pk["peak_number"],
                peak_name=pk.get("peak_name", f"Peak {pk['peak_number']}"),
                retention_time=pk["retention_time"],
                peak_area=pk["peak_area"],
                peak_height=pk.get("peak_height", 0.0),
                tailing_factor=pk.get("tailing_factor", 1.0),
                theoretical_plates=pk.get("theoretical_plates", 2500.0),
                resolution=pk.get("resolution", 0.0),
                area_percent=pk.get("area_percent", 100.0),
                page_number=pk.get("page_number", 1)
            ))

        # Store TLC Records
        for tlc in extracted.get("tlc_records", []):
            db.add(TLCRecord(
                document_id=doc.id,
                sample_id=tlc.get("sample_id"),
                solvent_system=tlc.get("solvent_system"),
                stationary_phase=tlc.get("stationary_phase"),
                substance_distance_mm=tlc["substance_distance_mm"],
                solvent_front_distance_mm=tlc["solvent_front_distance_mm"],
                calculated_rf=tlc["calculated_rf"],
                reported_rf=tlc.get("reported_rf"),
                delta_rf=tlc.get("delta_rf"),
                spot_count=tlc.get("spot_count", 1),
                page_number=tlc.get("page_number", 1)
            ))

        doc.processing_status = "EXTRACTED"

        # Auto-link or create Verification Case if case_id was not explicitly specified
        if not doc.case_id:
            batch_param = next((p for p in extracted.get("parameters", []) if normalize_field(p["raw_key"], p["raw_value"])["canonical_key"] == "batch_number"), None)
            prod_param = next((p for p in extracted.get("parameters", []) if normalize_field(p["raw_key"], p["raw_value"])["canonical_key"] == "product_name"), None)
            
            import re
            clean_name = re.sub(r'[^A-Za-z0-9]', '_', filename.split('.')[0]).strip('_').upper()
            batch_val = batch_param["raw_value"].strip() if batch_param else f"BATCH-{clean_name}"
            prod_val = prod_param["raw_value"].strip() if prod_param else filename.split(".")[0]

            existing_case = db.query(VerificationCase).filter(VerificationCase.batch_number == batch_val).first()
            if existing_case:
                doc.case_id = existing_case.id
            else:
                new_case = VerificationCase(
                    case_number=f"CASE-{batch_val}",
                    product_name=prod_val,
                    batch_number=batch_val,
                    description=f"Auto-generated case for batch {batch_val} from uploaded {filename}"
                )
                db.add(new_case)
                db.commit()
                db.refresh(new_case)
                doc.case_id = new_case.id

        db.commit()

        # Trigger Cross-Document and Regulatory Verification for the Case
        if doc.case_id:
            from app.api.cases import run_case_verification
            try:
                run_case_verification(doc.case_id, db, jurisdiction=jurisdiction)
            except Exception:
                pass

        # Log Audit Trail
        db.add(AuditLog(
            action="DOCUMENT_UPLOAD_AND_EXTRACTION",
            entity_name="Document",
            entity_id=doc.id,
            new_value={
                "file_name": doc.file_name,
                "file_hash_sha256": file_hash,
                "document_type": document_type,
                "parameters_count": len(extracted.get("parameters", [])),
                "peaks_count": len(extracted.get("peaks", [])),
                "tlc_count": len(extracted.get("tlc_records", []))
            },
            justification_reason="Automated intake and deterministic parameter extraction"
        ))
        db.commit()

    except Exception as e:
        doc.processing_status = "FAILED"
        doc.error_message = str(e)
        db.commit()
        raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")

    return {
        "document_id": doc.id,
        "case_id": doc.case_id,
        "file_name": doc.file_name,
        "document_type": doc.document_type,
        "sha256": file_hash,
        "status": doc.processing_status,
        "page_count": doc.page_count
    }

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
        return ingest_file_bytes(filename, contents, document_type, case_id, db, jurisdiction=jurisdiction)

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

    return ingest_file_bytes(filename, contents, document_type, case_id, db, jurisdiction=jurisdiction)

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

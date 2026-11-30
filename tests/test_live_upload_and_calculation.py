import io
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pypdf import PageObject, PdfWriter, PdfReader
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject
from app.database import Base, engine, SessionLocal
from app.models import Document, ExtractedParameter, ChromatogramPeak, TLCRecord, Finding, VerificationCase
from app.api.documents import ingest_file_bytes

def create_dynamic_test_pdf() -> bytes:
    """Creates a valid PDF document with analytical laboratory report content."""
    writer = PdfWriter()
    page = PageObject.create_blank_page(width=612, height=792)
    
    font = DictionaryObject({
        NameObject('/Type'): NameObject('/Font'),
        NameObject('/Subtype'): NameObject('/Type1'),
        NameObject('/BaseFont'): NameObject('/Helvetica')
    })
    font_ref = writer._add_object(font)

    res = DictionaryObject({
        NameObject('/Font'): DictionaryObject({
            NameObject('/F1'): font_ref
        })
    })
    page[NameObject('/Resources')] = res

    # Construct analytical report stream
    stream_content = b"""BT
/F1 12 Tf
50 720 Td (CERTIFICATE OF ANALYSIS & CHROMATOGRAPHIC REPORT) Tj
0 -25 Td (Product Name: Amoxicillin Trihydrate Capsules) Tj
0 -18 Td (Batch Number: BATCH-AMX-9941) Tj
0 -18 Td (Sample ID: SMP-AMX-01) Tj
0 -18 Td (Sample Weight: 250.5 mg) Tj
0 -18 Td (Standard Weight: 50.1 mg) Tj
0 -18 Td (Standard Area: 1250000) Tj
0 -18 Td (Sample Area: 1251500) Tj
0 -18 Td (Reported Assay: 99.85 %) Tj
0 -25 Td (TLC REPORT IDENTIFICATION TEST) Tj
0 -18 Td (Substance Distance: 52.0 mm) Tj
0 -18 Td (Solvent Front Distance: 100.0 mm) Tj
0 -18 Td (Reported Rf: 0.5200) Tj
0 -25 Td (CHROMATOGRAPHIC PEAK INTEGRATION TABLE) Tj
0 -18 Td (Peak# Name Retention_Time Area Height Tailing Plates Resolution Area%) Tj
0 -18 Td (1 Amoxicillin 3.45 1251500 85400 1.15 4800 0.00 99.85) Tj
0 -18 Td (2 Impurity_A 6.12 1850 120 1.08 6100 4.50 0.15) Tj
ET"""
    stream = DecodedStreamObject()
    stream.set_data(stream_content)
    page[NameObject('/Contents')] = writer._add_object(stream)
    writer.add_page(page)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()

def test_live_file_upload_and_actual_calculation():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    print("=" * 70)
    print("  TESTING REAL DOCUMENT UPLOAD & LIVE DETERMINISTIC CALCULATIONS")
    print("=" * 70)

    # 1. Dynamically generate real PDF document
    pdf_bytes = create_dynamic_test_pdf()
    assert len(pdf_bytes) > 0, "PDF bytes should be generated"

    # 2. Perform live upload and extraction
    upload_data = ingest_file_bytes(
        filename="Amoxicillin_Analytical_Report.pdf",
        contents=pdf_bytes,
        document_type="HPLC_REPORT",
        case_id=None,
        db=db
    )
    doc_id = upload_data["document_id"]
    case_id = upload_data["case_id"]
    print(f"[OK] Live Upload Succeeded: Doc ID={doc_id}, Case ID={case_id}, SHA-256={upload_data['sha256']}")

    # 3. Verify extracted parameters in DB
    params = db.query(ExtractedParameter).filter(ExtractedParameter.document_id == doc_id).all()
    print(f"[OK] Extracted Parameters Count: {len(params)}")
    assert len(params) > 0, "Parameters should be extracted"
    for p in params:
        print(f"     * {p.raw_key}: {p.raw_value} -> Canonical: {p.canonical_key} (Num: {p.normalized_numeric_value})")

    # 4. Verify Chromatogram Peaks & System Suitability
    peaks = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id == doc_id).all()
    print(f"\n[OK] Extracted Chromatogram Peaks: {len(peaks)}")
    assert len(peaks) == 2, f"Both peaks must be parsed, got {len(peaks)}"
    for pk in peaks:
        print(f"     * Peak #{pk.peak_number}: {pk.peak_name} | RT: {pk.retention_time} min | Area: {pk.peak_area} | Plates N: {pk.theoretical_plates} | Tailing T: {pk.tailing_factor}")
        assert pk.retention_time > 0
        assert pk.peak_area > 0

    # 5. Verify TLC Record Extraction
    tlc_records = db.query(TLCRecord).filter(TLCRecord.document_id == doc_id).all()
    print(f"\n[OK] Extracted TLC Records: {len(tlc_records)}")
    assert len(tlc_records) >= 1, "TLC distance data must be extracted"
    tlc = tlc_records[0]
    print(f"     * Substance Distance: {tlc.substance_distance_mm} mm | Solvent Front: {tlc.solvent_front_distance_mm} mm")
    print(f"     * Deterministic Calculated Rf: {tlc.calculated_rf} | Reported Rf: {tlc.reported_rf}")
    assert tlc.calculated_rf == 0.52, f"Calculated Rf must equal 52/100=0.52, got {tlc.calculated_rf}"

    # 6. Verify Cross-Document / Intra-Document Consistency Findings
    findings = db.query(Finding).filter(Finding.case_id == case_id).all()
    print(f"\n[OK] Automated Findings Evaluated: {len(findings)}")
    for f in findings:
        print(f"     * [{f.severity}] {f.category} ({f.rule_id}): {f.description}")

    print("\n" + "=" * 70)
    print("  ALL LIVE UPLOAD, EXTRACTION & CALCULATION TESTS PASSED!")
    print("=" * 70)

if __name__ == "__main__":
    test_live_file_upload_and_actual_calculation()

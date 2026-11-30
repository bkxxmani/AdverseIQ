import io
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pypdf import PageObject, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject
from app.database import Base, engine, SessionLocal
from app.models import RegulatoryBook, RuleChunk, RegulatoryRule, Document, VerificationCase, Finding
from app.api.admin_rules import execute_book_chunking
from app.api.documents import ingest_file_bytes

def create_sample_regulatory_pdf() -> bytes:
    """Creates a sample multi-page regulatory rule book with sections and monograph specifications."""
    writer = PdfWriter()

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

    # Page 1: Chapter & General System Suitability Limits
    page1 = PageObject.create_blank_page(width=612, height=792)
    page1[NameObject('/Resources')] = res
    p1_content = b"""BT
/F1 12 Tf
50 720 Td (CHAPTER 621 CHROMATOGRAPHIC SYSTEM SUITABILITY) Tj
0 -25 Td (SECTION 1: GENERAL SYSTEM SUITABILITY ACCEPTANCE CRITERIA) Tj
0 -18 Td (The chromatographic system is deemed suitable only when all suitability criteria are met.) Tj
0 -18 Td (The column efficiency or theoretical plates should be not less than 2000 for the main peak.) Tj
0 -18 Td (The peak tailing factor shall be not more than 2.0 unless otherwise stated in the monograph.) Tj
0 -18 Td (The peak resolution between critical peak pairs shall be not less than 1.5.) Tj
0 -25 Td (SECTION 2: LABORATORY TESTING RECORDS) Tj
0 -18 Td (All analytical records shall include sample weight, standard weight, analyst name, and testing date.) Tj
ET"""
    stream1 = DecodedStreamObject()
    stream1.set_data(p1_content)
    page1[NameObject('/Contents')] = writer._add_object(stream1)
    writer.add_page(page1)

    # Page 2: Monograph Specification
    page2 = PageObject.create_blank_page(width=612, height=792)
    page2[NameObject('/Resources')] = res
    p2_content = b"""BT
/F1 12 Tf
50 720 Td (MONOGRAPH: AMOXICILLIN FINISHED PRODUCT SPECIFICATION) Tj
0 -25 Td (ITEM 17: FINISHED PRODUCT RELEASE CRITERIA) Tj
0 -18 Td (Assay of Amoxicillin shall be not less than 98.0 % and not more than 102.0 % of the stated amount.) Tj
0 -18 Td (TLC Identification test: Rf value between 0.50 to 0.60.) Tj
0 -18 Td (Every Certificate of Analysis must state batch number, testing date, and QC conclusion.) Tj
ET"""
    stream2 = DecodedStreamObject()
    stream2.set_data(p2_content)
    page2[NameObject('/Contents')] = writer._add_object(stream2)
    writer.add_page(page2)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()

def test_admin_and_chunking_flow():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    print("=" * 70)
    print("  TESTING ADMIN REGULATORY BOOK INGESTION & CHUNKING WORKBENCH")
    print("=" * 70)

    # 1. Generate & Save Regulatory Book
    rule_pdf_bytes = create_sample_regulatory_pdf()
    from app.config import RULES_DIR
    book_path = RULES_DIR / "USP_General_Chapter_621_Test.pdf"
    with open(book_path, "wb") as f:
        f.write(rule_pdf_bytes)

    book = RegulatoryBook(
        file_name="USP_General_Chapter_621_Test.pdf",
        title="USP General Chapter <621> & Monograph Guide",
        authority="USP / US FDA",
        regulation_code="USP <621>",
        file_path=str(book_path),
        file_hash_sha256="abc123testsha256",
        page_count=2,
        status="UPLOADED"
    )
    db.add(book)
    db.commit()
    db.refresh(book)
    print(f"[OK] Rule Book Ingested: ID={book.id}, Title='{book.title}', Pages={book.page_count}")

    # 2. Execute Chunking Engine
    chunk_res = execute_book_chunking(book.id, db)
    print(f"[OK] Chunking Executed: Total Chunks={chunk_res['total_chunks']}, Candidates Detected={chunk_res['rule_candidates_found']}")
    assert chunk_res["total_chunks"] >= 2, "Should generate at least 2 structured chunks"

    # 3. Inspect Extracted Chunks
    chunks = db.query(RuleChunk).filter(RuleChunk.book_id == book.id).order_by(RuleChunk.chunk_index.asc()).all()
    for c in chunks:
        cand = c.detected_rule_candidate or {}
        print(f"\n   * Chunk #{c.chunk_index} [P.{c.page_number}] Header: '{c.section_header}'")
        print(f"     Type: {c.chunk_type} | Detected Rule: {cand.get('summary', 'None')}")
        print(f"     Text snippet: {c.content_text[:120]}...")

    # 4. Promote a Candidate Chunk to an Active Rule
    candidate_chunk = next((c for c in chunks if c.chunk_type == "SYSTEM_SUITABILITY" and c.detected_rule_candidate.get("parameter_target") == "tailing_factor"), chunks[0])
    cand_info = candidate_chunk.detected_rule_candidate or {}

    promoted_rule = RegulatoryRule(
        book_id=book.id,
        authority=book.authority,
        regulation_code=book.regulation_code,
        title="USP <621> Peak Tailing Constraint",
        section=candidate_chunk.section_header,
        document_type_applied="HPLC_REPORT",
        requirement_text=candidate_chunk.content_text,
        rule_type=cand_info.get("rule_type", "BOUNDARY"),
        parameter_target=cand_info.get("parameter_target", "tailing_factor"),
        operator=cand_info.get("operator", "<="),
        threshold_value=cand_info.get("threshold_value", 2.0),
        severity_if_missing="MAJOR",
        source_page_number=candidate_chunk.page_number,
        is_active=True
    )
    db.add(promoted_rule)
    candidate_chunk.is_promoted_to_rule = True
    db.commit()
    db.refresh(promoted_rule)
    print(f"\n[OK] Promoted Chunk to Active Rule: ID={promoted_rule.id}, Target={promoted_rule.parameter_target} {promoted_rule.operator} {promoted_rule.threshold_value}")

    print("\n" + "=" * 70)
    print("  ALL ADMIN INGESTION, CHUNKING & PROMOTION TESTS PASSED!")
    print("=" * 70)

if __name__ == "__main__":
    test_admin_and_chunking_flow()

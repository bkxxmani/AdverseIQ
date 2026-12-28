import os
import tempfile
from fastapi.testclient import TestClient
from fpdf import FPDF
from docx import Document as DocxDocument

from app.main import app
from app.extractors.pdf_extractor import extract_pdf_data
from app.extractors.docx_extractor import extract_docx_data
from app.engines.rule_evaluator import eval_json_logic, attach_visual_locations
from app.security import create_access_token


def test_pymupdf_real_bounding_boxes():
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(90, 10, "Batch Number: AMX-2026-01", ln=True)
    pdf.cell(90, 10, "Assay HPLC: 99.2 %", ln=True)

    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp_path = tmp.name
    try:
        pdf.output(tmp_path)
        res = extract_pdf_data(tmp_path)
        assert res["page_count"] == 1
        assert len(res["parameters"]) >= 2
        bb = res["parameters"][0]["bbox"]
        assert len(bb) == 4
        assert 0.0 <= bb[0] < bb[2] <= 1.0
        assert 0.0 <= bb[1] < bb[3] <= 1.0
        # Real PyMuPDF coordinates should not be hardcoded 0.05..0.95 width
        assert bb[2] < 0.90
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_docx_block_id_and_preview_html():
    doc = DocxDocument()
    doc.add_heading("Certificate of Analysis", level=1)
    doc.add_paragraph("Batch Number: DOCX-BATCH-09")
    tbl = doc.add_table(rows=1, cols=2)
    tbl.rows[0].cells[0].text = "Assay"
    tbl.rows[0].cells[1].text = "94.5 %"

    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp_path = tmp.name
    try:
        doc.save(tmp_path)
        res = extract_docx_data(tmp_path)
        assert len(res["parameters"]) >= 2
        p_batch = next(p for p in res["parameters"] if "Batch" in p["raw_key"])
        p_assay = next(p for p in res["parameters"] if "Assay" in p["raw_key"])
        assert p_batch["block_id"].startswith("p-")
        assert p_assay["block_id"].startswith("tr-")
        assert f'data-block-id="{p_batch["block_id"]}"' in res["preview_html"]
        assert f'data-block-id="{p_assay["block_id"]}"' in res["preview_html"]
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_json_logic_and_visual_location_grounding():
    assert eval_json_logic({"and": [{">=": [{"var": "assay"}, 98.0]}, {"<=": [{"var": "assay"}, 102.0]}]}, {"assay": 99.1}) is True
    assert eval_json_logic({"and": [{">=": [{"var": "assay"}, 98.0]}, {"<=": [{"var": "assay"}, 102.0]}]}, {"assay": 95.0}) is False
    assert eval_json_logic({"missing": ["batch_number"]}, {"assay": 99.1}) == ["batch_number"]

    findings = [{
        "rule_id": "RULE_ASSAY_OOS",
        "category": "QUANTITATIVE_LIMIT",
        "severity": "CRITICAL",
        "description": "Assay percentage 94.5% is below limit.",
        "reason": "Observed 94.5%, expected 98.0-102.0%",
    }]
    params = [{
        "canonical_key": "assay_percentage",
        "raw_key": "Assay",
        "raw_value": "94.5 %",
        "page_number": 1,
        "bbox": [0.12, 0.34, 0.55, 0.37],
        "block_id": "tr-0-0",
    }]
    grounded = attach_visual_locations(findings, params)
    assert grounded[0]["bbox"] == [0.12, 0.34, 0.55, 0.37]
    assert grounded[0]["block_id"] == "tr-0-0"
    assert grounded[0]["source_type"] == "DETERMINISTIC_RULE"
    assert len(grounded[0]["rectification"]) > 10


def test_document_upload_and_visual_preview_endpoints():
    client = TestClient(app)
    token = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    headers = {"Authorization": f"Bearer {token}"}

    doc = DocxDocument()
    doc.add_paragraph("Batch Number: TEST-DOCX-01")
    doc.add_paragraph("Assay: 95.0 %")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp_path = tmp.name
    try:
        doc.save(tmp_path)
        with open(tmp_path, "rb") as f:
            resp = client.post(
                "/api/v1/documents/upload",
                headers=headers,
                files={"file": ("test_coa.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                data={"document_type": "COA", "jurisdiction": "CDSCO"},
            )
        assert resp.status_code == 200
        data = resp.json()
        doc_id = data["document_id"]
        assert doc_id is not None
        assert data["file_format"] == "DOCX"
        assert "preview_html" not in data

        prev_resp = client.get(f"/api/v1/documents/{doc_id}/preview-html", headers=headers)
        assert prev_resp.status_code == 403

        file_resp = client.get(f"/api/v1/documents/{doc_id}/file", headers=headers)
        assert file_resp.status_code == 403

        dl_resp = client.get(f"/api/v1/documents/{doc_id}/download", headers=headers)
        assert dl_resp.status_code == 403
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

import os
import tempfile
import uuid
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_access_token


def test_phase4_anda_ten_modules_and_twelve_reports():
    client = TestClient(app)
    analyst_tok = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    admin_tok = create_access_token({"username": "admin", "email": "admin_regulatory_lead@adversiq.local", "role": "admin"})
    h_analyst = {"Authorization": f"Bearer {analyst_tok}"}
    h_admin = {"Authorization": f"Bearer {admin_tok}"}

    anda_num = f"ANDA-{uuid.uuid4().hex[:6].upper()}"
    create_resp = client.post(
        "/api/v1/anda/projects",
        headers=h_analyst,
        json={
            "application_number": anda_num,
            "generic_product_name": "Metformin HCl 500mg ER Tablets",
            "active_ingredient": "Metformin Hydrochloride",
            "rld_name": "Glucophage XR",
            "rld_application_number": "NDA-021202",
            "patent_certification": "Paragraph IV",
        },
    )
    assert create_resp.status_code == 200
    pid = create_resp.json()["project"]["id"]

    # Upload CMC doc to A05
    doc = DocxDocument()
    doc.add_paragraph("Drug Product Composition and Batch Formula.")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp_path = tmp.name
    try:
        doc.save(tmp_path)
        with open(tmp_path, "rb") as f:
            up_cmc = client.post(
                f"/api/v1/anda/projects/{pid}/upload",
                headers=h_analyst,
                files={"file": ("cmc_m3.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                data={"module_code": "A05", "ectd_sequence": "0000"},
            )
        assert up_cmc.status_code == 200
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    # Upload invalid PDF to A02 to verify Technical Validation Failed
    bad_pdf = client.post(
        f"/api/v1/anda/projects/{pid}/upload",
        headers=h_analyst,
        files={"file": ("corrupt_ectd.pdf", b"NOT_A_REAL_PDF_HEADER", "application/pdf")},
        data={"module_code": "A02", "ectd_sequence": "0000"},
    )
    assert bad_pdf.status_code == 200
    assert bad_pdf.json()["pdf_tech_valid"] is False

    # Log FDA IR communication
    comm_resp = client.post(
        f"/api/v1/anda/projects/{pid}/fda-communications",
        headers=h_analyst,
        json={"comm_type": "IR", "reference_id": "IR-2026-01", "summary": "Clarify BE fasting data"},
    )
    assert comm_resp.status_code == 200
    assert len(comm_resp.json()["fda_communications"]) == 1

    # Verify before legal sign-off: A03 must be Review Required, A02 Technical Validation Failed
    v1 = client.post(f"/api/v1/anda/projects/{pid}/verify", headers=h_analyst)
    assert v1.status_code == 200
    d1 = v1.json()
    assert len(d1["module_states"]) == 10
    a03 = next(m for m in d1["module_states"] if m["module_code"] == "A03")
    assert a03["status"] == "Review Required"
    a02 = next(m for m in d1["module_states"] if m["module_code"] == "A02")
    assert a02["status"] == "Technical Validation Failed"

    # Legal counsel clears A03
    leg_resp = client.post(
        f"/api/v1/anda/projects/{pid}/legal-review",
        headers=h_analyst,
        json={"legal_review_status": "Legal Approved", "counsel_note": "Paragraph IV notice verified."},
    )
    assert leg_resp.status_code == 200

    # Admin cannot mark Dossier Ready while missing modules remain (409)
    bad_app = client.post(
        f"/api/v1/anda/projects/{pid}/approve",
        headers=h_admin,
        json={"decision": "Dossier Ready for Authorized Submission Review", "comments": "Test", "password": "admin123"},
    )
    assert bad_app.status_code == 409

    # Verify all 12 required ANDA report endpoints
    reports = [
        "dossier-readiness", "ectd-validation", "rld-equivalence", "patent-exclusivity",
        "cmc", "bioequivalence", "labeling", "stability",
        "facility-dmf", "fda-deficiencies", "missing-documents", "evidence-index"
    ]
    for rep in reports:
        r = client.get(f"/api/v1/anda/projects/{pid}/export/{rep}", headers=h_analyst)
        assert r.status_code == 200

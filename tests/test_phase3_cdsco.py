import os
import tempfile
import uuid
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_access_token


def test_phase3_cdsco_ten_modules_and_reports():
    client = TestClient(app)
    analyst_tok = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    admin_tok = create_access_token({"username": "admin", "email": "admin_regulatory_lead@adversiq.local", "role": "admin"})
    h_analyst = {"Authorization": f"Bearer {analyst_tok}"}
    h_admin = {"Authorization": f"Bearer {admin_tok}"}

    app_ref = f"CDSCO-APP-{uuid.uuid4().hex[:6].upper()}"
    create_resp = client.post(
        "/api/v1/cdsco/assessments",
        headers=h_analyst,
        json={
            "application_ref": app_ref,
            "company_name": "AdversIQ Pharma Pvt Ltd",
            "site_address": "Plot 42, Genome Valley, Hyderabad",
            "licence_number": "TS/25/2026/001",
            "responsible_officer": "Dr. A. Rao",
        },
    )
    assert create_resp.status_code == 200
    aid = create_resp.json()["registration"]["id"]

    # Upload Schedule M evidence to C03
    doc = DocxDocument()
    doc.add_paragraph("Premises and sanitation SOP verified.")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp_path = tmp.name
    try:
        doc.save(tmp_path)
        with open(tmp_path, "rb") as f:
            up_resp = client.post(
                f"/api/v1/cdsco/assessments/{aid}/upload",
                headers=h_analyst,
                files={"file": ("schedule_m_sop.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                data={"module_code": "C03", "document_type": "SOP"},
            )
        assert up_resp.status_code == 200
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    # Mark C08 as Not Applicable (must require justification)
    na_bad = client.post(
        f"/api/v1/cdsco/assessments/{aid}/not-applicable",
        headers=h_analyst,
        json={"module_code": "C08", "justification": "no"},
    )
    assert na_bad.status_code == 422

    na_ok = client.post(
        f"/api/v1/cdsco/assessments/{aid}/not-applicable",
        headers=h_analyst,
        json={"module_code": "C08", "justification": "API intermediate exported immediately; stability handled by finished dosage manufacturer."},
    )
    assert na_ok.status_code == 200

    # Run 10-Module Check
    ver_resp = client.post(f"/api/v1/cdsco/assessments/{aid}/verify", headers=h_analyst)
    assert ver_resp.status_code == 200
    dash = ver_resp.json()
    assert len(dash["module_states"]) == 10
    assert len(dash["schedule_m_matrix"]) == 11
    c08 = next(m for m in dash["module_states"] if m["module_code"] == "C08")
    assert c08["status"] == "Not Applicable"
    c04 = next(m for m in dash["module_states"] if m["module_code"] == "C04")
    assert c04["status"] == "Missing Evidence"

    # Admin cannot complete assessment while missing evidence remains (409)
    bad_app = client.post(
        f"/api/v1/cdsco/assessments/{aid}/approve",
        headers=h_admin,
        json={"decision": "Assessment Completed", "comments": "Trying completion", "password": "admin123"},
    )
    assert bad_app.status_code == 409

    # Verify all 10 required CDSCO report endpoints
    reports = [
        "assessment-report", "schedule-m", "licence", "manufacturing-docs",
        "raw-materials", "validation", "qc-analytical", "stability",
        "deficiencies-capa", "missing-evidence"
    ]
    for rep in reports:
        r = client.get(f"/api/v1/cdsco/assessments/{aid}/export/{rep}", headers=h_analyst)
        assert r.status_code == 200

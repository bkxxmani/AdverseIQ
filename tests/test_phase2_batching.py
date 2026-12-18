import os
import tempfile
import uuid
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.main import app
from app.security import create_access_token


def test_phase2_batching_end_to_end():
    client = TestClient(app)
    analyst_tok = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    admin_tok = create_access_token({"username": "admin", "email": "admin_regulatory_lead@adversiq.local", "role": "admin"})
    h_analyst = {"Authorization": f"Bearer {analyst_tok}"}
    h_admin = {"Authorization": f"Bearer {admin_tok}"}

    # 1. Create Modular Product Project with Custom Rules
    proj_resp = client.post(
        "/api/v1/batching/projects",
        headers=h_analyst,
        json={
            "name": f"Amoxicillin 500mg {uuid.uuid4().hex[:5]}",
            "product_code": "AMX-500",
            "dosage_form": "Tablet",
            "strength": "500 mg",
            "master_formula_ref": "MFR-AMX-01",
            "custom_rules": [
                {
                    "name": "Assay Limits",
                    "parameter": "assay_percentage",
                    "operator": "RANGE",
                    "min_value": 98.0,
                    "max_value": 102.0,
                    "severity": "CRITICAL",
                }
            ],
        },
    )
    assert proj_resp.status_code == 200
    proj_id = proj_resp.json()["id"]

    # 2. Register Batch in the Product Stream
    batch_num = f"AMX-BATCH-{uuid.uuid4().hex[:6].upper()}"
    reg_resp = client.post(
        f"/api/v1/batching/projects/{proj_id}/batches",
        headers=h_analyst,
        json={
            "batch_number": batch_num,
            "batch_size": "100,000 Tablets",
            "mfg_date": "2026-12-01",
            "expiry_date": "2028-11-30",
            "mfg_site": "Plant A - Hyderabad",
        },
    )
    assert reg_resp.status_code == 200
    batch_id = reg_resp.json()["identification"]["id"]

    # 3. Attach Batch Document to M05 with OOS Assay (94.5%)
    doc = DocxDocument()
    doc.add_paragraph(f"Batch Number: {batch_num}")
    doc.add_paragraph("Assay: 94.5 %")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp_path = tmp.name
    try:
        doc.save(tmp_path)
        with open(tmp_path, "rb") as f:
            up_resp = client.post(
                f"/api/v1/batching/batches/{batch_id}/upload",
                headers=h_analyst,
                files={"file": ("batch_coa.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                data={"module_code": "M05", "document_type": "COA"},
            )
        assert up_resp.status_code == 200
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    # 4. Update Yield Reconciliation (M10)
    rec_resp = client.put(
        f"/api/v1/batching/batches/{batch_id}/reconciliation",
        headers=h_analyst,
        json={
            "theoretical_yield": 1000.0,
            "actual_yield": 985.0,
            "rejected_quantity": 10.0,
            "recorded_losses": 5.0,
        },
    )
    assert rec_resp.status_code == 200
    assert rec_resp.json()["percentage_yield"] == 98.5
    assert rec_resp.json()["unexplained_discrepancies"] == 0.0

    # 5. Run 10-Module Verification
    ver_resp = client.post(f"/api/v1/batching/batches/{batch_id}/verify", headers=h_analyst)
    assert ver_resp.status_code == 200
    dash = ver_resp.json()
    assert len(dash["module_summary"]) == 10
    # Missing modules must never pass
    m02 = next(m for m in dash["module_summary"] if m["module_code"] == "M02")
    assert m02["verification_status"] == "Missing Information"
    # Custom rule for Assay 94.5% must fail
    assay_fail = [f for f in dash["detailed_findings"] if f["field_checked"] == "assay_percentage" and f["status"] == "FAIL"]
    assert len(assay_fail) >= 1

    # 6. QA E-Signature Gate checks
    # Non-admin blocked (403)
    non_admin_disp = client.post(
        f"/api/v1/batching/batches/{batch_id}/dispose",
        headers=h_analyst,
        json={"final_disposition": "On Hold", "qa_comments": "Hold test", "password": "analyst123"},
    )
    assert non_admin_disp.status_code == 403

    # Admin cannot release when critical/missing items exist (409)
    bad_rel = client.post(
        f"/api/v1/batching/batches/{batch_id}/dispose",
        headers=h_admin,
        json={"final_disposition": "Approved for Release", "qa_comments": "Trying release", "password": "admin123"},
    )
    assert bad_rel.status_code == 409

    # Admin can place On Hold with valid password
    hold_resp = client.post(
        f"/api/v1/batching/batches/{batch_id}/dispose",
        headers=h_admin,
        json={"final_disposition": "On Hold", "qa_comments": "OOS assay and missing BMR", "password": "admin123"},
    )
    assert hold_resp.status_code == 200
    assert hold_resp.json()["identification"]["overall_status"] == "On Hold"
    assert hold_resp.json()["qa_assessment"]["e_signature_hash"] is not None

    # 7. Verify all 6 required report exports
    for ep in ["pdf", "excel", "csv", "modules", "evidence-index", "audit-trail", "disposition"]:
        exp_r = client.get(f"/api/v1/batching/batches/{batch_id}/export/{ep}", headers=h_analyst)
        assert exp_r.status_code == 200

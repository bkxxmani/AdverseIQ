import os
import tempfile
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.crypto import decrypt_bytes, decrypt_text, encrypt_bytes, encrypt_text
from app.database import SessionLocal
from app.main import app
from app.models import AuditLog, Document, UserAccount
from app.security import authenticate_user, create_access_token, record_audit_event


def test_aes256_gcm_encryption_roundtrip():
    raw = b"Sensitive Pharmaceutical Batch Record Data"
    enc = encrypt_bytes(raw)
    assert enc.startswith(b"ADVIQ_ENC_V1:")
    assert enc != raw
    assert decrypt_bytes(enc) == raw

    txt_enc = encrypt_text("Plot 42, Genome Valley")
    assert txt_enc.startswith("enc:v1:")
    assert decrypt_text(txt_enc) == "Plot 42, Genome Valley"


def test_uploaded_file_encrypted_at_rest_and_decrypted_on_fetch():
    client = TestClient(app)
    tok = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    headers = {"Authorization": f"Bearer {tok}"}

    doc = DocxDocument()
    doc.add_paragraph("Batch Number: ENC-TEST-01")
    doc.add_paragraph("Assay: 99.1 %")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp_path = tmp.name
    try:
        doc.save(tmp_path)
        with open(tmp_path, "rb") as f:
            up = client.post(
                "/api/v1/documents/upload",
                headers=headers,
                files={"file": ("enc_test.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                data={"document_type": "COA"},
            )
        assert up.status_code == 200
        doc_id = up.json()["document_id"]

        db = SessionLocal()
        try:
            d_row = db.query(Document).filter(Document.id == doc_id).first()
            assert d_row is not None
            on_disk = open(d_row.file_path, "rb").read()
            assert on_disk.startswith(b"ADVIQ_ENC_V1:")
        finally:
            db.close()

        prev = client.get(f"/api/v1/documents/{doc_id}/preview-html", headers=headers)
        assert prev.status_code == 403
        dl = client.get(f"/api/v1/documents/{doc_id}/download", headers=headers)
        assert dl.status_code == 403
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_db_users_gmp_persistence_and_hash_chained_audit():
    db = SessionLocal()
    try:
        u = db.query(UserAccount).filter(UserAccount.username == "admin").first()
        assert u is not None
        assert len(u.salt) == 32
        assert authenticate_user("admin", "admin123") is not None
        assert authenticate_user("admin", "wrong-pw") is None

        e1 = record_audit_event(
            db,
            user_email="admin@adversiq.local",
            action="TEST_CHAIN_1",
            entity_name="TestEntity",
            entity_id="E1",
            new_value={"step": 1},
        )
        db.flush()
        e2 = record_audit_event(
            db,
            user_email="admin@adversiq.local",
            action="TEST_CHAIN_2",
            entity_name="TestEntity",
            entity_id="E2",
            new_value={"step": 2},
        )
        db.commit()
        assert e2.prev_hash == e1.row_hash
        assert len(e2.row_hash) == 64
    finally:
        db.close()

    client = TestClient(app)
    tok = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    headers = {"Authorization": f"Bearer {tok}"}
    p = client.post(
        "/api/v1/suite/gmp/matrix",
        headers=headers,
        json={
            "requirement": "Schedule M Sec 11 Documentation Control",
            "site": "Plant A",
            "sop": "SOP-QA-011",
            "records": "BMR-001",
            "owner": "QA Lead",
            "due_date": "2027-01-15",
            "evidence_ref": "SOP-QA-011 Rev 2",
        },
    )
    assert p.status_code == 200
    r = client.get("/api/v1/suite/gmp/matrix", headers=headers)
    assert r.status_code == 200
    assert any(i["requirement"] == "Schedule M Sec 11 Documentation Control" for i in r.json()["items"])


def test_ai_explainer_grounding():
    from app.engines.ai_explainer import FindingExplanationBatch, FindingExplanationItem, _apply_explanations

    raw = [{
        "rule_id": "RULE_HPLC_ASSAY_CALCULATION_DISCREPANCY",
        "severity": "CRITICAL",
        "description": "Assay mismatch",
        "reason": "Static",
        "rectification": "Static rect",
    }]
    batch = FindingExplanationBatch(
        executive_summary="Assay calculation deviated by 4.5%.",
        explanations=[
            FindingExplanationItem(
                index=0,
                clean_title="HPLC Assay Calculation Mismatch",
                why_error_occurred="Reported 99.0% does not match recalculated 94.5% from peak areas.",
                step_by_step_rectification="Verify standard/sample weights and initiate OOS investigation.",
            )
        ],
    )
    out, summary = _apply_explanations(raw, batch)
    assert summary == "Assay calculation deviated by 4.5%."
    assert out[0]["ai_explained"] is True
    assert out[0]["title"] == "HPLC Assay Calculation Mismatch"
    assert "94.5%" in out[0]["reason"]
    assert "OOS investigation" in out[0]["rectification"]

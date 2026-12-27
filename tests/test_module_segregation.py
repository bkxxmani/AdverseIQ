import uuid
from fastapi.testclient import TestClient
from app.main import app
from app.security import create_access_token


def test_regulatory_and_batching_complete_segregation():
    client = TestClient(app)
    tok = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    headers = {"Authorization": f"Bearer {tok}"}

    shared_lot = f"LOT-SEG-{uuid.uuid4().hex[:6].upper()}"
    reg_file = f"reg_coa_{uuid.uuid4().hex[:6]}.csv"
    batch_file = f"batch_coa_{uuid.uuid4().hex[:6]}.csv"

    csv_reg = f"Product Name,Paracetamol\nBatch Number,{shared_lot}\nAssay,99.2%\n".encode("utf-8")
    csv_batch = f"Product Name,Paracetamol\nBatch Number,{shared_lot}\nAssay,98.4%\n".encode("utf-8")

    # Upload to REGULATORY
    r1 = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": (reg_file, csv_reg, "text/csv")},
        data={"document_type": "COA", "jurisdiction": "CDSCO", "module_domain": "REGULATORY"},
    )
    assert r1.status_code == 200
    reg_doc_id = r1.json()["document_id"]

    # Upload to BATCHING
    r2 = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": (batch_file, csv_batch, "text/csv")},
        data={"document_type": "COA", "jurisdiction": "BATCH", "module_domain": "BATCHING"},
    )
    assert r2.status_code == 200
    batch_doc_id = r2.json()["document_id"]

    # 1. Separate Document Management
    reg_docs = client.get("/api/v1/documents?module_domain=REGULATORY", headers=headers).json()
    batch_docs = client.get("/api/v1/documents?module_domain=BATCHING", headers=headers).json()
    reg_ids = {d["id"] for d in reg_docs}
    batch_ids = {d["id"] for d in batch_docs}
    assert reg_doc_id in reg_ids
    assert batch_doc_id not in reg_ids
    assert batch_doc_id in batch_ids
    assert reg_doc_id not in batch_ids

    # 2. Separate Findings
    reg_findings = client.get("/api/v1/findings?module_domain=REGULATORY", headers=headers).json()
    batch_findings = client.get("/api/v1/findings?module_domain=BATCHING", headers=headers).json()
    assert all(f.get("doc_a_name") != batch_file for f in reg_findings)
    assert all(f.get("doc_a_name") != reg_file for f in batch_findings)

    # 3. Separate Activity History / Audit Trail
    reg_audit = client.get("/api/v1/audit?module_domain=REGULATORY&limit=50", headers=headers).json()
    batch_audit = client.get("/api/v1/audit?module_domain=BATCHING&limit=50", headers=headers).json()
    assert any(a["entity_id"] == reg_doc_id for a in reg_audit)
    assert all(a["entity_id"] != batch_doc_id for a in reg_audit)
    assert any(a["entity_id"] == batch_doc_id for a in batch_audit)
    assert all(a["entity_id"] != reg_doc_id for a in batch_audit)

    # 4. Separate Suite Overview & Integrity Versions & Cases
    reg_iv = client.get("/api/v1/suite/integrity/versions?module_domain=REGULATORY", headers=headers).json()
    batch_iv = client.get("/api/v1/suite/integrity/versions?module_domain=BATCHING", headers=headers).json()
    assert all(d["id"] != batch_doc_id for d in reg_iv["documents"])
    assert all(d["id"] != reg_doc_id for d in batch_iv["documents"])

    reg_cases = client.get("/api/v1/suite/batches?module_domain=REGULATORY", headers=headers).json()["batches"]
    batch_cases = client.get("/api/v1/suite/batches?module_domain=BATCHING", headers=headers).json()["batches"]
    reg_case_ids = {c["id"] for c in reg_cases}
    batch_case_ids = {c["id"] for c in batch_cases}
    assert reg_case_ids.isdisjoint(batch_case_ids)

    # 5. Separate Sidebars & Dashboards in Frontend HTML
    html = client.get("/").text
    assert 'id="sidebar-nav-regulatory"' in html
    assert 'id="sidebar-nav-batching"' in html
    assert 'id="view-dashboard"' in html
    assert 'id="view-batch-dashboard"' in html


def test_cdsco_and_anda_strict_segregation():
    client = TestClient(app)
    tok = create_access_token({"username": "analyst", "email": "qa_analyst@adversiq.local", "role": "user"})
    headers = {"Authorization": f"Bearer {tok}"}

    lot = f"LOT-CA-{uuid.uuid4().hex[:6].upper()}"
    cdsco_csv = f"Product Name,Amoxicillin\nBatch Number,{lot}\nAssay,99.0%\n".encode("utf-8")
    anda_csv = f"Product Name,Metformin\nBatch Number,{lot}\nAssay,99.5%\n".encode("utf-8")

    r_cdsco = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": (f"cdsco_{lot}.csv", cdsco_csv, "text/csv")},
        data={"document_type": "COA", "jurisdiction": "CDSCO", "module_domain": "CDSCO"},
    )
    assert r_cdsco.status_code == 200
    cdsco_doc_id = r_cdsco.json()["document_id"]

    r_anda = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": (f"anda_{lot}.csv", anda_csv, "text/csv")},
        data={"document_type": "COA", "jurisdiction": "ANDA", "module_domain": "ANDA"},
    )
    assert r_anda.status_code == 200
    anda_doc_id = r_anda.json()["document_id"]

    cdsco_ids = {d["id"] for d in client.get("/api/v1/documents?module_domain=CDSCO", headers=headers).json()}
    anda_ids = {d["id"] for d in client.get("/api/v1/documents?module_domain=ANDA", headers=headers).json()}
    assert cdsco_doc_id in cdsco_ids and anda_doc_id not in cdsco_ids
    assert anda_doc_id in anda_ids and cdsco_doc_id not in anda_ids

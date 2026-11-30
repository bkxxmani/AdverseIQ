from fastapi.testclient import TestClient
from app.main import app
from app.database import SessionLocal
from app.models import VerificationCase, Document, ExtractedParameter, ChromatogramPeak, Finding
from app.engines.compiler_diagnostics import format_compiler_diagnostics, determine_error_metadata

client = TestClient(app)

def test_compiler_error_metadata():
    # Test error code mapping
    m1 = determine_error_metadata({"rule_id": "RULE_HPLC_ASSAY_CALCULATION_DISCREPANCY", "severity": "CRITICAL"})
    assert m1["code"] == "E0101"
    assert m1["category"] == "FORMULATION_CALCULATION"

    m2 = determine_error_metadata({"rule_id": "RULE_HPLC_GRAPH_TABLE_MISMATCH", "severity": "CRITICAL"})
    assert m2["code"] == "E0201"
    assert m2["category"] == "GRAPH_VS_TABLE"

    m3 = determine_error_metadata({"rule_id": "RULE_CROSS_BATCH_NUMBER_CONSISTENCY", "severity": "CRITICAL"})
    assert m3["code"] == "E0301"
    assert m3["category"] == "CROSS_DOCUMENTATION"

    m4 = determine_error_metadata({"rule_id": "REGULATORY_BOUNDARY_VIOLATION", "severity": "MAJOR"})
    assert m4["code"] == "E0401"
    assert m4["category"] == "QUANTITATIVE_LIMIT"

    print("[PASS] Diagnostic metadata taxonomy verified.")

def test_compiler_report_generation():
    sample_findings = [
        {
            "rule_id": "RULE_HPLC_ASSAY_CALCULATION_DISCREPANCY",
            "category": "CALCULATION_ERROR",
            "severity": "CRITICAL",
            "doc_a_name": "Amoxicillin_HPLC_Report.pdf",
            "doc_a_page": 2,
            "sub_index": "Table 2: Assay Calculation",
            "description": "Recalculated assay from recorded weights/areas is 19.98%, but report notes 99.85%",
            "decision_impact": "Mathematical calculation mismatch in analytical report",
            "rule_clause": "GD-10 Calculations in IP Clause 11: Formulation Assay",
            "recalculated_formula": "(Sample_Area / Std_Area) * (Std_Weight / Sample_Weight) * Purity * 100",
            "inputs_evaluated": "A_smp=1,251,500, A_std=1,250,000, W_std=50.1mg, W_smp=250.5mg, P=99.8%",
            "value_a": "19.98%",
            "value_b": "99.85%"
        },
        {
            "rule_id": "RULE_HPLC_GRAPH_TABLE_MISMATCH",
            "category": "CHROMATOGRAM_GRAPH_VERIFICATION",
            "severity": "CRITICAL",
            "doc_a_name": "Amoxicillin_HPLC_Report.pdf",
            "doc_a_page": 1,
            "sub_index": "Table 1: Peak Integration vs Table 2: Calculation Worksheet",
            "description": "Chromatogram primary peak has area 1251500, but calculation worksheet records 1250000",
            "decision_impact": "Discrepancy between raw chromatographic peak integration and recorded worksheet value",
            "rule_clause": "21 CFR § 211.194(a) Raw Data Concordance",
            "value_a": "1,251,500",
            "value_b": "1,250,000"
        },
        {
            "rule_id": "RULE_CROSS_BATCH_NUMBER_CONSISTENCY",
            "category": "CROSS_DOC_MISMATCH",
            "severity": "CRITICAL",
            "doc_a_name": "Certificate_of_Analysis.pdf",
            "doc_a_page": 1,
            "doc_b_name": "Amoxicillin_HPLC_Report.pdf",
            "doc_b_page": 1,
            "sub_index": "Header / Identification Table",
            "description": "Mismatch in Batch Number: 'BATCH-AMX-9941' vs 'BATCH-AMX-9942'",
            "decision_impact": "Critical cross-document batch release contradiction",
            "rule_clause": "21 CFR § 211.194 / ALCOA+ Cross-Record Traceability",
            "value_a": "BATCH-AMX-9941",
            "value_b": "BATCH-AMX-9942"
        },
        {
            "rule_id": "REGULATORY_BOUNDARY_VIOLATION",
            "category": "QUANTITATIVE_LIMIT",
            "severity": "MINOR",
            "doc_a_name": "Amoxicillin_HPLC_Report.pdf",
            "doc_a_page": 1,
            "sub_index": "System Suitability & Monograph Limits",
            "description": "Theoretical plates value (1840) fails statutory minimum requirement (>= 2000)",
            "decision_impact": "Column efficiency below pharmacopeial limit",
            "rule_clause": "USP <621> / GD-10 Calculations in IP Clause 22 Column Efficiency",
            "value_a": "1840",
            "value_b": ">= 2000"
        }
    ]

    report = format_compiler_diagnostics(sample_findings, batch_id="BATCH-AMX-9941")
    assert report["verdict"] == "FAIL"
    assert report["error_count"] == 3
    assert report["warning_count"] == 1
    assert "E0101" in report["raw_compiler_output"]
    assert "E0201" in report["raw_compiler_output"]
    assert "E0301" in report["raw_compiler_output"]
    assert "W0401" in report["raw_compiler_output"]
    assert "GD-10 Calculations in IP" in report["raw_compiler_output"]
    assert "^^^^^^" in report["raw_compiler_output"]

    print("\n--- SAMPLE COMPILER TERMINAL OUTPUT ---")
    print(report["raw_compiler_output"])
    print("---------------------------------------\n")
    print("[PASS] Full Compiler Report formatting verified.")

def test_api_compiler_diagnostics_endpoint():
    db = SessionLocal()
    case = db.query(VerificationCase).first()
    case_id = case.id if case else None
    db.close()
    
    if case_id:
        res = client.get(f"/api/v1/cases/{case_id}/compiler-diagnostics")
        assert res.status_code == 200
        data = res.json()
        assert "verdict" in data
        assert "error_count" in data
        assert "raw_compiler_output" in data
        print(f"[PASS] API endpoint returned verdict: {data['verdict']} ({data['error_count']} errors, {data['warning_count']} warnings)")

if __name__ == "__main__":
    test_compiler_error_metadata()
    test_compiler_report_generation()
    test_api_compiler_diagnostics_endpoint()
    print("\n[ALL COMPILER DIAGNOSTIC TESTS PASSED SUCCESSFULLY!]")

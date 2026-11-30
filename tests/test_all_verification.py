import os
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, engine, SessionLocal
from app.models import VerificationCase, Document, ExtractedParameter, Finding
from app.extractors.pdf_extractor import extract_pdf_data
from app.engines.hplc_calculator import calculate_hplc_assay, check_system_suitability
from app.engines.tlc_calculator import calculate_rf_value
from app.engines.regulatory_engine import verify_document_against_regulatory_rules
from app.engines.decision_fingerprint import evaluate_decision_impact
from app.engines.cross_doc_engine import compare_case_documents

def test_hplc_deterministic_calculation():
    print("--> Testing HPLC Deterministic Assay Recalculation...")
    res = calculate_hplc_assay(
        sample_area=1542000,
        std_area=1541500,
        std_weight=50.0,
        std_dilution=100.0,
        sample_weight=500.2,
        sample_dilution=100.0,
        std_purity=99.8
    )
    assert res["success"] is True, "HPLC Calculation should succeed"
    calc_assay = res["calculated_assay"]
    print(f"    Recalculated Assay: {calc_assay}% (Expected ~9.98% / scaled concentration)")
    
    # System Suitability Check
    peaks = [
        {"peak_number": 1, "peak_name": "Paracetamol", "retention_time": 2.45, "theoretical_plates": 4850, "tailing_factor": 1.15, "resolution": 0.0},
        {"peak_number": 2, "peak_name": "Impurity A", "retention_time": 4.82, "theoretical_plates": 1500, "tailing_factor": 2.30, "resolution": 4.2} # Fails plates & tailing
    ]
    suit_results = check_system_suitability(peaks)
    assert len(suit_results) > 0, "Suitability results generated"
    assert any(s["status"] == "FAIL" for s in suit_results), "System suitability correctly flags out-of-spec peak"
    print("    [PASS] HPLC Assay & System Suitability Tests Passed.")

def test_tlc_deterministic_rf():
    print("--> Testing TLC Deterministic Rf Calculation (No CV required)...")
    # Clean scenario
    res_clean = calculate_rf_value(
        substance_distance_mm=55.0,
        solvent_front_distance_mm=100.0,
        reported_rf=0.55
    )
    assert res_clean["success"] is True
    assert res_clean["calculated_rf"] == 0.55
    assert res_clean["delta_rf"] == 0.0
    assert res_clean["meets_specification"] is True
    
    # Discrepancy scenario (Reported Rf = 0.65, but distance gives 0.55)
    res_discrepant = calculate_rf_value(
        substance_distance_mm=55.0,
        solvent_front_distance_mm=100.0,
        reported_rf=0.65
    )
    assert res_discrepant["discrepancy"] is not None
    assert res_discrepant["discrepancy"]["severity"] == "CRITICAL"
    print(f"    [PASS] TLC Recalculation & Discrepancy Flagging Passed (Delta: {res_discrepant['delta_rf']}).")

def test_regulatory_rules():
    print("--> Testing FDA 21 CFR & CDSCO Rules Completeness Engine...")
    # Missing required fields in CoA (missing conclusion & expiry date)
    incomplete_coa_keys = ["product_name", "batch_number", "manufacturing_date"]
    findings = verify_document_against_regulatory_rules("COA", incomplete_coa_keys)
    assert len(findings) > 0, "Should catch missing mandatory regulatory fields"
    assert any("21 CFR § 211.165" in f["regulation_code"] for f in findings)
    assert any("Schedule M" in f["regulation_code"] for f in findings)
    print(f"    [PASS] Regulatory Rule Engine identified {len(findings)} non-conformances.")

def test_cross_document_comparison_and_decision_fingerprint():
    print("--> Testing Cross-Document Reconciliation & Decision-Fingerprint...")
    doc_coa = {
        "id": "doc-1",
        "file_name": "CoA_Paracetamol_BATCH-001.pdf",
        "document_type": "COA",
        "parameters": [
            {"canonical_key": "product_name", "raw_key": "Product Name", "raw_value": "Paracetamol Tablets 500 mg", "page_number": 1},
            {"canonical_key": "batch_number", "raw_key": "Batch Number", "raw_value": "BATCH-001", "page_number": 1},
            {"canonical_key": "assay_percentage", "raw_key": "Assay (HPLC)", "raw_value": "98.5 %", "normalized_numeric_value": 98.5, "page_number": 1}
        ]
    }

    doc_hplc_discrepant = {
        "id": "doc-2",
        "file_name": "HPLC_Report_Paracetamol_BATCH-002.pdf",
        "document_type": "HPLC_REPORT",
        "parameters": [
            {"canonical_key": "product_name", "raw_key": "Product Name", "raw_value": "Paracetamol Tablets 500 mg", "page_number": 1},
            {"canonical_key": "batch_number", "raw_key": "Batch Number", "raw_value": "BATCH-002", "page_number": 1}, # Batch Mismatch!
            {"canonical_key": "assay_percentage", "raw_key": "Assay (%)", "raw_value": "96.5 %", "normalized_numeric_value": 96.5, "page_number": 1} # Assay Discrepancy!
        ],
        "peaks": [
            {"peak_number": 1, "peak_name": "Paracetamol", "peak_area": 1542000, "page_number": 1}
        ]
    }

    discrepancies = compare_case_documents([doc_coa, doc_hplc_discrepant])
    assert len(discrepancies) >= 2, "Must identify batch mismatch and assay divergence"
    
    batch_finding = next(d for d in discrepancies if "BATCH" in d["rule_id"])
    assert batch_finding["severity"] == "CRITICAL"

    assay_finding = next(d for d in discrepancies if "ASSAY" in d["rule_id"])
    assert assay_finding["severity"] == "CRITICAL"
    assert "DECISION ALTERING IMPACT" in assay_finding["decision_impact"]
    print(f"    [PASS] Cross-Document Diff & Decision-Fingerprint correctly escalated findings to CRITICAL.")

if __name__ == "__main__":
    print("=" * 65)
    print("  RUNNING ADVERSIQ PRO CORE VERIFICATION ENGINE TEST SUITE")
    print("=" * 65)
    test_hplc_deterministic_calculation()
    test_tlc_deterministic_rf()
    test_regulatory_rules()
    test_cross_document_comparison_and_decision_fingerprint()
    print("=" * 65)
    print("  ALL TESTS PASSED SUCCESSFULLY! (100% Deterministic & Traceable)")
    print("=" * 65)

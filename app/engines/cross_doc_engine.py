import re
from typing import List, Dict, Any
from app.engines.decision_fingerprint import evaluate_decision_impact
from app.engines.regulatory_engine import verify_document_against_regulatory_rules

def compare_case_documents(
    case_documents: List[Dict[str, Any]],
    specifications: Dict[str, Any] = None,
    rules_catalog: List[Any] = None,
    jurisdiction: str = "FDA"
) -> List[Dict[str, Any]]:
    """
    Cross-compares all parameters, tables, peak graph values, and descriptions
    across all documents within a verification case. Enforces FDA rules strictly when jurisdiction is FDA.
    """
    findings = []
    if not case_documents:
        return findings

    # Global deduplication set — prevents identical regulatory findings from
    # appearing repeatedly when multiple documents share the same missing fields.
    _seen_reg_findings: set = set()

    spec_min = specifications.get("assay_min", 98.0) if specifications else 98.0
    spec_max = specifications.get("assay_max", 102.0) if specifications else 102.0

    # 1. Gather all parameters indexed by canonical key
    param_map: Dict[str, List[Dict[str, Any]]] = {}
    for doc in case_documents:
        doc_id = doc["id"]
        doc_name = doc["file_name"]
        doc_type = doc["document_type"]

        # Run Regulatory Checks for this document against FDA (or specified jurisdiction)
        extracted_keys = [p["canonical_key"] for p in doc.get("parameters", [])]
        extracted_numeric = {p["canonical_key"]: p["normalized_numeric_value"] for p in doc.get("parameters", []) if p.get("normalized_numeric_value") is not None}
        
        # Inject peak parameters for system suitability boundary rules
        if doc.get("peaks"):
            primary_pk = max(doc["peaks"], key=lambda p: p.get("peak_area", 0))
            if primary_pk.get("tailing_factor"):
                extracted_numeric["tailing_factor"] = primary_pk["tailing_factor"]
            if primary_pk.get("theoretical_plates"):
                extracted_numeric["theoretical_plates"] = primary_pk["theoretical_plates"]
            if primary_pk.get("resolution"):
                extracted_numeric["resolution"] = primary_pk["resolution"]

        # Inject TLC calculated Rf if present
        if doc.get("tlc_records"):
            extracted_numeric["calculated_rf"] = doc["tlc_records"][0].get("calculated_rf")

        reg_findings = verify_document_against_regulatory_rules(
            document_type=doc_type,
            extracted_canonical_keys=extracted_keys,
            extracted_numeric_params=extracted_numeric,
            rules_catalog=rules_catalog,
            jurisdiction=jurisdiction
        )
        for rf in reg_findings:
            # Global deduplication key: same rule + same missing fields = same finding
            # Prevents the same regulatory gap from appearing once per document
            missing_fields = tuple(sorted(rf.get("missing_fields", [])))
            dedup_key = (rf["rule_id"], missing_fields)
            if dedup_key in _seen_reg_findings:
                continue
            _seen_reg_findings.add(dedup_key)

            missing_list = rf.get("missing_fields", [])
            reason_text = (
                f"Fields [{', '.join(missing_list)}] were NOT detected in the uploaded document. "
                f"These are mandatory under {rf['authority']} {rf['regulation_code']}."
            ) if missing_list else rf.get("description", "")

            findings.append({
                "rule_id": rf["rule_id"],
                "category": rf.get("category", "REGULATORY_COMPLIANCE"),
                "severity": rf["severity"],
                "description": rf["description"],
                "reason": reason_text,
                "decision_impact": (
                    f"⚠ NON-CONFORMANCE: {rf['authority']} {rf['regulation_code']} — "
                    f"document cannot be legally released or accepted without these fields. "
                    f"Audit observation risk."
                ),
                "doc_a_id": doc_id,
                "doc_a_name": doc_name,
                "doc_a_page": 1,
                "value_a": f"Missing: {', '.join(missing_list)}" if missing_list else "Requirement Not Met",
                "value_b": f"Required by: {rf['authority']} {rf['regulation_code']}",
                "doc_b_id": None,
                "doc_b_name": None,
                "doc_b_page": None,
                "sub_index": rf.get("sub_index", "Mandatory Records Section"),
            })

        for p in doc.get("parameters", []):
            canon = p["canonical_key"]
            if canon not in param_map:
                param_map[canon] = []
            param_map[canon].append({
                "doc_id": doc_id,
                "doc_name": doc_name,
                "doc_type": doc_type,
                "page": p.get("page_number", 1),
                "raw_key": p.get("raw_key", ""),
                "raw_val": p.get("raw_value", ""),
                "numeric_val": p.get("normalized_numeric_value"),
                "unit": p.get("unit")
            })

    # 2. Reconcile Critical Repeated Fields: batch_number, product_name, sample_id
    critical_fields = ["batch_number", "product_name", "sample_id"]
    for field in critical_fields:
        entries = param_map.get(field, [])
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                e1, e2 = entries[i], entries[j]
                if e1["doc_id"] == e2["doc_id"]:
                    continue # only compare across distinct documents

                val1 = clean_str(e1["raw_val"])
                val2 = clean_str(e2["raw_val"])

                if val1 != val2:
                    impact = evaluate_decision_impact(field, e1["raw_val"], e2["raw_val"])
                    findings.append({
                        "rule_id": f"RULE_CROSS_{field.upper()}_CONSISTENCY",
                        "category": "CROSS_DOC_MISMATCH",
                        "severity": impact["severity"],
                        "description": (
                            f"Mismatch in {field.replace('_', ' ').title()}: "
                            f"'{e1['raw_val']}' in {e1['doc_name']} (Page {e1['page']}) vs. "
                            f"'{e2['raw_val']}' in {e2['doc_name']} (Page {e2['page']})."
                        ),
                        "decision_impact": impact["impact_reason"],
                        "rule_clause": "21 CFR § 211.194 / ALCOA+ Cross-Record Traceability",
                        "sub_index": "Header / Identification Table",
                        "doc_a_id": e1["doc_id"],
                        "doc_a_name": e1["doc_name"],
                        "doc_a_page": e1["page"],
                        "value_a": e1["raw_val"],
                        "doc_b_id": e2["doc_id"],
                        "doc_b_name": e2["doc_name"],
                        "doc_b_page": e2["page"],
                        "value_b": e2["raw_val"]
                    })

    # 3. Reconcile Analytical Assay: CoA reported vs HPLC computed vs Specification
    assay_entries = param_map.get("assay_percentage", [])
    if len(assay_entries) >= 2:
        for i in range(len(assay_entries)):
            for j in range(i + 1, len(assay_entries)):
                a1, a2 = assay_entries[i], assay_entries[j]
                if a1["doc_id"] == a2["doc_id"]:
                    continue # only compare across distinct documents

                if a1["numeric_val"] is not None and a2["numeric_val"] is not None:
                    delta = abs(a1["numeric_val"] - a2["numeric_val"])
                    if delta > 0.2: # more than normal analytical variance
                        impact = evaluate_decision_impact(
                            "assay_percentage", a1["numeric_val"], a2["numeric_val"],
                            spec_min, spec_max
                        )
                        findings.append({
                            "rule_id": "RULE_CROSS_ASSAY_CONCORDANCE",
                            "category": "ANALYTICAL_DISCREPANCY",
                            "severity": impact["severity"],
                            "description": (
                                f"Assay Value Inconsistency: {a1['doc_name']} reports {a1['numeric_val']}% "
                                f"while {a2['doc_name']} reports {a2['numeric_val']}% (Delta: {delta:.2f}%)."
                            ),
                            "decision_impact": impact["impact_reason"],
                            "rule_clause": "Finished Product Monograph Concordance / 21 CFR § 211.165",
                            "sub_index": "Certificate vs Test Run Assay",
                            "doc_a_id": a1["doc_id"],
                            "doc_a_name": a1["doc_name"],
                            "doc_a_page": a1["page"],
                            "value_a": f"{a1['numeric_val']}%",
                            "doc_b_id": a2["doc_id"],
                            "doc_b_name": a2["doc_name"],
                            "doc_b_page": a2["page"],
                            "value_b": f"{a2['numeric_val']}%"
                        })

    # 4. Confirm Graph Peak Data vs Calculation Parameters
    # Check if primary peak area in HPLC matches the sample response area used in calculation
    for doc in case_documents:
        peaks = doc.get("peaks", [])
        if peaks and doc["document_type"] == "HPLC_REPORT":
            # Primary peak (highest area)
            primary_peak = max(peaks, key=lambda p: p.get("peak_area", 0))
            # Look for sample area in parameters
            sample_area_param = next(
                (p for p in doc.get("parameters", []) if "sample" in p.get("raw_key", "").lower() and "area" in p.get("raw_key", "").lower()),
                None
            )
            if sample_area_param and sample_area_param.get("normalized_numeric_value"):
                rep_area = sample_area_param["normalized_numeric_value"]
                peak_area = primary_peak["peak_area"]
                if abs(rep_area - peak_area) > 1.0:
                    findings.append({
                        "rule_id": "RULE_HPLC_GRAPH_TABLE_MISMATCH",
                        "category": "CHROMATOGRAM_GRAPH_VERIFICATION",
                        "severity": "CRITICAL",
                        "description": (
                            f"Graph Peak Data Mismatch: Chromatogram primary peak '{primary_peak['peak_name']}' "
                            f"has area {peak_area}, but the description/calculation table records sample area as {rep_area}."
                        ),
                        "decision_impact": "Discrepancy between raw chromatographic peak integration and recorded worksheet value. Possible data manipulation or wrong integration table attached.",
                        "rule_clause": "21 CFR § 211.194(a) Raw Chromatographic Data Concordance",
                        "sub_index": "Table 1: Peak Integration vs Table 2: Calculation Worksheet",
                        "doc_a_id": doc["id"],
                        "doc_a_name": doc["file_name"],
                        "doc_a_page": primary_peak.get("page_number", 1),
                        "value_a": f"Graph Peak Area: {peak_area}",
                        "doc_b_id": doc["id"],
                        "doc_b_name": doc["file_name"],
                        "doc_b_page": sample_area_param.get("page_number", 1),
                        "value_b": f"Noted Area: {rep_area}"
                    })

    # 5. Check TLC Rf values in TLC Reports
    for doc in case_documents:
        for tlc in doc.get("tlc_records", []):
            if tlc.get("reported_rf") is not None:
                calc_rf = tlc.get("calculated_rf")
                rep_rf = tlc.get("reported_rf")
                delta = abs(calc_rf - rep_rf)
                if delta > 0.01:
                    findings.append({
                        "rule_id": "RULE_TLC_RF_CALCULATION_ERROR",
                        "category": "CALCULATION_ERROR",
                        "severity": "CRITICAL" if delta > 0.05 else "MAJOR",
                        "description": (
                            f"TLC Rf Calculation Error in {doc['file_name']}: Distance travelled ({tlc['substance_distance_mm']} mm) "
                            f"/ Solvent front ({tlc['solvent_front_distance_mm']} mm) = {calc_rf:.4f}, but reported Rf is {rep_rf:.4f} (Delta: {delta:.4f})."
                        ),
                        "decision_impact": "Mathematical error in reported TLC retention factor. Report must be corrected.",
                        "rule_clause": "USP <201> Thin-Layer Chromatography / IP Vol. 1 General Chapter 2.4.1",
                        "sub_index": "Table 1: Planar Migration Distances",
                        "recalculated_formula": "Rf = Distance_Substance / Distance_Solvent_Front",
                        "inputs_evaluated": f"D_substance={tlc['substance_distance_mm']} mm, D_front={tlc['solvent_front_distance_mm']} mm",
                        "doc_a_id": doc["id"],
                        "doc_a_name": doc["file_name"],
                        "doc_a_page": tlc.get("page_number", 1),
                        "value_a": f"Recalculated Rf: {calc_rf:.4f}",
                        "doc_b_id": doc["id"],
                        "doc_b_name": doc["file_name"],
                        "doc_b_page": tlc.get("page_number", 1),
                        "value_b": f"Reported Rf: {rep_rf:.4f}"
                    })

    # 6. Check HPLC Deterministic Assay % Recalculation against Reported Assay
    for doc in case_documents:
        if doc["document_type"] == "HPLC_REPORT":
            params = {p["canonical_key"]: p["normalized_numeric_value"] for p in doc.get("parameters", []) if p.get("normalized_numeric_value") is not None}
            s_area = params.get("sample_area")
            std_area = params.get("standard_area")
            s_weight = params.get("sample_weight")
            std_weight = params.get("standard_weight")
            s_dil = params.get("sample_dilution", 100.0) or 100.0
            std_dil = params.get("standard_dilution", 100.0) or 100.0
            std_purity = params.get("standard_purity", 99.8) or 99.8
            reported_assay = params.get("assay_percentage")

            # Fallback to primary peak area if sample_area key not explicitly labeled in header
            if not s_area and doc.get("peaks"):
                s_area = max(doc["peaks"], key=lambda p: p.get("peak_area", 0)).get("peak_area")

            if s_area and std_area and s_weight and std_weight and reported_assay:
                from app.engines.hplc_calculator import calculate_hplc_assay
                calc = calculate_hplc_assay(
                    sample_area=s_area,
                    std_area=std_area,
                    std_weight=std_weight,
                    std_dilution=std_dil,
                    sample_weight=s_weight,
                    sample_dilution=s_dil,
                    std_purity=std_purity
                )
                if calc.get("success"):
                    calc_val = calc["calculated_assay"]
                    delta = abs(calc_val - reported_assay)
                    if delta > 0.1:
                        findings.append({
                            "rule_id": "RULE_HPLC_ASSAY_CALCULATION_DISCREPANCY",
                            "category": "CALCULATION_ERROR",
                            "severity": "CRITICAL" if delta > 1.0 else "MAJOR",
                            "description": (
                                f"HPLC Assay Calculation Mismatch in {doc['file_name']}: "
                                f"Recalculated assay from recorded weights/areas is {calc_val}%, "
                                f"but report notes calculated assay as {reported_assay}% (Delta: {delta:.2f}%)."
                            ),
                            "decision_impact": "Mathematical error or uncontrolled calculation in analytical report.",
                            "rule_clause": "USP <621> / GD-10 Calculations in IP Clause 11: Formulation Assay",
                            "sub_index": "Table 2: Assay Formulation Calculation",
                            "recalculated_formula": "(Sample_Area / Std_Area) * (Std_Weight / Sample_Weight) * Purity * 100",
                            "inputs_evaluated": f"A_smp={s_area:,.1f}, A_std={std_area:,.1f}, W_std={std_weight}mg, W_smp={s_weight}mg, P={std_purity}%",
                            "doc_a_id": doc["id"],
                            "doc_a_name": doc["file_name"],
                            "doc_a_page": 1,
                            "value_a": f"Recalculated: {calc_val}%",
                            "doc_b_id": doc["id"],
                            "doc_b_name": doc["file_name"],
                            "doc_b_page": 1,
                            "value_b": f"Reported: {reported_assay}%"
                        })

    return findings

def clean_str(val: str) -> str:
    return re.sub(r"[\s\-_#.]", "", str(val)).strip().lower()

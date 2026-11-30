from typing import List, Dict, Any

FDA_RULES = [
    {
        "id": "RULE_FDA_211_194_A",
        "authority": "FDA",
        "regulation_code": "21 CFR § 211.194(a)",
        "title": "Laboratory Records - Complete Testing Data",
        "section": "211.194(a)(1-8)",
        "document_type_applied": "HPLC_REPORT",
        "requirement_text": "Laboratory records shall include complete data derived from all tests necessary to ensure compliance with established specifications, including statement of weights and measures, complete record of all data secured in each test, calculations, and analyst signatures.",
        "mandatory_fields": [
            "batch_number",
            "sample_id",
            "testing_date",
            "method_id",
            "analyst_name",
            "sample_weight",
            "standard_weight"
        ],
        "severity_if_missing": "CRITICAL"
    },
    {
        "id": "RULE_FDA_211_165",
        "authority": "FDA",
        "regulation_code": "21 CFR § 211.165",
        "title": "Testing and Release for Distribution",
        "section": "211.165(a)",
        "document_type_applied": "COA",
        "requirement_text": "For each batch of drug product, there shall be appropriate laboratory determination of satisfactory conformance to final specifications, including identity and strength of each active ingredient.",
        "mandatory_fields": [
            "product_name",
            "batch_number",
            "manufacturing_date",
            "expiry_date",
            "assay_percentage",
            "conclusion"
        ],
        "severity_if_missing": "CRITICAL"
    },
    {
        "id": "RULE_FDA_PART_11",
        "authority": "FDA",
        "regulation_code": "21 CFR Part 11",
        "title": "Electronic Records & Traceability",
        "section": "11.10(e)",
        "document_type_applied": "ALL",
        "requirement_text": "Use of secure, computer-generated, time-stamped audit trails to independently record the date and time of operator entries and actions that create, modify, or delete electronic records.",
        "mandatory_fields": [
            "batch_number"
        ],
        "severity_if_missing": "CRITICAL"
    }
]

CDSCO_RULES = [
    {
        "id": "RULE_CDSCO_SCHED_M_1",
        "authority": "CDSCO",
        "regulation_code": "Schedule M - Part I",
        "title": "Good Manufacturing Practices - Certificate of Analysis Requirements",
        "section": "Schedule M Item 17",
        "document_type_applied": "COA",
        "requirement_text": "Every Certificate of Analysis must state batch number, date of manufacture, date of expiry, protocol/specification reference, analytical results with prescribed limits, and authorization signature of Quality Control Manager.",
        "mandatory_fields": [
            "batch_number",
            "product_name",
            "specification_reference",
            "testing_date",
            "conclusion"
        ],
        "severity_if_missing": "MAJOR"
    },
    {
        "id": "RULE_CDSCO_GLP_HPLC",
        "authority": "CDSCO",
        "regulation_code": "CDSCO Good Laboratory Practices (GLP)",
        "title": "Chromatographic Record & System Suitability Compliance",
        "section": "GLP Guidelines Section 7",
        "document_type_applied": "HPLC_REPORT",
        "requirement_text": "All HPLC analytical reports must maintain verifiable instrument conditions (flow rate, wavelength, column type) and system suitability confirmation prior to sample assay evaluation.",
        "mandatory_fields": [
            "method_id",
            "batch_number",
            "testing_date"
        ],
        "severity_if_missing": "MAJOR"
    }
]

# Backward compatibility alias
FDA_CDSCO_RULES = FDA_RULES

def verify_document_against_regulatory_rules(
    document_type: str,
    extracted_canonical_keys: List[str],
    extracted_numeric_params: Dict[str, float] = None,
    rules_catalog: List[Any] = None,
    jurisdiction: str = "FDA"
) -> List[Dict[str, Any]]:
    """
    Checks whether required regulatory fields and analytical thresholds are satisfied
    under the specified jurisdiction ("FDA" or "CDSCO").
    """
    findings = []
    
    # If no custom DB rules passed, fallback to default rules for selected jurisdiction
    if rules_catalog is not None:
        rules = rules_catalog
    else:
        rules = CDSCO_RULES if jurisdiction.upper() == "CDSCO" else FDA_RULES

    extracted_numeric = extracted_numeric_params or {}
    seen_finding_signatures = set()

    for rule in rules:
        # Support dict (from default list) or SQLAlchemy RegulatoryRule model object
        if hasattr(rule, "document_type_applied"):
            doc_type_app = rule.document_type_applied
            is_act = getattr(rule, "is_active", True)
            rule_id = rule.id
            authority = rule.authority or "FDA"
            reg_code = rule.regulation_code or ""
            title = rule.title or ""
            mand_fields = rule.mandatory_fields or []
            sev = rule.severity_if_missing or "MAJOR"
            r_type = getattr(rule, "rule_type", "COMPLETENESS")
            param_target = getattr(rule, "parameter_target", None)
            op = getattr(rule, "operator", None)
            thresh = getattr(rule, "threshold_value", None)
            min_v = getattr(rule, "min_value", None)
            max_v = getattr(rule, "max_value", None)
        else:
            doc_type_app = rule.get("document_type_applied", "ALL")
            is_act = rule.get("is_active", True)
            rule_id = rule.get("id")
            authority = rule.get("authority", "FDA")
            reg_code = rule.get("regulation_code", "")
            title = rule.get("title", "")
            mand_fields = rule.get("mandatory_fields", [])
            sev = rule.get("severity_if_missing", "MAJOR")
            r_type = rule.get("rule_type", "COMPLETENESS")
            param_target = rule.get("parameter_target")
            op = rule.get("operator")
            thresh = rule.get("threshold_value")
            min_v = rule.get("min_value")
            max_v = rule.get("max_value")

        if not is_act:
            continue

        auth_upper = authority.upper()
        code_upper = reg_code.upper()

        # Strict FDA Enforcement: skip CDSCO / IP / Schedule M rules if jurisdiction is FDA
        if jurisdiction.upper() == "FDA":
            if any(k in auth_upper or k in code_upper for k in ["CDSCO", "SCHEDULE M", "INDIAN PHARMACOPOEIA", " IP "]):
                continue
        # Strict CDSCO Enforcement: skip US FDA / 21 CFR rules if jurisdiction is CDSCO
        elif jurisdiction.upper() == "CDSCO":
            if any(k in auth_upper or k in code_upper for k in ["FDA", "21 CFR", "USP"]):
                continue

        if doc_type_app != "ALL" and doc_type_app != document_type:
            continue

        # 1. Evaluate Completeness Rules
        if r_type == "COMPLETENESS" and mand_fields:
            missing = [f for f in mand_fields if f not in extracted_canonical_keys]
            if missing:
                sig = (reg_code, tuple(sorted(missing)))
                if sig in seen_finding_signatures:
                    continue
                seen_finding_signatures.add(sig)

                findings.append({
                    "rule_id": rule_id,
                    "authority": authority,
                    "regulation_code": reg_code,
                    "title": title,
                    "severity": sev,
                    "category": "REGULATORY_MISSING_FIELD",
                    "missing_fields": missing,
                    "description": f"[{authority} - {reg_code}] Missing mandatory regulatory field(s): {', '.join(missing)} in {document_type}.",
                    "rule_clause": f"{authority} {reg_code}: {title}",
                    "sub_index": "Mandatory Records Section",
                    "value_a": "Missing from Report",
                    "value_b": f"Mandatory Fields: {', '.join(missing)}"
                })

        # 2. Evaluate Boundary Rules (Plates, Tailing, Assay Range, Rf)
        elif r_type == "BOUNDARY" and param_target:
            val = extracted_numeric.get(param_target)
            if val is not None:
                if op == ">=" and thresh is not None and val < thresh:
                    findings.append({
                        "rule_id": rule_id,
                        "authority": authority,
                        "regulation_code": reg_code,
                        "title": title,
                        "severity": sev,
                        "category": "NUMERICAL_BOUNDARY_BREACH",
                        "description": f"[{authority} - {reg_code}] {param_target} value ({val}) fails statutory minimum requirement (>= {thresh}) in {document_type}.",
                        "rule_clause": f"{authority} {reg_code}: {title}",
                        "sub_index": "System Suitability & Monograph Limits",
                        "value_a": f"Observed: {val}",
                        "value_b": f"Required: >= {thresh}"
                    })
                elif op == "<=" and thresh is not None and val > thresh:
                    findings.append({
                        "rule_id": rule_id,
                        "authority": authority,
                        "regulation_code": reg_code,
                        "title": title,
                        "severity": sev,
                        "category": "NUMERICAL_BOUNDARY_BREACH",
                        "description": f"[{authority} - {reg_code}] {param_target} value ({val}) exceeds statutory maximum limit (<= {thresh}) in {document_type}.",
                        "rule_clause": f"{authority} {reg_code}: {title}",
                        "sub_index": "System Suitability & Monograph Limits",
                        "value_a": f"Observed: {val}",
                        "value_b": f"Required: <= {thresh}"
                    })
                elif op == "RANGE" and min_v is not None and max_v is not None:
                    if not (min_v <= val <= max_v):
                        findings.append({
                            "rule_id": rule_id,
                            "authority": authority,
                            "regulation_code": reg_code,
                            "title": title,
                            "severity": sev,
                            "category": "NUMERICAL_BOUNDARY_BREACH",
                            "description": f"[{authority} - {reg_code}] {param_target} value ({val}) is out of specification range [{min_v} - {max_v}] in {document_type}.",
                            "rule_clause": f"{authority} {reg_code}: {title}",
                            "sub_index": "Finished Product Monograph Limits",
                            "value_a": f"Observed: {val}",
                            "value_b": f"Required Range: [{min_v} - {max_v}]"
                        })

    return findings

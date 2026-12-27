import re
from typing import List, Dict, Any, Optional

ERROR_CODE_MAP = {
    "CALCULATION_ERROR": {
        "code": "E0101",
        "category": "FORMULATION_CALCULATION",
        "title": "Formulation Calculation Mismatch",
        "level": "error"
    },
    "RULE_HPLC_ASSAY_CALCULATION_DISCREPANCY": {
        "code": "E0101",
        "category": "FORMULATION_CALCULATION",
        "title": "HPLC Assay Formulation Calculation Mismatch",
        "level": "error"
    },
    "RULE_TLC_RF_CALCULATION_ERROR": {
        "code": "E0102",
        "category": "FORMULATION_CALCULATION",
        "title": "TLC Retardation Factor (Rf) Calculation Error",
        "level": "error"
    },
    "RULE_HPLC_GRAPH_TABLE_MISMATCH": {
        "code": "E0201",
        "category": "GRAPH_VS_TABLE",
        "title": "Graph vs Description Peak Discrepancy",
        "level": "error"
    },
    "CHROMATOGRAM_GRAPH_VERIFICATION": {
        "code": "E0201",
        "category": "GRAPH_VS_TABLE",
        "title": "Chromatogram Integration vs Worksheet Mismatch",
        "level": "error"
    },
    "RULE_CROSS_BATCH_NUMBER_CONSISTENCY": {
        "code": "E0301",
        "category": "CROSS_DOCUMENTATION",
        "title": "Cross-Document Batch Number Mismatch",
        "level": "error"
    },
    "RULE_CROSS_PRODUCT_NAME_CONSISTENCY": {
        "code": "E0302",
        "category": "CROSS_DOCUMENTATION",
        "title": "Cross-Document Product Name Mismatch",
        "level": "error"
    },
    "RULE_CROSS_ASSAY_CONCORDANCE": {
        "code": "E0303",
        "category": "CROSS_DOCUMENTATION",
        "title": "Cross-Document Assay Concordance Drift",
        "level": "error"
    },
    "CROSS_DOC_MISMATCH": {
        "code": "E0304",
        "category": "CROSS_DOCUMENTATION",
        "title": "Cross-Document Reconciliation Conflict",
        "level": "error"
    },
    "ANALYTICAL_DISCREPANCY": {
        "code": "E0305",
        "category": "CROSS_DOCUMENTATION",
        "title": "Cross-Document Analytical Discrepancy",
        "level": "error"
    },
    "REGULATORY_BOUNDARY_VIOLATION": {
        "code": "E0401",
        "category": "QUANTITATIVE_LIMIT",
        "title": "Quantitative Pharmacopeial Limit Breached",
        "level": "error"
    },
    "SYSTEM_SUITABILITY": {
        "code": "E0402",
        "category": "QUANTITATIVE_LIMIT",
        "title": "Quantitative System Suitability Limit Breached",
        "level": "error"
    },
    "MONOGRAPH": {
        "code": "E0403",
        "category": "QUANTITATIVE_LIMIT",
        "title": "Finished Product Monograph Specification Breached",
        "level": "error"
    },
    "REGULATORY_MISSING_FIELD": {
        "code": "E0501",
        "category": "STATUTORY_COMPLETENESS",
        "title": "Mandatory Statutory Record Missing",
        "level": "error"
    },
    "REGULATORY_COMPLIANCE": {
        "code": "E0502",
        "category": "STATUTORY_COMPLETENESS",
        "title": "Regulatory Compliance Non-Conformance",
        "level": "error"
    }
}

def determine_error_metadata(finding: Dict[str, Any]) -> Dict[str, str]:
    rule_id = finding.get("rule_id", "")
    category = finding.get("category", "")
    severity = str(finding.get("severity", "MAJOR")).upper()

    meta = ERROR_CODE_MAP.get(rule_id) or ERROR_CODE_MAP.get(category)
    if not meta:
        if "graph" in rule_id.lower() or "graph" in category.lower():
            meta = ERROR_CODE_MAP["RULE_HPLC_GRAPH_TABLE_MISMATCH"]
        elif "calc" in rule_id.lower() or "formula" in rule_id.lower():
            meta = ERROR_CODE_MAP["CALCULATION_ERROR"]
        elif "cross" in rule_id.lower() or "mismatch" in category.lower():
            meta = ERROR_CODE_MAP["CROSS_DOC_MISMATCH"]
        elif "bound" in rule_id.lower() or "limit" in rule_id.lower():
            meta = ERROR_CODE_MAP["REGULATORY_BOUNDARY_VIOLATION"]
        else:
            meta = {
                "code": "E0999",
                "category": category or "GENERAL_NON_CONFORMANCE",
                "title": finding.get("description", "Regulatory Discrepancy")[:45],
                "level": "error" if severity in ["CRITICAL", "MAJOR"] else "warning"
            }

    level = "warning" if severity in ["MINOR", "INFO"] else "error"
    code = meta["code"]
    if level == "warning" and code.startswith("E"):
        code = "W" + code[1:]

    return {
        "code": code,
        "category": meta["category"],
        "title": meta["title"],
        "level": level
    }

def format_single_diagnostic(finding: Any) -> Dict[str, Any]:
    if hasattr(finding, "__table__"):
        f_dict = {c.name: getattr(finding, c.name) for c in finding.__table__.columns}
    elif isinstance(finding, dict):
        f_dict = finding
    elif hasattr(finding, "__dict__"):
        f_dict = finding.__dict__
    else:
        f_dict = dict(finding)

    meta = determine_error_metadata(f_dict)
    
    doc_a = f_dict.get("doc_a_name") or "Analytical_Document.pdf"
    page_a = f_dict.get("doc_a_page") or 1
    sub_index_a = f_dict.get("sub_index") or f_dict.get("doc_a_subindex") or "Section 1"
    
    doc_b = f_dict.get("doc_b_name")
    page_b = f_dict.get("doc_b_page")
    sub_index_b = f_dict.get("doc_b_subindex")
    
    desc = f_dict.get("description", "")
    clause = f_dict.get("rule_clause") or f_dict.get("decision_impact") or "Statutory Monograph Standard"
    formula = f_dict.get("recalculated_formula") or f_dict.get("formula")
    inputs = f_dict.get("inputs_evaluated") or f_dict.get("inputs")
    reason = f_dict.get("reason")

    val_a = f_dict.get("value_a")
    val_b = f_dict.get("value_b")

    loc_str = f"{doc_a}:Page {page_a}:{sub_index_a}"
    if doc_b:
        loc_str += f" vs {doc_b}:Page {page_b or 1}"

    # Build ASCII compiler snippet
    snippet_lines = []
    
    if meta["category"] == "FORMULATION_CALCULATION":
        snippet_lines.append(f" 1 | Reported Value: {val_b or 'Recorded in Report'}")
        pointer_text = f"^^^^^^ Recalculated result is {val_a or 'discrepant'}"
        snippet_lines.append(f"   |                 {pointer_text}")
    elif meta["category"] == "GRAPH_VS_TABLE":
        snippet_lines.append(f" 1 | Chromatogram Primary Peak Area: {val_a or 'Raw Peak Integration'}")
        snippet_lines.append(f" 2 | Calculation Input Sample Area: {val_b or 'Worksheet Input'}")
        pointer_text = "^^^^^^^^^ Mismatch between raw chromatographic peak integration and recorded worksheet value"
        snippet_lines.append(f"   |                                {pointer_text}")
    elif meta["category"] == "CROSS_DOCUMENTATION":
        snippet_lines.append(f" 1 | {doc_a} (P.{page_a}): {val_a or 'Value A'}")
        snippet_lines.append(f" 2 | {doc_b or 'Doc B'} (P.{page_b or 1}): {val_b or 'Value B'}")
        pointer_text = "^^^^^^^^^^^^^^ Conflicting assignment across submission dossier"
        snippet_lines.append(f"   |                {pointer_text}")
    elif meta["category"] == "QUANTITATIVE_LIMIT":
        snippet_lines.append(f" 1 | Observed Value: {val_a or desc}")
        pointer_text = "^^^^^ Value violates active pharmacopeial specification threshold"
        snippet_lines.append(f"   |                {pointer_text}")
    else:
        # Completeness / Other
        snippet_lines.append(f" 1 | Record: {desc}")
        snippet_lines.append(f"   |         ^^^^^^^^ Mandatory compliance field missing or invalid")

    raw_block = (
        f"{meta['level']}[{meta['code']}]: {meta['title']}\n"
        f"  --> {loc_str}\n"
        f"   |\n" +
        "\n".join(snippet_lines) + "\n" +
        f"   |\n"
    )

    if formula:
        raw_block += f"   = formula:  {formula}\n"
    if inputs:
        raw_block += f"   = inputs:   {inputs}\n"
    if clause:
        raw_block += f"   = clause:   {clause}\n"

    # Highlighted REASON and IMPACT — the actual cause and consequence
    reason = f_dict.get("reason")
    impact = f_dict.get("decision_impact")
    if reason:
        raw_block += f"   ! reason:   {reason}\n"
    if impact:
        raw_block += f"   ! impact:   {impact}\n"

    return {
        "code": meta["code"],
        "level": meta["level"],
        "category": meta["category"],
        "title": f_dict.get("title") or meta["title"],
        "location": loc_str,
        "location_detail": f_dict.get("location_detail") or f"Page {page_a}",
        "matched_text": f_dict.get("matched_text") or "",
        "doc_a": doc_a,
        "page_a": page_a,
        "sub_index": sub_index_a,
        "doc_b": doc_b,
        "page_b": page_b,
        "description": desc,
        "clause": clause,
        "formula": formula,
        "inputs": inputs,
        "reason": reason,
        "impact": impact,
        "value_a": val_a,
        "value_b": val_b,
        "bbox": f_dict.get("bbox"),
        "block_id": f_dict.get("block_id"),
        "rectification": f_dict.get("rectification") or f_dict.get("evidence_needed"),
        "source_type": f_dict.get("source_type", "DETERMINISTIC_RULE"),
        "rendered_block": raw_block.strip()
    }

def format_compiler_diagnostics(findings: List[Dict[str, Any]], batch_id: str = "CURRENT_BATCH") -> Dict[str, Any]:
    """
    Transforms raw verification findings into a compiler diagnostic report (PASS / FAIL).
    """
    diagnostics = [format_single_diagnostic(f) for f in findings]
    
    error_count = sum(1 for d in diagnostics if d["level"] == "error")
    warning_count = sum(1 for d in diagnostics if d["level"] == "warning")
    
    verdict = "PASS" if error_count == 0 else "FAIL"
    has_inconclusive = any(
        "inconclusive" in (d.get("description", "") + " " + d.get("title", "")).lower()
        or "placeholder" in (d.get("description", "") + " " + d.get("title", "")).lower()
        or "missing" in d.get("title", "").lower()
        for d in diagnostics
    )
    if error_count == 0 and warning_count == 0:
        compliance_classification = "Compliant"
    elif error_count == 0 and warning_count > 0:
        compliance_classification = "Partially Compliant"
    elif has_inconclusive and error_count <= 2:
        compliance_classification = "Inconclusive – Additional Evidence Required"
    else:
        compliance_classification = "Non-Compliant"

    # Assemble complete compiler console text
    sep = "=" * 80
    header = (
        f"{sep}\n"
        f"  ADVERSIQ PRO COMPILATION VERDICT: [{verdict}]\n"
        f"  Target Dossier / Batch: {batch_id} | Status: {error_count} ERRORS, {warning_count} WARNINGS\n"
        f"{sep}\n"
    )

    if not diagnostics:
        body = "\n  [OK] All data consistency, graph concordance, and quantitative limits verified.\n  [OK] 0 errors, 0 warnings found. Compilation successful.\n"
    else:
        body = "\n" + "\n\n".join([d["rendered_block"] for d in diagnostics]) + "\n"

    footer = f"\n{sep}\nCompilation finished: {verdict} ({error_count} errors, {warning_count} warnings)\n{sep}"
    
    raw_console_text = header + body + footer

    # Category Breakdown & Structured Evidence-Linked Rows (Slide 9)
    cat_counts = {}
    evidence_rows = []
    for d in diagnostics:
        c = d["category"]
        cat_counts[c] = cat_counts.get(c, 0) + 1
        lvl = d.get("level", "error")
        status_label = "Discrepancy" if lvl == "error" else "Review"
        evidence_rows.append({
            "finding_id": None,
            "check": d.get("title") or c,
            "category": c,
            "observed": d.get("value_a") or d.get("inputs") or d.get("description", "")[:120],
            "criterion_source": d.get("value_b") or d.get("clause") or "CDSCO / Schedule M",
            "status": status_label,
            "severity": "CRITICAL" if lvl == "error" else "MAJOR",
            "evidence": {
                "document": d.get("doc_a"),
                "page": d.get("page_a", 1),
                "section": d.get("sub_index"),
                "location": d.get("location"),
                "location_detail": d.get("location_detail"),
                "matched_text": d.get("matched_text"),
            },
            "reasoning": d.get("reason") or d.get("description") or d.get("impact") or "",
            "rectification": d.get("rectification") or "",
            "source_type": d.get("source_type", "DETERMINISTIC_RULE"),
            "bbox": d.get("bbox"),
            "block_id": d.get("block_id"),
            "formula": d.get("formula"),
            "review_status": "NEW",
            "reviewer_comment": None,
        })

    return {
        "verdict": verdict,
        "compliance_classification": compliance_classification,
        "error_count": error_count,
        "warning_count": warning_count,
        "category_counts": cat_counts,
        "raw_compiler_output": raw_console_text,
        "diagnostics": diagnostics,
        "evidence_rows": evidence_rows,
    }

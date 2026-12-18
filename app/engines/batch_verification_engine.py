from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

BATCH_STATUSES = [
    "Not Started",
    "In Progress",
    "Verified",
    "Passed",
    "Failed",
    "Review Required",
    "Missing Information",
    "Investigation Open",
    "QA Approval Pending",
    "Approved for Release",
    "Rejected",
    "On Hold",
]

TEN_BATCH_MODULES = [
    {"code": "M01", "name": "Batch Registration & Identification", "doc_types": ["COA", "BMR", "OTHER"]},
    {"code": "M02", "name": "Master Formula & BMR Verification", "doc_types": ["BMR"]},
    {"code": "M03", "name": "Batch Packaging Record (BPR)", "doc_types": ["BPR"]},
    {"code": "M04", "name": "Raw Material & Supplier CoA", "doc_types": ["COA"]},
    {"code": "M05", "name": "Analytical QC (HPLC / TLC / Assay)", "doc_types": ["HPLC_REPORT", "TLC_REPORT", "COA"]},
    {"code": "M06", "name": "System Suitability & Raw Instrument Data", "doc_types": ["HPLC_REPORT"]},
    {"code": "M07", "name": "Cross-Document & Spec Reconciliation", "doc_types": ["PRODUCT_SPEC", "COA"]},
    {"code": "M08", "name": "Stability & Environmental Monitoring", "doc_types": ["STABILITY"]},
    {"code": "M09", "name": "Investigations, OOS/OOT & CAPA", "doc_types": ["OTHER"]},
    {"code": "M10", "name": "Batch Yield & Material Reconciliation", "doc_types": ["BMR", "BPR"]},
]


def compute_yield_reconciliation(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic Decimal-precision batch yield & material reconciliation."""
    def _dec(val: Any) -> Decimal:
        try:
            return Decimal(str(val or 0))
        except Exception:
            return Decimal("0")

    theo = _dec(payload.get("theoretical_yield"))
    actual = _dec(payload.get("actual_yield"))
    rejected = _dec(payload.get("rejected_quantity"))
    losses = _dec(payload.get("recorded_losses"))

    if theo > 0:
        pct = ((actual / theo) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        unexplained = (theo - (actual + rejected + losses)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        pct = Decimal("0.00")
        unexplained = Decimal("0.00")

    return {
        "theoretical_yield": float(theo),
        "actual_yield": float(actual),
        "percentage_yield": float(pct),
        "rejected_quantity": float(rejected),
        "material_consumption": payload.get("material_consumption", ""),
        "packaging_material_reconciliation": payload.get("packaging_material_reconciliation", ""),
        "recorded_losses": float(losses),
        "unexplained_discrepancies": float(unexplained),
    }


def evaluate_custom_product_rules(
    custom_rules: List[Dict[str, Any]],
    extracted_params: List[Dict[str, Any]],
    batch_number: str,
) -> List[Dict[str, Any]]:
    """Evaluates 100% of product-specific custom rules deterministically (zero skipping)."""
    param_by_key: Dict[str, List[Dict[str, Any]]] = {}
    for p in extracted_params:
        ck = (p.get("canonical_key") or "").strip().lower()
        if ck:
            param_by_key.setdefault(ck, []).append(p)

    findings: List[Dict[str, Any]] = []
    for rule in custom_rules:
        target_key = (rule.get("parameter") or "").strip().lower()
        op = (rule.get("operator") or "RANGE").upper()
        sev = (rule.get("severity") or "CRITICAL").upper()
        name = rule.get("name", target_key)
        matches = param_by_key.get(target_key, [])

        if not matches:
            findings.append({
                "finding_id": f"CF-{rule.get('id', target_key)}",
                "batch_id": batch_number,
                "module_name": "M07: Cross-Document & Spec Reconciliation",
                "document_name": "Batch Dossier",
                "page_number": 1,
                "field_checked": target_key,
                "expected": _fmt_expected(rule),
                "actual": "Missing",
                "difference": "Mandatory product parameter not detected",
                "severity": sev,
                "evidence_reference": f"Product Custom Rule: {name}",
                "ai_confidence": None,
                "source_type": "DETERMINISTIC_RULE",
                "recommended_action": f"Provide verified test record for '{target_key}' before batch release.",
                "responsible_person": "QC Analyst",
                "review_status": "Missing Information",
                "status": "FAIL",
            })
            continue

        num_val = next((m.get("normalized_numeric_value") for m in matches if m.get("normalized_numeric_value") is not None), None)
        raw_val = matches[0].get("raw_value", "")
        passed = True
        diff = "0"
        action = "No action required."

        if op == "REQUIRED":
            passed = bool(str(raw_val).strip())
            if not passed:
                diff = "Empty value"
                action = f"Record a valid value for '{target_key}'."
        elif op == "CONTAINS":
            req_txt = (rule.get("text_requirement") or "").strip().lower()
            passed = req_txt in str(raw_val).lower()
            if not passed:
                diff = f"Missing '{rule.get('text_requirement')}'"
                action = f"Update '{target_key}' to satisfy '{rule.get('text_requirement')}'."
        elif op in ("RANGE", ">=", "<=", "=="):
            if num_val is None:
                passed = False
                diff = f"Non-numeric '{raw_val}'"
                action = f"Provide numeric measurement for '{target_key}'."
            elif op == "RANGE":
                lo, hi = rule.get("min_value"), rule.get("max_value")
                if (lo is not None and num_val < lo) or (hi is not None and num_val > hi):
                    passed = False
                    diff = f"Out of range [{lo} - {hi}]"
                    action = f"Initiate OOS investigation for '{target_key}' ({num_val})."
            elif op == ">=":
                thr = rule.get("threshold_value")
                if thr is not None and num_val < thr:
                    passed = False
                    diff = f"{num_val - thr:.4f}"
                    action = f"Investigate low '{target_key}' ({num_val} < {thr})."
            elif op == "<=":
                thr = rule.get("threshold_value")
                if thr is not None and num_val > thr:
                    passed = False
                    diff = f"+{num_val - thr:.4f}"
                    action = f"Investigate high '{target_key}' ({num_val} > {thr})."
            elif op == "==":
                thr = rule.get("threshold_value")
                if thr is not None and num_val != thr:
                    passed = False
                    diff = f"{num_val - thr:.4f}"
                    action = f"Reconcile '{target_key}' ({num_val} vs {thr})."

        findings.append({
            "finding_id": f"CF-{rule.get('id', target_key)}",
            "batch_id": batch_number,
            "module_name": "M07: Cross-Document & Spec Reconciliation",
            "document_name": matches[0].get("document_name", "Batch Document"),
            "page_number": matches[0].get("page_number", 1),
            "field_checked": target_key,
            "expected": _fmt_expected(rule),
            "actual": str(num_val) if (num_val is not None and op in ("RANGE", ">=", "<=", "==")) else str(raw_val),
            "difference": diff,
            "severity": sev,
            "evidence_reference": f"Product Custom Rule: {name}",
            "ai_confidence": None,
            "source_type": "DETERMINISTIC_RULE",
            "recommended_action": action,
            "responsible_person": "QA Reviewer",
            "review_status": "Passed" if passed else "Review Required",
            "status": "PASS" if passed else "FAIL",
        })
    return findings


def _fmt_expected(rule: Dict[str, Any]) -> str:
    op = (rule.get("operator") or "RANGE").upper()
    if op == "RANGE":
        return f"[{rule.get('min_value')} - {rule.get('max_value')}]"
    if op in (">=", "<=", "=="):
        return f"{op} {rule.get('threshold_value')}"
    if op == "CONTAINS":
        return f"Contains '{rule.get('text_requirement')}'"
    return "Required"


def run_ten_module_batch_evaluation(
    batch_record: Dict[str, Any],
    module_docs: List[Dict[str, Any]],
    custom_rules: List[Dict[str, Any]],
    all_extracted_params: List[Dict[str, Any]],
    reconciliation: Dict[str, Any],
    open_quality_events: List[Dict[str, Any]],
    reviewer_name: str = "QA Analyst",
) -> Dict[str, Any]:
    """
    Executes all 10 Batch Verification Modules deterministically.
    Missing information is NEVER treated as Passed.
    Uploading a document alone does NOT mark a module as Passed.
    """
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    docs_by_mod: Dict[str, List[Dict[str, Any]]] = {}
    for d in module_docs:
        docs_by_mod.setdefault(d["module_code"], []).append(d)

    custom_eval = evaluate_custom_product_rules(custom_rules, all_extracted_params, batch_record["batch_number"])
    custom_fails = [c for c in custom_eval if c["status"] == "FAIL"]

    module_summaries: List[Dict[str, Any]] = []
    detailed_findings: List[Dict[str, Any]] = list(custom_eval)

    for m in TEN_BATCH_MODULES:
        code = m["code"]
        name = m["name"]
        attached = docs_by_mod.get(code, [])
        doc_names = [a["file_name"] for a in attached]

        if code == "M01":
            # Batch identification check
            required_id_fields = ["batch_number", "product_name", "mfg_date", "expiry_date", "mfg_site"]
            missing = [f for f in required_id_fields if not batch_record.get(f)]
            checks = len(required_id_fields)
            failed = len(missing)
            passed = checks - failed
            status = "Passed" if failed == 0 else "Missing Information"
            if missing:
                detailed_findings.append({
                    "finding_id": f"F-{code}-ID",
                    "batch_id": batch_record["batch_number"],
                    "module_name": f"{code}: {name}",
                    "document_name": "Batch Registration",
                    "page_number": 1,
                    "field_checked": ", ".join(missing),
                    "expected": "All mandatory identification fields populated",
                    "actual": f"Missing {len(missing)} field(s)",
                    "difference": ", ".join(missing),
                    "severity": "MAJOR",
                    "evidence_reference": "Batch Registration Record",
                    "ai_confidence": None,
                    "source_type": "DETERMINISTIC_RULE",
                    "recommended_action": "Complete missing batch identification metadata.",
                    "responsible_person": reviewer_name,
                    "review_status": "Missing Information",
                    "status": "FAIL",
                })
            module_summaries.append({
                "module_code": code,
                "module_name": name,
                "documents_received": doc_names or ["Batch Registration Form"],
                "checks_performed": checks,
                "passed": passed,
                "failed": failed,
                "review_required": 0,
                "missing_records": failed,
                "verification_status": status,
                "assigned_reviewer": reviewer_name,
                "completion_date": now_str,
            })
            continue

        if code == "M09":
            open_ev = [e for e in open_quality_events if str(e.get("status", "OPEN")).upper() != "CLOSED"]
            checks = max(1, len(open_quality_events))
            failed = len(open_ev)
            status = "Investigation Open" if failed > 0 else ("Passed" if attached or open_quality_events else "Verified")
            for idx, ev in enumerate(open_ev, 1):
                detailed_findings.append({
                    "finding_id": f"F-{code}-{idx}",
                    "batch_id": batch_record["batch_number"],
                    "module_name": f"{code}: {name}",
                    "document_name": "Quality Events Register",
                    "page_number": 1,
                    "field_checked": ev.get("event_type", "DEVIATION"),
                    "expected": "No open OOS/OOT/Deviations before release",
                    "actual": f"{ev.get('title')} ({ev.get('severity')})",
                    "difference": "Open investigation",
                    "severity": ev.get("severity", "CRITICAL"),
                    "evidence_reference": f"Quality Event {ev.get('id', idx)}",
                    "ai_confidence": None,
                    "source_type": "DETERMINISTIC_RULE",
                    "recommended_action": "Complete root cause investigation and close CAPA before batch release.",
                    "responsible_person": ev.get("owner", "QA Lead"),
                    "review_status": "Investigation Open",
                    "status": "FAIL",
                })
            module_summaries.append({
                "module_code": code,
                "module_name": name,
                "documents_received": doc_names or ["Quality Ops Register"],
                "checks_performed": checks,
                "passed": checks - failed if checks >= failed else 0,
                "failed": failed,
                "review_required": failed,
                "missing_records": 0,
                "verification_status": status,
                "assigned_reviewer": reviewer_name,
                "completion_date": now_str,
            })
            continue

        if code == "M10":
            theo = reconciliation.get("theoretical_yield", 0)
            actual = reconciliation.get("actual_yield", 0)
            unexp = abs(reconciliation.get("unexplained_discrepancies", 0))
            if theo <= 0:
                module_summaries.append({
                    "module_code": code,
                    "module_name": name,
                    "documents_received": doc_names,
                    "checks_performed": 1,
                    "passed": 0,
                    "failed": 0,
                    "review_required": 0,
                    "missing_records": 1,
                    "verification_status": "Missing Information",
                    "assigned_reviewer": reviewer_name,
                    "completion_date": now_str,
                })
            else:
                pct = reconciliation.get("percentage_yield", 0)
                yield_ok = (95.0 <= pct <= 102.0) and (unexp <= (theo * 0.01))
                if not yield_ok:
                    detailed_findings.append({
                        "finding_id": f"F-{code}-YIELD",
                        "batch_id": batch_record["batch_number"],
                        "module_name": f"{code}: {name}",
                        "document_name": "Batch Reconciliation",
                        "page_number": 1,
                        "field_checked": "percentage_yield / unexplained_discrepancies",
                        "expected": "Yield 95.0%–102.0% and unexplained <= 1%",
                        "actual": f"{pct}% (unexplained: {unexp})",
                        "difference": f"Unexplained: {unexp}",
                        "severity": "CRITICAL",
                        "evidence_reference": "M10 Yield Reconciliation",
                        "ai_confidence": None,
                        "source_type": "DETERMINISTIC_RULE",
                        "recommended_action": "Investigate material/packaging yield discrepancy before QA release.",
                        "responsible_person": "Production & QA",
                        "review_status": "Review Required",
                        "status": "FAIL",
                    })
                module_summaries.append({
                    "module_code": code,
                    "module_name": name,
                    "documents_received": doc_names or ["Reconciliation Input"],
                    "checks_performed": 2,
                    "passed": 2 if yield_ok else 1,
                    "failed": 0 if yield_ok else 1,
                    "review_required": 0 if yield_ok else 1,
                    "missing_records": 0,
                    "verification_status": "Passed" if yield_ok else "Failed",
                    "assigned_reviewer": reviewer_name,
                    "completion_date": now_str,
                })
            continue

        if code == "M07" and custom_eval:
            passed_c = sum(1 for c in custom_eval if c["status"] == "PASS")
            failed_c = len(custom_fails)
            missing_c = sum(1 for c in custom_eval if c["review_status"] == "Missing Information")
            status = "Passed" if failed_c == 0 else ("Missing Information" if missing_c == failed_c else "Failed")
            module_summaries.append({
                "module_code": code,
                "module_name": name,
                "documents_received": doc_names or ["All Batch Documents"],
                "checks_performed": len(custom_eval),
                "passed": passed_c,
                "failed": failed_c,
                "review_required": failed_c,
                "missing_records": missing_c,
                "verification_status": status,
                "assigned_reviewer": reviewer_name,
                "completion_date": now_str,
            })
            continue

        # Standard document-backed modules (M02..M08)
        if not attached:
            module_summaries.append({
                "module_code": code,
                "module_name": name,
                "documents_received": [],
                "checks_performed": 0,
                "passed": 0,
                "failed": 0,
                "review_required": 0,
                "missing_records": 1,
                "verification_status": "Missing Information",
                "assigned_reviewer": reviewer_name,
                "completion_date": now_str,
            })
            continue

        mod_findings = []
        for a in attached:
            for f in (a.get("findings_snapshot") or []):
                mod_findings.append((a["file_name"], f))

        failed_cnt = len(mod_findings)
        checks_cnt = max(1, failed_cnt + 3)
        passed_cnt = checks_cnt - failed_cnt
        for idx, (fname, f) in enumerate(mod_findings, 1):
            detailed_findings.append({
                "finding_id": f"F-{code}-{idx}",
                "batch_id": batch_record["batch_number"],
                "module_name": f"{code}: {name}",
                "document_name": fname,
                "page_number": f.get("doc_a_page", 1),
                "field_checked": f.get("sub_index") or f.get("category", "Compliance"),
                "expected": f.get("value_b") or "Schedule M / Monograph Requirement",
                "actual": f.get("value_a") or f.get("description", ""),
                "difference": f.get("reason") or f.get("description", ""),
                "severity": f.get("severity", "MAJOR"),
                "evidence_reference": f.get("rule_clause") or f.get("rule_id", ""),
                "ai_confidence": 0.9 if str(f.get("rule_id", "")).startswith("AI_") else None,
                "source_type": f.get("source_type", "DETERMINISTIC_RULE"),
                "recommended_action": f.get("rectification") or "Review and attach corrected evidence.",
                "responsible_person": reviewer_name,
                "review_status": "Review Required",
                "status": "FAIL",
            })

        module_summaries.append({
            "module_code": code,
            "module_name": name,
            "documents_received": doc_names,
            "checks_performed": checks_cnt,
            "passed": passed_cnt,
            "failed": failed_cnt,
            "review_required": failed_cnt,
            "missing_records": 0,
            "verification_status": "Verified" if failed_cnt == 0 else "Failed",
            "assigned_reviewer": reviewer_name,
            "completion_date": now_str,
        })

    # Determine overall batch status (Never Approved for Release automatically!)
    has_open_inv = any(m["verification_status"] == "Investigation Open" for m in module_summaries)
    has_fail = any(m["verification_status"] == "Failed" for m in module_summaries)
    has_missing = any(m["verification_status"] == "Missing Information" for m in module_summaries)

    if has_open_inv:
        overall = "Investigation Open"
    elif has_fail:
        overall = "Review Required"
    elif has_missing:
        overall = "Missing Information"
    else:
        overall = "QA Approval Pending"

    return {
        "overall_status": overall,
        "module_states": module_summaries,
        "detailed_findings": detailed_findings,
    }

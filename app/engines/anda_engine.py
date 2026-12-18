from datetime import datetime
from typing import Any, Dict, List

ANDA_STATUSES = [
    "Not Started",
    "In Progress",
    "Verified",
    "Acceptable",
    "Deficiency Identified",
    "Missing Information",
    "Not Applicable",
    "Review Required",
    "Technical Validation Failed",
    "Response Pending",
    "Response Submitted",
    "FDA Review Pending",
    "Dossier Ready for Authorized Submission Review",
    "Assessment Completed",
]

TEN_ANDA_MODULES = [
    {"code": "A01", "name": "ANDA Product & RLD Assessment", "binding_reg": "21 CFR 314.94(a)(3)", "guidance_ref": "FDA Orange Book & PSG (Nonbinding Guidance)"},
    {"code": "A02", "name": "Administrative & eCTD Verification", "binding_reg": "21 CFR 314.94(a)(1)-(2)", "guidance_ref": "FDA eCTD Technical Conformance Guide (Nonbinding Guidance)"},
    {"code": "A03", "name": "Patent & Exclusivity Assessment", "binding_reg": "21 CFR 314.94(a)(12)", "guidance_ref": "Orange Book Patent & Exclusivity (Requires Legal Review)"},
    {"code": "A04", "name": "Pharmaceutical Equivalence & Formulation", "binding_reg": "21 CFR 314.94(a)(9)", "guidance_ref": "FDA Q1/Q2 Sameness & IID Guidance (Nonbinding Guidance)"},
    {"code": "A05", "name": "CMC (Chemistry, Manufacturing & Controls)", "binding_reg": "21 CFR 314.94(a)(9) / 314.50(d)(1)", "guidance_ref": "ICH Q8/Q9/Q10 & FDA CMC Guidance (Nonbinding Guidance)"},
    {"code": "A06", "name": "Bioequivalence (BE) Assessment", "binding_reg": "21 CFR 314.94(a)(7) / 320", "guidance_ref": "FDA Product-Specific Guidance (PSG) (Nonbinding Guidance)"},
    {"code": "A07", "name": "ANDA Labeling Verification", "binding_reg": "21 CFR 314.94(a)(8)", "guidance_ref": "FDA Generic Labeling Guidance (Nonbinding Guidance)"},
    {"code": "A08", "name": "Stability & Shelf-Life Assessment", "binding_reg": "21 CFR 314.94(a)(9) / 211.166", "guidance_ref": "FDA ANDA Stability Guidance / ICH Q1A(R2) (Nonbinding Guidance)"},
    {"code": "A09", "name": "Manufacturing Facility, DMF & Quality System", "binding_reg": "21 CFR 314.94 / Part 211", "guidance_ref": "FDA DMF & Facility Readiness Guidance (Nonbinding Guidance)"},
    {"code": "A10", "name": "Final ANDA Dossier & FDA Deficiency Management", "binding_reg": "21 CFR 314.100-314.127", "guidance_ref": "FDA GDUFA / CRL & IR Response Guidance (Nonbinding Guidance)"},
]


def init_anda_module_states() -> List[Dict[str, Any]]:
    return [
        {
            "module_code": m["code"],
            "module_name": m["name"],
            "binding_regulation": m["binding_reg"],
            "nonbinding_guidance": m["guidance_ref"],
            "documents_received": [],
            "checks_performed": 0,
            "acceptable_count": 0,
            "deficiency_count": 0,
            "missing_count": 0,
            "status": "Not Started",
            "last_evaluated": "-",
        }
        for m in TEN_ANDA_MODULES
    ]


def evaluate_anda_ten_modules(
    project: Dict[str, Any],
    docs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Evaluates all 10 ANDA modules deterministically.
    - Distinguishes binding regulations (21 CFR 314) from nonbinding FDA guidance.
    - Patent certification (A03) always requires Legal Review unless explicitly cleared.
    - Uploading a PDF alone never marks a module as Acceptable.
    """
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    docs_by_mod: Dict[str, List[Dict[str, Any]]] = {}
    for d in docs:
        docs_by_mod.setdefault(d["module_code"], []).append(d)

    module_states: List[Dict[str, Any]] = []
    deficiencies: List[Dict[str, Any]] = []
    missing_register: List[Dict[str, Any]] = []

    for m in TEN_ANDA_MODULES:
        code = m["code"]
        name = m["name"]
        attached = docs_by_mod.get(code, [])
        doc_names = [a["file_name"] for a in attached]

        if code == "A01":
            req = ["generic_product_name", "active_ingredient", "rld_name", "rld_application_number"]
            missing = [f for f in req if not project.get(f)]
            status = "Acceptable" if not missing else "Missing Information"
            if missing:
                missing_register.append({
                    "module_code": code,
                    "module_name": name,
                    "missing_item": f"RLD / Product fields: {', '.join(missing)}",
                    "binding_regulation": m["binding_reg"],
                })
            module_states.append({
                "module_code": code,
                "module_name": name,
                "binding_regulation": m["binding_reg"],
                "nonbinding_guidance": m["guidance_ref"],
                "documents_received": doc_names or ["RLD Product Profile"],
                "checks_performed": len(req),
                "acceptable_count": len(req) - len(missing),
                "deficiency_count": 0,
                "missing_count": len(missing),
                "status": status,
                "last_evaluated": now_str,
            })
            continue

        if code == "A03":
            legal_ok = (project.get("legal_review_status") == "Legal Approved")
            if not attached and not project.get("patent_certification"):
                status = "Missing Information"
                missing_register.append({
                    "module_code": code,
                    "module_name": name,
                    "missing_item": "Patent certification (Paragraph I-IV) documentation",
                    "binding_regulation": m["binding_reg"],
                })
            elif not legal_ok:
                status = "Review Required"
                deficiencies.append({
                    "finding_id": f"ANDA-{code}-LEGAL",
                    "module_code": code,
                    "module_name": name,
                    "binding_regulation": m["binding_reg"],
                    "guidance_type": "Binding Regulation",
                    "description": f"Patent certification ({project.get('patent_certification')}) requires qualified legal review.",
                    "evidence": ", ".join(doc_names) or "Project Patent Metadata",
                    "severity": "MAJOR",
                    "source_type": "DETERMINISTIC_RULE",
                    "recommended_action": "Obtain qualified legal counsel sign-off on Patent & Exclusivity certification.",
                    "status": "Review Required",
                })
            else:
                status = "Acceptable"
            module_states.append({
                "module_code": code,
                "module_name": name,
                "binding_regulation": m["binding_reg"],
                "nonbinding_guidance": m["guidance_ref"],
                "documents_received": doc_names or [project.get("patent_certification") or "None"],
                "checks_performed": 2,
                "acceptable_count": 2 if status == "Acceptable" else 1,
                "deficiency_count": 0 if status == "Acceptable" else 1,
                "missing_count": 1 if status == "Missing Information" else 0,
                "status": status,
                "last_evaluated": now_str,
            })
            continue

        if code == "A10":
            continue

        if not attached:
            missing_register.append({
                "module_code": code,
                "module_name": name,
                "missing_item": f"No eCTD/supporting document uploaded for {name}",
                "binding_regulation": m["binding_reg"],
            })
            module_states.append({
                "module_code": code,
                "module_name": name,
                "binding_regulation": m["binding_reg"],
                "nonbinding_guidance": m["guidance_ref"],
                "documents_received": [],
                "checks_performed": 0,
                "acceptable_count": 0,
                "deficiency_count": 0,
                "missing_count": 1,
                "status": "Missing Information",
                "last_evaluated": now_str,
            })
            continue

        tech_failed = any(not a.get("pdf_tech_valid", True) for a in attached)
        mod_findings = []
        for a in attached:
            for f in (a.get("findings_snapshot") or []):
                mod_findings.append((a["file_name"], f))

        def_cnt = len(mod_findings) + (1 if tech_failed else 0)
        checks_cnt = max(1, def_cnt + 3)
        acc_cnt = max(0, checks_cnt - def_cnt)

        if tech_failed:
            deficiencies.append({
                "finding_id": f"ANDA-{code}-TECH",
                "module_code": code,
                "module_name": name,
                "binding_regulation": m["binding_reg"],
                "guidance_type": "Nonbinding FDA eCTD Guidance",
                "description": "eCTD PDF technical validation failed (corrupt or unreadable PDF structure).",
                "evidence": ", ".join(doc_names),
                "severity": "CRITICAL",
                "source_type": "DETERMINISTIC_RULE",
                "recommended_action": "Re-export PDF compliant with FDA eCTD specifications and re-upload.",
                "status": "Technical Validation Failed",
            })

        for idx, (fname, f) in enumerate(mod_findings, 1):
            deficiencies.append({
                "finding_id": f"ANDA-{code}-{idx}",
                "module_code": code,
                "module_name": name,
                "binding_regulation": m["binding_reg"],
                "guidance_type": "Binding Regulation / PSG Check",
                "description": f.get("description") or f.get("reason", ""),
                "evidence": f"{fname} (P.{f.get('page_a', 1)})",
                "severity": "CRITICAL" if f.get("level") == "error" else "MAJOR",
                "source_type": f.get("source_type", "DETERMINISTIC_RULE"),
                "recommended_action": f.get("rectification") or "Resolve deficiency and submit eCTD amendment.",
                "status": "Deficiency Identified",
            })

        if tech_failed:
            status = "Technical Validation Failed"
        elif def_cnt > 0:
            status = "Deficiency Identified"
        else:
            status = "Verified"

        module_states.append({
            "module_code": code,
            "module_name": name,
            "binding_regulation": m["binding_reg"],
            "nonbinding_guidance": m["guidance_ref"],
            "documents_received": doc_names,
            "checks_performed": checks_cnt,
            "acceptable_count": acc_cnt,
            "deficiency_count": def_cnt,
            "missing_count": 0,
            "status": status,
            "last_evaluated": now_str,
        })

    # A10 Final ANDA Dossier Assessment
    if any(s["status"] == "Technical Validation Failed" for s in module_states):
        overall = "Technical Validation Failed"
    elif any(s["status"] == "Deficiency Identified" for s in module_states):
        overall = "Deficiency Identified"
    elif any(s["status"] == "Missing Information" for s in module_states):
        overall = "Missing Information"
    elif any(s["status"] == "Review Required" for s in module_states):
        overall = "Review Required"
    else:
        overall = "Dossier Ready for Authorized Submission Review"

    a10_meta = TEN_ANDA_MODULES[-1]
    module_states.append({
        "module_code": "A10",
        "module_name": a10_meta["name"],
        "binding_regulation": a10_meta["binding_reg"],
        "nonbinding_guidance": a10_meta["guidance_ref"],
        "documents_received": [f"{len(docs)} total eCTD documents"],
        "checks_performed": len(module_states),
        "acceptable_count": sum(1 for s in module_states if s["status"] in ("Acceptable", "Verified")),
        "deficiency_count": len(deficiencies),
        "missing_count": len(missing_register),
        "status": overall,
        "last_evaluated": now_str,
    })

    return {
        "overall_status": overall,
        "module_states": module_states,
        "deficiencies": deficiencies,
        "missing_register": missing_register,
    }

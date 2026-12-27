import os
import re
import asyncio
import shutil
import tempfile
import hashlib
import email
import base64
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session
from app.config import UPLOAD_DIR, AI_MODEL, MAX_UPLOAD_BYTES
from app.crypto import encrypt_bytes, decrypt_bytes
from app.database import get_db
from app.security import require_auth, check_rate_limit
from app.engines.job_queue import run_serialized
from app.models import Document, ExtractedParameter, ChromatogramPeak, TLCRecord, AuditLog, VerificationCase, RegulatoryRule, Finding
from app.extractors.pdf_extractor import extract_pdf_data
from app.extractors.excel_csv_extractor import extract_excel_data, extract_csv_data
from app.extractors.docx_extractor import extract_docx_data, render_docx_preview_html
from app.engines.normalizer import normalize_field
from app.engines.regulatory_engine import verify_document_against_regulatory_rules
from app.engines.compiler_diagnostics import format_compiler_diagnostics
from app.engines.rule_evaluator import attach_visual_locations
from app.engines.ai_explainer import async_explain_findings
from app.engines.ai_extractor import extract_pdf_with_ai_async
from app.engines.ai_compliance_engine import evaluate_compliance_with_ai
from app.engines.knowledge_base import get_knowledge_stats

router = APIRouter(prefix="/documents", tags=["documents"])

def _auto_classify_document_type(filename: str, extracted: dict, requested_type: str) -> str:
    req = (requested_type or "").strip().upper()
    if req and req not in ("AUTO", "AUTO_DETECT", "AUTO-DETECT"):
        return req
    low = (filename or "").lower()
    secs = " ".join(str(s) for s in extracted.get("detected_sections", [])).lower()
    if extracted.get("peaks") or "hplc" in low or "chromatogra" in secs:
        return "HPLC_REPORT"
    if extracted.get("tlc_records") or "tlc" in low or "hptlc" in low:
        return "TLC_REPORT"
    if "bmr" in low or "batch manufacturing" in secs:
        return "BMR"
    if "bpr" in low or "batch packaging" in secs:
        return "BPR"
    if "stability" in low or "stability" in secs:
        return "STABILITY"
    if "protocol" in low:
        return "VALIDATION_PROTOCOL"
    if "validation" in low:
        return "VALIDATION_REPORT"
    if "spec" in low:
        return "PRODUCT_SPEC"
    return "COA"


def _normalize_domain(module_domain: str = None, jurisdiction: str = None) -> str:
    md = (module_domain or "").strip().upper()
    if md in ("BATCH", "BATCHING"):
        return "BATCHING"
    if md == "ANDA":
        return "ANDA"
    if md in ("REGULATORY", "CDSCO"):
        return "CDSCO"
    jur = (jurisdiction or "").strip().upper()
    if jur in ("BATCH", "BATCHING"):
        return "BATCHING"
    if jur == "ANDA":
        return "ANDA"
    return "CDSCO"


async def ingest_file_bytes_async(
    filename: str,
    contents: bytes,
    document_type: str = "COA",
    case_id: str = None,
    db: Session = None,
    jurisdiction: str = "CDSCO",
    module_domain: str = None,
) -> dict:
    """
    Stateless AI-powered extraction & RAG-grounded verification with deterministic math.
    Uses local Ollama (Phi-4-mini) or cloud OpenAI-compatible API when available,
    falling back seamlessly to deterministic extraction if offline.
    """
    if not contents:
        raise HTTPException(status_code=400, detail="No file content provided.")

    file_hash = hashlib.sha256(contents).hexdigest()
    file_ext = filename.split(".")[-1].upper() if "." in filename else "PDF"

    # Preserve original uploaded file encrypted at rest (AES-256-GCM) in UPLOAD_DIR
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(filename or "document.pdf"))
    preserved_path = UPLOAD_DIR / f"{file_hash[:12]}_{safe_name}"
    if not preserved_path.exists():
        preserved_path.write_bytes(encrypt_bytes(contents))

    # Temporary file processing for extraction
    suffix = f".{file_ext.lower()}"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
        tmp_file.write(contents)
        temp_path = tmp_file.name

    try:
        if file_ext == "PDF":
            extracted = await extract_pdf_with_ai_async(temp_path)
        elif file_ext in ["XLSX", "XLS"]:
            extracted = extract_excel_data(temp_path)
        elif file_ext == "CSV":
            extracted = extract_csv_data(temp_path)
        elif file_ext == "DOCX":
            extracted = extract_docx_data(temp_path)
        else:
            extracted = {"page_count": 1, "parameters": [], "peaks": [], "tlc_records": []}
    finally:
        # Guarantee no file is kept on disk
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass

    # Extract keys and normalized parameters
    extracted_keys = []
    normalized_params_list = []
    extracted_numeric = {}

    for p in extracted.get("parameters", []):
        if "canonical_key" in p and "normalized_numeric_value" in p:
            norm = {
                "canonical_key": p["canonical_key"],
                "normalized_numeric_value": p.get("normalized_numeric_value"),
                "unit": p.get("unit")
            }
        else:
            norm = normalize_field(p["raw_key"], p["raw_value"])
        extracted_keys.append(norm["canonical_key"])
        if norm.get("normalized_numeric_value") is not None:
            extracted_numeric[norm["canonical_key"]] = norm["normalized_numeric_value"]
        normalized_params_list.append({
            "canonical_key": norm["canonical_key"],
            "raw_key": p["raw_key"],
            "raw_value": p["raw_value"],
            "normalized_numeric_value": norm["normalized_numeric_value"],
            "unit": norm["unit"],
            "page_number": p.get("page_number", 1),
            "bbox": p.get("bbox", (0.05, 0.1, 0.95, 0.15)),
            "block_id": p.get("block_id"),
            "confidence": p.get("confidence", 0.95)
        })

    # Chromatogram Peaks
    peaks_list = extracted.get("peaks", [])
    if peaks_list:
        primary_pk = max(peaks_list, key=lambda pk: pk.get("peak_area", 0))
        if primary_pk.get("tailing_factor"):
            extracted_numeric["tailing_factor"] = primary_pk["tailing_factor"]
        if primary_pk.get("theoretical_plates"):
            extracted_numeric["theoretical_plates"] = primary_pk["theoretical_plates"]
        if primary_pk.get("resolution"):
            extracted_numeric["resolution"] = primary_pk["resolution"]

    # TLC records
    tlc_list = extracted.get("tlc_records", [])
    if tlc_list:
        extracted_numeric["calculated_rf"] = tlc_list[0].get("calculated_rf")

    jur_upper = (jurisdiction or "CDSCO").strip().upper()
    if jur_upper not in ("CDSCO", "ANDA", "BATCH"):
        jur_upper = "CDSCO"
    document_type = _auto_classify_document_type(filename, extracted, document_type)
    extraction_engine = extracted.get("extraction_engine", "deterministic")
    findings = []

    # 1. ALWAYS run 100% of Deterministic Regulatory Rules (never skipped when AI is online)
    if True:
        active_rules = db.query(RegulatoryRule).filter(RegulatoryRule.is_active == True).all() if db else []
        if jur_upper == "CDSCO":
            scoped_rules = [
                r for r in active_rules
                if any(k in ((r.authority or "") + " " + (r.regulation_code or "")).upper() for k in ["CDSCO", "SCHEDULE M", "INDIAN PHARMACOPOEIA", " IP "])
            ]
        else:
            scoped_rules = [
                r for r in active_rules
                if not any(k in ((r.authority or "") + " " + (r.regulation_code or "")).upper() for k in ["CDSCO", "SCHEDULE M", "INDIAN PHARMACOPOEIA", " IP "])
            ]

        raw_findings = verify_document_against_regulatory_rules(
            document_type=document_type,
            extracted_canonical_keys=extracted_keys,
            extracted_numeric_params=extracted_numeric,
            rules_catalog=scoped_rules,
            jurisdiction=jur_upper
        )

        seen_missing_fields = set()
        seen_rule_sigs = set()
        for rf in raw_findings:
            missing_list = rf.get("missing_fields", [])
            if missing_list:
                new_missing = [m for m in missing_list if m not in seen_missing_fields]
                if not new_missing:
                    continue
                seen_missing_fields.update(new_missing)
                missing_list = new_missing
            else:
                dedup_sig = (rf["rule_id"], rf.get("description", "")[:80])
                if dedup_sig in seen_rule_sigs:
                    continue
                seen_rule_sigs.add(dedup_sig)

            clean_fields = ", ".join(m.replace("_", " ").title() for m in missing_list)
            reason_text = (
                f"Required {clean_fields} not found in {filename}."
            ) if missing_list else rf.get("description", "")

            findings.append({
                "rule_id": rf["rule_id"],
                "category": rf.get("category", "REGULATORY_COMPLIANCE"),
                "severity": rf["severity"],
                "title": f"Missing {clean_fields}" if missing_list else rf.get("sub_index", "Compliance Issue"),
                "description": reason_text,
                "reason": reason_text,
                "decision_impact": "",
                "doc_a_name": filename,
                "doc_a_page": 1,
                "sub_index": rf.get("sub_index", "Mandatory Records Section"),
                "value_a": f"Missing: {clean_fields}" if missing_list else "Requirement Not Met",
                "value_b": f"{rf['authority']} {rf['regulation_code']}"
            })

    # 2. Additive AI Proposal Audit (when local/cloud LLM is active)
    if extraction_engine == "ai_local_or_cloud":
        ai_findings = await evaluate_compliance_with_ai(
            filename=filename,
            document_type=document_type,
            jurisdiction=jur_upper,
            extracted_data=extracted,
            db=db
        )
        findings.extend(ai_findings)

    # Deterministic HPLC assay & peak calculation breakdown (for HPLC reports & dossiers with HPLC data)
    calculation_breakdown = {"has_hplc": False, "has_tlc": False}
    std_peaks = [pk for pk in peaks_list if "std" in str(pk.get("peak_name", "")).lower() or "standard" in str(pk.get("peak_name", "")).lower()]
    smp_peaks = [pk for pk in peaks_list if "smp" in str(pk.get("peak_name", "")).lower() or "sample" in str(pk.get("peak_name", "")).lower()]

    mean_std_area = round(sum(p["peak_area"] for p in std_peaks) / len(std_peaks), 2) if std_peaks else extracted_numeric.get("standard_area")
    mean_smp_area = round(sum(p["peak_area"] for p in smp_peaks) / len(smp_peaks), 2) if smp_peaks else extracted_numeric.get("sample_area")
    if not mean_smp_area and peaks_list:
        mean_smp_area = max(peaks_list, key=lambda p: p.get("peak_area", 0)).get("peak_area")

    std_rsd_pct = None
    if len(std_peaks) >= 2 and mean_std_area and mean_std_area > 0:
        areas = [p["peak_area"] for p in std_peaks]
        variance = sum((a - mean_std_area) ** 2 for a in areas) / (len(areas) - 1)
        std_rsd_pct = round((variance ** 0.5) / mean_std_area * 100.0, 4)

    s_weight = extracted_numeric.get("sample_weight") or extracted_numeric.get("sample_concentration")
    std_weight = extracted_numeric.get("standard_weight") or extracted_numeric.get("standard_concentration")
    std_purity = extracted_numeric.get("standard_purity") or 99.8
    if std_purity <= 1.0:
        std_purity *= 100.0
    rep_assay = extracted_numeric.get("assay_percentage")

    if peaks_list or (mean_std_area and mean_smp_area):
        calc_assay = None
        delta_assay = None
        formula_steps = []
        if std_peaks:
            std_sum_str = " + ".join(f"{p['peak_area']:,.0f}" for p in std_peaks)
            formula_steps.append(f"Mean Standard Area = ({std_sum_str}) / {len(std_peaks)} = {mean_std_area:,.2f}")
        elif mean_std_area:
            formula_steps.append(f"Standard Area = {mean_std_area:,.2f}")

        if smp_peaks:
            smp_sum_str = " + ".join(f"{p['peak_area']:,.0f}" for p in smp_peaks)
            formula_steps.append(f"Mean Sample Area = ({smp_sum_str}) / {len(smp_peaks)} = {mean_smp_area:,.2f}")
        elif mean_smp_area:
            formula_steps.append(f"Sample Area = {mean_smp_area:,.2f}")

        if std_rsd_pct is not None:
            formula_steps.append(f"Standard %RSD = {std_rsd_pct:.4f}% (USP <621> Limit: <= 2.0%)")

        if mean_smp_area and mean_std_area and mean_std_area > 0:
            ratio_factor = (std_weight / s_weight) if (std_weight and s_weight and s_weight > 0) else 1.0
            calc_assay = round((mean_smp_area / mean_std_area) * ratio_factor * std_purity, 2)
            w_label = f"({std_weight} / {s_weight})" if (std_weight and s_weight) else "(1.0 / 1.0)"
            formula_steps.append(
                f"Assay % = ({mean_smp_area:,.2f} / {mean_std_area:,.2f}) × {w_label} × {std_purity:.2f}% = {calc_assay:.2f}%"
            )
            if rep_assay is not None:
                delta_assay = round(abs(calc_assay - rep_assay), 2)
                if delta_assay > 0.1:
                    findings.append({
                        "rule_id": "RULE_HPLC_ASSAY_CALCULATION_DISCREPANCY",
                        "category": "CALCULATION_ERROR",
                        "severity": "CRITICAL" if delta_assay > 1.0 else "MAJOR",
                        "description": f"HPLC Assay Mismatch: Calculated {calc_assay}% vs Reported {rep_assay}%",
                        "reason": f"Recalculated assay ({calc_assay}%) differs from reported ({rep_assay}%) by {delta_assay:.2f}%.",
                        "doc_a_name": filename,
                        "doc_a_page": 1,
                        "recalculated_formula": "(Mean_Sample_Area / Mean_Std_Area) * (Std_Factor / Sample_Factor) * Purity",
                        "value_a": f"Recalculated: {calc_assay}%",
                        "value_b": f"Reported: {rep_assay}%"
                    })

        # Build grounded narrative inference paragraph for UI
        if calc_assay is not None:
            rsd_clause = (
                f"Standard injection precision is %RSD = {std_rsd_pct:.4f}% ({'within' if std_rsd_pct <= 2.0 else 'exceeds'} the 2.0% USP <621>/IP limit). "
                if std_rsd_pct is not None else ""
            )
            if rep_assay is not None:
                match_txt = (
                    f"which matches the reported assay ({rep_assay}%, delta {delta_assay:.2f}% <= 0.10%), proving the arithmetic calculation is true and accurate"
                    if delta_assay is not None and delta_assay <= 0.1
                    else f"which differs from the reported assay ({rep_assay}%) by {delta_assay:.2f}% (> 0.10% tolerance), indicating a calculation discrepancy"
                )
            else:
                match_txt = "providing an independent deterministic potency check"

            spec_txt = (
                "The recalculated potency lies within the 95.0%–105.0% monograph range."
                if 95.0 <= calc_assay <= 105.0
                else "The recalculated potency falls outside the 95.0%–105.0% monograph range (OOS)."
            )
            inference_text = (
                f"From the extracted chromatographic data ({len(std_peaks)} standard, {len(smp_peaks)} sample injections), "
                f"the Mean Sample Area ({mean_smp_area:,.2f}) compared against Mean Standard Area ({mean_std_area:,.2f}) "
                f"yields an independently recalculated Assay of {calc_assay:.2f}%, {match_txt}. {rsd_clause}{spec_txt}"
            )
        else:
            pk_desc = ""
            if peaks_list:
                p0 = peaks_list[0]
                pk_desc = f"Peak '{p0.get('peak_name', 'Peak')}' shows Area = {p0.get('peak_area')} at Retention Time = {p0.get('retention_time')} min. "
            inference_text = (
                f"Chromatographic integration extracted {len(peaks_list)} peak(s) ({pk_desc.strip()}). "
                f"However, no Reference Standard peak area was available in this document alongside the sample peak, "
                f"so Mean Standard Area, %RSD (<= 2.0%), and Assay % potency cannot be deterministically verified on this peak alone. "
                f"A passing chromatography verification requires both Standard and Sample peak areas, system suitability (N >= 2,000, T <= 2.0), and retention time matching."
            )

        calculation_breakdown["has_hplc"] = True
        calculation_breakdown["hplc"] = {
            "mean_std_area": mean_std_area,
            "mean_smp_area": mean_smp_area,
            "std_rsd_pct": std_rsd_pct,
            "std_purity": std_purity,
            "std_factor": std_weight,
            "smp_factor": s_weight,
            "calculated_assay": calc_assay,
            "reported_assay": rep_assay,
            "delta": delta_assay,
            "steps": formula_steps,
            "peaks": peaks_list,
            "inference": inference_text
        }

    # Deterministic TLC Rf verification if applicable
    tlc_steps = []
    for tlc in tlc_list:
        calc_rf = tlc.get("calculated_rf")
        rep_rf = tlc.get("reported_rf")
        sub_d = tlc.get("substance_distance_mm")
        front_d = tlc.get("solvent_front_distance_mm")
        tlc_steps.append({
            "sample_id": tlc.get("sample_id") or "Sample",
            "formula": f"Rf = {sub_d} mm / {front_d} mm = {calc_rf:.4f}",
            "calculated_rf": calc_rf,
            "reported_rf": rep_rf,
            "delta": round(abs(calc_rf - rep_rf), 4) if rep_rf is not None else None
        })
        if rep_rf is not None:
            delta = abs(calc_rf - rep_rf)
            if delta > 0.01:
                findings.append({
                    "rule_id": "RULE_TLC_RF_CALCULATION_ERROR",
                    "category": "CALCULATION_ERROR",
                    "severity": "CRITICAL" if delta > 0.05 else "MAJOR",
                    "description": f"TLC Rf Calculation Error: Distance travelled ({sub_d} mm) / Solvent front ({front_d} mm) = {calc_rf:.4f}, but reported Rf is {rep_rf:.4f}.",
                    "reason": f"Calculated Rf {calc_rf:.4f} != Reported Rf {rep_rf:.4f} (Delta: {delta:.4f})",
                    "doc_a_name": filename,
                    "doc_a_page": tlc.get("page_number", 1),
                    "recalculated_formula": "Rf = Distance_Substance / Distance_Solvent_Front",
                    "value_a": f"Recalculated: {calc_rf:.4f}",
                    "value_b": f"Reported: {rep_rf:.4f}"
                })
    if tlc_steps:
        calculation_breakdown["has_tlc"] = True
        calculation_breakdown["tlc"] = tlc_steps

    # Ground every finding to exact PDF bbox / DOCX block_id + rectification guidance
    findings = attach_visual_locations(
        findings,
        normalized_params_list,
        peaks_list,
        tlc_list,
        raw_pages=extracted.get("raw_pages", []),
    )

    # Enrich findings with grounded AI QA explanation & rectification when local/cloud LLM is online
    raw_ctx = " ".join((pg.get("text") or "")[:300] for pg in (extracted.get("raw_pages") or [])[:3])
    findings, ai_exec_summary = await async_explain_findings(
        findings,
        domain=jur_upper,
        context_snippet=f"File: {filename} ({document_type}). {raw_ctx}",
    )

    # Format into compiler diagnostics
    batch_title = filename.split(".")[0].upper()
    diag_report = format_compiler_diagnostics(findings, batch_id=batch_title)

    # Persist Batch Workspace (VerificationCase), Document, Extracted Parameters, Peaks, TLC & Findings
    persisted_case_id = case_id
    persisted_doc_id = None
    if db is not None:
        try:
            batch_val = None
            prod_val = None
            for np_item in normalized_params_list:
                if np_item["canonical_key"] == "batch_number" and not batch_val:
                    batch_val = str(np_item["raw_value"])[:80]
                elif np_item["canonical_key"] == "product_name" and not prod_val:
                    prod_val = str(np_item["raw_value"])[:180]

            domain = _normalize_domain(module_domain, jurisdiction)
            case_obj = None
            if persisted_case_id:
                case_obj = db.query(VerificationCase).filter(VerificationCase.id == persisted_case_id).first()
            if case_obj is None and batch_val:
                case_obj = db.query(VerificationCase).filter(
                    VerificationCase.batch_number == batch_val,
                    VerificationCase.module_domain == domain,
                ).first()
            if case_obj is None:
                prefix = "BATCH" if domain == "BATCHING" else "REG"
                desc_prefix = "Batching Workspace" if domain == "BATCHING" else f"{jur_upper} Regulatory Workspace"
                case_obj = VerificationCase(
                    case_number=f"{prefix}-{(batch_val or batch_title)[:20]}-{file_hash[:6].upper()}",
                    product_name=prod_val or filename.rsplit(".", 1)[0],
                    batch_number=batch_val or f"LOT-{file_hash[:6].upper()}",
                    module_domain=domain,
                    status="COMPLETED" if diag_report["verdict"] == "PASS" else "OPEN",
                    description=f"{desc_prefix} initialized from {filename}",
                )
                db.add(case_obj)
                db.flush()
            else:
                if diag_report["verdict"] == "FAIL":
                    case_obj.status = "OPEN"
            persisted_case_id = case_obj.id

            doc_obj = Document(
                case_id=persisted_case_id,
                file_name=filename,
                file_path=str(preserved_path),
                file_hash_sha256=file_hash,
                file_format=file_ext,
                document_type=document_type,
                module_domain=domain,
                processing_status="VERIFIED",
                page_count=extracted.get("page_count", 1),
            )
            db.add(doc_obj)
            db.flush()
            persisted_doc_id = doc_obj.id

            for np_item in normalized_params_list:
                bbox = np_item.get("bbox") or (0.05, 0.1, 0.95, 0.15)
                db.add(ExtractedParameter(
                    document_id=persisted_doc_id,
                    canonical_key=np_item["canonical_key"],
                    raw_key=str(np_item["raw_key"])[:250],
                    raw_value=str(np_item["raw_value"])[:500],
                    normalized_numeric_value=np_item.get("normalized_numeric_value"),
                    unit=np_item.get("unit"),
                    page_number=np_item.get("page_number", 1),
                    bbox_x1=float(bbox[0]), bbox_y1=float(bbox[1]),
                    bbox_x2=float(bbox[2]), bbox_y2=float(bbox[3]),
                    confidence=float(np_item.get("confidence", 0.95)),
                ))

            for idx_pk, pk in enumerate(peaks_list, 1):
                db.add(ChromatogramPeak(
                    document_id=persisted_doc_id,
                    peak_number=int(pk.get("peak_number", idx_pk)),
                    peak_name=str(pk.get("peak_name", "Peak"))[:100],
                    retention_time=float(pk.get("retention_time") or 0.0),
                    peak_area=float(pk.get("peak_area") or 0.0),
                    peak_height=pk.get("peak_height"),
                    tailing_factor=pk.get("tailing_factor"),
                    theoretical_plates=pk.get("theoretical_plates"),
                    resolution=pk.get("resolution"),
                    area_percent=pk.get("area_percent"),
                    page_number=int(pk.get("page_number", 1)),
                ))

            for tlc in tlc_list:
                db.add(TLCRecord(
                    document_id=persisted_doc_id,
                    sample_id=tlc.get("sample_id"),
                    substance_distance_mm=float(tlc.get("substance_distance_mm") or 0.0),
                    solvent_front_distance_mm=float(tlc.get("solvent_front_distance_mm") or 1.0),
                    calculated_rf=float(tlc.get("calculated_rf") or 0.0),
                    reported_rf=tlc.get("reported_rf"),
                    delta_rf=tlc.get("delta_rf"),
                    page_number=int(tlc.get("page_number", 1)),
                ))

            ev_rows = diag_report.get("evidence_rows", [])
            for idx_f, f_dict in enumerate(findings):
                f_obj = Finding(
                    case_id=persisted_case_id,
                    rule_id=str(f_dict.get("rule_id", "CDSCO_RULE"))[:100],
                    module_domain=domain,
                    category=str(f_dict.get("category", "REGULATORY_COMPLIANCE"))[:100],
                    severity=str(f_dict.get("severity", "MAJOR"))[:50],
                    status="NEW",
                    description=str(f_dict.get("description", "")),
                    decision_impact=f_dict.get("decision_impact") or f_dict.get("reason"),
                    doc_a_id=persisted_doc_id,
                    doc_a_name=filename,
                    doc_a_page=int(f_dict.get("doc_a_page", 1) or 1),
                    value_a=str(f_dict.get("value_a") or "")[:250],
                    value_b=str(f_dict.get("value_b") or "")[:250],
                )
                db.add(f_obj)
                db.flush()
                if idx_f < len(ev_rows):
                    ev_rows[idx_f]["finding_id"] = f_obj.id

            db.add(AuditLog(
                user_email="qa_analyst@adversiq.local",
                module_domain=domain,
                action="AI_DOCUMENT_VERIFICATION",
                entity_name="Document",
                entity_id=persisted_doc_id or file_hash[:16],
                new_value={
                    "case_id": persisted_case_id,
                    "file_name": filename,
                    "document_type": document_type,
                    "jurisdiction": jur_upper,
                    "ai_model": AI_MODEL if extraction_engine == "ai_local_or_cloud" else "deterministic",
                    "verdict": diag_report["verdict"],
                    "compliance_classification": diag_report.get("compliance_classification"),
                    "error_count": diag_report["error_count"],
                },
                justification_reason=f"Verified via {extraction_engine} under {jur_upper} rules",
            ))
            db.commit()
        except Exception:
            db.rollback()

    return {
        "case_id": persisted_case_id,
        "document_id": persisted_doc_id,
        "file_name": filename,
        "file_format": file_ext,
        "document_type": document_type,
        "detected_document_type": document_type,
        "jurisdiction": jur_upper,
        "sha256": file_hash,
        "page_count": extracted.get("page_count", 1),
        "preview_html": extracted.get("preview_html"),
        "parameters": normalized_params_list,
        "peaks": peaks_list,
        "tlc_records": tlc_list,
        "calculation_breakdown": calculation_breakdown,
        "detected_sections": extracted.get("detected_sections", [document_type]),
        "ai_engine": {
            "mode": extraction_engine,
            "model": AI_MODEL if extraction_engine == "ai_local_or_cloud" else "deterministic",
            "knowledge_base": get_knowledge_stats()
        },
        "ai_summary": ai_exec_summary,
        "compiler_diagnostics": diag_report,
        # Direct pass of diagnostic report fields
        "verdict": diag_report["verdict"],
        "compliance_classification": diag_report.get("compliance_classification", "Non-Compliant"),
        "error_count": diag_report["error_count"],
        "warning_count": diag_report["warning_count"],
        "category_counts": diag_report["category_counts"],
        "raw_compiler_output": diag_report["raw_compiler_output"],
        "diagnostics": diag_report["diagnostics"],
        "evidence_rows": diag_report.get("evidence_rows", []),
        "total_findings": len(findings)
    }


def ingest_file_bytes(
    filename: str,
    contents: bytes,
    document_type: str = "COA",
    case_id: str = None,
    db: Session = None,
    jurisdiction: str = "CDSCO"
) -> dict:
    """Synchronous compatibility wrapper for tests/scripts."""
    return asyncio.run(ingest_file_bytes_async(filename, contents, document_type, case_id, db, jurisdiction))


@router.post("/upload")
async def upload_document(
    request: Request,
    db: Session = Depends(get_db),
    user: dict = Depends(require_auth),
):
    check_rate_limit(request)
    content_type = request.headers.get("content-type", "")
    
    # Support JSON base64 upload
    if "application/json" in content_type:
        payload = await request.json()
        filename = payload.get("file_name", "document.pdf")
        contents = base64.b64decode(payload.get("file_base64", ""))
        if len(contents) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded file exceeds size limit.")
        document_type = payload.get("document_type", "COA")
        case_id = payload.get("case_id")
        jurisdiction = (payload.get("jurisdiction") or "CDSCO").strip().upper()
        module_domain = payload.get("module_domain")
        return await run_serialized(
            lambda: ingest_file_bytes_async(
                filename, contents, document_type, case_id, db,
                jurisdiction=jurisdiction, module_domain=module_domain
            )
        )

    # Support multipart/form-data
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds size limit.")
    header_bytes = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    msg = email.message_from_bytes(header_bytes + body)

    case_id = None
    document_type = "AUTO"
    jurisdiction = "CDSCO"
    module_domain = None
    filename = "uploaded_document.pdf"
    contents = b""

    for part in msg.get_payload():
        if isinstance(part, str):
            continue
        field_name = part.get_param("name", header="content-disposition")
        if field_name == "case_id":
            case_id = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or None
        elif field_name == "document_type":
            document_type = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip() or "AUTO"
        elif field_name == "jurisdiction":
            jurisdiction = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip().upper() or "CDSCO"
        elif field_name == "module_domain":
            module_domain = (part.get_payload(decode=True) or b"").decode("utf-8", errors="ignore").strip().upper() or None
        elif field_name == "file":
            filename = part.get_filename() or "uploaded_document.pdf"
            contents = part.get_payload(decode=True) or b""

    return await run_serialized(
        lambda: ingest_file_bytes_async(
            filename, contents, document_type, case_id, db,
            jurisdiction=jurisdiction, module_domain=module_domain
        )
    )

@router.get("")
def list_documents(case_id: str = None, module_domain: str = None, db: Session = Depends(get_db)):
    q = db.query(Document)
    if case_id:
        q = q.filter(Document.case_id == case_id)
    if module_domain:
        q = q.filter(Document.module_domain == _normalize_domain(module_domain))
    docs = q.order_by(Document.created_at.desc()).all()
    return [{
        "id": d.id,
        "case_id": d.case_id,
        "file_name": d.file_name,
        "document_type": d.document_type,
        "module_domain": d.module_domain,
        "file_format": d.file_format,
        "sha256": d.file_hash_sha256,
        "processing_status": d.processing_status,
        "page_count": d.page_count,
        "created_at": d.created_at.isoformat()
    } for d in docs]

@router.get("/{document_id}")
def get_document_details(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    params = db.query(ExtractedParameter).filter(ExtractedParameter.document_id == document_id).all()
    peaks = db.query(ChromatogramPeak).filter(ChromatogramPeak.document_id == document_id).all()
    tlc = db.query(TLCRecord).filter(TLCRecord.document_id == document_id).all()

    return {
        "document": {
            "id": doc.id,
            "case_id": doc.case_id,
            "file_name": doc.file_name,
            "document_type": doc.document_type,
            "file_format": doc.file_format,
            "sha256": doc.file_hash_sha256,
            "page_count": doc.page_count,
            "status": doc.processing_status
        },
        "parameters": [{
            "id": p.id,
            "canonical_key": p.canonical_key,
            "raw_key": p.raw_key,
            "raw_value": p.raw_value,
            "normalized_numeric_value": p.normalized_numeric_value,
            "unit": p.unit,
            "page_number": p.page_number,
            "bbox": [p.bbox_x1, p.bbox_y1, p.bbox_x2, p.bbox_y2],
            "confidence": p.confidence,
            "is_confirmed": p.is_confirmed,
            "analyst_corrected_value": p.analyst_corrected_value
        } for p in params],
        "peaks": [{
            "id": pk.id,
            "peak_number": pk.peak_number,
            "peak_name": pk.peak_name,
            "retention_time": pk.retention_time,
            "peak_area": pk.peak_area,
            "peak_height": pk.peak_height,
            "tailing_factor": pk.tailing_factor,
            "theoretical_plates": pk.theoretical_plates,
            "resolution": pk.resolution,
            "area_percent": pk.area_percent,
            "page_number": pk.page_number
        } for pk in peaks],
        "tlc_records": [{
            "id": t.id,
            "sample_id": t.sample_id,
            "solvent_system": t.solvent_system,
            "stationary_phase": t.stationary_phase,
            "substance_distance_mm": t.substance_distance_mm,
            "solvent_front_distance_mm": t.solvent_front_distance_mm,
            "calculated_rf": t.calculated_rf,
            "reported_rf": t.reported_rf,
            "delta_rf": t.delta_rf,
            "spot_count": t.spot_count,
            "page_number": t.page_number
        } for t in tlc]
    }

@router.get("/{document_id}/download")
def download_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc or not os.path.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="File not found")
    raw = decrypt_bytes(open(doc.file_path, "rb").read())
    return Response(
        content=raw,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{doc.file_name}"'},
    )


@router.get("/{document_id}/file")
def view_document_inline(document_id: str, db: Session = Depends(get_db)):
    """Serves the decrypted PDF/document inline for the PDF.js visual red-box viewer."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc or not doc.file_path or not os.path.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Preserved document file not found")
    raw = decrypt_bytes(open(doc.file_path, "rb").read())
    media_type = "application/pdf" if doc.file_format.upper() == "PDF" else "application/octet-stream"
    return Response(content=raw, media_type=media_type, headers={"Content-Disposition": f'inline; filename="{doc.file_name}"'})


@router.get("/{document_id}/preview-html")
def preview_document_html(document_id: str, db: Session = Depends(get_db)):
    """Decrypts preserved DOCX in memory and returns block-indexed HTML so errors highlight in red."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc or not doc.file_path or not os.path.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Preserved document file not found")
    if doc.file_format.upper() != "DOCX":
        raise HTTPException(status_code=400, detail="HTML block preview is only supported for DOCX files.")
    raw = decrypt_bytes(open(doc.file_path, "rb").read())
    with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        html_out = render_docx_preview_html(tmp_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    return {"document_id": doc.id, "file_name": doc.file_name, "html": html_out}

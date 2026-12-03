from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session

from app.config import AI_MODE
from app.schemas_ai import ComplianceEvaluationResult
from app.engines.llm_client import async_chat_json, is_ai_available
from app.engines.knowledge_base import retrieve_relevant_clauses
from app.engines.rule_learner import get_learned_rules

COMPLIANCE_SYSTEM_PROMPT = """You are AdversIQ's Pharmaceutical Regulatory Compliance & Quality Auditor AI.
You evaluate an uploaded laboratory/regulatory document against:
1. The LEARNED REGULATORY RULES extracted from the organization's official PDFs for {jurisdiction}.
2. The RETRIEVED REGULATORY CLAUSES from the knowledge base.

Strict Audit Instructions:
1. Check EVERY rule in the Learned Regulatory Rules against the document's extracted parameters, peak data, and evidence flags.
2. Flag EVERY genuine non-conformance, including:
   - Missing mandatory fields (batch_number, product_name, manufacturing_date, expiry_date, testing_date, analyst_name, QA signature/authorization, specification_reference, method_id, standard_weight, sample_weight, conclusion).
   - Missing QA signature or release authorization (or claiming "RELEASED" without QA authorization).
   - Quantitative / specification breaches (e.g. Uniformity AV > 15.0, Tailing > 2.0, Theoretical Plates < 2000, %RSD > 2.0%, Standard injections < 5, Assay outside 95.0-105.0% or 98.0-102.0%).
   - Incomplete method validation, missing blank/raw chromatograms, or stability duration insufficient for assigned expiry.
   - Placeholder/synthetic/incomplete records treated as final evidence.
3. For each finding, cite the exact `clause_citation` from the Learned Rules or Retrieved Clauses.
4. Set `page_number` to the page in the UPLOADED DOCUMENT (between 1 and {max_pages}), NOT the rule PDF page.
5. Only return an empty `findings` list if ALL learned rules and mandatory records are genuinely satisfied."""


PRIORITY_CANONICAL_KEYS = {
    "batch_number", "product_name", "assay_percentage", "dissolution_percentage",
    "total_impurities", "uniformity_av", "water_content", "standard_weight",
    "sample_weight", "standard_area", "sample_area", "standard_concentration",
    "sample_concentration", "standard_purity", "testing_date", "manufacturing_date",
    "expiry_date", "specification_reference", "method_id", "analyst_name",
    "reviewer_name", "conclusion", "tailing_factor", "theoretical_plates",
    "standard_injection_count"
}


async def evaluate_compliance_with_ai(
    filename: str,
    document_type: str,
    jurisdiction: str,
    extracted_data: Dict[str, Any],
    db: Optional[Session] = None
) -> List[Dict[str, Any]]:
    """
    Runs AI compliance evaluation grounded in:
    1. Learned structured rules distilled from Rules/ PDFs (learned_rules.json)
    2. Semantic RAG clauses from vector_index.npz
    """
    if AI_MODE == "deterministic":
        return []

    status = is_ai_available(timeout=1.5)
    if not status.get("available"):
        return []

    sections = extracted_data.get("detected_sections") or [document_type]
    params = extracted_data.get("parameters", [])
    peaks = extracted_data.get("peaks", [])
    ev = extracted_data.get("evidence_summary", {})
    max_pages = max(1, int(extracted_data.get("page_count", 1)))

    # 1. Load distilled rules learned from Rules/ PDFs
    learned_rules = get_learned_rules(jurisdiction)
    # Prioritize rules matching detected sections / document_type and focused Verification/Reference PDFs
    def _rule_priority(r: Dict[str, Any]) -> tuple:
        dtypes = r.get("document_types", ["ALL"])
        sec_match = any(sec in dtypes for sec in sections) or (document_type in dtypes)
        cite = r.get("clause_citation", "").lower()
        is_focused = ("verification rules" in cite) or ("reference database" in cite) or ("training_document" in cite)
        is_crit = (r.get("severity", "MAJOR") == "CRITICAL")
        return (0 if sec_match else 1, 0 if is_focused else 1, 0 if is_crit else 1)

    relevant_learned = [
        r for r in learned_rules
        if "ALL" in r.get("document_types", ["ALL"])
        or any(sec in r.get("document_types", []) for sec in sections)
        or document_type in r.get("document_types", [])
    ]
    if not relevant_learned:
        relevant_learned = learned_rules
    relevant_learned = sorted(relevant_learned, key=_rule_priority)

    learned_block = "\n".join([
        f"- [{r['authority']} | {r['check_category']} | {r['severity']}] {r['title']}: {r['requirement']} (Clause: {r['clause_citation']})"
        for r in relevant_learned[:22]
    ]) if relevant_learned else "No pre-distilled rules found; evaluate using retrieved clauses."

    # 2. Retrieve top RAG clauses from vector index
    query_text = (
        f"Jurisdiction {jurisdiction}. Document {document_type}. "
        f"Sections: {', '.join(sections)}. "
        f"Missing notes: {'; '.join(ev.get('missing_evidence_notes', [])[:6])}"
    )
    clauses = retrieve_relevant_clauses(query_text, jurisdiction=jurisdiction, top_k=4, db=db)
    rag_block = "\n".join([
        f"- [{c['authority']} | {c['source']} | P.{c['page_number']}] {c['text'][:300]}"
        for c in clauses
    ]) if clauses else ""

    # 3. Prioritize key analytical/compliance parameters before general lines
    priority_lines = []
    other_lines = []
    seen_pv = set()
    for p in params:
        ck = p.get("canonical_key", "")
        rv = str(p.get("raw_value", ""))[:70]
        pg = p.get("page_number", 1)
        sig = (ck, rv, pg)
        if sig in seen_pv:
            continue
        seen_pv.add(sig)
        line = f"P.{pg} {ck}: {rv}"
        if ck in PRIORITY_CANONICAL_KEYS:
            priority_lines.append(line)
        else:
            other_lines.append(line)

    combined_params = (priority_lines + other_lines)[:55]

    peak_summary = f"{len(peaks)} chromatographic peaks extracted."
    if peaks:
        rts = [str(pk.get("retention_time")) for pk in peaks[:6]]
        areas = [str(pk.get("peak_area")) for pk in peaks[:6]]
        peak_summary += f" RTs={rts}, Areas={areas}"

    user_prompt = (
        f"FILE: {filename} (TOTAL PAGES: {max_pages}) | DECLARED TYPE: {document_type} | JURISDICTION: {jurisdiction}\n"
        f"DETECTED SECTIONS: {', '.join(sections)}\n"
        f"EVIDENCE FLAGS: {ev}\n"
        f"CHROMATOGRAPHY: {peak_summary}\n\n"
        f"EXTRACTED PARAMETERS (P.<page> in {filename}):\n" + "\n".join(combined_params) + "\n\n"
        f"LEARNED REGULATORY RULES ({jurisdiction}):\n{learned_block}\n\n"
        f"RETRIEVED REGULATORY CLAUSES:\n{rag_block}"
    )

    result = await async_chat_json(
        COMPLIANCE_SYSTEM_PROMPT.format(jurisdiction=jurisdiction, max_pages=max_pages),
        user_prompt,
        ComplianceEvaluationResult
    )
    if not result:
        return []

    findings: List[Dict[str, Any]] = []
    for idx, f in enumerate(result.findings, start=1):
        pnum = f.page_number if (f.page_number and 1 <= f.page_number <= max_pages) else 1
        findings.append({
            "rule_id": f"AI_RAG_{jurisdiction}_{idx}",
            "category": f.category,
            "severity": f.severity,
            "description": f"[{f.title}] {f.description}",
            "reason": f.reason,
            "decision_impact": f.decision_impact,
            "rule_clause": f.clause_citation,
            "evidence_needed": f.evidence_needed,
            "doc_a_name": filename,
            "doc_a_page": pnum,
            "sub_index": f"AI Knowledge Audit ({f.category})",
            "value_a": f.reason[:120],
            "value_b": f.clause_citation[:120]
        })

    return findings

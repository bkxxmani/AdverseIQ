from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session

from app.config import AI_MODE
from app.schemas_ai import ComplianceEvaluationResult
from app.engines.llm_client import async_chat_json, is_ai_available
from app.engines.knowledge_base import retrieve_relevant_clauses

COMPLIANCE_SYSTEM_PROMPT = """You are AdversIQ's Pharmaceutical Regulatory Compliance & Quality Auditor AI.
You evaluate extracted laboratory/dossier evidence strictly against the retrieved regulatory clauses for the active jurisdiction ({jurisdiction}).

Rules:
1. Only flag genuine, evidence-backed non-conformances, missing mandatory records, cross-document mismatches, out-of-specification (OOS) values, insufficient stability/validation evidence, or unsupported release claims.
2. Cite the exact clause/source from the Retrieved Regulatory Knowledge below in `clause_citation`.
3. Provide clear `reason`, `decision_impact`, `evidence_needed`, and exact `page_number`.
4. Do NOT invent arithmetic errors—deterministic Python handles exact math. Focus on semantic compliance, completeness, authorization/signatures, stability duration vs expiry, validation gaps, and specification status (proposed vs compendial).
5. If the evidence satisfies all retrieved clauses for the jurisdiction, return an empty `findings` list."""


async def evaluate_compliance_with_ai(
    filename: str,
    document_type: str,
    jurisdiction: str,
    extracted_data: Dict[str, Any],
    db: Optional[Session] = None
) -> List[Dict[str, Any]]:
    """
    Runs RAG-grounded AI compliance evaluation using retrieved clauses from Rules/ PDFs.
    Returns findings formatted for compiler_diagnostics.py.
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

    # Build concise query for RAG retrieval
    query_text = (
        f"Jurisdiction {jurisdiction}. Document type {document_type}. "
        f"Sections: {', '.join(sections)}. "
        f"Key parameters: {', '.join(sorted(list({p.get('canonical_key', '') for p in params[:35]})))}. "
        f"Missing notes: {'; '.join(ev.get('missing_evidence_notes', [])[:8])}"
    )

    clauses = retrieve_relevant_clauses(query_text, jurisdiction=jurisdiction, top_k=6, db=db)
    if clauses:
        rag_block = "\n".join([
            f"- [{c['authority']} | {c['source']} | P.{c['page_number']} | {c['section_header']}] {c['text'][:450]}"
            for c in clauses
        ])
    else:
        rag_block = f"Standard {jurisdiction} GMP/GLP & Pharmacopeial compliance requirements."

    # Build compact structured evidence summary to fit comfortably in 4K context
    param_lines = []
    seen_pv = set()
    for p in params:
        sig = (p.get("canonical_key"), str(p.get("raw_value", ""))[:60], p.get("page_number", 1))
        if sig in seen_pv:
            continue
        seen_pv.add(sig)
        param_lines.append(f"P.{sig[2]} {sig[0]}: {sig[1]}")
        if len(param_lines) >= 45:
            break

    peak_summary = f"{len(peaks)} chromatographic peaks extracted."
    if peaks:
        rts = [str(pk.get("retention_time")) for pk in peaks[:5]]
        areas = [str(pk.get("peak_area")) for pk in peaks[:5]]
        peak_summary += f" RTs={rts}, Areas={areas}"

    user_prompt = (
        f"FILE: {filename} (TOTAL PAGES: {extracted_data.get('page_count', 1)}) | DECLARED TYPE: {document_type} | JURISDICTION: {jurisdiction}\n"
        f"DETECTED SECTIONS: {', '.join(sections)}\n"
        f"EVIDENCE FLAGS: {ev}\n"
        f"CHROMATOGRAPHY: {peak_summary}\n\n"
        f"EXTRACTED PARAMETERS (P.<page_number> in {filename}):\n" + "\n".join(param_lines) + "\n\n"
        f"RETRIEVED REGULATORY KNOWLEDGE ({jurisdiction}):\n{rag_block}\n\n"
        f"IMPORTANT: For each finding, set `page_number` to the page in {filename} (between 1 and {extracted_data.get('page_count', 1)}), NOT the page number of the regulatory PDF."
    )

    result = await async_chat_json(
        COMPLIANCE_SYSTEM_PROMPT.format(jurisdiction=jurisdiction),
        user_prompt,
        ComplianceEvaluationResult
    )
    if not result:
        return []

    max_pages = max(1, int(extracted_data.get("page_count", 1)))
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

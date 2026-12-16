import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

from app.config import RULES_DIR, SOURCE_RULES_DIR
from app.engines.chunking_engine import chunk_regulatory_pdf
from app.engines.llm_client import chat_json, is_ai_available

LEARNED_RULES_PATH = RULES_DIR / "learned_rules.json"


class LearnedRuleItem(BaseModel):
    title: str = Field(description="Concise rule title")
    authority: str = Field(description="FDA, CDSCO, or GENERAL")
    document_types: List[str] = Field(default_factory=lambda: ["ALL"], description="COA, HPLC_REPORT, TLC_REPORT, STABILITY, BATCH_ANALYSIS, ALL")
    check_category: str = Field(description="COMPLETENESS, CALCULATION, QUANTITATIVE_LIMIT, CROSS_DOC, or DATA_INTEGRITY")
    clause_citation: str = Field(description="Exact source file, section, and page")
    requirement: str = Field(description="Clear actionable rule or formula that must be checked")
    target_parameters: List[str] = Field(default_factory=list, description="Canonical parameter keys involved")
    severity: str = Field(default="MAJOR", description="CRITICAL or MAJOR")


class LearnedRuleBatch(BaseModel):
    rules: List[LearnedRuleItem] = Field(default_factory=list)


LEARNER_SYSTEM_PROMPT = """You are a pharmaceutical regulatory knowledge engineer.
Extract concrete, verifiable compliance, calculation, quantitative limit, or cross-document rules from the provided regulatory PDF excerpt.
Only extract rules that can be checked against an uploaded laboratory report (CoA, HPLC, TLC, Batch Analysis, Stability, or CTD Dossier).
Include exact formulas, numerical limits (e.g. N >= 2000, T <= 2.0, %RSD <= 2.0%, AV <= 15.0, Rf = Ds/Df), or mandatory fields/signatures when stated.
Return strictly valid JSON."""


from app.engines.knowledge_base import _infer_authority as _infer_auth


def learn_rules_from_pdfs(max_chunks_per_small_pdf: int = 8) -> Dict[str, Any]:
    """
    Reads the regulatory & training PDFs in Rules/ using the local/cloud LLM
    and distills them into structured, verifiable rules in learned_rules.json.
    """
    if not SOURCE_RULES_DIR.exists():
        return {"status": "error", "message": "Rules directory not found."}

    ai_status = is_ai_available(timeout=2.0)
    if not ai_status.get("available"):
        return {"status": "error", "message": "AI engine not reachable."}

    all_learned: List[Dict[str, Any]] = []
    processed_files: List[str] = []

    # Scan all CDSCO, Drugs Act/Rules, NDCTR, Cosmetics, IP, and analytical training PDFs recursively
    priority_pdfs = sorted(SOURCE_RULES_DIR.rglob("*.pdf"), key=lambda p: p.stat().st_size)

    for pdf_path in priority_pdfs:
        fname = pdf_path.name
        auth = _infer_auth(fname)
        if auth == "FDA":
            continue
        try:
            chunks = chunk_regulatory_pdf(str(pdf_path), max_chunk_words=320)
        except Exception:
            continue

        # Filter to high-signal chunks (containing must/shall/limit/formula/assay/signature/batch/chromatog)
        signal_kw = ("must", "shall", "required", "limit", "not more than", "not less than", "assay", "formula", "rf", "tailing", "plates", "signature", "batch", "stability", "cfr", "schedule m")
        scored = [c for c in chunks if any(k in c.get("content_text", "").lower() for k in signal_kw)]
        selected = (scored if scored else chunks)[:max_chunks_per_small_pdf]

        # Batch 2 chunks per LLM call to keep within 3072-4096 ctx
        for i in range(0, len(selected), 2):
            batch = selected[i:i + 2]
            excerpt = "\n\n".join([
                f"[SOURCE: {fname} | AUTHORITY: {auth} | PAGE: {c.get('page_number', 1)} | SECTION: {c.get('section_header', 'General')}]\n{c.get('content_text', '')[:1100]}"
                for c in batch
            ])
            res = chat_json(LEARNER_SYSTEM_PROMPT, excerpt, LearnedRuleBatch)
            if res and res.rules:
                for r in res.rules:
                    item = r.model_dump()
                    if item["authority"] not in ("FDA", "CDSCO", "GENERAL"):
                        item["authority"] = auth
                    all_learned.append(item)

        processed_files.append(fname)

    # Deduplicate by (authority, requirement[:80])
    deduped: List[Dict[str, Any]] = []
    seen = set()
    for r in all_learned:
        sig = (r["authority"], r["requirement"][:80].lower())
        if sig not in seen:
            seen.add(sig)
            deduped.append(r)

    LEARNED_RULES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LEARNED_RULES_PATH, "w", encoding="utf-8") as f:
        json.dump(deduped, f, indent=2)

    return {
        "status": "success",
        "files_processed": processed_files,
        "learned_rule_count": len(deduped),
        "output_path": str(LEARNED_RULES_PATH)
    }


def _enrich_rule_metadata(r: Dict[str, Any]) -> Dict[str, Any]:
    """Attach deterministic rule_id, verification_status, applicability, and approval_status (Slide 6)."""
    item = dict(r)
    sig_src = f"{item.get('authority', 'CDSCO')}|{item.get('title', '')}|{item.get('requirement', '')[:120]}"
    if not item.get("rule_id"):
        item["rule_id"] = "RL-" + hashlib.sha1(sig_src.encode("utf-8", errors="ignore")).hexdigest()[:10].upper()

    combined = f"{item.get('evidence', '')} {item.get('requirement', '')} {item.get('clause_citation', '')}".lower()
    is_implied = any(k in combined for k in ["not explicitly stated", "implied in", "implied by", "inferred"])
    if not item.get("verification_status"):
        item["verification_status"] = "INFERRED_GUIDANCE" if is_implied else "VERIFIED"
    if not item.get("approval_status"):
        item["approval_status"] = "PENDING_REVIEW" if item["verification_status"] == "INFERRED_GUIDANCE" else "APPROVED"
    if not item.get("applicability"):
        item["applicability"] = {
            "document_type": item.get("target_document", "ALL"),
            "parameter": item.get("parameter") or "general_compliance",
            "jurisdiction": "CDSCO",
        }
    if not item.get("version"):
        item["version"] = "CDSCO-2026.1"
    return item


def get_learned_rules(jurisdiction: str = "CDSCO", include_unapproved: bool = False) -> List[Dict[str, Any]]:
    if not LEARNED_RULES_PATH.exists():
        return []
    try:
        with open(LEARNED_RULES_PATH, "r", encoding="utf-8") as f:
            raw_rules = json.load(f)
        enriched = [_enrich_rule_metadata(r) for r in raw_rules if r.get("authority", "").upper() in ("CDSCO", "GENERAL")]
        if include_unapproved:
            return enriched
        return [r for r in enriched if r.get("approval_status") == "APPROVED"]
    except Exception:
        return []


def review_learned_rule(rule_id: str, approval_status: str, reviewer: str = "qa_reviewer", note: str = "") -> Optional[Dict[str, Any]]:
    """Human-in-the-loop approval or rejection for inferred/extracted rules (Slide 6)."""
    if not LEARNED_RULES_PATH.exists():
        return None
    status_norm = approval_status.strip().upper()
    if status_norm not in ("APPROVED", "REJECTED", "PENDING_REVIEW"):
        status_norm = "PENDING_REVIEW"

    with open(LEARNED_RULES_PATH, "r", encoding="utf-8") as f:
        raw_rules = json.load(f)

    updated_item = None
    out_rules = []
    for r in raw_rules:
        item = _enrich_rule_metadata(r)
        if item["rule_id"] == rule_id:
            item["approval_status"] = status_norm
            if status_norm == "APPROVED":
                item["verification_status"] = "VERIFIED"
            item["reviewed_by"] = reviewer
            item["reviewed_at"] = datetime.utcnow().isoformat()
            if note:
                item["review_note"] = note
            updated_item = item
        out_rules.append(item)

    if updated_item is not None:
        with open(LEARNED_RULES_PATH, "w", encoding="utf-8") as f:
            json.dump(out_rules, f, indent=2)
    return updated_item

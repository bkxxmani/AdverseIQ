import asyncio
from typing import Dict, Any, List
from pydantic import BaseModel, Field

from app.config import AI_MODE
from app.engines.llm_client import async_chat_json, is_ai_available
from app.extractors.pdf_extractor import extract_pdf_data
from app.engines.normalizer import normalize_field


class SemanticDocumentClassification(BaseModel):
    detected_sections: List[str] = Field(
        default_factory=list,
        description="Document sections present, e.g. COA, HPLC_REPORT, TLC_REPORT, SYSTEM_SUITABILITY, BATCH_ANALYSIS, STABILITY, SPECIFICATION, METHOD_VALIDATION, ADMINISTRATIVE"
    )
    key_mappings: Dict[str, str] = Field(
        default_factory=dict,
        description="Map of raw_key -> canonical_key (e.g. batch_number, product_name, assay_percentage, dissolution_percentage, total_impurities, uniformity_av, water_content, standard_weight, sample_weight, testing_date, manufacturing_date, expiry_date, specification_reference, method_id, analyst_name, conclusion)"
    )
    has_qa_signature: bool = Field(default=False, description="True only if actual QA release authorization/signature is present")
    has_analyst_signature: bool = Field(default=False, description="True only if analyst/reviewer signatures are present")
    has_raw_chromatogram: bool = Field(default=False, description="True if full raw chromatogram integration data is present")
    is_placeholder_or_incomplete: bool = Field(default=False, description="True if document contains placeholder, synthetic, or missing evidence")
    overall_status_claims: List[str] = Field(default_factory=list, description="Any claimed release/disposition status strings")
    missing_evidence_notes: List[str] = Field(default_factory=list, description="Explicitly missing tests, validations, or records noted in the document")


CLASSIFY_SYSTEM_PROMPT = """You are a pharmaceutical analytical & regulatory document intelligence engine.
Given the extracted raw keys and page summaries from a multi-page laboratory/regulatory PDF:
1. Classify `detected_sections` (COA, HPLC_REPORT, TLC_REPORT, SYSTEM_SUITABILITY, BATCH_ANALYSIS, STABILITY, SPECIFICATION, METHOD_VALIDATION, ADMINISTRATIVE).
2. Map any unmapped or ambiguous `raw_key` strings in `key_mappings` to canonical keys:
   batch_number, product_name, assay_percentage, dissolution_percentage, total_impurities, uniformity_av, water_content, standard_weight, sample_weight, standard_area, sample_area, testing_date, manufacturing_date, expiry_date, specification_reference, method_id, analyst_name, conclusion.
3. Evaluate `has_qa_signature`, `has_analyst_signature`, `has_raw_chromatogram`, `is_placeholder_or_incomplete`, `overall_status_claims`, and `missing_evidence_notes`.
Return strictly valid JSON matching the schema."""


async def extract_pdf_with_ai_async(file_path: str) -> Dict[str, Any]:
    """
    Fast Hybrid AI Extraction for 4GB VRAM & Cloud:
    1. Deterministic layout/table parser extracts all raw key-value pairs, peak tables, and TLC rows in <0.2s.
    2. Local/Cloud LLM semantically classifies document sections, normalizes ambiguous keys,
       and extracts evidence/integrity flags in a single compact call (~5-10s on RTX 2050).
    """
    baseline = await asyncio.to_thread(extract_pdf_data, file_path)

    if AI_MODE == "deterministic":
        baseline["extraction_engine"] = "deterministic"
        return baseline

    status = await asyncio.to_thread(is_ai_available, 1.5)
    if not status.get("available"):
        baseline["extraction_engine"] = "deterministic_fallback"
        baseline["ai_status"] = status
        return baseline

    raw_params = baseline.get("parameters", [])
    raw_pages = baseline.get("raw_pages", [])

    # Build compact digest of the document (fits comfortably inside 3072-4096 ctx)
    unique_raw_keys = []
    seen_k = set()
    for p in raw_params:
        rk = p.get("raw_key", "").strip()
        if rk and rk not in seen_k:
            seen_k.add(rk)
            unique_raw_keys.append(rk)

    page_snippets = []
    for pg in raw_pages[:15]:
        pnum = pg.get("page", 1)
        txt = " ".join((pg.get("text") or "").split())[:450]
        page_snippets.append(f"[P.{pnum}] {txt}")

    user_prompt = (
        f"UNIQUE RAW KEYS ({len(unique_raw_keys)}): {', '.join(unique_raw_keys[:80])}\n\n"
        f"PAGE SUMMARIES:\n" + "\n".join(page_snippets)
    )

    ai_meta = await async_chat_json(CLASSIFY_SYSTEM_PROMPT, user_prompt, SemanticDocumentClassification)
    if ai_meta is None:
        baseline["extraction_engine"] = "deterministic_fallback"
        return baseline

    # Apply AI semantic key mappings on top of deterministic normalizer
    ai_key_map = {k.lower().strip(): v for k, v in ai_meta.key_mappings.items()}
    enriched_params = []
    for p in raw_params:
        norm = normalize_field(p["raw_key"], p["raw_value"])
        rk_lower = p["raw_key"].lower().strip()
        if rk_lower in ai_key_map and ai_key_map[rk_lower]:
            norm["canonical_key"] = ai_key_map[rk_lower]
        enriched_params.append({
            **p,
            "canonical_key": norm["canonical_key"],
            "normalized_numeric_value": norm["normalized_numeric_value"],
            "unit": norm["unit"]
        })

    return {
        "page_count": baseline.get("page_count", len(raw_pages)),
        "parameters": enriched_params,
        "peaks": baseline.get("peaks", []),
        "tlc_records": baseline.get("tlc_records", []),
        "raw_pages": raw_pages,
        "detected_sections": ai_meta.detected_sections or ["COA"],
        "evidence_summary": {
            "has_qa_signature": ai_meta.has_qa_signature,
            "has_analyst_signature": ai_meta.has_analyst_signature,
            "has_raw_chromatogram": ai_meta.has_raw_chromatogram,
            "is_placeholder_or_incomplete": ai_meta.is_placeholder_or_incomplete,
            "overall_status_claims": ai_meta.overall_status_claims,
            "missing_evidence_notes": ai_meta.missing_evidence_notes
        },
        "extraction_engine": "ai_local_or_cloud"
    }

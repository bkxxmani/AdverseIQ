import re
from typing import Dict, Any, Optional

CANONICAL_FIELD_MAPPING = {
    # Product
    r"product\s*(?:name)?": "product_name",
    r"item\s*(?:name|desc)?": "product_name",
    r"material": "product_name",
    
    # Batch / Lot
    r"\bbatch\s*size\b": "batch_size",
    r"\bbatch\s*(?:no|num|number|id|code)\b": "batch_number",
    r"\bbatch\s*#\b": "batch_number",
    r"\blot\s*(?:no|num|number|id|code)?\b": "batch_number",
    r"\blot\s*#\b": "batch_number",
    r"\bb\.?\s*no\.?\b": "batch_number",
    r"^batch$": "batch_number",
    
    # Dates
    r"\btest(?:ing)?\s*date\b": "testing_date",
    r"\banalysis\s*date\b": "testing_date",
    r"\bmfg\.?\s*date\b": "manufacturing_date",
    r"\bmanufacturing\s*date\b": "manufacturing_date",
    r"\bexp(?:iry)?\s*date\b": "expiry_date",
    
    # Assay / Content
    r"\bassay(?:\s*hplc)?\b": "assay_percentage",
    r"\bcontent\s*(?:percentage|%)?\b": "assay_percentage",
    r"\bpurity\s*(?:percentage|%)?\b": "assay_percentage",
    r"\bcalculated\s*assay\b": "assay_percentage",

    # Analytical Weights, Areas & Dilutions (Checked BEFORE generic sample)
    r"\bsample\s*weight\b": "sample_weight",
    r"\bsample\s*dilution\b": "sample_dilution",
    r"\b(?:mean\s*)?sample\s*area\b": "sample_area",
    r"\bsample\s*(?:nominal\s*)?concentration\b": "sample_concentration",
    r"\bstd\s*weight\b": "standard_weight",
    r"\bstandard\s*weight\b": "standard_weight",
    r"\bstd\s*dilution\b": "standard_dilution",
    r"\bstandard\s*dilution\b": "standard_dilution",
    r"\b(?:mean\s*)?std\s*area\b": "standard_area",
    r"\b(?:mean\s*)?standard\s*area\b": "standard_area",
    r"\bstandard\s*concentration\b": "standard_concentration",
    r"\bdilution\s*factor\b": "dilution_factor",
    r"\bstd\s*purity\b": "standard_purity",
    r"\bstandard\s*potency\b": "standard_purity",

    # Quality, Stability, TLC & CDSCO Schedule M Parameters
    r"\buniformity(?:\s*av)?\b": "uniformity_av",
    r"\bdissolution(?:\s*result)?\b": "dissolution_percentage",
    r"\btotal\s*impurities\b": "total_impurities",
    r"\brelated\s*substances\b": "related_substances",
    r"\btailing\s*factor\b": "tailing_factor",
    r"\btheoretical\s*plates\b": "theoretical_plates",
    r"\bresolution(?:\s*rs)?\b": "resolution",
    r"\b(?:rrt|relative\s*retention\s*time)\b": "relative_retention_time",
    r"\brf(?:\s*value)?\b": "calculated_rf",
    r"\b(?:loss\s*on\s*drying|lod)\b": "loss_on_drying",
    r"\b(?:moisture|water\s*content|karl\s*fischer)\b": "water_content",
    r"\b(?:actual\s*)?yield(?:\s*%|percentage)?\b": "yield_percentage",
    r"\bstorage\s*condition\b": "storage_condition",
    r"\b(?:mfg\.?\s*lic(?:ense)?|licence\s*no)\b": "manufacturing_license",
    r"\bstandard\s*injections\b": "standard_injection_count",

    # Sample Identification
    r"\bsample\s*(?:id|no|code|identification)\b": "sample_id",
    r"^sample$": "sample_id",
    
    # References & Personnel
    r"method\s*(?:no|id|ref|reference)?": "method_id",
    r"spec(?:ification)?\s*(?:no|ref|reference)?": "specification_reference",
    r"analyst\s*(?:name)?": "analyst_name",
    r"reviewed\s*by": "reviewer_name",
    r"conclusion": "conclusion",
    r"disposition": "conclusion",
    r"overall\s*status": "conclusion"
}

def normalize_field(raw_key: str, raw_val: str) -> Dict[str, Any]:
    cleaned_key = re.sub(r"[^\w\s]", "", raw_key).strip().lower()
    canonical_key = cleaned_key.replace(" ", "_")

    for pattern, canon in CANONICAL_FIELD_MAPPING.items():
        if re.search(pattern, cleaned_key):
            canonical_key = canon
            break

    # Parse numeric value and unit
    numeric_val = None
    unit = None
    
    # e.g., "98.5 %", "500 mg", "0.55"
    num_match = re.search(r"([-+]?\d*\.?\d+)\s*([a-zA-Z%µ/]+)?", raw_val)
    if num_match:
        try:
            numeric_val = float(num_match.group(1))
            unit = num_match.group(2) if num_match.group(2) else None
        except ValueError:
            pass

    return {
        "canonical_key": canonical_key,
        "raw_key": raw_key,
        "raw_value": raw_val,
        "normalized_numeric_value": numeric_val,
        "unit": unit
    }

import re
from typing import List, Dict, Any, Optional
from pypdf import PdfReader

HEADER_PATTERNS = [
    r"^(?:CHAPTER|SECTION|ITEM|ARTICLE|SCHEDULE|PART)\s+[A-Za-z0-9\.\-\_]+.*",
    r"^(?:21\s*CFR\s*§?\s*\d+\.\d+.*)",
    r"^(?:MONOGRAPH\s*:\s*.+)",
    r"^(?:[A-Z\s]{4,40}:?$)"
]

def safe_float(val_str: Any) -> Optional[float]:
    """Safely parses string to float, ignoring trailing punctuation or returning None."""
    if val_str is None:
        return None
    cleaned = re.sub(r"[^\d.]", "", str(val_str)).strip(".")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except (ValueError, TypeError):
        return None

def chunk_regulatory_pdf(file_path: str, max_chunk_words: int = 350) -> List[Dict[str, Any]]:
    """
    Layout-aware, section-headed chunking for regulatory PDFs.
    Extracts structured chunks with page numbers, section headers, and candidate rules.
    """
    reader = PdfReader(file_path)
    chunks = []
    chunk_index = 1

    current_header = "General Guidance"

    for page_idx, page in enumerate(reader.pages):
        page_num = page_idx + 1
        try:
            page_text = page.extract_text() or ""
        except Exception:
            page_text = ""

        lines = page_text.splitlines()
        current_para = []

        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue

            # Check if this line is a Section / Chapter / Article Header
            is_header = False
            for pat in HEADER_PATTERNS:
                if re.match(pat, line_str, re.IGNORECASE):
                    is_header = True
                    break

            if is_header and len(line_str) < 120:
                if current_para:
                    chunk_text = " ".join(current_para).strip()
                    if len(chunk_text.split()) >= 20:
                        candidate = detect_rule_in_text(chunk_text)
                        chunks.append({
                            "chunk_index": chunk_index,
                            "page_number": page_num,
                            "section_header": current_header,
                            "content_text": chunk_text,
                            "chunk_type": candidate.get("chunk_type", "GENERAL"),
                            "detected_rule_candidate": candidate
                        })
                        chunk_index += 1
                        current_para = []
                current_header = line_str

            current_para.append(line_str)

            if len(" ".join(current_para).split()) >= max_chunk_words:
                chunk_text = " ".join(current_para).strip()
                candidate = detect_rule_in_text(chunk_text)
                chunks.append({
                    "chunk_index": chunk_index,
                    "page_number": page_num,
                    "section_header": current_header,
                    "content_text": chunk_text,
                    "chunk_type": candidate.get("chunk_type", "GENERAL"),
                    "detected_rule_candidate": candidate
                })
                chunk_index += 1
                current_para = []

        if current_para:
            chunk_text = " ".join(current_para).strip()
            if len(chunk_text.split()) >= 15:
                candidate = detect_rule_in_text(chunk_text)
                chunks.append({
                    "chunk_index": chunk_index,
                    "page_number": page_num,
                    "section_header": current_header,
                    "content_text": chunk_text,
                    "chunk_type": candidate.get("chunk_type", "GENERAL"),
                    "detected_rule_candidate": candidate
                })
                chunk_index += 1

    return chunks

def detect_rule_in_text(text: str) -> Dict[str, Any]:
    """
    Scans chunk text for regulatory limits, tolerances, and mandatory requirements safely.
    """
    try:
        lower = text.lower()

        # 1. Theoretical Plates Check
        plates_match = re.search(r"(?:theoretical\s+plates|column\s+efficiency|plate\s+count)\s*(?:is|should\s+be|shall\s+be)?\s*(?:not\s+less\s+than|>=?|at\s+least)?\s*(\d{3,6})\b", lower)
        if plates_match:
            val = safe_float(plates_match.group(1))
            if val is not None and val >= 500:
                return {
                    "chunk_type": "SYSTEM_SUITABILITY",
                    "rule_type": "BOUNDARY",
                    "parameter_target": "theoretical_plates",
                    "operator": ">=",
                    "threshold_value": val,
                    "target_document": "HPLC_REPORT",
                    "severity": "MAJOR",
                    "summary": f"Theoretical plates must be >= {val}"
                }

        # 2. Tailing Factor Check
        tailing_match = re.search(r"(?:tailing\s+factor|peak\s+symmetry|asymmetry\s+factor)\s*(?:is|should\s+be|shall\s+be)?\s*(?:not\s+more\s+than|<=?|maximum)?\s*(\d+(?:\.\d+)?)\b", lower)
        if tailing_match:
            val = safe_float(tailing_match.group(1))
            if val is not None and val > 0:
                return {
                    "chunk_type": "SYSTEM_SUITABILITY",
                    "rule_type": "BOUNDARY",
                    "parameter_target": "tailing_factor",
                    "operator": "<=",
                    "threshold_value": val,
                    "target_document": "HPLC_REPORT",
                    "severity": "MAJOR",
                    "summary": f"Peak tailing factor must be <= {val}"
                }

        # 3. Peak Resolution Check (Strict: avoids Indian Rupee 'Rs.' fee mentions)
        if "resolution" in lower or "peak separation" in lower:
            res_match = re.search(r"(?:resolution|peak\s+separation)\s*(?:between|is|shall\s+be)?\s*(?:not\s+less\s+than|>=?|at\s+least)?\s*(\d+(?:\.\d+)?)\b", lower)
            if res_match:
                val = safe_float(res_match.group(1))
                if val is not None and val > 0:
                    return {
                        "chunk_type": "SYSTEM_SUITABILITY",
                        "rule_type": "BOUNDARY",
                        "parameter_target": "resolution",
                        "operator": ">=",
                        "threshold_value": val,
                        "target_document": "HPLC_REPORT",
                        "severity": "MINOR",
                        "summary": f"Peak resolution must be >= {val}"
                    }

        # 4. Assay & Content Range Check
        assay_range_match = re.search(r"(?:assay|content|contains?|containing)\s*(?:of|is|shall\s+be)?\s*(?:not\s+less\s+than\s*(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)?\s*and\s*not\s+more\s+than\s*(\d+(?:\.\d+)?)|between\s*(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)?\s*and\s*(\d+(?:\.\d+)?))\b", lower)
        if assay_range_match:
            g = assay_range_match.groups()
            min_v = safe_float(g[0] or g[2])
            max_v = safe_float(g[1] or g[3])
            if min_v is not None and max_v is not None and min_v < max_v:
                return {
                    "chunk_type": "MONOGRAPH",
                    "rule_type": "BOUNDARY",
                    "parameter_target": "assay_percentage",
                    "operator": "RANGE",
                    "min_value": min_v,
                    "max_value": max_v,
                    "target_document": "COA",
                    "severity": "CRITICAL",
                    "summary": f"Assay must be within specification [{min_v}% - {max_v}%]"
                }

        # 5. Dissolution Testing Check
        diss_match = re.search(r"(?:dissolution|dissolved)\s*(?:is|should\s+be|shall\s+be)?\s*(?:not\s+less\s+than|>=?|at\s+least)?\s*(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)\b", lower)
        if diss_match:
            val = safe_float(diss_match.group(1))
            if val is not None and 10.0 <= val <= 100.0:
                return {
                    "chunk_type": "MONOGRAPH",
                    "rule_type": "BOUNDARY",
                    "parameter_target": "dissolution_percentage",
                    "operator": ">=",
                    "threshold_value": val,
                    "target_document": "COA",
                    "severity": "CRITICAL",
                    "summary": f"Dissolution must be >= {val}%"
                }

        # 6. Related Substances / Impurities Check
        imp_match = re.search(r"(?:related\s+substances?|total\s+impurities|any\s+individual\s+impurity|known\s+impurity|unknown\s+impurity|degradation\s+products?)\s*(?:is|shall\s+be)?\s*(?:not\s+more\s+than|<=?|maximum|not\s+exceeding)?\s*(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)\b", lower)
        if imp_match:
            val = safe_float(imp_match.group(1))
            if val is not None and 0.01 <= val <= 10.0:
                return {
                    "chunk_type": "MONOGRAPH",
                    "rule_type": "BOUNDARY",
                    "parameter_target": "related_substances",
                    "operator": "<=",
                    "threshold_value": val,
                    "target_document": "COA",
                    "severity": "MAJOR",
                    "summary": f"Related substances / impurities must be <= {val}%"
                }

        # 7. pH Specification Check
        ph_range_match = re.search(r"\bph\b\s*(?:is|value|between|shall\s+be)?\s*(\d+(?:\.\d+)?)\s*(?:to|-|and)\s*(\d+(?:\.\d+)?)\b", lower)
        if ph_range_match:
            min_ph = safe_float(ph_range_match.group(1))
            max_ph = safe_float(ph_range_match.group(2))
            if min_ph is not None and max_ph is not None and min_ph < max_ph and max_ph <= 14.0:
                return {
                    "chunk_type": "MONOGRAPH",
                    "rule_type": "BOUNDARY",
                    "parameter_target": "ph_value",
                    "operator": "RANGE",
                    "min_value": min_ph,
                    "max_value": max_ph,
                    "target_document": "COA",
                    "severity": "MAJOR",
                    "summary": f"pH must be within [{min_ph} - {max_ph}]"
                }

        # 8. Loss on Drying / Moisture / Water Content Check
        lod_match = re.search(r"(?:loss\s+on\s+drying|water\s+content|moisture)\s*(?:is|shall\s+be)?\s*(?:not\s+more\s+than|<=?|maximum|not\s+exceeding)?\s*(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)\b", lower)
        if lod_match:
            val = safe_float(lod_match.group(1))
            if val is not None and val <= 25.0:
                return {
                    "chunk_type": "MONOGRAPH",
                    "rule_type": "BOUNDARY",
                    "parameter_target": "loss_on_drying",
                    "operator": "<=",
                    "threshold_value": val,
                    "target_document": "COA",
                    "severity": "MAJOR",
                    "summary": f"Loss on drying / water content must be <= {val}%"
                }

        # 9. TLC Rf Value Check
        if "rf" in lower or "retardation factor" in lower:
            tlc_match = re.search(r"(?:rf|retardation\s+factor|retention\s+factor)\s*(?:value)?\s*(?:is|between|about)?\s*(\d+(?:\.\d+)?)\s*(?:to|-|and)\s*(\d+(?:\.\d+)?)\b", lower)
            if tlc_match:
                min_rf = safe_float(tlc_match.group(1))
                max_rf = safe_float(tlc_match.group(2))
                if min_rf is not None and max_rf is not None and min_rf < max_rf and max_rf <= 1.0:
                    return {
                        "chunk_type": "MONOGRAPH",
                        "rule_type": "BOUNDARY",
                        "parameter_target": "calculated_rf",
                        "operator": "RANGE",
                        "min_value": min_rf,
                        "max_value": max_rf,
                        "target_document": "TLC_REPORT",
                        "severity": "MAJOR",
                        "summary": f"TLC Rf must be within [{min_rf} - {max_rf}]"
                    }

        # 10. Completeness / Mandatory Laboratory Records & Label Declarations
        completeness_triggers = [
            "records shall include", "shall include", "must record", "certificate of analysis must state",
            "laboratory records shall", "shall be declared on the label", "label shall state",
            "declared on the label", "label shall indicate", "entered on the label"
        ]
        if any(k in lower for k in completeness_triggers):
            fields = []
            if "weight" in lower:
                fields.extend(["sample_weight", "standard_weight"])
            if "batch" in lower or "lot" in lower:
                fields.append("batch_number")
            if "analyst" in lower or "signature" in lower:
                fields.append("analyst_name")
            if "date" in lower or "expiry" in lower:
                fields.append("testing_date")
            if "method" in lower or "sop" in lower:
                fields.append("method_id")
            if "label" in lower or "declared" in lower:
                fields.append("product_name")

            if fields:
                return {
                    "chunk_type": "PROCEDURE",
                    "rule_type": "COMPLETENESS",
                    "mandatory_fields": list(set(fields)),
                    "target_document": "ALL",
                    "severity": "CRITICAL",
                    "summary": f"Mandatory fields required: {', '.join(set(fields))}"
                }

    except Exception:
        pass

    return {
        "chunk_type": "GENERAL",
        "rule_type": None,
        "summary": "General contextual / procedural clause"
    }

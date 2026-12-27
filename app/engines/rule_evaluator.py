from typing import Any, Dict, List, Optional


def eval_json_logic(rule: Any, data: Dict[str, Any]) -> Any:
    """
    Lightweight, zero-dependency deterministic JSON Logic evaluator.
    Supports standard operators: and, or, !, ==, !=, <, <=, >, >=, in, var, missing.
    """
    if not isinstance(rule, dict):
        return rule

    if not rule:
        return True

    op, vals = next(iter(rule.items()))
    if not isinstance(vals, list):
        vals = [vals]

    if op == "var":
        key = vals[0]
        default = vals[1] if len(vals) > 1 else None
        cur: Any = data
        for part in str(key).split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return default
        return cur

    if op == "missing":
        return [k for k in vals if data.get(k) in (None, "", [])]

    if op == "and":
        res = True
        for v in vals:
            res = eval_json_logic(v, data)
            if not res:
                return False
        return bool(res)

    if op == "or":
        for v in vals:
            res = eval_json_logic(v, data)
            if res:
                return True
        return False

    if op == "!":
        return not bool(eval_json_logic(vals[0], data))

    evaluated = [eval_json_logic(v, data) for v in vals]

    if op == "==":
        return evaluated[0] == evaluated[1]
    if op == "!=":
        return evaluated[0] != evaluated[1]
    if op == "in":
        return evaluated[0] in evaluated[1] if evaluated[1] is not None else False

    try:
        a = float(evaluated[0])
        b = float(evaluated[1])
        if op == "<":
            return a < b
        if op == "<=":
            if len(evaluated) == 3:
                c = float(evaluated[2])
                return a <= b <= c
            return a <= b
        if op == ">":
            return a > b
        if op == ">=":
            return a >= b
    except (TypeError, ValueError):
        return False

    return False


def _describe_bbox_location(page_num: int, bbox: Optional[List[float]], block_id: Optional[str] = None, is_fallback: bool = False) -> str:
    if is_fallback:
        if block_id:
            return f"Page {page_num} • Block {block_id} (Document-level check)"
        return f"Page {page_num} • Document Header (Missing / General field)"
    if block_id and not bbox:
        return f"Page {page_num} • Word Block {block_id}"
    if not bbox or len(bbox) < 4:
        return f"Page {page_num}"

    x0, y0, x1, y1 = [float(v) for v in bbox[:4]]
    if y0 < 0.22:
        v_zone = "Top Header"
    elif y0 < 0.45:
        v_zone = "Upper Section"
    elif y0 < 0.72:
        v_zone = "Middle Section"
    elif y0 < 0.88:
        v_zone = "Lower Section"
    else:
        v_zone = "Footer / Signature Area"

    width = x1 - x0
    cx = (x0 + x1) / 2.0
    if width > 0.55:
        h_zone = "Full-Width"
    elif cx < 0.36:
        h_zone = "Left"
    elif cx > 0.64:
        h_zone = "Right"
    else:
        h_zone = "Center"

    pct_down = max(0, min(99, int(round(y0 * 100))))
    loc = f"Page {page_num} • {v_zone} ({h_zone}, {pct_down}% down)"
    if block_id:
        loc += f" • Block {block_id}"
    return loc


def _find_line_in_raw_pages(
    needles: List[str],
    raw_pages: List[Dict[str, Any]],
    preferred_page: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    clean_needles = [n.strip().lower() for n in needles if n and len(str(n).strip()) >= 3]
    if not clean_needles or not raw_pages:
        return None

    ordered_pages = list(raw_pages)
    if preferred_page is not None:
        ordered_pages.sort(key=lambda pg: 0 if pg.get("page") == preferred_page else 1)

    for pg in ordered_pages:
        pnum = int(pg.get("page") or 1)
        for ln in pg.get("lines") or []:
            txt = (ln.get("text") or "").strip()
            txt_l = txt.lower()
            if not txt_l:
                continue
            for nd in clean_needles:
                if nd in txt_l:
                    return {"page_number": pnum, "bbox": list(ln.get("bbox") or []), "text": txt}
    return None


def attach_visual_locations(
    findings: List[Dict[str, Any]],
    normalized_params: List[Dict[str, Any]],
    peaks: List[Dict[str, Any]] = None,
    tlc_records: List[Dict[str, Any]] = None,
    raw_pages: List[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Grounds every finding (deterministic or AI) to exact PDF page numbers, bounding boxes [x0,y0,x1,y1],
    DOCX block_ids, human-readable location_detail, and matched_text snippet.
    """
    peaks = peaks or []
    tlc_records = tlc_records or []
    raw_pages = raw_pages or []

    # Build specificity-ordered parameter lookup (longest key first)
    param_candidates: List[tuple] = []
    for p in normalized_params:
        for field in ("canonical_key", "raw_key", "raw_value"):
            val = str(p.get(field) or "").strip().lower()
            if len(val) >= 3:
                param_candidates.append((val, p))
                if "_" in val:
                    param_candidates.append((val.replace("_", " "), p))
    param_candidates.sort(key=lambda x: len(x[0]), reverse=True)

    enriched = []
    for f in findings:
        item = dict(f)
        desc_lower = f"{item.get('description', '')} {item.get('reason', '')} {item.get('value_a', '')}".lower()
        is_fallback = False

        # 1. Match normalized parameter
        matched_param: Optional[Dict[str, Any]] = None
        for needle, p in param_candidates:
            if needle in desc_lower:
                matched_param = p
                break

        if matched_param:
            item["doc_a_page"] = int(matched_param.get("page_number") or item.get("doc_a_page") or 1)
            if not item.get("bbox") and matched_param.get("bbox"):
                item["bbox"] = list(matched_param["bbox"])
            if matched_param.get("block_id") and not item.get("block_id"):
                item["block_id"] = matched_param["block_id"]
            if not item.get("matched_text"):
                rk = str(matched_param.get("raw_key") or "").strip()
                rv = str(matched_param.get("raw_value") or "").strip()
                item["matched_text"] = f"{rk}: {rv}".strip(": ")[:140]

        # 2. Match chromatographic peak or TLC record if still missing bbox/matched_text
        if not item.get("bbox") and peaks and any(k in desc_lower for k in ("peak", "hplc", "tailing", "plates", "resolution", "retention", "rt")):
            best_pk = peaks[0]
            for pk in peaks:
                pname = str(pk.get("peak_name") or "").lower()
                if pname and pname in desc_lower:
                    best_pk = pk
                    break
            pk_page = int(best_pk.get("page_number") or item.get("doc_a_page") or 1)
            item["doc_a_page"] = pk_page
            line_hit = _find_line_in_raw_pages(
                [str(best_pk.get("peak_name") or ""), str(best_pk.get("retention_time") or ""), str(best_pk.get("tailing_factor") or "")],
                raw_pages,
                preferred_page=pk_page,
            )
            if line_hit and line_hit.get("bbox"):
                item["bbox"] = line_hit["bbox"]
                item["matched_text"] = line_hit["text"][:140]

        if not item.get("bbox") and tlc_records and any(k in desc_lower for k in ("tlc", "rf", "solvent", "spot")):
            best_tlc = tlc_records[0]
            tlc_page = int(best_tlc.get("page_number") or item.get("doc_a_page") or 1)
            item["doc_a_page"] = tlc_page
            line_hit = _find_line_in_raw_pages(
                [str(best_tlc.get("spot_name") or ""), str(best_tlc.get("reported_rf") or ""), "rf"],
                raw_pages,
                preferred_page=tlc_page,
            )
            if line_hit and line_hit.get("bbox"):
                item["bbox"] = line_hit["bbox"]
                item["matched_text"] = line_hit["text"][:140]

        # 3. Search raw_pages lines for value_a / key terms if still no bbox
        if not item.get("bbox") and raw_pages:
            raw_needles = [str(item.get("value_a") or ""), str(item.get("sub_index") or "")]
            line_hit = _find_line_in_raw_pages(raw_needles, raw_pages, preferred_page=item.get("doc_a_page"))
            if line_hit and line_hit.get("bbox"):
                item["doc_a_page"] = line_hit["page_number"]
                item["bbox"] = line_hit["bbox"]
                item["matched_text"] = line_hit["text"][:140]

        if not item.get("bbox"):
            is_fallback = True
            item["bbox"] = [0.05, 0.04, 0.95, 0.11]

        page_num = int(item.get("doc_a_page") or 1)
        item["doc_a_page"] = page_num
        if not item.get("location_detail"):
            item["location_detail"] = _describe_bbox_location(
                page_num,
                item.get("bbox"),
                block_id=item.get("block_id"),
                is_fallback=is_fallback,
            )

        if not item.get("rectification"):
            item["rectification"] = item.get("evidence_needed") or _default_rectification(item)

        if not item.get("source_type"):
            rid = str(item.get("rule_id", ""))
            item["source_type"] = "AI_OBSERVATION" if rid.startswith("AI_") else "DETERMINISTIC_RULE"

        enriched.append(item)
    return enriched


def _default_rectification(finding: Dict[str, Any]) -> str:
    cat = str(finding.get("category", "")).upper()
    desc = str(finding.get("description", "")).lower()
    val_a = str(finding.get("value_a", "")).strip()
    title = str(finding.get("title", "")).strip()

    if "missing" in cat.lower() or "missing" in desc or val_a.lower().startswith("missing:"):
        fields = val_a.replace("Missing:", "").strip() or title.replace("Missing", "").strip() or "required information"
        return f"Add the missing {fields} to your document, save the updated file, and upload it again."
    if "out of specification" in desc or "monograph" in cat.lower() or "boundary" in cat.lower():
        return "This test result is outside the allowed limit. Double-check the lab calculation and sample data, and hold the batch for QA review."
    if "calculation" in cat.lower() or "assay" in desc or "rf" in desc:
        return "The reported number does not match the recalculated formula. Re-check the input weights/areas or distances and correct the report."
    if "suitability" in cat.lower() or "tailing" in desc or "plates" in desc:
        return "The instrument check failed quality limits. Re-run the standard injections on a properly equilibrated column and attach the new report."
    return "Check the highlighted item in your document, correct the value or attach the missing page, and re-upload."

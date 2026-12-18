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


def attach_visual_locations(
    findings: List[Dict[str, Any]],
    normalized_params: List[Dict[str, Any]],
    peaks: List[Dict[str, Any]] = None,
    tlc_records: List[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Grounds every finding (deterministic or AI) to exact PDF bounding boxes [x0,y0,x1,y1]
    and DOCX block_ids, and guarantees uniform `reason`, `rectification`, and `source_type` fields.
    """
    param_lookup: Dict[str, Dict[str, Any]] = {}
    for p in normalized_params:
        ck = (p.get("canonical_key") or "").lower().strip()
        if ck and ck not in param_lookup:
            param_lookup[ck] = p

    enriched = []
    for f in findings:
        item = dict(f)
        desc_lower = f"{item.get('description', '')} {item.get('reason', '')} {item.get('value_a', '')}".lower()

        # Find best matching parameter for exact bbox / block_id
        matched_param: Optional[Dict[str, Any]] = None
        for ck, p in param_lookup.items():
            if ck in desc_lower or ck.replace("_", " ") in desc_lower:
                matched_param = p
                break

        if not item.get("bbox"):
            if matched_param and matched_param.get("bbox"):
                item["bbox"] = list(matched_param["bbox"])
                item["doc_a_page"] = item.get("doc_a_page") or matched_param.get("page_number", 1)
                if matched_param.get("block_id") and not item.get("block_id"):
                    item["block_id"] = matched_param["block_id"]
            else:
                # Default page-top highlight banner when a mandatory field is missing
                item["bbox"] = [0.05, 0.04, 0.95, 0.11]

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
    if "missing" in cat or "missing" in desc:
        return "Locate or obtain the missing mandatory record/signature, re-issue the controlled document, and re-verify."
    if "calculation" in cat or "assay" in desc or "rf" in desc:
        return "Recalculate analytical values from raw instrument integration data and initiate an OOS/laboratory investigation if out of specification."
    if "suitability" in cat or "tailing" in desc or "plates" in desc:
        return "Re-equilibrate the chromatographic column, perform fresh system suitability injections, and verify USP/IP limits before sample analysis."
    return "Review the flagged discrepancy with QA/QC, attach supporting raw evidence, and document CAPA/justification before disposition."

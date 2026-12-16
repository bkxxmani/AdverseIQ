from typing import List, Dict, Any, Optional
import numpy as np


def analyze_stability_oot(
    time_points_months: List[float],
    values: List[float],
    spec_limit: float,
    limit_type: str = "NMT",
    historical_values: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """
    Deterministic linear regression & Out-of-Trend (OOT) forecasting for stability data (M06).
    Never invents shelf-life approval; reports slope, R^2, and projected limit crossing.
    """
    if len(time_points_months) < 2 or len(time_points_months) != len(values):
        return {"valid": False, "error": "At least 2 matching time points and values are required."}

    x = np.array(time_points_months, dtype=float)
    y = np.array(values, dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    y_pred = slope * x + intercept

    ss_res = float(np.sum((y - y_pred) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = round(1.0 - (ss_res / ss_tot), 4) if ss_tot > 0 else 1.0

    # Forecast up to 24 or 36 months
    max_t = max(24.0, float(np.max(x)) + 12.0)
    forecast_x = [float(np.max(x)), max_t]
    forecast_y = [round(float(slope * t + intercept), 4) for t in forecast_x]

    projected_breach_month = None
    if abs(slope) > 1e-6:
        t_cross = (spec_limit - intercept) / slope
        if t_cross > 0:
            projected_breach_month = round(float(t_cross), 1)

    oot_flag = False
    if limit_type.upper() == "NMT" and slope > 0.005 and (projected_breach_month is not None and projected_breach_month <= 36.0):
        oot_flag = True
    elif limit_type.upper() == "NLT" and slope < -0.005 and (projected_breach_month is not None and projected_breach_month <= 36.0):
        oot_flag = True

    # Separate OOS detection (observed point already breaches specification limit)
    if limit_type.upper() == "NMT":
        oos_flag = bool(np.any(y > spec_limit))
    else:
        oos_flag = bool(np.any(y < spec_limit))

    # Regression uncertainty (95% CI half-width based on residual std error)
    n_pts = len(x)
    if n_pts > 2:
        se = float(np.sqrt(ss_res / (n_pts - 2)))
        ci_95 = round(1.96 * se, 4)
    else:
        ci_95 = 0.0

    return {
        "valid": True,
        "slope_per_month": round(float(slope), 5),
        "intercept": round(float(intercept), 4),
        "r_squared": r2,
        "ci_95_half_width": ci_95,
        "spec_limit": spec_limit,
        "limit_type": limit_type.upper(),
        "oos_alert": oos_flag,
        "oot_alert": oot_flag,
        "projected_breach_month": projected_breach_month,
        "points": [{"month": float(m), "value": float(v)} for m, v in zip(x, y)],
        "historical_points": [{"month": float(m), "value": float(v)} for m, v in zip(x, historical_values)] if historical_values else [],
        "forecast": [{"month": m, "value": v, "upper_95": round(v + ci_95, 4), "lower_95": round(v - ci_95, 4)} for m, v in zip(forecast_x, forecast_y)],
        "interpretation": (
            f"OOS Alert: Observed value already breaches {limit_type.upper()} {spec_limit} (slope {slope:+.4f}/mo, R²={r2}, ±{ci_95}). Immediate OOS investigation required."
            if oos_flag
            else (
                f"OOT Warning: Rising/drifting slope ({slope:+.4f}/mo, R²={r2}, 95% band ±{ci_95}) projects crossing {limit_type.upper()} {spec_limit} around Month {projected_breach_month}."
                if oot_flag
                else f"Trend stable (slope {slope:+.4f}/mo, R²={r2}, 95% band ±{ci_95}) within {limit_type.upper()} {spec_limit}."
            )
        ),
    }


def compare_validation_protocol_report(
    protocol_clauses: List[Dict[str, Any]],
    report_clauses: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Clause-by-clause consistency checker between Approved Validation Protocol and Final Report (M07).
    """
    rep_map = {str(c.get("parameter", "")).strip().lower(): c for c in report_clauses}
    comparisons = []
    divergences = 0

    for pc in protocol_clauses:
        pname = str(pc.get("parameter", "")).strip()
        pkey = pname.lower()
        rc = rep_map.get(pkey)
        p_val = str(pc.get("criterion", "")).strip()
        r_val = str(rc.get("criterion", "Absent")) if rc else "Absent"
        matches = (p_val.lower() == r_val.lower())
        if not matches:
            divergences += 1
        comparisons.append({
            "parameter": pname,
            "protocol_value": p_val,
            "report_value": r_val,
            "status": "MATCH" if matches else "DIVERGENCE",
        })

    return {
        "total_clauses": len(comparisons),
        "divergences": divergences,
        "verdict": "CONSISTENT" if divergences == 0 else f"{divergences} OF {len(comparisons)} CLAUSES DIVERGE -> QA REVIEW",
        "comparisons": comparisons,
    }


def get_default_gmp_matrix() -> List[Dict[str, Any]]:
    """Starts empty — populated only from real user entries or extracted document gaps."""
    return []


def get_suite_overview_payload(db_stats: Dict[str, Any]) -> Dict[str, Any]:
    """
    Returns 100% real database-driven dashboard metrics (zero static/dummy data).
    """
    cases_count = db_stats.get("cases_count", 0)
    docs_count = db_stats.get("docs_count", 0)
    total_findings = db_stats.get("total_findings", 0)
    critical_findings = db_stats.get("critical_findings", 0)
    recent_docs = db_stats.get("recent_docs", [])
    recent_findings = db_stats.get("recent_findings", [])

    passed_docs = sum(1 for d in recent_docs if d.get("verdict") == "PASS")
    failed_docs = sum(1 for d in recent_docs if d.get("verdict") == "FAIL")

    return {
        "kpis": {
            "total_batches": cases_count,
            "documents_verified": docs_count,
            "compliant_records": passed_docs,
            "non_compliant_records": failed_docs,
            "critical_findings": critical_findings,
            "total_findings": total_findings,
        },
        "recent_verifications": recent_docs,
        "ai_insights": recent_findings,
    }


def parse_stability_dataset(contents: bytes, filename: str) -> Dict[str, Any]:
    """Parse CSV or XLSX stability timepoint datasets for M06."""
    import io
    import csv
    import re

    months: List[float] = []
    values: List[float] = []
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "csv"

    rows: List[List[Any]] = []
    if ext in ("xlsx", "xls"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(contents), data_only=True)
        ws = wb.active
        for r in ws.iter_rows(values_only=True):
            rows.append(list(r))
    else:
        text = contents.decode("utf-8", errors="ignore")
        rows = list(csv.reader(io.StringIO(text)))

    for row in rows:
        nums = []
        for cell in row:
            if cell is None:
                continue
            m = re.search(r"[-+]?\d*\.?\d+", str(cell))
            if m:
                nums.append(float(m.group(0)))
        if len(nums) >= 2:
            months.append(nums[0])
            values.append(nums[1])

    return {"months": months, "values": values, "row_count": len(months)}


def extract_validation_clauses_from_bytes(contents: bytes, filename: str) -> List[Dict[str, Any]]:
    """Extract parameter/criterion clauses from uploaded Protocol or Report (PDF, CSV, or JSON)."""
    import io
    import json
    import os
    import tempfile

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "pdf"
    if ext == "json":
        data = json.loads(contents.decode("utf-8", errors="ignore"))
        return data if isinstance(data, list) else []

    if ext == "csv":
        import csv
        text = contents.decode("utf-8", errors="ignore")
        clauses = []
        for row in csv.DictReader(io.StringIO(text)):
            p = row.get("parameter") or row.get("Parameter") or row.get("test") or ""
            c = row.get("criterion") or row.get("Criterion") or row.get("limit") or row.get("result") or ""
            if p:
                clauses.append({"parameter": p.strip(), "criterion": c.strip()})
        return clauses

    # PDF extraction via deterministic parser
    from app.extractors.pdf_extractor import extract_pdf_data
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp.write(contents)
        tmp_path = tmp.name
    try:
        ext_data = extract_pdf_data(tmp_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    clauses = []
    seen = set()
    for p in ext_data.get("parameters", []):
        rk = str(p.get("raw_key", "")).strip()
        rv = str(p.get("raw_value", "")).strip()
        if rk and rk.lower() not in seen:
            seen.add(rk.lower())
            clauses.append({"parameter": rk, "criterion": rv})
    return clauses

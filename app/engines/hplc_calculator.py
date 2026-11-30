from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, List

def calculate_hplc_assay(
    sample_area: float,
    std_area: float,
    std_weight: float,
    std_dilution: float,
    sample_weight: float,
    sample_dilution: float,
    std_purity: float = 99.8
) -> Dict[str, Any]:
    """
    Deterministic USP/Ph. Eur calculation of Assay Percentage:
    Assay (%) = (SampleArea / StdArea) * (StdWeight / StdDilution) * (SampleDilution / SampleWeight) * StdPurity
    """
    if std_area <= 0 or sample_weight <= 0 or std_dilution <= 0:
        return {
            "success": False,
            "error": "Division by zero or invalid input parameters in HPLC assay calculation."
        }

    # Use Decimal for audit-grade determinism
    d_sample_area = Decimal(str(sample_area))
    d_std_area = Decimal(str(std_area))
    d_std_weight = Decimal(str(std_weight))
    d_std_dil = Decimal(str(std_dilution))
    d_sample_weight = Decimal(str(sample_weight))
    d_sample_dil = Decimal(str(sample_dilution))
    d_std_purity = Decimal(str(std_purity))

    response_ratio = d_sample_area / d_std_area
    weight_ratio = (d_std_weight / d_std_dil) / (d_sample_weight / d_sample_dil)
    calculated_assay = response_ratio * weight_ratio * d_std_purity
    
    rounded_assay = calculated_assay.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "success": True,
        "formula": "(SampleArea / StdArea) * (StdWeight / StdDil) * (SampleDil / SampleWeight) * StdPurity",
        "inputs": {
            "sample_area": sample_area,
            "std_area": std_area,
            "std_weight": std_weight,
            "std_dilution": std_dilution,
            "sample_weight": sample_weight,
            "sample_dilution": sample_dilution,
            "std_purity": std_purity
        },
        "calculated_assay": float(rounded_assay),
        "steps": [
            f"Response Ratio = {sample_area} / {std_area} = {float(response_ratio):.6f}",
            f"Concentration Correction = {float(weight_ratio):.6f}",
            f"Assay (%) = {float(rounded_assay)}%"
        ]
    }

def check_system_suitability(peaks: List[Dict[str, Any]], criteria: Dict[str, float] = None) -> List[Dict[str, Any]]:
    """Evaluates chromatographic system suitability parameters against pharmacopeia limits."""
    if criteria is None:
        criteria = {
            "min_theoretical_plates": 2000.0,
            "max_tailing_factor": 2.0,
            "min_resolution": 1.5
        }

    results = []
    for peak in peaks:
        name = peak.get("peak_name", f"Peak {peak.get('peak_number')}")
        plates = peak.get("theoretical_plates")
        tailing = peak.get("tailing_factor")
        res = peak.get("resolution")

        # 1. Theoretical Plates Check
        if plates is not None and plates > 0:
            passed = plates >= criteria["min_theoretical_plates"]
            results.append({
                "parameter": "Theoretical Plates (N)",
                "peak": name,
                "value": plates,
                "criterion": f">= {criteria['min_theoretical_plates']}",
                "status": "PASS" if passed else "FAIL",
                "severity": "NORMAL" if passed else "MAJOR",
                "description": f"{name}: {plates} plates ({'Meets' if passed else 'Fails'} criterion >= {criteria['min_theoretical_plates']})"
            })

        # 2. Tailing Factor Check
        if tailing is not None and tailing > 0:
            passed = tailing <= criteria["max_tailing_factor"]
            results.append({
                "parameter": "Tailing Factor (T)",
                "peak": name,
                "value": tailing,
                "criterion": f"<= {criteria['max_tailing_factor']}",
                "status": "PASS" if passed else "FAIL",
                "severity": "NORMAL" if passed else "MAJOR",
                "description": f"{name}: Tailing factor {tailing} ({'Meets' if passed else 'Exceeds'} criterion <= {criteria['max_tailing_factor']})"
            })

        # 3. Resolution Check (if multiple peaks)
        if res is not None and res > 0:
            passed = res >= criteria["min_resolution"]
            results.append({
                "parameter": "Resolution (Rs)",
                "peak": name,
                "value": res,
                "criterion": f">= {criteria['min_resolution']}",
                "status": "PASS" if passed else "FAIL",
                "severity": "NORMAL" if passed else "MINOR",
                "description": f"{name}: Resolution {res} ({'Meets' if passed else 'Below'} criterion >= {criteria['min_resolution']})"
            })

    return results

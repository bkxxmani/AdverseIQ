from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, Optional

def calculate_rf_value(
    substance_distance_mm: float,
    solvent_front_distance_mm: float,
    reported_rf: Optional[float] = None,
    spec_min_rf: float = 0.50,
    spec_max_rf: float = 0.60
) -> Dict[str, Any]:
    """
    Deterministic Rf calculation from uploaded report data:
    Rf = Distance travelled by substance / Distance travelled by solvent front
    """
    if solvent_front_distance_mm <= 0:
        return {
            "success": False,
            "error": "Solvent front distance must be greater than zero."
        }
    if substance_distance_mm < 0:
        return {
            "success": False,
            "error": "Substance distance cannot be negative."
        }
    if substance_distance_mm > solvent_front_distance_mm:
        return {
            "success": False,
            "error": f"Physical impossibility: Substance distance ({substance_distance_mm} mm) cannot exceed solvent front ({solvent_front_distance_mm} mm)."
        }

    d_sub = Decimal(str(substance_distance_mm))
    d_front = Decimal(str(solvent_front_distance_mm))
    calculated_rf = (d_sub / d_front).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    calc_float = float(calculated_rf)

    discrepancy = None
    delta = None
    if reported_rf is not None:
        delta = round(abs(calc_float - reported_rf), 4)
        if delta > 0.01:
            discrepancy = {
                "severity": "CRITICAL" if delta > 0.05 else "MAJOR",
                "message": f"Calculation Discrepancy: Reported Rf is {reported_rf}, but recalculated value from recorded distances is {calc_float:.4f} (Delta: {delta})."
            }

    # Compare with monograph/spec limits
    in_spec = spec_min_rf <= calc_float <= spec_max_rf

    return {
        "success": True,
        "formula": "Distance_Substance / Distance_SolventFront",
        "inputs": {
            "substance_distance_mm": substance_distance_mm,
            "solvent_front_distance_mm": solvent_front_distance_mm,
            "reported_rf": reported_rf
        },
        "calculated_rf": calc_float,
        "reported_rf": reported_rf,
        "delta_rf": delta,
        "discrepancy": discrepancy,
        "meets_specification": in_spec,
        "spec_limits": f"{spec_min_rf} - {spec_max_rf}",
        "steps": [
            f"Distance travelled by substance = {substance_distance_mm} mm",
            f"Distance travelled by solvent front = {solvent_front_distance_mm} mm",
            f"Recalculated Rf = {substance_distance_mm} / {solvent_front_distance_mm} = {calc_float:.4f}"
        ]
    }

from decimal import Decimal
from typing import Dict, Any, Optional

def evaluate_decision_impact(
    field_name: str,
    val_a: Any,
    val_b: Any,
    spec_min: Optional[float] = None,
    spec_max: Optional[float] = None
) -> Dict[str, Any]:
    """
    Assesses whether a discrepancy alters a laboratory, QA, or regulatory decision.
    Implements sensitivity analysis across specification bounds.
    """
    if field_name == "batch_number":
        return {
            "alters_decision": True,
            "severity": "CRITICAL",
            "impact_reason": (
                f"Batch identity mismatch: Document A specifies '{val_a}' while Document B specifies '{val_b}'. "
                "This invalidates the verification case: analytical results cannot be certified for an unverified batch lot."
            )
        }

    if field_name == "product_name":
        return {
            "alters_decision": True,
            "severity": "CRITICAL",
            "impact_reason": (
                f"Product identity conflict: '{val_a}' vs. '{val_b}'. "
                "Cross-product contamination or mislabeling risk. Immediate QA investigation required."
            )
        }

    if field_name == "assay_percentage" and spec_min is not None and spec_max is not None:
        try:
            num_a = float(val_a)
            num_b = float(val_b)
            in_spec_a = spec_min <= num_a <= spec_max
            in_spec_b = spec_min <= num_b <= spec_max

            if in_spec_a != in_spec_b:
                return {
                    "alters_decision": True,
                    "severity": "CRITICAL",
                    "impact_reason": (
                        f"DECISION ALTERING IMPACT: Value A ({num_a}%) {'PASSES' if in_spec_a else 'FAILS'} "
                        f"specification [{spec_min}% - {spec_max}%], but Value B ({num_b}%) "
                        f"{'PASSES' if in_spec_b else 'FAILS'}. This directly alters the batch disposition decision!"
                    )
                }
            else:
                return {
                    "alters_decision": False,
                    "severity": "MAJOR",
                    "impact_reason": (
                        f"Numerical divergence: Delta of {abs(num_a - num_b):.2f}% between documents. "
                        f"While both values fall within [{spec_min}% - {spec_max}%], the discrepancy indicates "
                        "transcription error or uncontrolled recalculation."
                    )
                }
        except (ValueError, TypeError):
            pass

    return {
        "alters_decision": False,
        "severity": "MAJOR",
        "impact_reason": f"Discrepancy detected between values: '{val_a}' vs '{val_b}'. Requires human QA review."
    }

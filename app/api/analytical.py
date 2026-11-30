from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from app.engines.hplc_calculator import calculate_hplc_assay, check_system_suitability
from app.engines.tlc_calculator import calculate_rf_value

router = APIRouter(prefix="/analytical", tags=["analytical"])

class HplcCalcRequest(BaseModel):
    sample_area: float
    std_area: float
    std_weight: float
    std_dilution: float
    sample_weight: float
    sample_dilution: float
    std_purity: float = 99.8

class TlcCalcRequest(BaseModel):
    substance_distance_mm: float
    solvent_front_distance_mm: float
    reported_rf: Optional[float] = None
    spec_min_rf: float = 0.50
    spec_max_rf: float = 0.60

@router.post("/hplc/calculate-assay")
def calculate_assay(req: HplcCalcRequest):
    return calculate_hplc_assay(
        sample_area=req.sample_area,
        std_area=req.std_area,
        std_weight=req.std_weight,
        std_dilution=req.std_dilution,
        sample_weight=req.sample_weight,
        sample_dilution=req.sample_dilution,
        std_purity=req.std_purity
    )

@router.post("/tlc/calculate-rf")
def calculate_rf(req: TlcCalcRequest):
    return calculate_rf_value(
        substance_distance_mm=req.substance_distance_mm,
        solvent_front_distance_mm=req.solvent_front_distance_mm,
        reported_rf=req.reported_rf,
        spec_min_rf=req.spec_min_rf,
        spec_max_rf=req.spec_max_rf
    )

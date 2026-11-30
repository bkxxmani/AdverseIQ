from typing import List, Optional, Dict, Any
from pydantic import BaseModel
from datetime import datetime

class VerificationCaseCreate(BaseModel):
    case_number: str
    product_name: str
    batch_number: str
    description: Optional[str] = None

class VerificationCaseResponse(BaseModel):
    id: str
    case_number: str
    product_name: str
    batch_number: str
    status: str
    description: Optional[str]
    created_at: datetime
    document_count: Optional[int] = 0
    findings_count: Optional[int] = 0

    class Config:
        from_attributes = True

class ExtractedParameterResponse(BaseModel):
    id: str
    document_id: str
    canonical_key: str
    raw_key: str
    raw_value: str
    normalized_numeric_value: Optional[float]
    unit: Optional[str]
    page_number: int
    bbox_x1: float
    bbox_y1: float
    bbox_x2: float
    bbox_y2: float
    confidence: float
    is_confirmed: bool
    analyst_corrected_value: Optional[str]

    class Config:
        from_attributes = True

class ParameterUpdateRequest(BaseModel):
    corrected_value: str
    justification_reason: str

class ChromatogramPeakResponse(BaseModel):
    id: str
    peak_number: int
    peak_name: str
    retention_time: float
    peak_area: float
    peak_height: Optional[float]
    tailing_factor: Optional[float]
    theoretical_plates: Optional[float]
    resolution: Optional[float]
    area_percent: Optional[float]
    page_number: int

    class Config:
        from_attributes = True

class TLCRecordResponse(BaseModel):
    id: str
    sample_id: Optional[str]
    solvent_system: Optional[str]
    stationary_phase: Optional[str]
    substance_distance_mm: float
    solvent_front_distance_mm: float
    calculated_rf: float
    reported_rf: Optional[float]
    delta_rf: Optional[float]
    spot_count: int
    appearance: Optional[str]
    page_number: int

    class Config:
        from_attributes = True

class FindingResponse(BaseModel):
    id: str
    case_id: str
    rule_id: str
    category: str
    severity: str
    status: str
    description: str
    decision_impact: Optional[str]
    doc_a_name: Optional[str]
    doc_a_page: Optional[int]
    value_a: Optional[str]
    doc_b_name: Optional[str]
    doc_b_page: Optional[int]
    value_b: Optional[str]
    reviewer_comment: Optional[str]
    resolution_reason: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True

class FindingReviewRequest(BaseModel):
    status: str # ACCEPTED, REJECTED, RESOLVED, FALSE_POSITIVE
    comment: Optional[str] = None
    justification_reason: str

class RegulatoryRuleResponse(BaseModel):
    id: str
    authority: str
    regulation_code: str
    title: str
    section: str
    document_type_applied: str
    requirement_text: str
    mandatory_fields: List[str]
    severity_if_missing: str
    is_active: bool

    class Config:
        from_attributes = True

class AuditLogResponse(BaseModel):
    id: int
    user_email: str
    action: str
    entity_name: str
    entity_id: str
    previous_value: Optional[Dict[str, Any]]
    new_value: Optional[Dict[str, Any]]
    justification_reason: Optional[str]
    timestamp: datetime

    class Config:
        from_attributes = True

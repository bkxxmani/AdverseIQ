from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class ExtractedParamItem(BaseModel):
    canonical_key: str = Field(
        description="Normalized snake_case key e.g. batch_number, product_name, assay_percentage, standard_weight, sample_weight, testing_date, manufacturing_date, expiry_date, uniformity_av, dissolution_percentage, total_impurities, specification_reference, method_id, analyst_name, conclusion"
    )
    raw_key: str = Field(description="Original label as printed in the document")
    raw_value: str = Field(description="Original value string as printed")
    numeric_value: Optional[float] = Field(default=None, description="Parsed numeric value if applicable")
    unit: Optional[str] = Field(default=None, description="Unit string such as %, mg, mg/mL, min")
    batch_id: Optional[str] = Field(default=None, description="Associated batch/lot ID if specified on this row")


class ExtractedPeakItem(BaseModel):
    injection_id: str = Field(description="Injection or Peak identifier e.g. STD-1, SMP-1, Peak 1")
    solution_type: str = Field(default="Unknown", description="Standard, Sample, Blank, or Unknown")
    peak_name: str = Field(default="Analyte")
    retention_time: Optional[float] = Field(default=None, description="Retention time in minutes")
    peak_area: Optional[float] = Field(default=None, description="Peak area counts or uV*s")
    tailing_factor: Optional[float] = Field(default=None)
    theoretical_plates: Optional[float] = Field(default=None)
    resolution: Optional[float] = Field(default=None)


class ExtractedTLCItem(BaseModel):
    sample_id: Optional[str] = Field(default=None)
    substance_distance_mm: Optional[float] = Field(default=None)
    solvent_front_mm: Optional[float] = Field(default=None)
    reported_rf: Optional[float] = Field(default=None)


class EvidenceFlags(BaseModel):
    has_qa_signature: bool = Field(default=False, description="True only if an actual QA release signature/authorization is present")
    has_analyst_signature: bool = Field(default=False, description="True only if analyst/reviewer signatures are present")
    has_raw_chromatogram: bool = Field(default=False, description="True if full raw chromatogram integration data is present")
    is_placeholder_or_incomplete: bool = Field(default=False, description="True if document contains placeholder, synthetic, or missing evidence")
    overall_status_claim: Optional[str] = Field(default=None, description="Claimed status e.g. RELEASED, NOT RELEASED, APPROVED")
    missing_evidence_notes: List[str] = Field(default_factory=list, description="Any explicitly missing tests, validations, or records noted on the page")


class PageExtractionResult(BaseModel):
    detected_sections: List[str] = Field(
        default_factory=list,
        description="Document sections found on this page, e.g. COA, HPLC_REPORT, TLC_REPORT, SYSTEM_SUITABILITY, BATCH_ANALYSIS, STABILITY, SPECIFICATION, METHOD_VALIDATION, ADMINISTRATIVE"
    )
    parameters: List[ExtractedParamItem] = Field(default_factory=list)
    peaks: List[ExtractedPeakItem] = Field(default_factory=list)
    tlc_records: List[ExtractedTLCItem] = Field(default_factory=list)
    evidence_flags: EvidenceFlags = Field(default_factory=EvidenceFlags)


class AIComplianceFindingItem(BaseModel):
    severity: Literal["CRITICAL", "MAJOR", "MINOR"] = Field(default="MAJOR")
    category: Literal[
        "REGULATORY_COMPLIANCE",
        "CROSS_DOCUMENTATION",
        "QUANTITATIVE_LIMIT",
        "DATA_INTEGRITY",
        "STABILITY_EXPIRY"
    ] = Field(default="REGULATORY_COMPLIANCE")
    title: str = Field(description="Short compiler-style error title")
    clause_citation: str = Field(description="Exact regulatory clause cited from the provided context")
    description: str = Field(description="Clear description of the non-conformance or missing evidence")
    reason: str = Field(description="Specific evidence in the document that triggered this finding")
    decision_impact: str = Field(description="Regulatory or batch release impact")
    evidence_needed: str = Field(description="What missing evidence or correction is required")
    page_number: int = Field(default=1, description="Page number in the uploaded document")


class ComplianceEvaluationResult(BaseModel):
    findings: List[AIComplianceFindingItem] = Field(default_factory=list)
    summary: str = Field(default="", description="Brief overall assessment of the evaluated sections")

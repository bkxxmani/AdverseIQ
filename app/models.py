import uuid
from datetime import datetime
from sqlalchemy import (
    Column, String, Integer, Float, Boolean, DateTime, ForeignKey, Text, JSON
)
from sqlalchemy.orm import relationship
from app.database import Base

def generate_uuid():
    return str(uuid.uuid4())

class VerificationCase(Base):
    __tablename__ = "verification_cases"

    id = Column(String, primary_key=True, default=generate_uuid)
    case_number = Column(String(100), unique=True, nullable=False, index=True)
    product_name = Column(String(255), nullable=False)
    batch_number = Column(String(100), nullable=False)
    module_domain = Column(String(30), default="REGULATORY", nullable=False, index=True)  # REGULATORY | BATCHING
    status = Column(String(50), default="OPEN") # OPEN, PROCESSING, COMPLETED, REVIEWED
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    documents = relationship("Document", back_populates="case", cascade="all, delete-orphan")
    findings = relationship("Finding", back_populates="case", cascade="all, delete-orphan")

class Document(Base):
    __tablename__ = "documents"

    id = Column(String, primary_key=True, default=generate_uuid)
    case_id = Column(String, ForeignKey("verification_cases.id", ondelete="CASCADE"), nullable=True)
    file_name = Column(String(255), nullable=False)
    file_path = Column(String(512), nullable=False)
    file_hash_sha256 = Column(String(64), nullable=False, index=True)
    file_format = Column(String(20), nullable=False) # PDF, XLSX, CSV, DOCX
    document_type = Column(String(50), nullable=False) # COA, HPLC_REPORT, TLC_REPORT, PRODUCT_SPEC, SOP, OTHER
    module_domain = Column(String(30), default="REGULATORY", nullable=False, index=True)  # REGULATORY | BATCHING
    version_number = Column(Integer, default=1)
    processing_status = Column(String(50), default="QUEUED") # QUEUED, EXTRACTED, VERIFIED, FAILED
    page_count = Column(Integer, default=1)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    case = relationship("VerificationCase", back_populates="documents")
    parameters = relationship("ExtractedParameter", back_populates="document", cascade="all, delete-orphan")
    peaks = relationship("ChromatogramPeak", back_populates="document", cascade="all, delete-orphan")
    tlc_records = relationship("TLCRecord", back_populates="document", cascade="all, delete-orphan")

class ExtractedParameter(Base):
    __tablename__ = "extracted_parameters"

    id = Column(String, primary_key=True, default=generate_uuid)
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    canonical_key = Column(String(100), nullable=False, index=True)
    raw_key = Column(String(255), nullable=False)
    raw_value = Column(Text, nullable=False)
    normalized_numeric_value = Column(Float, nullable=True)
    unit = Column(String(50), nullable=True)
    page_number = Column(Integer, default=1)
    bbox_x1 = Column(Float, default=0.0)
    bbox_y1 = Column(Float, default=0.0)
    bbox_x2 = Column(Float, default=0.0)
    bbox_y2 = Column(Float, default=0.0)
    confidence = Column(Float, default=1.0)
    is_confirmed = Column(Boolean, default=False)
    analyst_corrected_value = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    document = relationship("Document", back_populates="parameters")

class ChromatogramPeak(Base):
    __tablename__ = "chromatogram_peaks"

    id = Column(String, primary_key=True, default=generate_uuid)
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    peak_number = Column(Integer, nullable=False)
    peak_name = Column(String(100), default="Unknown")
    retention_time = Column(Float, nullable=False)     # min
    peak_area = Column(Float, nullable=False)          # uV*s
    peak_height = Column(Float, nullable=True)         # uV
    tailing_factor = Column(Float, nullable=True)      # T (USP)
    theoretical_plates = Column(Float, nullable=True)  # N
    resolution = Column(Float, nullable=True)          # Rs
    area_percent = Column(Float, nullable=True)        # %
    page_number = Column(Integer, default=1)
    created_at = Column(DateTime, default=datetime.utcnow)

    document = relationship("Document", back_populates="peaks")

class TLCRecord(Base):
    __tablename__ = "tlc_records"

    id = Column(String, primary_key=True, default=generate_uuid)
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    sample_id = Column(String(100), nullable=True)
    solvent_system = Column(String(255), nullable=True)
    stationary_phase = Column(String(255), nullable=True)
    substance_distance_mm = Column(Float, nullable=False)
    solvent_front_distance_mm = Column(Float, nullable=False)
    calculated_rf = Column(Float, nullable=False)
    reported_rf = Column(Float, nullable=True)
    delta_rf = Column(Float, nullable=True)
    spot_count = Column(Integer, default=1)
    appearance = Column(String(255), nullable=True)
    page_number = Column(Integer, default=1)
    created_at = Column(DateTime, default=datetime.utcnow)

    document = relationship("Document", back_populates="tlc_records")

class Finding(Base):
    __tablename__ = "findings"

    id = Column(String, primary_key=True, default=generate_uuid)
    case_id = Column(String, ForeignKey("verification_cases.id", ondelete="CASCADE"), nullable=False)
    rule_id = Column(String(100), nullable=False)
    module_domain = Column(String(30), default="REGULATORY", nullable=False, index=True)  # REGULATORY | BATCHING
    category = Column(String(100), nullable=False) # CROSS_DOC_MISMATCH, CALCULATION_ERROR, SYSTEM_SUITABILITY, REGULATORY_MISSING_FIELD
    severity = Column(String(50), nullable=False)  # CRITICAL, MAJOR, MINOR, INFORMATIONAL
    status = Column(String(50), default="NEW")     # NEW, UNDER_REVIEW, ACCEPTED, REJECTED, RESOLVED, FALSE_POSITIVE
    description = Column(Text, nullable=False)
    decision_impact = Column(Text, nullable=True)
    doc_a_id = Column(String, nullable=True)
    doc_a_name = Column(String(255), nullable=True)
    doc_a_page = Column(Integer, nullable=True)
    value_a = Column(String(255), nullable=True)
    doc_b_id = Column(String, nullable=True)
    doc_b_name = Column(String(255), nullable=True)
    doc_b_page = Column(Integer, nullable=True)
    value_b = Column(String(255), nullable=True)
    reviewer_comment = Column(Text, nullable=True)
    resolution_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    case = relationship("VerificationCase", back_populates="findings")

class RegulatoryBook(Base):
    __tablename__ = "regulatory_books"

    id = Column(String, primary_key=True, default=generate_uuid)
    file_name = Column(String(255), nullable=False)
    title = Column(String(255), nullable=False)
    authority = Column(String(100), nullable=False) # US FDA, CDSCO, USP, In-House SOP, etc.
    regulation_code = Column(String(100), nullable=True) # e.g. 21 CFR Part 211, Schedule M, USP <621>
    file_path = Column(String(512), nullable=False)
    file_hash_sha256 = Column(String(64), nullable=False)
    page_count = Column(Integer, default=1)
    status = Column(String(50), default="UPLOADED") # UPLOADED, CHUNKED, RULES_EXTRACTED
    chunk_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    chunks = relationship("RuleChunk", back_populates="book", cascade="all, delete-orphan")
    rules = relationship("RegulatoryRule", back_populates="book")

class RuleChunk(Base):
    __tablename__ = "rule_chunks"

    id = Column(String, primary_key=True, default=generate_uuid)
    book_id = Column(String, ForeignKey("regulatory_books.id", ondelete="CASCADE"), nullable=False)
    chunk_index = Column(Integer, nullable=False)
    page_number = Column(Integer, default=1)
    section_header = Column(String(255), nullable=True)
    content_text = Column(Text, nullable=False)
    chunk_type = Column(String(50), default="GENERAL") # GENERAL, MONOGRAPH, SYSTEM_SUITABILITY, CALCULATION, PROCEDURE
    detected_rule_candidate = Column(JSON, nullable=True) # Candidate rule extracted by chunker
    is_promoted_to_rule = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    book = relationship("RegulatoryBook", back_populates="chunks")

class RegulatoryRule(Base):
    __tablename__ = "regulatory_rules"

    id = Column(String, primary_key=True, default=generate_uuid)
    book_id = Column(String, ForeignKey("regulatory_books.id", ondelete="SET NULL"), nullable=True)
    authority = Column(String(50), nullable=False) # US FDA, CDSCO, USP, In-House SOP
    regulation_code = Column(String(100), nullable=False) # e.g. 21 CFR 211.194, CDSCO Schedule M
    title = Column(String(255), nullable=False)
    section = Column(String(100), nullable=False)
    document_type_applied = Column(String(50), nullable=False) # COA, HPLC_REPORT, TLC_REPORT, ALL
    requirement_text = Column(Text, nullable=False)
    rule_type = Column(String(50), default="COMPLETENESS") # COMPLETENESS, BOUNDARY, FORMULA, CONCORDANCE
    mandatory_fields = Column(JSON, nullable=True) # List of required canonical keys
    parameter_target = Column(String(100), nullable=True) # e.g. assay_percentage, tailing_factor
    operator = Column(String(20), nullable=True) # <=, >=, RANGE, ==
    threshold_value = Column(Float, nullable=True)
    min_value = Column(Float, nullable=True)
    max_value = Column(Float, nullable=True)
    severity_if_missing = Column(String(50), default="MAJOR") # CRITICAL, MAJOR, MINOR
    source_page_number = Column(Integer, nullable=True)
    is_active = Column(Boolean, default=True)

    book = relationship("RegulatoryBook", back_populates="rules")

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_email = Column(String(255), default="qa_analyst@adversiq.local")
    module_domain = Column(String(30), default="REGULATORY", nullable=False, index=True)  # REGULATORY | BATCHING
    action = Column(String(100), nullable=False)
    entity_name = Column(String(100), nullable=False)
    entity_id = Column(String, nullable=False)
    previous_value = Column(JSON, nullable=True)
    new_value = Column(JSON, nullable=True)
    justification_reason = Column(Text, nullable=True)
    prev_hash = Column(String(64), nullable=True)
    row_hash = Column(String(64), nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


class UserAccount(Base):
    __tablename__ = "user_accounts"

    id = Column(String, primary_key=True, default=generate_uuid)
    username = Column(String(100), unique=True, nullable=False, index=True)
    email = Column(String(255), nullable=False)
    role = Column(String(50), default="user")  # admin | user
    salt = Column(String(64), nullable=False)
    password_hash = Column(String(128), nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class GMPMatrixItem(Base):
    __tablename__ = "gmp_matrix_items"

    id = Column(String, primary_key=True, default=generate_uuid)
    requirement = Column(String(255), unique=True, nullable=False)
    site = Column(String(150), default="Plant A")
    sop = Column(String(150), default="-")
    records = Column(String(255), default="-")
    owner = Column(String(120), default="QA Lead")
    due_date = Column(String(50), default="-")
    evidence_ref = Column(String(255), nullable=True)
    document_id = Column(String, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow)


class BatchProductProject(Base):
    __tablename__ = "batch_product_projects"

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String(255), nullable=False)
    product_code = Column(String(100), nullable=True)
    dosage_form = Column(String(100), default="Tablet")
    strength = Column(String(100), nullable=True)
    master_formula_ref = Column(String(150), nullable=True)
    description = Column(Text, nullable=True)
    custom_rules = Column(JSON, default=list)
    created_by = Column(String(100), default="analyst")
    created_at = Column(DateTime, default=datetime.utcnow)

    batches = relationship("BatchRegistration", back_populates="project", cascade="all, delete-orphan")


class BatchRegistration(Base):
    __tablename__ = "batch_registrations"

    id = Column(String, primary_key=True, default=generate_uuid)
    project_id = Column(String, ForeignKey("batch_product_projects.id", ondelete="CASCADE"), nullable=False)
    batch_number = Column(String(100), unique=True, nullable=False, index=True)
    product_name = Column(String(255), nullable=False)
    product_code = Column(String(100), nullable=True)
    dosage_form = Column(String(100), default="Tablet")
    strength = Column(String(100), nullable=True)
    batch_size = Column(String(100), nullable=True)
    mfg_date = Column(String(50), nullable=True)
    expiry_date = Column(String(50), nullable=True)
    mfg_site = Column(String(255), nullable=True)
    master_formula_ref = Column(String(150), nullable=True)
    registered_by = Column(String(100), default="analyst")
    overall_status = Column(String(50), default="Not Started")
    module_states = Column(JSON, default=list)
    reconciliation_data = Column(JSON, default=dict)
    qa_signoff = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("BatchProductProject", back_populates="batches")
    batch_docs = relationship("BatchModuleDocument", back_populates="batch", cascade="all, delete-orphan")


class BatchModuleDocument(Base):
    __tablename__ = "batch_module_documents"

    id = Column(String, primary_key=True, default=generate_uuid)
    batch_id = Column(String, ForeignKey("batch_registrations.id", ondelete="CASCADE"), nullable=False)
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    module_code = Column(String(20), nullable=False)  # M01..M10
    module_name = Column(String(150), nullable=False)
    file_name = Column(String(255), nullable=False)
    file_hash_sha256 = Column(String(64), nullable=False)
    findings_snapshot = Column(JSON, default=list)
    uploaded_by = Column(String(100), default="analyst")
    created_at = Column(DateTime, default=datetime.utcnow)

    batch = relationship("BatchRegistration", back_populates="batch_docs")


class CDSCOAssessment(Base):
    __tablename__ = "cdsco_assessments"

    id = Column(String, primary_key=True, default=generate_uuid)
    application_ref = Column(String(120), unique=True, nullable=False, index=True)
    company_name = Column(String(255), nullable=False)
    site_address = Column(Text, nullable=True)
    licence_number = Column(String(120), nullable=True)
    product_category = Column(String(120), default="Formulation")
    dosage_form = Column(String(100), default="Tablet")
    application_type = Column(String(100), default="Manufacturing / GMP")
    licensing_authority = Column(String(150), default="CDSCO / State Licensing Authority")
    submission_date = Column(String(50), nullable=True)
    responsible_officer = Column(String(120), nullable=True)
    overall_status = Column(String(60), default="Not Started")
    module_states = Column(JSON, default=list)
    schedule_m_matrix = Column(JSON, default=list)
    not_applicable_justifications = Column(JSON, default=dict)
    qa_signoff = Column(JSON, default=dict)
    created_by = Column(String(100), default="analyst")
    created_at = Column(DateTime, default=datetime.utcnow)

    evidences = relationship("CDSCOModuleEvidence", back_populates="assessment", cascade="all, delete-orphan")


class CDSCOModuleEvidence(Base):
    __tablename__ = "cdsco_module_evidences"

    id = Column(String, primary_key=True, default=generate_uuid)
    assessment_id = Column(String, ForeignKey("cdsco_assessments.id", ondelete="CASCADE"), nullable=False)
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    module_code = Column(String(20), nullable=False)  # C01..C10
    module_name = Column(String(150), nullable=False)
    file_name = Column(String(255), nullable=False)
    file_hash_sha256 = Column(String(64), nullable=False)
    findings_snapshot = Column(JSON, default=list)
    extracted_summary = Column(JSON, default=dict)
    uploaded_by = Column(String(100), default="analyst")
    created_at = Column(DateTime, default=datetime.utcnow)

    assessment = relationship("CDSCOAssessment", back_populates="evidences")


class ANDAProject(Base):
    __tablename__ = "anda_projects"

    id = Column(String, primary_key=True, default=generate_uuid)
    application_number = Column(String(100), unique=True, nullable=False, index=True)
    generic_product_name = Column(String(255), nullable=False)
    active_ingredient = Column(String(255), nullable=False)
    dosage_form = Column(String(100), default="Tablet")
    strength = Column(String(100), nullable=True)
    route_of_administration = Column(String(100), default="Oral")
    rld_name = Column(String(255), nullable=True)
    rld_application_number = Column(String(100), nullable=True)
    rld_manufacturer = Column(String(255), nullable=True)
    orange_book_ref = Column(String(150), nullable=True)
    psg_reference = Column(String(150), nullable=True)
    patent_certification = Column(String(50), default="Paragraph I")
    legal_review_status = Column(String(50), default="Review Required")
    fda_communications = Column(JSON, default=list)
    overall_status = Column(String(80), default="Not Started")
    module_states = Column(JSON, default=list)
    qa_signoff = Column(JSON, default=dict)
    created_by = Column(String(100), default="analyst")
    created_at = Column(DateTime, default=datetime.utcnow)

    documents = relationship("ANDAModuleDocument", back_populates="project", cascade="all, delete-orphan")


class ANDAModuleDocument(Base):
    __tablename__ = "anda_module_documents"

    id = Column(String, primary_key=True, default=generate_uuid)
    project_id = Column(String, ForeignKey("anda_projects.id", ondelete="CASCADE"), nullable=False)
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    module_code = Column(String(20), nullable=False)  # A01..A10
    module_name = Column(String(150), nullable=False)
    ectd_sequence = Column(String(20), default="0000")
    file_name = Column(String(255), nullable=False)
    file_hash_sha256 = Column(String(64), nullable=False)
    pdf_tech_valid = Column(Boolean, default=True)
    findings_snapshot = Column(JSON, default=list)
    uploaded_by = Column(String(100), default="analyst")
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("ANDAProject", back_populates="documents")

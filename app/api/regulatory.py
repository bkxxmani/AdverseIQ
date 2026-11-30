from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import RegulatoryRule

router = APIRouter(prefix="/regulatory", tags=["regulatory"])

@router.get("/rules")
def get_regulatory_rules(db: Session = Depends(get_db)):
    rules = db.query(RegulatoryRule).order_by(RegulatoryRule.authority.asc(), RegulatoryRule.regulation_code.asc()).all()
    return [{
        "id": r.id,
        "authority": r.authority,
        "regulation_code": r.regulation_code,
        "title": r.title,
        "section": r.section,
        "document_type_applied": r.document_type_applied,
        "requirement_text": r.requirement_text,
        "rule_type": r.rule_type,
        "mandatory_fields": r.mandatory_fields or [],
        "parameter_target": r.parameter_target,
        "operator": r.operator,
        "threshold_value": r.threshold_value,
        "min_value": r.min_value,
        "max_value": r.max_value,
        "severity_if_missing": r.severity_if_missing,
        "source_page_number": r.source_page_number,
        "is_active": r.is_active
    } for r in rules]

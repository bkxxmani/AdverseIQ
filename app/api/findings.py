from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from app.database import get_db
from app.models import Finding, AuditLog
from app.schemas import FindingResponse, FindingReviewRequest

router = APIRouter(prefix="/findings", tags=["findings"])

@router.get("", response_model=List[FindingResponse])
def list_findings(case_id: str = None, severity: str = None, module_domain: str = None, db: Session = Depends(get_db)):
    q = db.query(Finding)
    if case_id:
        q = q.filter(Finding.case_id == case_id)
    if severity:
        q = q.filter(Finding.severity == severity)
    if module_domain:
        md = module_domain.strip().upper()
        md = "BATCHING" if md in ("BATCH", "BATCHING") else ("ANDA" if md == "ANDA" else "CDSCO")
        q = q.filter(Finding.module_domain == md)
    return q.order_by(Finding.created_at.desc()).all()

@router.put("/{finding_id}/review")
def review_finding(finding_id: str, review_in: FindingReviewRequest, db: Session = Depends(get_db)):
    finding = db.query(Finding).filter(Finding.id == finding_id).first()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    old_status = finding.status
    finding.status = review_in.status
    finding.reviewer_comment = review_in.comment
    finding.resolution_reason = review_in.justification_reason

    db.add(AuditLog(
        action="REVIEW_FINDING_DISPOSITION",
        module_domain=finding.module_domain or "CDSCO",
        entity_name="Finding",
        entity_id=finding.id,
        previous_value={"status": old_status},
        new_value={"status": finding.status, "comment": finding.reviewer_comment},
        justification_reason=review_in.justification_reason
    ))
    db.commit()
    db.refresh(finding)

    return {
        "status": "success",
        "finding_id": finding.id,
        "new_status": finding.status
    }

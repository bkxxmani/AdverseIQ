from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from typing import List
from app.database import get_db
from app.models import AuditLog
from app.schemas import AuditLogResponse

router = APIRouter(prefix="/audit", tags=["audit"])

@router.get("", response_model=List[AuditLogResponse])
def get_audit_trail(limit: int = 100, module_domain: str = None, db: Session = Depends(get_db)):
    q = db.query(AuditLog)
    if module_domain:
        md = module_domain.strip().upper()
        md = "BATCHING" if md in ("BATCH", "BATCHING") else ("ANDA" if md == "ANDA" else "CDSCO")
        q = q.filter(AuditLog.module_domain == md)
    return q.order_by(AuditLog.timestamp.desc()).limit(limit).all()

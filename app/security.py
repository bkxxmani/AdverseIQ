import hashlib
import hmac
import json
import os
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import JWT_SECRET_KEY, JWT_ALGORITHM, JWT_EXPIRE_MINUTES, RATE_LIMIT_RPM

bearer_scheme = HTTPBearer(auto_error=False)


def _hash_password(password: str, salt: str = "adversiq-salt-v1") -> str:
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return dk.hex()


def create_salted_password(password: str) -> tuple[str, str]:
    """Generates a unique 16-byte hex salt and scrypt password hash for DB storage."""
    salt = os.urandom(16).hex()
    return salt, _hash_password(password, salt=salt)


def record_audit_event(
    db: Any,
    *,
    user_email: str,
    action: str,
    entity_name: str,
    entity_id: str,
    module_domain: str = "REGULATORY",
    previous_value: Any = None,
    new_value: Any = None,
    justification_reason: str = "",
) -> Any:
    """Appends a tamper-evident, SHA-256 hash-chained AuditLog row."""
    from app.models import AuditLog

    last = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    prev_hash = (last.row_hash if last and last.row_hash else "GENESIS")
    ts = datetime.utcnow()
    payload = json.dumps(
        {
            "prev": prev_hash,
            "user": user_email,
            "domain": module_domain,
            "action": action,
            "entity": entity_name,
            "entity_id": str(entity_id),
            "new": new_value,
            "ts": ts.isoformat(),
        },
        sort_keys=True,
        default=str,
    )
    row_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    entry = AuditLog(
        user_email=user_email,
        module_domain=module_domain,
        action=action,
        entity_name=entity_name,
        entity_id=str(entity_id),
        previous_value=previous_value,
        new_value=new_value,
        justification_reason=justification_reason,
        prev_hash=prev_hash,
        row_hash=row_hash,
        timestamp=ts,
    )
    db.add(entry)
    return entry


def _load_users() -> Dict[str, Dict[str, str]]:
    """
    Loads authorized users from AUTH_USERS_JSON env var or default local accounts.
    Override AUTH_USERS_JSON in .env for production passwords.
    """
    env_raw = os.environ.get("AUTH_USERS_JSON")
    if env_raw:
        try:
            return json.loads(env_raw)
        except Exception:
            pass

    admin_pw = os.environ.get("ADVERSEIQ_ADMIN_PASSWORD", "admin123")
    analyst_pw = os.environ.get("ADVERSEIQ_USER_PASSWORD", "analyst123")
    return {
        "admin": {
            "username": "admin",
            "email": "admin_regulatory_lead@adversiq.local",
            "role": "admin",
            "password_hash": _hash_password(admin_pw),
        },
        "analyst": {
            "username": "analyst",
            "email": "qa_analyst@adversiq.local",
            "role": "user",
            "password_hash": _hash_password(analyst_pw),
        },
    }


def authenticate_user(username: str, password: str) -> Optional[Dict[str, str]]:
    uname = (username or "").strip().lower()
    # 1. Check DB UserAccount table (per-user salted scrypt)
    try:
        from app.database import SessionLocal
        from app.models import UserAccount

        db = SessionLocal()
        try:
            acct = db.query(UserAccount).filter(UserAccount.username == uname, UserAccount.is_active == True).first()
            if acct:
                cand = _hash_password(password or "", salt=acct.salt)
                if hmac.compare_digest(cand, acct.password_hash):
                    return {"username": acct.username, "email": acct.email, "role": acct.role}
                return None
        finally:
            db.close()
    except Exception:
        pass

    # 2. Fallback to env-configured accounts
    users = _load_users()
    user = users.get(uname)
    if not user:
        return None
    candidate_hash = _hash_password(password or "")
    if not hmac.compare_digest(candidate_hash, user["password_hash"]):
        return None
    return {
        "username": user["username"],
        "email": user["email"],
        "role": user["role"],
    }


def create_access_token(user_info: Dict[str, str]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_info["username"],
        "email": user_info["email"],
        "role": user_info["role"],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=JWT_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    try:
        return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.")


def require_auth(credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme)) -> Dict[str, Any]:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials)


def require_admin(user: Dict[str, Any] = Depends(require_auth)) -> Dict[str, Any]:
    if user.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator role required.")
    return user


# Lightweight in-memory sliding-window rate limiter (no Redis needed)
_rate_buckets: Dict[str, deque] = defaultdict(deque)


def check_rate_limit(request: Request, limit_rpm: int = RATE_LIMIT_RPM) -> None:
    client_ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
    now = time.time()
    bucket = _rate_buckets[client_ip]
    while bucket and now - bucket[0] > 60.0:
        bucket.popleft()
    if len(bucket) >= limit_rpm:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending more AI requests.",
        )
    bucket.append(now)

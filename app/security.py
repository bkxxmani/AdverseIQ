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
    users = _load_users()
    user = users.get((username or "").strip().lower())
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

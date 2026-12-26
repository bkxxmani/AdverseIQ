import base64
import hashlib
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import JWT_SECRET_KEY


def _get_aes_key() -> bytes:
    """Derives a 256-bit AES key from ADVERSEIQ_ENCRYPTION_KEY or JWT_SECRET_KEY."""
    raw = os.environ.get("ADVERSEIQ_ENCRYPTION_KEY") or JWT_SECRET_KEY
    return hashlib.sha256(raw.encode("utf-8")).digest()


def encrypt_bytes(data: bytes) -> bytes:
    """Encrypts raw file bytes using AES-256-GCM with a random 96-bit nonce."""
    if not data:
        return data
    nonce = os.urandom(12)
    ct = AESGCM(_get_aes_key()).encrypt(nonce, data, None)
    return b"ADVIQ_ENC_V1:" + nonce + ct


def decrypt_bytes(blob: bytes) -> bytes:
    """Decrypts AES-256-GCM file bytes; transparently passes through legacy unencrypted bytes."""
    if not blob or not blob.startswith(b"ADVIQ_ENC_V1:"):
        return blob
    payload = blob[len(b"ADVIQ_ENC_V1:"):]
    nonce, ct = payload[:12], payload[12:]
    return AESGCM(_get_aes_key()).decrypt(nonce, ct, None)


def encrypt_text(text: str) -> str:
    """Encrypts a UTF-8 string into an 'enc:v1:<base64>' token."""
    if text is None or text == "" or str(text).startswith("enc:v1:"):
        return text
    token = base64.urlsafe_b64encode(encrypt_bytes(str(text).encode("utf-8"))).decode("ascii")
    return f"enc:v1:{token}"


def decrypt_text(val: str) -> str:
    """Decrypts an 'enc:v1:...' token back to UTF-8 string; passes through plaintext."""
    if val is None or not isinstance(val, str) or not val.startswith("enc:v1:"):
        return val
    raw = base64.urlsafe_b64decode(val[len("enc:v1:"):].encode("ascii"))
    return decrypt_bytes(raw).decode("utf-8")

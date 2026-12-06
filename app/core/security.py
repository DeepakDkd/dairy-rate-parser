import hashlib
import hmac
import json
import secrets
from typing import Any


def verify_bearer_token(authorization_header: str | None, expected_secret: str) -> bool:
    """Verify Authorization: Bearer <secret> using constant-time comparison."""
    if not authorization_header:
        return False
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return secrets.compare_digest(parts[1].strip(), expected_secret)


def sign_webhook_payload(payload: dict[str, Any], secret: str) -> str:
    """Compute HMAC-SHA256 hex digest for webhook payload verification."""
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

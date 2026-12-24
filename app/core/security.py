import hashlib
import hmac
import secrets


def verify_bearer_token(authorization_header: str | None, expected_secret: str) -> bool:
    """Verify Authorization: Bearer <secret> using constant-time comparison."""
    if not authorization_header:
        return False
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return secrets.compare_digest(parts[1].strip(), expected_secret)


def sign_webhook_payload(body: bytes, secret: str) -> str:
    """Sign the exact bytes sent on the wire, including float and Unicode formatting."""
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

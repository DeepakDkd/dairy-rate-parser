import hashlib
import hmac
import secrets
import re


def valid_job_urls(origin: str, webhook: str, sources: list[str]) -> bool:
    """Only the configured Dairy-Mate routes, or a shared loopback origin in development."""
    callback = "/api/rate-chart/webhook"
    if not origin:
        origin = webhook.removesuffix(callback)
        if not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?", origin):
            return False
    if webhook != origin + callback or not 1 <= len(sources) <= 8:
        return False
    source = re.compile(re.escape(origin) + r"/api/rate-chart/source/[1-9][0-9]*\?[^#\s]+")
    return all(source.fullmatch(url) for url in sources)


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

from fastapi import Depends, Header, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.security import verify_bearer_token


def require_api_key(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    """Validate incoming Bearer token against RATE_PARSER_SECRET_KEY."""
    if not verify_bearer_token(authorization, settings.rate_parser_secret_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Bearer authorization token.",
        )

from fastapi import APIRouter

router = APIRouter()


@router.get("/health", tags=["Health"])
async def health_check() -> dict[str, str]:
    """Lightweight health probe for Render warm-up and uptime checks."""
    return {
        "status": "healthy",
        "service": "dairy-rate-parser",
        "version": "1.0.0",
    }

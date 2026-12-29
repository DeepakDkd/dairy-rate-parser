from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/health", tags=["Health"])
async def health_check(request: Request) -> dict[str, str]:
    """Report service availability without loading the OCR models."""
    return {
        "status": "healthy",
        "service": "dairy-rate-parser",
        "version": request.app.version,
    }

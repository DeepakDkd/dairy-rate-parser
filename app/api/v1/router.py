from fastapi import APIRouter

from app.api.v1.endpoints import health, parser

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(parser.router, prefix="/api/v1", tags=["Parser"])

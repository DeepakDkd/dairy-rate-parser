from fastapi import FastAPI

from app.api.v1.router import api_router
from app.core.config import get_settings

get_settings()  # Reject incomplete deployment configuration before serving traffic.

app = FastAPI(
    title="Dairy Rate Parser",
    description="Asynchronous PDF & multi-image milk rate chart extraction microservice.",
    version="1.1.0",
)

app.include_router(api_router)

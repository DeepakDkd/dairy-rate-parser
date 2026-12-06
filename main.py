from fastapi import FastAPI

from app.api.v1.router import api_router

app = FastAPI(
    title="Dairy Rate Parser",
    description="Asynchronous PDF & multi-image milk rate chart extraction microservice.",
    version="1.0.0",
)

app.include_router(api_router)

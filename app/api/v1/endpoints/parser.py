import asyncio
from typing import Literal
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Response, UploadFile, status
from app.core.config import get_settings
from app.core.security import valid_job_urls

from app.api.v1.deps import require_api_key
from app.models.schemas import (
    MilkTypeInput,
    ParseAcceptedResponse,
    ParseJobRequest,
    RateMethodInput,
    WebhookPayload,
)
from app.services.pipeline import MAX_BYTES, parse_sources, process_documents_sync, run_parse_job
from app.services.preprocessor import ChartLimitError

router = APIRouter()


@router.post(
    "/parse",
    response_model=WebhookPayload | ParseAcceptedResponse,
    responses={202: {"model": ParseAcceptedResponse}},
    dependencies=[Depends(require_api_key)],
)
async def start_parse_job(
    payload: ParseJobRequest,
    background_tasks: BackgroundTasks,
    response: Response,
    mode: Literal["sync", "async"] = "async",
) -> WebhookPayload | ParseAcceptedResponse:
    """Keep the original webhook contract for callers that omit the mode."""
    if not valid_job_urls(get_settings().rate_chart_app_url, payload.webhook_url, payload.file_urls):
        raise HTTPException(422, "Expected 1–8 Dairy-Mate source links and its callback URL.")
    if mode == "sync":
        return await parse_sources(payload)
    response.status_code = status.HTTP_202_ACCEPTED
    background_tasks.add_task(run_parse_job, payload)
    return ParseAcceptedResponse(
        job_id=payload.job_id,
        status="QUEUED",
        message="Rate chart parsing initiated in background.",
    )


@router.post(
    "/parse-sync",
    response_model=WebhookPayload,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_api_key)],
)
async def parse_uploaded_files_sync(
    files: list[UploadFile] = File(...),
    job_id: str = Form(default="sync-preview"),
    dairy_id: int = Form(default=1),
    milk_type: MilkTypeInput = Form(default="AUTO"),
    method: RateMethodInput = Form(default="FAT_LR"),
) -> WebhookPayload:
    """
    Synchronous multipart upload endpoint for local testing, Swagger UI, and direct previews.
    """
    file_tuples: list[tuple[str, bytes]] = []
    if not 1 <= len(files) <= 8:
        raise HTTPException(422, "Upload 1–8 files.")
    remaining = MAX_BYTES
    for f in files:
        content = await f.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0:
            raise HTTPException(413, "Combined files exceed 4 MB.")
        file_tuples.append((f.filename or "upload.jpg", content))

    try:
        return await asyncio.to_thread(
            process_documents_sync, file_tuples, job_id, dairy_id, milk_type, method,
        )
    except ChartLimitError as exc:
        raise HTTPException(422, str(exc)) from exc

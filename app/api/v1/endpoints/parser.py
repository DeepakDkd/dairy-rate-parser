import asyncio
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile, status

from app.api.v1.deps import require_api_key
from app.models.schemas import (
    MilkTypeInput,
    ParseAcceptedResponse,
    ParseJobRequest,
    RateMethodInput,
    WebhookPayload,
)
from app.services.pipeline import process_documents_sync, run_parse_job

router = APIRouter()


@router.post(
    "/parse",
    response_model=ParseAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_api_key)],
)
async def start_parse_job(
    payload: ParseJobRequest,
    background_tasks: BackgroundTasks,
) -> ParseAcceptedResponse:
    """
    Queue an asynchronous multi-image or PDF rate chart parsing job.
    Immediately responds with 202 Accepted and posts extracted sections to webhook_url.
    """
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
    for f in files:
        content = await f.read()
        file_tuples.append((f.filename or "upload.jpg", content))

    return await asyncio.to_thread(
        process_documents_sync,
        file_tuples,
        job_id,
        dairy_id,
        milk_type,
        method,
    )

from __future__ import annotations

import asyncio
import gc
import json
import logging
from typing import Sequence

import httpx

from app.core.config import get_settings
from app.core.security import sign_webhook_payload
from app.models.schemas import (
    MilkTypeInput,
    ParseJobRequest,
    RateMethodInput,
    RateSection,
    WebhookPayload,
)
from app.services.grid_reconstructor import map_ocr_to_raw_page, reconstruct_sections
from app.services.ocr_extractor import get_ocr_extractor
from app.services.pdf_extractor import ExtractedRawPage, extract_pdf_tables, is_pdf_bytes
from app.services.preprocessor import preprocess_page_image
from app.services.validator import validate_section


MAX_BYTES = 4 * 1024 * 1024


async def _fetch_file_bytes(url: str, timeout: float, remaining: int) -> tuple[bytes, str]:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            data = bytearray()
            async for chunk in resp.aiter_bytes(65536):
                if len(data) + len(chunk) > remaining:
                    raise ValueError("Combined files exceed 4 MB")
                data.extend(chunk)
            return bytes(data), url


def process_documents_sync(
    files: Sequence[tuple[str, bytes]],
    job_id: str,
    dairy_id: int,
    milk_type: MilkTypeInput = "AUTO",
    method: RateMethodInput = "FAT_LR",
) -> WebhookPayload:
    """
    Synchronous CPU pipeline: process 1+ image/PDF byte payloads into a validated WebhookPayload.
    Runs inside a worker thread when invoked from async FastAPI handlers.
    """
    ocr = get_ocr_extractor()
    raw_pages: list[ExtractedRawPage] = []
    page_counter = 1

    for filename, data in files:
        if is_pdf_bytes(data, filename):
            digital_pages, scanned_imgs = extract_pdf_tables(data)
            for dp in digital_pages:
                dp.page_number = page_counter
                raw_pages.append(dp)
                page_counter += 1
            for img_bytes in scanned_imgs:
                table_roi, geometry = preprocess_page_image(img_bytes)
                raw_page = map_ocr_to_raw_page(page_counter, table_roi, geometry, ocr)
                raw_pages.append(raw_page)
                page_counter += 1
                del table_roi, geometry
                gc.collect()
        else:
            table_roi, geometry = preprocess_page_image(data)
            raw_page = map_ocr_to_raw_page(page_counter, table_roi, geometry, ocr)
            raw_pages.append(raw_page)
            page_counter += 1
            del table_roi, geometry
            gc.collect()

    resolved_method, axis_x, reconstructed = reconstruct_sections(
        raw_pages,
        requested_milk_type=milk_type,
        requested_method=method,
    )

    if not reconstructed:
        return WebhookPayload(
            job_id=job_id,
            dairy_id=dairy_id,
            status="FAILED",
            method="FAT_LR" if resolved_method not in ("FAT_LR", "FAT_SNF") else resolved_method,
            axis_x="LR" if axis_x not in ("LR", "SNF") else axis_x,
            source_pages=len(raw_pages),
            confidence_score=0.0,
            sections=[],
            warnings=[],
            error_message="No valid rate table rows could be extracted from the provided document(s).",
        )

    validated_sections: list[RateSection] = []
    all_warnings: list[str] = []
    section_confs: list[float] = []

    for sec in reconstructed:
        v_sec, sec_warnings, mean_conf = validate_section(sec)
        validated_sections.append(v_sec)
        all_warnings.extend(sec_warnings)
        section_confs.append(mean_conf)

    overall_conf = (
        round(sum(section_confs) / len(section_confs), 3) if section_confs else 0.0
    )

    return WebhookPayload(
        job_id=job_id,
        dairy_id=dairy_id,
        status="READY_FOR_REVIEW",
        method="FAT_LR" if resolved_method not in ("FAT_LR", "FAT_SNF") else resolved_method,
        axis_x="LR" if axis_x not in ("LR", "SNF") else axis_x,
        source_pages=len(raw_pages),
        confidence_score=overall_conf,
        sections=validated_sections,
        warnings=all_warnings,
        error_message=None,
    )


async def dispatch_webhook(payload: WebhookPayload, webhook_url: str) -> None:
    """POST parsed result back to Next.js webhook with HMAC signature and retries."""
    settings = get_settings()
    body = json.dumps(payload.model_dump(mode="json"), separators=(",", ":"), sort_keys=True).encode()
    signature = sign_webhook_payload(body, settings.rate_parser_secret_key)
    headers = {
        "Content-Type": "application/json",
        "X-Parser-Signature": signature,
    }

    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        for attempt in range(1, settings.webhook_max_retries + 1):
            try:
                resp = await client.post(webhook_url, content=body, headers=headers)
                if resp.is_success:
                    return
            except httpx.HTTPError:
                pass
            if attempt < settings.webhook_max_retries:
                await asyncio.sleep(2 ** (attempt - 1))
    logging.getLogger(__name__).error("Webhook delivery failed for job %s", payload.job_id)


async def parse_sources(job: ParseJobRequest) -> WebhookPayload:
    """Download the authorized files and parse them for either delivery mode."""
    settings = get_settings()
    try:
        fetched: list[tuple[str, bytes]] = []
        remaining = MAX_BYTES
        for idx, url in enumerate(job.file_urls, start=1):
            content, name = await _fetch_file_bytes(url, settings.http_timeout_seconds, remaining)
            remaining -= len(content)
            fetched.append((name or f"page_{idx}", content))

        return await asyncio.to_thread(
            process_documents_sync,
            fetched,
            job.job_id,
            job.dairy_id,
            job.milk_type,
            job.method,
        )
    except Exception as exc:
        # HTTP exceptions can include the full temporary download URL.
        logging.getLogger(__name__).error("Job %s failed (%s)", job.job_id, type(exc).__name__)
        return WebhookPayload(
            job_id=job.job_id,
            dairy_id=job.dairy_id,
            status="FAILED",
            method="FAT_LR" if job.method == "AUTO" else job.method,
            axis_x="SNF" if job.method == "FAT_SNF" else "LR",
            source_pages=len(job.file_urls),
            confidence_score=0.0,
            sections=[],
            warnings=[],
            error_message="Could not download or read the chart. Check the source files and retry.",
        )


async def run_parse_job(job: ParseJobRequest) -> None:
    await dispatch_webhook(await parse_sources(job), job.webhook_url)

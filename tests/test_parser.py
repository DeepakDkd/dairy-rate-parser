from pathlib import Path
import asyncio
import hashlib
import hmac
import io
import json

import httpx
import pypdfium2 as pdfium
import pytest
from PIL import Image
from app.core.config import Settings
from app.core.security import valid_job_urls
from app.models.schemas import WebhookPayload
from app.services.pipeline import dispatch_webhook, _fetch_file_bytes

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.services.grid_reconstructor import reconstruct_sections
from app.services.pdf_extractor import ExtractedRawPage
from app.services.preprocessor import ChartLimitError, check_dimensions, decode_image_bytes
from app.services.validator import validate_section
from main import app

client = TestClient(app)


def blank_pdf(pages=1, width=600, height=800):
    buf = io.BytesIO()
    with pdfium.PdfDocument.new() as doc:
        for _ in range(pages):
            doc.new_page(width, height).close()
        doc.save(buf)
    return buf.getvalue()


def test_dimensions_before_decode(monkeypatch):
    check_dimensions(4000, 4000)
    check_dimensions(6000, 1000)
    with pytest.raises(ChartLimitError):
        check_dimensions(4000, 4001)
    monkeypatch.setattr("cv2.imdecode", lambda *_: pytest.fail("decoded oversized image"))
    for fmt in ("PNG", "JPEG"):
        buf = io.BytesIO()
        Image.new("L", (6001, 10)).save(buf, fmt)
        with pytest.raises(ChartLimitError):
            decode_image_bytes(buf.getvalue())


def test_preview_limits_before_render(monkeypatch):
    monkeypatch.setattr(pdfium.PdfPage, "render", lambda *_a, **_kw: pytest.fail("rendered oversized PDF"))
    headers = {"Authorization": f"Bearer {get_settings().rate_parser_secret_key}"}
    for data in (blank_pdf(9), blank_pdf(width=2401), blank_pdf(width=1800, height=1800)):
        response = client.post("/api/v1/parse-sync", headers=headers, files={"files": ("chart.pdf", data)})
        assert response.status_code == 422


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_pdf_limit_in_both_modes(monkeypatch, mode):
    origin = "https://example.com"
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_chart_app_url", origin)
    callbacks = []

    async def fetch(*args):
        return blank_pdf(9), "chart.pdf"

    async def callback(payload, url):
        callbacks.append(payload.model_dump(mode="json"))

    monkeypatch.setattr("app.services.pipeline._fetch_file_bytes", fetch)
    monkeypatch.setattr("app.services.pipeline.dispatch_webhook", callback)
    response = client.post(f"/api/v1/parse?mode={mode}", json={
        "job_id": "oversize", "dairy_id": 1,
        "file_urls": [origin + "/api/rate-chart/source/1?signature=fixture"],
        "webhook_url": origin + "/api/rate-chart/webhook",
    }, headers={"Authorization": f"Bearer {settings.rate_parser_secret_key}"})
    assert response.status_code == (200 if mode == "sync" else 202)
    assert len(callbacks) == (0 if mode == "sync" else 1)
    result = response.json() if mode == "sync" else callbacks[0]
    assert result["status"] == "FAILED"
    assert "8 pages" in result["error_message"]


def test_callback_signs_exact_posted_bytes(monkeypatch) -> None:
    payload = WebhookPayload(
        job_id="check", dairy_id=1, status="FAILED", method="FAT_LR",
        axis_x="LR", source_pages=1, confidence_score=0.0, error_message="No rows ₹",
    )
    calls = []

    async def capture(self, url, *, content, headers):
        key = get_settings().rate_parser_secret_key.encode()
        assert headers["X-Parser-Signature"] == hmac.new(key, content, hashlib.sha256).hexdigest()
        assert "Authorization" not in headers
        assert json.loads(content) == payload.model_dump(mode="json")
        calls.append(url)
        return httpx.Response(200)

    monkeypatch.setattr(httpx.AsyncClient, "post", capture)
    asyncio.run(dispatch_webhook(payload, "https://example.invalid/callback"))
    assert calls == ["https://example.invalid/callback"]


def test_ocr_retries_initialization_and_reuses_engine(monkeypatch) -> None:
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock
    import numpy as np
    from app.services.ocr_extractor import OcrExtractor

    engine = Mock(return_value=[])
    factory = Mock(side_effect=[RuntimeError("model unavailable"), engine])
    monkeypatch.setitem(sys.modules, "rapidocr", SimpleNamespace(RapidOCR=factory))
    extractor = OcrExtractor()
    factory.assert_not_called()
    image = np.zeros((10, 10, 3), dtype=np.uint8)
    with pytest.raises(RuntimeError, match="model unavailable"):
        extractor.extract_boxes(image)
    assert extractor.extract_boxes(image) == []
    assert extractor.recognize_single_crop(image) == ("", 0.0)
    assert factory.call_count == 2
    params = factory.call_args.kwargs["params"]
    assert params["EngineConfig.onnxruntime.intra_op_num_threads"] == 1
    assert params["EngineConfig.onnxruntime.inter_op_num_threads"] == 1


def test_health_endpoint() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["version"] == app.version
    assert body["service"] == "dairy-rate-parser"


def test_parse_requires_valid_bearer_token() -> None:
    resp = client.post(
        "/api/v1/parse",
        json={
            "job_id": "job_1",
            "dairy_id": 1,
            "file_urls": ["https://example.com/rate1.jpeg"],
            "webhook_url": "https://example.com/webhook",
        },
    )
    assert resp.status_code == 401


def test_multi_page_combined_chart_reconstruction_and_per_section_validation() -> None:
    # Simulate rate2 uploaded BEFORE rate1 to confirm out-of-order stitching works
    page_2 = ExtractedRawPage(
        page_number=2,
        rows=[
            ["फेट प्रतिशत", "25", "26", "27", "28", "29", "30"],
            ["7.3", "58.09", "59.86", "59.86", "60.34", "61.09", "61.84"],
            ["7.4", "58.97", "60.68", "60.68", "61.22", "61.97", "62.72"],
        ],
        confidences=[[1.0] * 7] * 3,
        merged_rows=set(),
    )
    page_1 = ExtractedRawPage(
        page_number=1,
        rows=[
            ["फेट प्रतिशत", "25", "26", "27", "28", "29", "30"],
            ["गाय के दूध हेतु दर रु 300"],
            ["4.9", "35.78", "38.24", "39.99", "40.74", "41.49", "42.24"],
            ["5.0", "36.20", "38.60", "40.35", "41.10", "41.85", "42.60"],
            ["भैंस के दूध हेतु दर रुपये 820.00"],
            ["5.1", "37.29", "39.48", "40.23", "41.82", "41.82", "42.48"],
            ["5.2", "38.20", "40.36", "41.11", "42.64", "42.64", "43.36"],
        ],
        confidences=[[1.0] * 7, [1.0], [1.0] * 7, [1.0] * 7, [1.0], [1.0] * 7, [1.0] * 7],
        merged_rows={1, 4},
    )

    method, axis_x, sections = reconstruct_sections(
        [page_2, page_1], requested_milk_type="AUTO", requested_method="FAT_LR"
    )
    assert method == "FAT_LR"
    assert axis_x == "LR"
    assert len(sections) == 2

    cow_sec, cow_warn, _ = validate_section(sections[0])
    buf_sec, buf_warn, _ = validate_section(sections[1])

    assert cow_sec.milk_type == "COW"
    assert cow_sec.fat_range.min == 4.9
    assert cow_sec.fat_range.max == 5.0
    assert cow_sec.flagged_cells == []
    assert cow_warn == []

    # Notice 5.0 -> 5.1 dropped at LR 27 (40.35 -> 40.23), which MUST NOT be flagged
    assert buf_sec.milk_type == "BUFFALO"
    assert "5.1" in buf_sec.grid
    assert "7.4" in buf_sec.grid
    assert buf_sec.flagged_cells == []
    # Gap warning expected only because synthetic test omitted 5.3..7.2
    assert any("Missing Fat row" in w for w in buf_warn)


def test_outlier_spike_flagged_with_suggested_value() -> None:
    page = ExtractedRawPage(
        page_number=1,
        rows=[
            ["Fat", "25", "26", "27"],
            ["3.2", "28.64", "30.14", "32.87"],
            ["3.3", "29.06", "80.56", "33.23"],  # 80.56 is OCR spike (should be ~30.56)
            ["3.4", "29.48", "30.98", "33.59"],
        ],
        confidences=[[1.0] * 4] * 4,
        merged_rows=set(),
    )
    _, _, sections = reconstruct_sections([page], requested_milk_type="COW", requested_method="FAT_LR")
    validated, warnings, _ = validate_section(sections[0])

    assert len(validated.flagged_cells) == 1
    flagged = validated.flagged_cells[0]
    assert flagged.page == 1
    assert flagged.fat == 3.3
    assert flagged.x == 26.0
    assert flagged.value == 80.56
    assert flagged.suggested_value is not None
    assert abs(flagged.suggested_value - 30.56) < 0.5
    assert warnings


def test_parse_endpoint_accepts_multi_urls_with_valid_auth(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_chart_app_url", "https://example.com")

    async def noop_job(_job) -> None:
        return None

    monkeypatch.setattr("app.api.v1.endpoints.parser.run_parse_job", noop_job)

    resp = client.post(
        "/api/v1/parse",
        headers={"Authorization": f"Bearer {settings.rate_parser_secret_key}"},
        json={
            "job_id": "job_multi_1",
            "dairy_id": 1,
            "milk_type": "AUTO",
            "method": "FAT_LR",
            "file_urls": [
                "https://example.com/api/rate-chart/source/1?signature=fixture",
                "https://example.com/api/rate-chart/source/2?signature=fixture",
            ],
            "webhook_url": "https://example.com/api/rate-chart/webhook",
        },
    )
    assert resp.status_code == 202
    assert resp.json()["status"] == "QUEUED"


def test_sync_returns_result_without_webhook(monkeypatch) -> None:
    settings = get_settings()
    origin = "https://example.com"
    monkeypatch.setattr(settings, "rate_chart_app_url", origin)
    body = {
        "job_id": "direct", "dairy_id": 1,
        "file_urls": [origin + "/api/rate-chart/source/1?signature=fixture"],
        "webhook_url": origin + "/api/rate-chart/webhook",
    }
    headers = {"Authorization": f"Bearer {settings.rate_parser_secret_key}"}

    async def failed_download(*args):
        raise httpx.ReadTimeout("unavailable")

    async def unexpected_callback(*args):
        pytest.fail("sync must not deliver a webhook")

    monkeypatch.setattr("app.services.pipeline._fetch_file_bytes", failed_download)
    monkeypatch.setattr("app.services.pipeline.dispatch_webhook", unexpected_callback)
    url = "/api/v1/parse?mode=sync"
    assert client.post(url, json=body).status_code == 401
    response = client.post(url, headers=headers, json=body)
    assert response.status_code == 200
    assert response.json()["job_id"] == "direct"
    assert response.json()["status"] == "FAILED"
    assert "signature" not in response.text
    body["file_urls"] = ["https://other.invalid/file"]
    assert client.post(url, headers=headers, json=body).status_code == 422


def test_restrict_job_routes_and_count() -> None:
    origin = "https://example.com"
    callback = origin + "/api/rate-chart/webhook"
    source = origin + "/api/rate-chart/source/1?signature=fixture"
    assert valid_job_urls(origin, callback, [source] * 8)
    assert not valid_job_urls(origin, callback, [source] * 9)
    assert not valid_job_urls(origin, callback, ["file:///sample.jpeg"])
    assert not valid_job_urls(origin, callback, [source.replace("example.com", "other.invalid")])
    assert not valid_job_urls(origin, callback + "/extra", [source])
    assert not valid_job_urls("", callback, [source])


def test_production_requires_origin_and_key() -> None:
    origin = "https://example.com"
    def settings(key, host):
        return Settings(_env_file=None, environment="production", rate_parser_secret_key=key, rate_chart_app_url=host)
    with pytest.raises(ValueError):
        settings("dev-secret-key", origin)
    with pytest.raises(ValueError):
        settings("x" * 32, "http://example.com")
    assert settings("x" * 32, origin + "/").rate_chart_app_url == origin


def test_sync_combined_limit() -> None:
    resp = client.post("/api/v1/parse-sync",
        headers={"Authorization": f"Bearer {get_settings().rate_parser_secret_key}"},
        files=[("files", ("one.jpg", b"x" * (4 * 1024 * 1024))), ("files", ("two.jpg", b"x"))])
    assert resp.status_code == 413


def test_download_limits_and_redirects(monkeypatch) -> None:
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "/elsewhere"})
        return httpx.Response(200, content=b"1234")

    client_type = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client_type(
        transport=httpx.MockTransport(respond), **kwargs))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(_fetch_file_bytes("https://example.com/redirect", 1, 4))
    with pytest.raises(ValueError, match="Combined files"):
        asyncio.run(_fetch_file_bytes("https://example.com/chart", 1, 3))
    assert calls == ["/redirect", "/chart"]


def test_fat_axis_digit_misread_auto_healed() -> None:
    page = ExtractedRawPage(
        page_number=2,
        rows=[
            ["K 24", "25", "26", "27", "28", "29", "30"],
            ["9.7", "79.54", "79.96", "80.71", "81.46", "82.21", "82.95"],
            ["9.8", "80.36", "80.84", "81.59", "82.34", "83.09", "83.83"],
            ["9.6", "81.18", "81.72", "82.47", "83.22", "83.97", "84.71"],  # 9.9 misread as 9.6
            ["10.0", "82.00", "82.60", "83.35", "84.10", "84.85", "85.59"],
        ],
        confidences=[[1.0] * 7] * 5,
        merged_rows=set(),
    )
    _, _, sections = reconstruct_sections([page], requested_milk_type="BUFFALO", requested_method="FAT_LR")
    validated, warnings, _ = validate_section(sections[0])

    assert validated.x_values == [25.0, 26.0, 27.0, 28.0, 29.0, 30.0]
    assert "9.9" in validated.grid
    assert validated.grid["9.9"]["25"] == 81.18
    assert validated.flagged_cells == []
    assert warnings == []


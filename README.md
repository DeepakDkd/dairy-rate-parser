# Dairy Rate Parser (`dairy-rate-parser`)

FastAPI microservice for extracting milk procurement rate charts (**Fat × LR** or **Fat × SNF**) from multi-image phone photos, scanned sheets, and PDFs into sectioned JSON matrices.

## Local Setup

```powershell
cd dairy-rate-parser
.\.venv\Scripts\Activate.ps1
copy .env.example .env
uvicorn main:app --reload --port 8000
```

For a fresh installation, replace the example secret with the same private `RATE_PARSER_SECRET_KEY` used in Dairy-Mate's `.env.local`. Keep existing configured files when restarting. Set `RATE_PARSER_URL=http://127.0.0.1:8000` and `RATE_CHART_APP_URL=http://127.0.0.1:3000` in Dairy-Mate and run both services. Interactive OpenAPI docs are at `http://localhost:8000/docs`.

The parse endpoint requires bearer authentication. Callbacks to Dairy-Mate's `/api/rate-chart/webhook` use `X-Parser-Signature`, the lowercase HMAC-SHA256 hex digest of the raw JSON request bytes. Verify before decoding. Callback requests omit the bearer secret. Failed delivery retries with exponential backoff.

## Endpoints

- `GET /health` — Render keep-alive health probe
- `POST /api/v1/parse` — Async multi-image / PDF job (`file_urls[]`, `milk_type: AUTO|COW|BUFFALO`, `method: FAT_LR|FAT_SNF|AUTO`) returning `202 Accepted` and posting `sections[]` to `webhook_url`
- `POST /api/v1/parse-sync` — Synchronous multipart upload for local testing & direct inspection

## Running Tests

```powershell
python -m pytest tests -v
```

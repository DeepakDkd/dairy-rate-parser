# Dairy Rate Parser (`dairy-rate-parser`)

FastAPI microservice for extracting milk procurement rate charts (**Fat × LR** or **Fat × SNF**) from multi-image phone photos, scanned sheets, and PDFs into sectioned JSON matrices.

## Local Setup

```powershell
cd services/dairy-rate-parser
.\.venv\Scripts\Activate.ps1
copy .env.example .env
uvicorn main:app --reload --port 8000
```

Interactive OpenAPI docs: `http://localhost:8000/docs`

## Endpoints

- `GET /health` — Render keep-alive health probe
- `POST /api/v1/parse` — Async multi-image / PDF job (`file_urls[]`, `milk_type: AUTO|COW|BUFFALO`, `method: FAT_LR|FAT_SNF|AUTO`) returning `202 Accepted` and posting `sections[]` to `webhook_url`
- `POST /api/v1/parse-sync` — Synchronous multipart upload for local testing & direct inspection

## Running Tests

```powershell
python -m pytest tests -v
```

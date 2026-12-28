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
- `POST /api/v1/parse?mode=sync` — DairyMate's default. Returns the completed result as HTTP 200 JSON. The shared request still validates the app origin and webhook URL but sends no callback.
- `POST /api/v1/parse?mode=async` — Returns HTTP 202 and posts the signed result to `webhook_url`. Omitting the query parameter preserves this original API behavior.
- `POST /api/v1/parse-sync` — Synchronous multipart upload for local testing & direct inspection

Set `RATE_PARSER_MODE=sync` or `async` on the Next.js server and restart it. Use sync on request-based Cloud Run. Async requires a host that keeps background work running after the response.

Jobs accept up to eight pages total. Images, embedded scans and scanned page renders (180 dpi) are limited to 6000 pixels per side and 16 megapixels. Split longer PDFs or export smaller pages before retrying. Digital tables are extracted directly.

## Running Tests

```powershell
python -m pytest tests -v
```
(.venv) PS C:\D\project\dairy\dairy-rate-parser>python -m uvicorn main:app --reload --port 8000
INFO:     Will watch for changes in these directories: ['C:\\D\\project\\dairy\\dairy-rate-parser']
ERROR:    [WinError 10013] An attempt was made to access a socket in a way forbidden by its access permissions
(.venv) PS C:\D\project\dairy\dairy-rate-parser> 
## Deployment and integration checks

The Docker image defaults to `ENVIRONMENT=production`. Supply a private random `RATE_PARSER_SECRET_KEY` of at least 32 characters shared with Dairy-Mate, and the same `RATE_CHART_APP_URL` HTTPS origin on both services. Inject settings at runtime. The Docker build excludes local environment files. Python deployments outside Docker must explicitly set `ENVIRONMENT=production`.

Async jobs accept only Dairy-Mate source links under `/api/rate-chart/source/{id}` and the matching `/api/rate-chart/webhook`. Redirects and filesystem sources are unsupported. For local development leave the parser's `RATE_CHART_APP_URL` unset to allow a shared loopback origin. Use the multipart preview endpoint for local files. Both endpoints limit input to eight files and 4 MiB combined.

With this service running locally on port 8000, follow Phase 8 in the sibling Dairy-Mate repository's `docs/RATE_PARSER_SPEC.md` to exercise signed downloads, OCR, callback and seller pricing on a demo database.

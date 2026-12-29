# Dairy Rate Parser change history

Paths are relative to this repository. Match RATE IDs with the sibling `dairy-mate/CHANGELOG.md`. Run `git show --name-status <commit>` to inspect affected files.

## 2026-12-29

### RATE-18 · Added · Optional Lambda Function URL image

- **Before → after** — The Lambda build target includes AWS Lambda Web Adapter 1.0.1 with a health probe. Default Docker builds retain standalone Uvicorn. Use sync on Lambda and keep async on a background-capable host.
- **Where** — `Dockerfile` and manual deployment instructions in `README.md`.
- **Checks** — 17 Python tests passed. Both images built for linux/amd64. Offline Runtime API simulation with a read-only filesystem verified authentication, payload handling and 414/414 prices in direct and callback modes. Production-configured multipart calls took 26.38 s first and 23.03 s warm locally. Live AWS verification pending.

### RATE-17 · Verified · Local operation with deployment paused

- **Before → after** — Marked Cloud Run instructions as optional and guarded local setup against overwriting a configured environment. Existing Docker and parser behavior retained.
- **Where** — `README.md`. See DairyMate RATE-17 for storage and integration checks.
- **Checks** — 17 Python tests and both local DairyMate parser workflows passed. No cloud deployment.

### RATE-16 · Changed · Cloud Run preparation

- **Before → after** — Package only runtime code, pin the tested OCR engine and runtime, omit pytest and bytecode from the image, and run one Uvicorn worker with the injected port. Health now reports the app version. Replaced stale startup error output with PowerShell deployment instructions.
- **Where** — `Dockerfile`, `requirements.txt`, `main.py`, `app/api/v1/endpoints/health.py`, `tests/test_parser.py` and `README.md`.
- **Checks** — 17 tests and Docker pip check passed. Offline Linux amd64 at 1 CPU and 1 GiB returned 414/414 prices for multipart, direct and signed callback tests. Peak container memory reached 442.5 MiB. Compressed layers totaled 214 MiB. Cloud deployment and hosted verification pending.

### RATE-14 · Changed · Chart resource limits

- **Before → after** — Check image headers before OpenCV decoding, bound PDF pages and scan dimensions, and process scans one at a time in source order. Limit failures reach both delivery modes and multipart preview.
- **Where** — `app/services/{pipeline,preprocessor,pdf_extractor}.py`, `app/api/v1/endpoints/parser.py`, tests and README. See DairyMate RATE-14 for browser compression.
- **Checks** — 17 Python tests passed. Local OCR matched 414 reference prices on the sample pair, larger copies, Chrome outputs and a scanned PDF. A digital table matched 18 prices. Source downloads and callbacks were isolated.

## 2026-12-28

### RATE-13 · Added · Direct and webhook delivery

- **Before → after** — DairyMate can request the completed JSON during the HTTP request. Legacy clients keep the signed callback. Both paths use the same download, OCR and validation functions.
- **Where** — `app/api/v1/endpoints/parser.py`, `app/services/pipeline.py`, `tests/test_parser.py` and `README.md`.
- **Checks** — 13 Python tests passed. Both modes passed isolated PostgreSQL and Chrome verification with 414 matching rates. No migration.

### RATE-12 · Changed · CPU use during chart recognition

- **Before → after** — OpenCV and ONNX Runtime sized thread pools from the host. Both now use one thread per operation to reduce contention under CPU quotas. Recognition batches and missing-cell retries retain their existing behavior.
- **Where** — `app/services/preprocessor.py`, `app/services/ocr_extractor.py` and `tests/test_parser.py`.
- **Checks** — 12 tests passed. Docker runs at 0.1, 0.5, 1 and 2 vCPU with 512 MiB matched 414/414 prices on the JPEG pair and scanned PDF, and 18/18 on a digital table. At 1 vCPU the pair took 36.4 s including model initialization. The scan then took 41.1 s. Timings vary with host load.

## 2026-12-24

### RATE-11 · Removed · Unavailable PaddleOCR fallback

- **Before → after** — Removed the optional PaddleOCR import, backend and engine selector. RapidOCR loads on first use. A failed initialization keeps the original error and the next request can retry. Existing OCR_ENGINE settings are ignored.
- **Where** — `app/services/ocr_extractor.py`, `app/core/config.py`, `.env.example` and `tests/test_parser.py`.
- **Checks** — 12 tests passed including initialization failure, retry and engine reuse. Both RATE-02 sample JPEGs produced identical before and after grids with 114 cow and 300 buffalo prices and no flags. No dependency or database changes.

### RATE-10 · Changed · Phase 8 parser deployment checks

- **Before → after** — Version 1.1.0 restricts async jobs to Dairy-Mate source and callback routes. Removed filesystem downloads and redirect following. Both endpoints cap total file bytes and count. Production startup requires an HTTPS app origin and a private key of at least 32 characters.
- **Where** — `app/core/{config,security}.py`, `app/api/v1/endpoints/parser.py`, `app/services/pipeline.py`, `main.py`, Dockerfile, new `.dockerignore`, `.env.example`, README and `tests/test_parser.py`.
- **Checks** — 11 pytest tests and Dairy-Mate RATE-10 rollback flow passed. The local Docker image excluded the environment file and extracted 414 prices in two sections from both JPEGs. The Python process peaked at 403,080 KiB RSS in one run. Hosted deployment remains unverified.

### RATE-05 · Changed · Signed callbacks to Dairy-Mate

- **Before → after** — Serialize once and sign the exact bytes sent. The callback no longer forwards the bearer secret. Only a 2xx response confirms delivery. Failed downloads return a generic message to avoid exposing temporary source links.
- **Where** — `app/core/security.py`, `app/services/pipeline.py`, `tests/test_parser.py` and `README.md`. See RATE-05 in Dairy-Mate for dispatch and storage.
- **Checks** — Seven Python tests passed. Local FastAPI → Next.js callback stored both sections from the two-page sample. Production deployment untested.

### RATE-02 · Verified · Multi-page FAT × LR extraction

- **Inputs** — `../dairy-mate/public/data/rate1.jpeg` and `rate2.jpeg`, separately and together. Parser revision `337f1a6`. No service code changed.
- **Result** — RapidOCR returned 246 prices on page one and 168 on page two. The combined grid matched both individual runs, with 114 cow and 300 buffalo prices across LR 25–30. No cells were flagged. Six parser tests passed.
- **Follow-up** — 100 prices differ from Dairy-Mate's static tables. See RATE-02 in Dairy-Mate. These samples do not establish accuracy for other layouts, PDFs or SNF charts. Live webhook delivery was not tested.
- **Repeat** — From the parser root with its environment active, run `python -m pytest tests -q` and `python scripts/verify_samples.py ../dairy-mate/public/data/rate1.jpeg ../dairy-mate/public/data/rate2.jpeg`. The script prints a summary. To compare every price, inspect `process_documents_sync(...).sections`.

## 2026-12-06

### RATE-01 · Added · FastAPI parsing service

- **Before → after** — README plan in `4e7f35f` → working service in `337f1a6`. `main.py` loads the API routes. `app/api/v1/endpoints/parser.py` handles asynchronous URL jobs and synchronous uploads.
- **Flow** — `app/services/pipeline.py` extracts PDF tables or runs image preprocessing and OCR, then reconstructs and validates sections. `app/models/schemas.py` defines the result. Async jobs send a signed webhook. Dairy-Mate's receiver is pending.
- **Checks** — See RATE-02 for the tested scope. Tests live in `tests/test_parser.py`.

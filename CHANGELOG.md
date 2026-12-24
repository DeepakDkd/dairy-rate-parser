# Dairy Rate Parser change history

Paths are relative to this repository. Match RATE IDs with the sibling `dairy-mate/CHANGELOG.md`. Run `git show --name-status <commit>` to inspect affected files.

## 2026-12-24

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

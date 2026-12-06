# DocuPilot AI

DocuPilot turns invoice and receipt PDFs, scans, and photos into records that a finance team can verify and export. It extracts text locally, keeps the original beside the review form, and records changes from extraction through approval.

![DocuPilot invoice review with source evidence and editable fields](docs/invoice-review-preview.png)

## Features

- **Upload and extract** PDF, JPEG, PNG, and WebP files in batches. DocuPilot uses native PDF text when available and local RapidOCR for scans and images.
- **Verify against the original** with page highlights, editable fields and line items, live validation, and advisory duplicate checks. Reviewers can confirm when a receipt has no printed number.
- **Work through a review queue** using filters and previous/next navigation. Inspect saved field changes in the document’s revision history.
- **Export approved records** as CSV or Excel, or create a handoff ZIP with the originals, review report, and SHA-256 manifest.
- **Organize workspaces** with member roles, invitations, audit events, and recoverable trash.

## Quick start

**Requirements:** Git, Node.js 24, Python 3.12, and PowerShell for the Windows launcher.

```powershell
git clone https://github.com/Ayushhh69/DocuPilotAI.git
cd DocuPilotAI
./start.ps1
```

The launcher starts React, the FastAPI server, and a separate extraction worker. Open [DocuPilot](http://127.0.0.1:5173/), create a local workspace, and upload your first document. To try a fictional invoice without an account, open the [interactive sample review](http://127.0.0.1:5173/welcome#try-it) while the app is running.

### Docker

With Docker Compose installed, run this from the repository root:

```sh
docker compose up --build
```

Open [DocuPilot on port 8000](http://127.0.0.1:8000/). Compose runs the compiled frontend, API, and extraction worker. Use [the readiness endpoint](http://127.0.0.1:8000/api/v1/health/ready) to check the database, storage, and worker.

### Vercel Services

The root [Vercel configuration](vercel.json) serves React and FastAPI on one origin. The browser calls `/api/v1/` directly. The Vercel API entrypoint accepts uploads for manual review without an OCR worker.

```powershell
$env:ALLOWED_ORIGINS = 'http://localhost:8017'
npx vercel dev --local --listen 8017
```

For cloud deployments, configure PostgreSQL, private S3-compatible storage, secure cookies, allowed HTTPS origins and hosts, and account verification. Provision the database schema before enabling the API. Vercel Function payload limits also apply to uploads and exports.

## Architecture

| Layer | Stack |
| --- | --- |
| Web | React, TypeScript, Vite, PDF.js |
| API and extraction | Python, FastAPI, PyMuPDF, RapidOCR |
| Jobs | Database-backed queue with a separate worker, leases, and retries |
| Metadata | SQLite by default, optional PostgreSQL with SQLAlchemy and psycopg |
| Files | Local disk by default, optional private S3-compatible object storage |

Local metadata and files live under `data/`. [Configuration reference](.env.example) lists supported environment variables. Apply shared settings to both the API and worker. Python processes do not automatically load the example file. Extraction runs locally without sending invoice files to a hosted AI provider.

## Development

```powershell
npm ci
npm run test:web
npm run build

python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r apps/api/requirements.lock
./.venv/Scripts/python.exe -m unittest discover -s tests -v
```

| Directory | Contents |
| --- | --- |
| [`apps/web`](apps/web) | React interface and frontend tests |
| [`apps/api`](apps/api) | API, extraction worker, storage, and migrations |
| [`tests`](tests) | Backend tests and integration smoke tests |
| [`docs`](docs) | Feature documentation and operational runbooks |

## Documentation

- [Batch uploads](docs/uploads.md), [live review](docs/live-review.md), [line-item extraction](docs/line-items.md), [duplicate checks](docs/duplicate-invoices.md), and [GSTIN checks](docs/gstin-checks.md)
- [Reviewed handoff packs](docs/reviewed-handoff.md) and [artifact integrity](docs/storage-integrity.md)
- [PostgreSQL](docs/postgresql.md), [S3-compatible storage](docs/object-storage.md), and [database migrations](docs/schema-upgrades.md)
- [Operational runbooks](docs/runbooks.md), [observability](docs/observability.md), and [production progress](docs/production-progress.md)
- [Original architecture proposal](DocuPilot_AI_Architecture.md) and [STAIR assessment](docs/stair-assessment.md)

## Project status

DocuPilot is under active development. Extraction creates a draft that a person reviews before approval and export. The default development quota is 300 uploaded pages per workspace. Billing and live email delivery are disabled. See the [production progress log](docs/production-progress.md) for validation evidence and outstanding deployment work.

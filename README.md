# DocuPilot AI

A React/TypeScript invoice workspace for accounting firms, distributors and finance teams, backed by FastAPI and local CPU OCR. Billing and live email delivery remain disabled by user choice. This is an actively developed application; hosted production readiness is not yet established.

## Run locally

Use Node 24 and Python 3.12. From the repository root in PowerShell:

    ./start.ps1

The launcher installs Python dependencies, starts the API and separate extraction worker, and serves React at http://127.0.0.1:5173. Keep development services on loopback.

For the compiled single-service website, build with npm run build, start .venv/Scripts/python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000 --no-access-log, and run .venv/Scripts/python -m apps.api.worker in another terminal. Open http://127.0.0.1:8000. Alternatively, docker compose up --build starts the packaged API/worker pair on loopback port 8000.

The default uses SQLite and private local files under data. Supply environment variables to both API and worker; .env.example documents them but is not automatically loaded. Never enable DOCUPILOT_INLINE_JOBS outside integration tests.

## Customer workflows

- The public invoice walkthrough at `/welcome#workflow` works with the keyboard. The public page uses a viewport-wide ShaderGradient background with a static fallback for reduced motion or unavailable WebGL. To use a published Unicorn Studio scene, set `UNICORN_PROJECT_ID` to its embed ID in the API process environment and restart the API.
- The document table supports quick edits to supplier name, invoice number, and date on drafts. It checks the values before saving and keeps the invoice in Needs review. Selecting documents opens an action tray. The live workflow counters filter the table by processing state.
- Public landing and sign-in messaging explains retyping invoice PDFs, checking uncertain numbers and separating client handoffs. Audience selection covers accounting firms, distributors and finance teams, with customer type saved at signup. The public /welcome page renders while account lookup is pending; its account-creation link opens the signup form.
- Password-hashed accounts, expiring HttpOnly sessions, profile menu, password changes and session revocation. Verification/recovery flows exist; email send controls remain disabled while unconfigured.
- Shared database-backed authentication budgets survive API restarts and multiple instances, with per-IP/action and account-identifier limits, fail-closed errors and a sign-in retry countdown. See [limits and proxy requirements](docs/auth-protection.md).
- Independent workspaces, up to twenty owned workspaces per account, member roles, manually shared email-bound invitation codes, switching and member removal. Stale workspace writes are rejected.
- PDF/JPEG/PNG uploads with signature, size and page limits; native extraction followed by local RapidOCR when needed. No invoice is sent to an external AI provider.
- A batch upload queue with measured transfer progress, per-file errors, pause/resume and safe retries. Closing the panel keeps this tab uploading; workspace switches clear its queue. See [upload behavior and retry limits](docs/uploads.md).
- Search, status/date filters, sorting, saved views, bulk retry/trash, overview metrics and review queues. Amount sorting compares raw values across currencies without conversion.
- Shared workspace preferences for light/dark/system appearance, density, display-date locale, date range, fallback currency, CSV delimiter and export format. Currency preferences do not convert money.
- Versioned review, actor-attributed audit events, safe CSV/XLSX exports, saved export search/filter/pagination and repeat downloads.
- Recoverable trash and administrator-confirmed permanent document deletion, with durable retry after interrupted storage removal.

## Review and source evidence

Fields and line items save together through PATCH /api/v1/documents/{id}/review. New uploads detect simple native/OCR item tables. Complete rows that reconcile with the extracted subtotal populate the review draft; incomplete or mismatched rows remain optional suggestions. Missing quantities are never inferred. Each detected row links to its original page/region even after editing or deleting other rows. Approval still requires human review. See [line-item behavior and limits](docs/line-items.md). One version check protects the whole draft. Approval, revision history and audit records commit in the same metadata transaction. Failed approval leaves stored data unchanged and keeps the browser draft available. Unsaved closes require confirmation.

Live draft checks update after a typing pause without saving. Fix controls focus invalid fields or row cells, and a check timeout/retry keeps edits available. Saved checks and unchecked drafts are clearly distinguished. An in-app Keep editing / Discard changes prompt protects closing a dirty review. See [live review behavior and limits](docs/live-review.md).

Checks cover required fields, real calendar dates, bounded nonnegative decimal notation, subtotal plus tax, entered rows versus subtotal and an optional offline GSTIN shape/check digit. Invalid entered GSTIN values block approval and new exports; blank values remain unchecked. Registration status, identifier components, state allocation and supplier ownership are not verified. See [GSTIN check behavior and limits](docs/gstin-checks.md). Dates accept day-first DD/MM/YYYY (also day-first dash/dot separators) or ISO YYYY-MM-DD, with four-digit years. Display locale does not reinterpret invoice dates. Amounts accept up to fourteen whole digits and four decimal places, without symbols, commas or exponent notation. Missing optional amounts/items remain explicitly unchecked. These checks do not prove that extracted values match the original.

The review panel can compare current invoice identity with other active workspace invoices, then expand another original without leaving the draft. Matches are advisory and do not block approval or change records. See [duplicate comparison behavior and limits](docs/duplicate-invoices.md).

Field source buttons jump to the recorded page and highlight its original region. Highlights stay aligned through zoom, page rotation, cropping and PDF UserUnit scaling. Changing a field does not change its extraction evidence. OCR highlights identify detected regions, which may include a full line; they do not establish recognition accuracy. Source text remains available beside the field.

New records store normalized display regions and native/OCR provenance. Older PDF rectangles are supported when the original contains sufficient native text. Older images/scanned PDFs without reliable regions fall back to page-only evidence. Missing fields have no extraction evidence.

The original renders locally with PDF.js navigation, zoom, page text and retry controls. Workers, fonts, character maps and decoders are bundled by prebuild/predev; invoice bytes stay within the browser and authenticated API. Rendering caps canvas resolution and releases workers on exit. The implementation follows [Mozilla PDF.js examples](https://mozilla.github.io/pdf.js/examples/); coordinate behavior is documented by [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/page.html).

## Exports and deletion

The export center creates CSV/Excel files from all approved invoices, independently of old table selections. Reviewed handoff ZIPs let reviewers choose a smaller approved batch and package its CSV, unchanged originals, source-linked review report and SHA-256 manifest. Clear batch, filename search and individual checkboxes support the 32 MiB content limit. See [handoff behavior and limits](docs/reviewed-handoff.md). Table export uses approved members of the selection. Viewers may download saved exports but cannot create them. GET /api/v1/exports/page supports literal ID/date search, file type, offset and limit, and returns the active workspace ID. Search dates use stored ISO text such as 2026-11-15.

CSV retains its first nine invoice columns and appends a `line_items` JSON column. XLSX includes an additional `Line items` sheet. Both contain the current reviewed rows and exact decimal products, without internal source metadata. Exports are capped at 32 MB; invalid legacy approvals require re-review. Consumers expecting exactly nine CSV columns must adapt.

Artifact creation precedes export history/audit writes in one metadata transaction, so storage failure cannot create a false success record. A storage write followed by database commit failure can still leave an orphan; reconciliation remains open. Existing saved exports remain snapshots after source invoices change or are deleted.

Owners/admins can permanently delete trashed documents in Settings → Storage after typing DELETE. Deletion intent commits before storage removal; pending deletion cannot be restored and can be retried idempotently. Completion removes the current original, fields, revisions and jobs while keeping redacted usage/audit identity. Existing exports, downloads, backups and historical object versions are separate copies and are not erased by this action. This is not certified secure-media erasure.

Usage is currently a 300-page lifetime development quota per workspace, including trash and purged records. Billing is disabled.

## Storage and worker operations

Jobs persist before upload completion. Workers claim leased jobs, run each extraction in a subprocess with a 120-second timeout, recover expired leases up to three attempts, and fence stale results. Graceful shutdown retires worker heartbeats. SQLite uses single-host service locks; PostgreSQL supports shared jobs and heartbeats across processes. This is a durable database queue, not the Redis/RQ architecture originally proposed.

DATABASE_URL enables SQLAlchemy/psycopg PostgreSQL metadata with a trusted schema per workspace. OBJECT_STORAGE=s3 enables private S3-compatible originals/exports; existing records retain their backend. The live/default app remains SQLite/local; no customer workspace was moved to PostgreSQL. See [PostgreSQL setup/migration](docs/postgresql.md), [object storage](docs/object-storage.md), and [operations/restore drills](docs/runbooks.md).

Request IDs, structured diagnostic logs and optional operator-token metrics support request investigation. Background read-only snapshots add aggregate job states, oldest queued timestamps, expired leases and worker heartbeat records, with explicit sample success/freshness. Metrics are disabled by default and separate from customer sessions. Request counters are per API process; processing gauges cover the shared fleet and must not be summed across replicas. See [observability behavior and limits](docs/observability.md).

Readiness checks database, storage, disk and worker state. The offline backup CLI supports locked SQLite/local snapshots with SHA-256 manifests, refuses overwrites, verifies integrity and invalidates restored sessions/account links. PostgreSQL/remote artifacts require coordinated provider-native backups. Production configuration requires secure cookies, explicit HTTPS origins and allowed hostnames; these guards do not establish hosted readiness.

## Verification

    npm ci
    npm run test:web
    npm run build
    ./.venv/Scripts/python.exe -m pip install -r apps/api/requirements.lock
    ./.venv/Scripts/python.exe -m unittest discover -s tests -v
    ./.venv/Scripts/python.exe tests/evidence_geometry_smoke.py

Current automated evidence (18 November 2026): 148 backend tests pass on Windows and Linux, 98 React tests pass, and the production build passes. Nineteen HTTP release checks pass against the isolated PostgreSQL/S3/API/two-worker stack, and fourteen PostgreSQL checks include read-only processing and storage snapshots. Eight PostgreSQL schema checks, eleven import checks and eleven S3 checks verify the new artifact-integrity policy. Earlier geometry checks compare eight actual PyMuPDF/PDF.js coordinate cases and independent pixel positions on rotated/cropped/scaled pages. Earlier browser checks verified source highlights, row editing/restoration, a missing OCR quantity, approval, actual CSV/XLSX downloads and mobile/light/dark layouts. Current browser checks additionally verify the prepared sample correction/approval/CSV download, calculator edits, selectable handoff creation and saved ZIP download, and narrow-screen source navigation. Downloaded handoff hashes and unchanged source bytes were independently checked. Fixtures are synthetic; this is not a representative invoice-accuracy or capacity benchmark.

Earlier two-API admission/restart, schema/import, object-storage, restore and multi-worker outage checks are recorded in the runbooks and chronological [production progress](docs/production-progress.md). Four current operator-metrics HTTP checks and an actual response-to-container-log correlation check pass, including a fresh processing snapshot. CI is defined but no hosted CI execution is claimed. The public landing/sample and handoff views were inspected on desktop and mobile. Duplicate-panel and Team visual inspection remains pending; React tests cover their functional controls and routes.

## Remaining production work

Hosted TLS/provider permissions and recovery validation; edge abuse protection and trusted-proxy validation; OS-level parser/resource isolation; worker/queue telemetry, log-pipeline operations and alert ownership; complete retention, object-version and orphan reconciliation; broader multilingual/complex-table, discount and tax-column extraction; live GSTIN registration verification; calibrated confidence and a permissioned invoice benchmark; sustained load and security testing remain open. OIDC/MFA, webhooks and ERP connectors are not implemented. Billing and email delivery are intentionally disabled.

Versioned Alembic migrations now cover accounts and tenant databases, with checksum validation, transactional upgrades and production checks. See the [offline upgrade procedure and rollback limits](docs/schema-upgrades.md).

The [architecture](DocuPilot_AI_Architecture.md) remains a proposed target; [production progress](docs/production-progress.md) records actual evidence and gaps. The [STAIR assessment](docs/stair-assessment.md) covers the referenced paper. Local synthetic checks do not prove complete production readiness.

Stored originals and exports now have database-backed integrity checks, with explicit unverified enrollment for older files and a read-only workspace inventory command. See [storage integrity and upgrade behavior](docs/storage-integrity.md).

## Product demonstration and launch materials

Try `/welcome#try-it` for a prepared fictional review with a real CSV download and sample PDF. The calculator at `/welcome#estimate` uses visitor assumptions, including scenarios that add time. See [reviewed handoff details](docs/reviewed-handoff.md) and [unpublished campaign drafts](docs/launch-copy.md). No campaign has been published or purchased. The current local compiled UI runs at http://127.0.0.1:8010/ with a separate extraction worker.

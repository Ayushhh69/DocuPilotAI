# DocuPilot AI — Complete Project Architecture

**Version:** 1.0 | **Status:** Proposed architecture | **Product:** Multi-tenant B2B SaaS

## 1. Executive summary

DocuPilot AI converts supplier invoices, purchase orders, delivery notes, and other business PDFs/images into validated, structured data. Users upload documents, automated workers extract fields and line items with deterministic PDF parsing, OCR, and optional vision-language models (VLMs), and reviewers correct uncertain results before exporting CSV/XLSX or consuming an API.

**Initial wedge:** Indian accounting firms and distributors processing supplier invoices. Avoid trying to support every document type in the MVP. Target 300-page and 1,000-page monthly plans only after benchmarking processing costs.

### Success criteria
- First usable extraction within 60 seconds for a typical 1–3-page invoice (target, not guarantee).
- Field-level confidence and evidence for every critical extracted value.
- No export of unapproved data unless explicitly configured.
- Tenant isolation, audit logs, retention/deletion, and usage metering from day one.
- Track extraction accuracy, manual correction time, and cost per processed page.

## 2. Scope

### MVP
1. Organization signup, user authentication, and roles.
2. Upload PDF/JPEG/PNG, with file type/size/page limits.
3. Asynchronous processing with status updates.
4. Invoice extraction: supplier name, GSTIN, invoice number/date, currency, line items, subtotal, taxes, and total.
5. Validation and human review with source-page evidence.
6. CSV/XLSX export and document history.
7. Usage metering, simple subscription limits, audit events.

### Later phases
Purchase orders, delivery notes, cross-document reconciliation, Tally/Zoho/ERP connectors, custom templates, webhooks, multilingual documents, customer-defined extraction schemas, API access, SSO, and enterprise controls.

### Non-goals for MVP
Autonomous accounting entries, tax/legal advice, guaranteed OCR accuracy, complex custom model training, and unrestricted third-party integrations.

## 3. High-level system architecture

```mermaid
flowchart TD
    U[Browser / Customer] --> CDN[CDN + HTTPS]
    CDN --> WEB[React + TypeScript SPA]
    WEB --> API[FastAPI API]
    API --> AUTH[Auth + RBAC]
    API --> PG[(PostgreSQL)]
    API --> OBJ[(S3-compatible Object Storage)]
    API --> REDIS[(Redis Queue)]
    REDIS --> WORKER[Python Extraction Workers]
    WORKER --> PDF[PyMuPDF / Native Text]
    WORKER --> OCR[PaddleOCR]
    WORKER --> VLM[Configurable VLM Provider]
    WORKER --> VALIDATE[Schema + Business Validation]
    VALIDATE --> PG
    WORKER --> OBJ
    API --> EXPORT[CSV/XLSX Generator]
    EXPORT --> OBJ
    API --> BILL[Billing Provider]
    API --> OBS[Metrics / Logs / Traces]
    WORKER --> OBS
```

**Trust boundaries:** Browser is untrusted; API verifies identity and tenant membership; workers process untrusted documents in isolated, resource-limited environments; external model providers receive document content only under customer-approved processing terms.

## 4. Technology decisions

| Layer | Technology | Rationale |
|---|---|---|
| Frontend | React, TypeScript, Vite, Tailwind, TanStack Query | Fast SPA and typed API integration |
| API | Python 3.12, FastAPI, Pydantic v2 | Strong document/ML ecosystem and typed contracts |
| Primary DB | PostgreSQL + Alembic + SQLAlchemy | Relational tenant, billing, document, review and audit data |
| Async queue | Redis + RQ (MVP) | Simple retries and background extraction |
| Object store | S3-compatible bucket | Durable encrypted original and derived artifacts |
| PDF text/rendering | PyMuPDF | Native text extraction, page rendering and coordinates |
| OCR | PaddleOCR | Text detection and recognition for scans |
| Model inference | Provider abstraction for VLM/LLM | Switch providers and track quality/cost |
| Excel export | openpyxl; CSV stdlib | Spreadsheet export |
| Auth | Managed OIDC provider or secure session-based auth | Avoid building password infrastructure unnecessarily |
| Payments | Indian-market-compatible subscription provider | Billing, invoices and webhook reconciliation |
| Monitoring | OpenTelemetry + structured logs + error tracking | Debug latency, failures and costs |
| Deployment | Docker; managed Postgres/Redis/object storage | Minimize operational overhead |

For the initial ₹2,000–₹10,000 budget, use low-cost managed tiers and API-based inference; do not self-host a GPU VLM. Validate provider pricing, data residency and contractual terms before production.

## 5. Component responsibilities

### 5.1 Frontend
Routes:
- `/login`, `/signup`, `/onboarding`
- `/app/documents` — list, filters, statuses
- `/app/documents/:id` — side-by-side PDF viewer and editable fields
- `/app/upload` — multi-file upload and progress
- `/app/exports` — export history
- `/app/settings/members`, `/app/settings/billing`, `/app/settings/retention`

Use generated OpenAPI TypeScript types; TanStack Query for server state; Zod for form validation; route-level error boundaries; accessible keyboard-driven review. Never store long-lived access tokens in localStorage.

### 5.2 API service
- Authenticate requests; resolve organization membership and role.
- Issue short-lived presigned upload/download URLs or proxy uploads for MVP.
- Validate file metadata, create document and job records, enqueue tasks.
- Expose extraction results, review edits, approvals, exports, usage and audit history.
- Verify payment-provider webhook signatures; handle duplicate events idempotently.
- Apply rate limits, tenant quotas and per-user authorization.

### 5.3 Extraction workers
Separate CPU-intensive processing from API processes. Workers read document IDs from Redis, fetch originals from object storage, perform extraction, save intermediate artifacts and final candidate fields, and mark jobs ready for review. Jobs must be idempotent and retry-safe.

### 5.4 Object storage
Private buckets/prefixes for `originals/`, `rendered/`, `extractions/`, and `exports/`. Use random opaque object keys, encryption at rest, scoped service identities, short-lived download links, lifecycle policies and deletion propagation. Never trust a client-supplied object key for access control.

## 6. End-to-end document processing flow

```mermaid
sequenceDiagram
    participant User
    participant UI as React UI
    participant API as FastAPI
    participant DB as PostgreSQL
    participant S3 as Object Storage
    participant Q as Redis/RQ
    participant W as Worker
    participant AI as OCR/VLM
    User->>UI: Upload invoice
    UI->>API: POST /documents/initiate
    API->>DB: Create document + upload intent
    API-->>UI: Upload URL + document ID
    UI->>S3: Upload file
    UI->>API: POST /documents/{id}/complete
    API->>S3: Verify object and metadata
    API->>DB: Mark queued; create job
    API->>Q: Enqueue job ID
    Q->>W: Deliver job
    W->>S3: Fetch and inspect PDF
    W->>AI: OCR / optional VLM extraction
    AI-->>W: Candidate fields + evidence
    W->>DB: Save extraction + validations
    W->>DB: Mark review_required
    UI->>API: Poll job/document status
    API-->>UI: Extraction results
    User->>UI: Correct and approve
    UI->>API: PATCH fields; POST approve
    API->>DB: Save revisions + audit trail
    User->>UI: Export
    UI->>API: POST /exports
    API->>S3: Write generated export
    API-->>UI: Short-lived download URL
```

**Important reliability detail:** a DB transaction and Redis enqueue are not atomic. Use a transactional outbox (recommended) or a periodic sweeper that re-enqueues stranded `queued` jobs. Deduplicate with unique job keys.

## 7. Extraction pipeline (detailed)

1. **Intake:** Verify MIME by file signatures, file size/page count, password protection, virus scan where available, and tenant quota. Reject executable/polyglot files and malformed documents.
2. **Normalize:** Convert to page images at bounded DPI; preserve original; record page dimensions, orientation and content hash. Enforce CPU, memory, page and time limits.
3. **Native PDF extraction:** Use PyMuPDF for selectable text, blocks and bounding boxes.
4. **OCR fallback:** Detect low-text/scanned pages and run PaddleOCR, retaining words, boxes and page numbers.
5. **Classification:** MVP supports invoice vs unsupported; add other classes later.
6. **Structured extraction:** Rule-based parsing for predictable fields; send necessary page text/images to a VLM when rules fail or tables are complex. Require strict JSON schema output; do not accept model text as executable instructions.
7. **Normalization:** Parse dates, amounts, currency, GSTIN format and line items. Preserve raw values alongside normalized values.
8. **Validation:** Verify `sum(qty * unit_price)` within rounding tolerance; subtotal + tax ≈ total; date sanity; duplicate invoice candidate; GSTIN checksum/format where applicable. A format check does not establish tax registration validity.
9. **Confidence and routing:** Use calibrated, field-specific scores derived from extraction evidence, model agreement and validation checks; label low-confidence fields for human review. Do not treat an LLM's self-reported confidence as calibrated probability.
10. **Persist:** Save extraction version, source provenance, field-level evidence, model version, token usage, latency and validation flags.
11. **Review and approval:** Show source PDF with highlight overlays; record editor and before/after values. Require approval before final export by default.

### Extraction contract example

```json
{
  "schema_version": "invoice.v1",
  "document_type": "invoice",
  "fields": {
    "invoice_number": {
      "raw": "INV-1029",
      "value": "INV-1029",
      "confidence": 0.94,
      "evidence": [{"page": 1, "bbox": [120, 82, 280, 105], "text": "Invoice # INV-1029"}]
    },
    "invoice_total": {
      "raw": "₹11,800.00",
      "value": "11800.00",
      "currency": "INR",
      "confidence": 0.91,
      "evidence": [{"page": 1, "bbox": [420, 690, 540, 714]}]
    }
  },
  "line_items": [],
  "validation_flags": [],
  "requires_review": true
}
```

Coordinates must specify a consistent system (e.g. page-space points, origin top-left) and page rotation. The example values are illustrative, not actual model outputs.

## 8. Database design

All tenant-owned tables include `organization_id` and are queried with explicit tenant scope. Consider PostgreSQL Row Level Security as defense-in-depth; still enforce access checks in the API. Use UUID primary keys and UTC timestamps.

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ MEMBERSHIPS : has
    USERS ||--o{ MEMBERSHIPS : joins
    ORGANIZATIONS ||--o{ DOCUMENTS : owns
    DOCUMENTS ||--o{ PROCESSING_JOBS : processed_by
    DOCUMENTS ||--o{ EXTRACTIONS : produces
    EXTRACTIONS ||--o{ FIELD_REVISIONS : edited_by
    DOCUMENTS ||--o{ APPROVALS : receives
    ORGANIZATIONS ||--o{ EXPORTS : creates
    ORGANIZATIONS ||--o{ SUBSCRIPTIONS : subscribes
    ORGANIZATIONS ||--o{ USAGE_EVENTS : meters
    ORGANIZATIONS ||--o{ AUDIT_EVENTS : records
```

### Suggested tables

| Table | Key columns |
|---|---|
| `organizations` | id, name, plan_id, retention_days, created_at |
| `users` | id, identity_provider_subject, email, created_at |
| `memberships` | id, organization_id, user_id, role (`owner/admin/reviewer/viewer`) |
| `documents` | id, organization_id, original_filename, mime_type, object_key, sha256, page_count, status, uploaded_by, created_at, deleted_at |
| `processing_jobs` | id, organization_id, document_id, pipeline_version, status, attempts, error_code, started_at, completed_at, idempotency_key |
| `extractions` | id, organization_id, document_id, job_id, schema_version, result_jsonb, model_id, confidence_summary, created_at |
| `field_revisions` | id, organization_id, extraction_id, json_path, old_value, new_value, changed_by, changed_at |
| `approvals` | id, organization_id, document_id, extraction_id, approved_by, approved_at |
| `exports` | id, organization_id, created_by, format, object_key, status, created_at, expires_at |
| `subscriptions` | id, organization_id, provider, external_subscription_id, status, period_start, period_end |
| `usage_events` | id, organization_id, document_id, kind, units, billable_period, dedupe_key, created_at |
| `audit_events` | id, organization_id, actor_id, action, resource_type, resource_id, metadata_jsonb, created_at |
| `outbox_events` | id, event_type, payload_jsonb, published_at, created_at |

**Indexes:** `(organization_id, created_at DESC)` on documents and audit events; unique `(organization_id, sha256)` only if duplicate uploads should be disallowed (otherwise use as a non-unique lookup); unique `(organization_id, idempotency_key)` on jobs; unique `usage_events.dedupe_key`. Store monetary values as decimal/numeric, never binary floats.

### Status model
`upload_pending → uploaded → queued → processing → review_required → approved → exported`.
Failure branches: `upload_failed`, `processing_failed`, `rejected`; `exported` can be an event rather than a terminal document state so repeated exports remain possible. Enforce transitions server-side.

## 9. API design (v1)

Base path: `/api/v1`. JSON error format includes `code`, `message`, `request_id`, and optional field errors.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/documents/initiate` | Validate metadata and create upload intent |
| POST | `/documents/{id}/complete` | Verify uploaded object and enqueue processing |
| GET | `/documents` | Paginated, tenant-filtered list |
| GET | `/documents/{id}` | Metadata, status and review summary |
| GET | `/documents/{id}/extractions/latest` | Candidate fields and evidence |
| PATCH | `/documents/{id}/fields` | Apply optimistic-lock-protected edits |
| POST | `/documents/{id}/approve` | Approve a specific extraction version |
| POST | `/documents/{id}/retry` | Retry eligible failed processing |
| DELETE | `/documents/{id}` | Soft-delete and schedule object purge |
| POST | `/exports` | Request CSV/XLSX for approved documents |
| GET | `/exports/{id}` | Export status and authorized download URL |
| GET | `/usage` | Period usage and limits |
| GET | `/organization/members` | Member list |
| POST | `/organization/invitations` | Invite users (admin/owner) |
| POST | `/billing/checkout` | Create provider checkout session |
| POST | `/webhooks/billing` | Signed provider callback |
| GET | `/health/live`, `/health/ready` | Service health |

Use cursor pagination, `Idempotency-Key` for create/complete/export endpoints, and version/ETag checks for concurrent review edits. Return `202 Accepted` for asynchronous operations.

## 10. Authentication, authorization and tenancy

- Use OIDC with secure HttpOnly, SameSite cookies and CSRF protection for cookie-authenticated state changes, or another well-reviewed managed auth setup.
- Roles: **owner** (billing/deletion), **admin** (members/settings), **reviewer** (edit/approve/export), **viewer** (read permitted documents).
- Every document, extraction, export and object-storage request must be scoped to the active organization.
- Verify active membership on every API request; never accept `organization_id` from the browser as sufficient proof of authorization.
- For multi-org users, switch active organization explicitly and re-check role.
- Do not include sensitive invoice text, API keys or raw document content in logs.

## 11. Security, privacy and compliance

- TLS in transit; encryption at rest; secrets in a managed secret store, never Git.
- Presigned upload URLs restricted by content length/type where supported, with server-side post-upload verification.
- Antivirus scanning, PDF parsing sandbox/resource caps, outbound network restrictions and dependency patching.
- Protect against prompt injection in uploaded documents: document content is data, not instructions; allowlisted tools only; structured-output schema validation; no autonomous external actions.
- Tenant isolation tests; least-privilege storage/database credentials; per-tenant quotas; audit logging.
- Explicit retention and deletion policies for originals, rendered images, extracted fields, backups and model-provider data. Clearly document backup deletion lag.
- Obtain customer consent and contracts for processing confidential financial documents. Assess applicability of India's DPDP framework and other obligations with counsel; do not claim compliance merely from using encryption.
- Choose model vendors with acceptable data retention, training-use, location and subprocessors policies. Prefer no-training API terms where available.
- Avoid storing full payment-card details; rely on payment provider hosted flows.

## 12. Reliability and operations

- **Retries:** Exponential backoff with jitter for transient errors; no retries for invalid/password-protected files without user intervention.
- **Dead-letter:** Mark exhausted jobs failed and allow audited manual retry.
- **Idempotency:** Stable job key, extraction version and usage event dedupe key prevent duplicate charges.
- **Concurrency:** Per-tenant queue fairness and global rate limits for external model APIs.
- **Timeouts:** Per-page OCR/model timeout and overall job deadline; handle cancellation.
- **Recovery:** DB backups with tested restore; object versioning or backups based on cost; periodic orphan upload/job cleanup.
- **Monitoring:** Request latency, queue age, extraction success rate, OCR/VLM failures, human correction rate, p95 processing time, cost/page, export errors and tenant quota consumption.
- **Alerting:** Queue stalled, high failure rates, billing webhook failures, storage access anomalies and cost spikes.

## 13. Deployment architecture

### MVP
```mermaid
flowchart LR
    B[Browser] --> FE[Static frontend hosting]
    FE --> API[Managed container: FastAPI]
    API --> DB[(Managed PostgreSQL)]
    API --> R[(Managed Redis)]
    API --> S[(S3-compatible storage)]
    R --> W[Container worker]
    W --> DB
    W --> S
    W --> M[External VLM API]
```

Deploy API and workers as separate services; worker concurrency should be bounded. Prefer same-region storage and database. Configure staging and production separately, migrations during deployment, health checks, secrets, HTTPS, and private database access. Avoid Kubernetes until scaling warrants it.

### Scale-up path
Introduce separate OCR and VLM worker pools, autoscaling by queue depth, a dedicated export worker, cached organization quotas, read replicas if measured DB load requires them, and optional private model inference for larger predictable workloads.

## 14. Repository structure

```text
docupilot-ai/
├── apps/
│   ├── web/                         # React + TypeScript
│   │   ├── src/components/
│   │   ├── src/features/{auth,documents,review,exports,billing}/
│   │   ├── src/lib/api/
│   │   └── src/routes/
│   └── api/                         # FastAPI
│       ├── app/main.py
│       ├── app/api/v1/
│       ├── app/core/{config,security,logging}.py
│       ├── app/db/{models,session}.py
│       ├── app/services/{documents,extractions,exports,billing}/
│       ├── app/schemas/
│       └── alembic/
├── workers/
│   ├── extraction/{pipeline,ocr,vlm,validators}.py
│   ├── exports/
│   └── tasks.py
├── packages/
│   ├── extraction_schemas/
│   └── shared_contracts/
├── infra/
│   ├── docker/
│   └── deployment/
├── tests/{unit,integration,e2e,fixtures}/
├── docs/{architecture,api,security,runbooks}/
├── docker-compose.yml
├── .env.example
└── README.md
```

## 15. Quality assurance and evaluation

Build a permissioned evaluation set of at least 50–100 diverse invoice samples, covering scanned PDFs, native PDFs, multiple layouts, different GST/tax presentations and poor-quality images. Keep evaluation data separate from training/prompt iteration.

| Metric | Definition | Initial target (hypothesis) |
|---|---|---|
| Field exact-match accuracy | Correct normalized fields / evaluated fields | ≥ 90% on selected invoice types |
| Critical field accuracy | Invoice number, date, supplier, total | ≥ 95% after human review |
| Review time | Median reviewer time per invoice | < 60 seconds for standard invoices |
| Processing success | Completed extraction / valid uploads | ≥ 98% |
| Cost per page | OCR + model + compute + storage allocated | Track and optimize before fixed pricing |
| Tenant isolation | Cross-tenant access attempts blocked | 100% in authorization tests |

Targets are goals, not measured performance. Add tests for file parsing, money rounding, field normalization, authorization, job retries, webhook signatures, duplicate events, and export formulas. Sanitize Excel cells starting with `=`, `+`, `-`, or `@` to mitigate CSV/Excel formula injection.

## 16. Billing and unit economics

Proposed test pricing: Starter ₹2,499/month for 300 pages, Growth ₹4,999/month for 1,000 pages, and custom Business pricing. Define billable pages clearly (e.g., pages successfully submitted for processing), communicate retry treatment, and meter usage exactly once.

**Unit economics formula:**

`gross_margin = (subscription_revenue - model_cost - OCR_compute - storage - payment_fees - variable_support_cost) / subscription_revenue`

Track per-document `pages`, `model_tokens`, `model_cost`, `worker_seconds`, `retries`, and `manual_review_minutes`. Do not set unlimited plans until worst-case costs are measured. ₹1 lakh MRR is roughly 20 customers at ₹4,999, before costs, churn, taxes and discounts.

## 17. 90-day implementation roadmap

| Period | Engineering deliverables | Business validation gate |
|---|---|---|
| Days 1–15 | 20–30 invoice fixtures; data schema; extraction prototype; wireframes | 15–20 interviews, 2 pilot commitments |
| Days 16–30 | Auth, orgs, upload, queue, extraction, review UI, export | Two users can complete end-to-end workflow |
| Days 31–45 | Confidence/evidence, validations, audit logs, retry handling, usage | First paid pilot and accuracy baseline |
| Days 46–60 | Billing, monitoring, security hardening, onboarding | 3–5 paying customers target |
| Days 61–75 | Better layouts, speed/cost optimization, role permissions, backups | Retention and time-saved evidence |
| Days 76–90 | Self-serve onboarding, support docs, case studies, limited integrations | Stretch target 10–15 paying customers |

Do not expand document types until invoice accuracy and repeat customer value are demonstrated.

## 18. Key architecture decisions and trade-offs

1. **PostgreSQL over MongoDB:** relational tenant access, billing and audit consistency outweigh document-schema flexibility; store evolving extraction payloads in JSONB.
2. **Async workers over synchronous API:** OCR/VLM latency must not block HTTP request threads.
3. **Human-in-the-loop over autonomous posting:** review prevents costly financial errors and builds trust.
4. **External VLM over self-hosted model initially:** lower setup cost, with privacy/vendor dependency trade-offs.
5. **Native text first, OCR second:** reduce inference costs and improve fidelity on text PDFs.
6. **Single invoice type first:** narrower schema enables measurable quality and faster customer validation.
7. **Object storage over database blobs:** keeps relational DB smaller and enables secure, scalable artifact lifecycle management.

## 19. Open decisions before production

- Which invoice formats and languages will pilot customers supply?
- What are the model provider's retention, training-use, residency and cost terms?
- Which auth, payment and hosting providers fit India-based customers and the initial budget?
- Is the product strictly human-approved, or will some customers authorize automated export?
- What retention periods and contractual data-processing terms are required?
- What real benchmark accuracy and unit costs justify page limits and pricing?

## 20. Definition of done for the MVP

A new organization can sign up, invite a reviewer, upload an allowed invoice, watch asynchronous status, inspect extracted fields and highlighted evidence, correct a field, approve a version, download a safe XLSX/CSV, and see page usage. Cross-tenant access is denied, processing failures can be retried safely, actions are audited, data deletion works, and an operator can diagnose a failed job without viewing sensitive document content in logs.

---

**Document note:** This is an implementation blueprint, not a claim that the product is already built or compliant with any particular regulatory standard.

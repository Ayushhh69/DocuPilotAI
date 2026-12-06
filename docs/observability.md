# Request diagnostics and private metrics

Each HTTP request receives a new server-generated UUID before authentication/routing. Responses carry X-Request-ID; unexpected errors before response headers also return that ID in a generic JSON 500. The original exception message is not returned. Existing business-error status/detail/Retry-After behavior remains intact. The main request helper, account-security calls, review, comparison and PDF-preview failures can display a validated reference for server errors while preserving the current form.

The new JSON request record contains event, service, level, UTC emission timestamp, request ID, bounded method, route template, status, response duration and completion outcome. Unknown paths use a fixed label. It does not serialize incoming request IDs, route parameters, query strings, client IPs, headers, cookies, bodies, invoice contents or uploaded filenames. Exceptions add their class and up to sixteen module/function/line locations, without messages, source lines, locals or parameter values. This follows the separation of diagnostic context and sensitive values discussed in [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html).

Request duration ends at the final ASGI body handoff, not at client receipt, and excludes background tasks. A complete outcome means the response completed, not that its status was successful. Handled 503 responses, for example, still have a 503 status. Errors after headers cannot rewrite the status: stream/background failures are recorded separately and propagate a sanitized transport error with the reference. Cancellation is propagated. Telemetry-sink failures do not fail an already-served request; records can be lost during a sink outage. This is not a complete error-reporting service or distributed tracing system.

The middleware uses the [Starlette ASGI interfaces](https://github.com/Kludex/starlette/blob/main/docs/middleware.md). Security headers, including API no-store behavior, apply to early failures and host rejections too. The root-path case is tested.

## Operator metrics

GET/HEAD `/internal/metrics` returns 404 while METRICS_TOKEN is unset/empty. Set a securely generated random 32–256 byte token through the server's secret configuration to enable it. Authorization requires `Bearer <token>`; customer sessions and query parameters do not grant access. Invalid credentials return 401. Production host validation still applies. Metrics responses are not cached, and the endpoint is omitted from public OpenAPI documentation.

The pinned Prometheus Python client supplies exposition and content negotiation: the compatibility text format is the fallback, with newer text/OpenMetrics formats negotiated through Accept. HEAD returns no body with the generated representation's length. See the [Python client](https://prometheus.github.io/client_python/) and [exposition specification](https://prometheus.io/docs/instrumenting/exposition_formats/).

| Metric | Meaning |
| --- | --- |
| docupilot_http_requests_total | Counts by route template, bounded method and status; successful metric scrapes excluded |
| docupilot_http_response_seconds | Histogram of server response duration through final body handoff |
| docupilot_http_failures_total | Unhandled, stream, background, aborted or incomplete responses; not a substitute for counting all HTTP 5xx |
| docupilot_process_start_time_seconds | Start of this API metrics registry |

Labels contain no request/customer/document identifiers. Request/duration label sets are capped at 2,048 plus an overflow aggregate; failures use the corresponding route/method and fixed outcome kinds. An overflow loses detail and needs investigation. Metrics are in-memory per API process and reset at restart. Scrape each individual API instance with one server process per target. Do not scrape a load-balanced multi-worker socket and interpret the changing registries as one counter. Shared-file multiprocess aggregation is not configured here. Authentication admission budgets remain independently persisted in the database.

## Processing snapshots

When operator metrics are enabled on the full API, a background sampler reads registered workspaces and worker heartbeats. It starts with the API lifespan, waits thirty seconds after each scan, and does not overlap scans within a process. Scrapes only copy the latest in-memory result; they do not query metadata or enqueue work. Disabling METRICS_TOKEN also disables this sampler. The sampler reads job state/timestamps, never original files, extracted fields, document names, or invoice contents.

| Metric | Meaning |
| --- | --- |
| docupilot_processing_snapshot_success | 1 if the latest completed scan succeeded, 0 on failure or before the first success |
| docupilot_processing_snapshot_timestamp_seconds | Start time of the last successful scan; 0 before the first success |
| docupilot_processing_snapshot_duration_seconds | Duration of the last scan attempt |
| docupilot_processing_snapshot_collecting | 1 while scanning, 0 while idle |
| docupilot_processing_snapshot_failures_total | Failed scan attempts since API process startup |
| docupilot_jobs{state} | Retained job records, grouped into queued/running/completed/failed/other |
| docupilot_oldest_queued_job_timestamp_seconds | Oldest queued job's creation time; 0 when no queued jobs exist |
| docupilot_expired_job_leases | Running jobs with a missing or expired lease at scan start |
| docupilot_worker_heartbeats_fresh | Heartbeat records within 180 seconds of scan start, with five seconds of forward clock-skew tolerance |
| docupilot_worker_last_heartbeat_timestamp_seconds | Latest recorded worker heartbeat, or 0 if none |
| docupilot_workspaces_observed | Registered workspaces read by the successful scan |

If any workspace/database query fails, no partial scan replaces the last successful result. The success flag becomes 0, the failure counter advances, and previous gauges remain available with their old timestamp. Before the first success, queue/worker gauges are omitted rather than reporting an invented empty queue. Operators must check success **and** freshness before interpreting the processing gauges. A long-running scan retains the previous sample; using scan-start time for freshness prevents a slow scan from appearing newer than its oldest observations. Clock corrections can make timestamps appear in the future and require investigation.

SQLite metadata files are opened in read-only mode, with a two-second busy timeout and a two-second query progress budget. Missing databases are not created. PostgreSQL uses one dedicated connection outside the application pool, read-only session defaults, a two-second connection/statement timeout and one-second lock timeout. Metadata IDs are paged in batches of 100; queries group unexpected states into a fixed other bucket. The scan covers registered organizations, not orphan storage folders. Queries do not claim/retry jobs, repair leases or run migrations.

Snapshots are observations across a scan, not one transaction across all workspaces. Job/membership/workspace changes can occur during collection and appear in subsequent scans. Scanning is proportional to the number of registered schemas and retained jobs; large-fleet cost still needs load validation. There is no global scan deadline or per-workspace skipping that could silently publish incomplete totals. Shutdown signals cancellation, interrupts SQLite progress, and waits up to three seconds for the daemon sampler; PostgreSQL queries have independent driver/server limits. An operating-system/driver outage can still exceed an ordinary application timeout.

Each API instance reports aggregate gauges for the same shared PostgreSQL fleet. **Do not sum these gauges across API replicas.** Select one fresh successful instance or apply a deliberate replica-deduplication policy. Request counters remain per API process. Completed/failed job counts describe records retained now; purge can decrease them, so they are not lifetime success/failure counters. A fresh heartbeat is a recent worker record, not proof of extraction accuracy or successful job progress. Unique WORKER_INSTANCE_ID values are required for meaningful PostgreSQL heartbeat record counts; local single-host storage has at most one worker heartbeat file.

Alerting should distinguish an unavailable/stale sampler from a queue that is successfully observed as empty. After that check, inspect waiting jobs and their oldest timestamp, expired running leases, and missing fresh workers. Queue age includes time since the job was created, including retry history. Choose alert thresholds and ownership from the actual processing/recovery objectives. Collector ingestion, alert rules, delivery channels, resource telemetry, extraction accuracy, page cost and sustained-capacity validation remain production work. The readiness endpoint is still a separate availability signal. No telemetry is sent to an external service by this code.

## Deployment and log handling

Keep the endpoint private, use HTTPS, preserve the API-generated response reference through the proxy and distribute the token through a secret manager/file configuration. Rotate it with the API and scraper together. Do not put it in URLs, browser storage, customer settings or ordinary access logs. The public synthetic token in compose.release-check.yaml is for that loopback-only test stack and must never be used in production.

The Docker entry point and local launcher disable Uvicorn access logging; use `--no-access-log` for manual Uvicorn launches too. Otherwise its separate default access log can include raw paths, query values and client addresses. Startup/server messages and other library/database/proxy logs are separate and need their own privacy/retention review. Previous logs/backups are not rewritten or erased by this change.

Compose API/worker containers use the json-file driver with a 10 MB size and three-file rotation limit. The actual test-container configuration is inspected. This is a container log bound, not a complete retention policy or collector. Locally redirected data/api.stderr.log contains request records alongside ordinary server messages and is not automatically rotated. Production operators must configure collection, access, rotation, monitoring and disposal for their actual hosting platform.

## Verification

Unit tests cover concurrent context/ID isolation, privacy of diagnostic fields, generic errors, expected errors, production host checks, root-path cache protection, disabled/protected metrics, bounded labels, content negotiation/HEAD, background timing, stream failures and sink failures. React tests cover reference validation, retry behavior and retained drafts after a server error.

The isolated release stack enables a synthetic operator token. Run `tests/observability_http_smoke.py`, capture only that API container's logs, then use `--log-path` plus `--probe-report` to match the response ID to exactly one record. The probe checks for a synthetic document/query/header marker in the metrics and container output. It now also waits for a fresh successful processing snapshot, fixed job-state labels and available worker heartbeats. CI defines the same sequence; hosted CI, real scraper ingestion, proxy/TLS behavior, alert delivery and production retention are not yet verified.

Processing tests cover aggregation, timestamp/lease semantics, read-only SQLite access, unknown states, missing databases, failed-scan preservation, nonblocking exposition, scan exclusion, cancellation and sampler lifecycle/re-entry. The PostgreSQL smoke checks aggregate both registered workspaces and a shared worker heartbeat while verifying that document/job state remains unchanged.

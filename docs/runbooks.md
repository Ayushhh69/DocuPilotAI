# Single-host operations

These procedures cover the current SQLite/filesystem deployment. They do not establish high availability, distributed operation, or compliance. Billing and live email delivery remain disabled.

## Health

`GET /api/v1/health/live` checks the HTTP service. `GET /api/v1/health/ready` returns 200 only if the account database passes its quick check, storage is writable, free space exceeds `MIN_FREE_DISK_BYTES` (100 MB default), and the extraction worker heartbeat is less than 180 seconds old. Otherwise readiness returns 503 with boolean checks. Never expose storage directories through your web server.

## Backup

For a read-only check of stored originals/exports and observed unreferenced objects, use the [storage integrity audit](storage-integrity.md). It does not repair, delete or silently trust legacy files. SQLite inspection requires the same stopped-service locks as backup; PostgreSQL physical inventory is a live observation.

Production releases require an explicit offline [schema upgrade](schema-upgrades.md) after a verified backup. Readiness now also checks expected schema revisions and object storage. Existing production schemas are checked at startup rather than upgraded automatically.

1. Announce a maintenance window and stop API and worker services. With Compose, use `docker compose stop`.
2. Run `python -m apps.api.backup create PATH_TO_DATA PATH_TO_NEW_SNAPSHOT` from a configured Python environment with access to storage. The snapshot must be outside the source directory and must not already exist.
3. Run `python -m apps.api.backup verify PATH_TO_SNAPSHOT` and retain the successful output in your operational records.
4. Restart API and worker, then check readiness and a document workflow.

The backup command obtains both service locks, preventing supported services from starting while data is copied. It copies databases using SQLite's backup API, preserves original/export files, records SHA-256 hashes, and verifies each database. Running an old release without these locks, manual database writers, external storage mutations and network filesystems are outside this guarantee. Snapshots contain confidential invoices and password hashes: encrypt them with your backup platform, restrict access, and store an additional copy outside the host. This tool does not encrypt snapshots itself.

## Restore drill

1. Keep the original data and snapshot untouched.
2. Run `python -m apps.api.backup restore PATH_TO_SNAPSHOT PATH_TO_NEW_DATA_DIRECTORY`. An existing destination is always rejected.
3. Point an isolated API and worker at the new directory using `DOCUPILOT_DATA_DIR`. Bind an alternate loopback port; do not connect this drill to external email or integrations.
4. Sign in again. Restoring invalidates old sessions, verification/reset tokens and pending invitations. Confirm membership, document preview, review, approval and export.
5. Record recovery time, data timestamp and any discrepancy. Verify actual recovery objectives before advertising them.

Do not replace production storage until the restored copy has passed verification. The CLI leaves incomplete staging/snapshot artifacts for inspection instead of deleting potentially useful data.

## Worker interruption

Jobs persist before the upload response. A worker lease lasts 180 seconds; each document subprocess has a 120-second timeout. Expired leases can be reclaimed up to three attempts. Stale workers cannot commit results. Timeouts or invalid inputs appear as failed documents and can be retried from the UI. Restore starts from persisted jobs, not a memory queue.

## Release checks

- `npm ci` and `npm run build`.
- Install `apps/api/requirements.lock`; run `python -m unittest discover -s tests -v`.
- `docker compose config --quiet` and `docker compose build`.
- Test both API and worker containers with an isolated volume, readiness and a real upload/review/export round trip.
- Repeat backup/restore, review dependency vulnerabilities, and confirm production HTTPS/origin/host/cookie configuration.

The CI workflow defines automated checks but is not evidence of a successful hosted CI run until it has actually run. Hosting, monitoring, off-host encrypted backups and incident ownership still require a chosen deployment environment.

The ordinary unit suite expects SQLite/local defaults. Do not run it inside a Compose service that inherits `DATABASE_URL` or S3 settings. After building the isolated release image, this PowerShell command runs the suite without inherited service configuration or network access:

```powershell
docker run --rm --network none --mount "type=bind,source=$($PWD.Path)/tests,target=/app/tests,readonly" docupilot-combined-check-api python -m unittest discover -s tests -v
```

Use the combined HTTP drill below for PostgreSQL/S3 integration coverage. Both commands create synthetic test data; the unit container uses disposable local storage.

## Combined disposable release drill

This separate stack uses synthetic credentials, dedicated project volumes and loopback port 18080. It does not mount the live data directory. Run from the repository root with the project Python environment:

```powershell
docker compose -p docupilot-combined-check -f compose.release-check.yaml up -d --build
.\.venv\Scripts\python.exe tests/release_smoke.py --base http://127.0.0.1:18080
.\.venv\Scripts\python.exe tests/combined_stack_smoke.py --disruption
docker compose -p docupilot-combined-check -f compose.release-check.yaml down
```

The disruption option stops only this fixed project's two test workers, verifies unhealthy readiness and a persisted queued upload, then restarts workers and verifies completion. Graceful shutdown finishes the current job and retires its heartbeat; abrupt termination relies on heartbeat expiry and lease recovery. This drill does not validate managed-provider encryption, remote backups, TLS or sustained customer load. Test volumes remain available after `down` for inspection.

The metadata test service also binds loopback port 15432 for disposable PostgreSQL schema/import drills. Profile `throttle-check` adds a second API on loopback 18081. Both API instances use the same test database and retain independent local directories. The following admission drill is intended for this fixed synthetic stack; it deliberately consumes the invalid-verification-token budget. Run the restart probe immediately after the first check, within the same minute window:

```powershell
docker compose -p docupilot-combined-check -f compose.release-check.yaml --profile throttle-check up -d --build
.\.venv\Scripts\python.exe tests/auth_limits_http_smoke.py
docker compose -p docupilot-combined-check -f compose.release-check.yaml --profile throttle-check restart api-peer
.\.venv\Scripts\python.exe tests/auth_limits_http_smoke.py --expect-blocked
docker compose -p docupilot-combined-check -f compose.release-check.yaml --profile throttle-check down
```

The probe waits for readiness after restart. If a minute boundary expires the test budget before the probe runs, that old budget can no longer prove restart persistence; rerun the full admission/restart sequence in a fresh window. See [authentication protection and proxy configuration](auth-protection.md) for the security boundary and remaining requirements.

After the HTTP release check, inspect actual object deletion before shutting down the stack:

```powershell
Get-Content -Raw tests/purge_storage_smoke.py | docker compose -p docupilot-combined-check -f compose.release-check.yaml exec -T -e DOCUPILOT_RELEASE_CHECK=1 api python -
```

## Pending deletion

Permanent deletion is restricted to owners/admins and documents already in trash. Deletion intent is persisted before storage removal, and the current original becomes inaccessible. A storage error or interrupted database commit leaves a `purging` record visible as “Deletion pending” in trash. Restore is denied; use Retry deletion to finish after the storage/database service recovers. Retry is idempotent, including when the original was already removed. There is currently no automatic background purge retry or retention scheduler.

Successful deletion clears document fields, filename, MIME, errors, revisions and processing jobs. A redacted record preserves ID, page count and upload time for lifetime usage, and audit events retain actor IDs. This is application-level deletion of current data, not certified secure media erasure. Existing exports, backups, downloaded copies, storage replicas and retained object versions need their own retention policies; this action does not remove them. Verify provider lifecycle policies and restore procedures before making customer retention commitments. Restoring an older backup may reintroduce previously deleted data and requires a separate deletion reconciliation process.

## Request references and operator metrics

See [observability](observability.md) before enabling METRICS_TOKEN or configuring a collector. Keep the operator secret separate from customer accounts and scrape one API process per target. The endpoint is disabled by default. Use --no-access-log for manual Uvicorn launches so a separate default access log does not retain raw URLs/query values. Docker entry points and the launcher include that flag; Compose bounds each API/worker container log to three 10 MB files. External log collection, alerting, privacy and retention still require operator configuration.

The loopback release stack has a public synthetic token solely for this drill:

```powershell
.\.venv\Scripts\python.exe tests/observability_http_smoke.py > data/observability-probe.json
docker compose -p docupilot-combined-check -f compose.release-check.yaml logs --no-log-prefix --no-color --tail 100 api > data/observability-api-logs.log
.\.venv\Scripts\python.exe tests/observability_http_smoke.py --log-path data/observability-api-logs.log --probe-report data/observability-probe.json
```

Capture the log promptly so the probe record remains in the selected tail. Do not include actual operator credentials in support attachments. Unexpected-error records contain the exception class and code locations, not raw exception messages or local variables. A complete response can still have an error HTTP status; inspect status and failure outcome separately. Worker/extraction telemetry and alert delivery remain open.

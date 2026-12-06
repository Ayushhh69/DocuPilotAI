# Versioned database upgrades

Accounts and each workspace have independent Alembic revision records and SHA-256 checksum ledgers. Revision `20261115_01` adopts recognized legacy layouts. Revision `20261115_02` adds lookup indexes; `20261115_03` adds upload receipts; `20261116_04` adds shared authentication budgets. Revision `20261117_05` records trusted artifact fingerprints; `20261117_06` explicitly enrolls older unverified references without creating a hash baseline. Applied revision files must stay immutable; later changes require new revisions. See [artifact integrity and audit](storage-integrity.md) for read behavior, legacy handling and guarded rollback.

## Inspect and upgrade

Run from the repository root with the locked Python environment and the intended `DOCUPILOT_DATA_DIR` and optional `DATABASE_URL`:

```powershell
.\.venv\Scripts\python.exe -m apps.api.schema plan
.\.venv\Scripts\python.exe -m apps.api.schema check
```

`status` and `plan` report scopes, revisions, checksums, pending steps and incompatibilities without creating database files or schemas. `check` exits unsuccessfully unless all discovered scopes are current and their supported table/column types, primary keys, required indexes and ledgers pass validation. These checks do not replace a backup or validate every business-data invariant. Never force-stamp an unknown layout to bypass an error. `--root PATH` overrides the local data root.

1. Stop every API and worker instance and prevent traffic/restarts for maintenance. Retain the previous application image.
2. Take and verify a coordinated backup. Use the [backup runbook](runbooks.md) for SQLite/local storage. PostgreSQL requires a native/provider backup coordinated with artifact storage; the SQLite backup CLI refuses PostgreSQL.
3. Install/build the new release. Run `schema plan` against the intended environment. Keep database credentials out of command arguments and customer-facing reports.
4. Run the explicit upgrade and check:

   ```powershell
   .\.venv\Scripts\python.exe -m apps.api.schema upgrade
   .\.venv\Scripts\python.exe -m apps.api.schema check
   ```

5. Start API and workers. Check readiness, login, workspace switching and a synthetic upload/review/export before returning traffic.

SQLite upgrade commands obtain both API and worker service locks. Each scope upgrades transactionally, including DDL, backfills, revision and ledger. PostgreSQL uses trusted tenant search paths, a transaction advisory lock per scope and a shared global migration-command lock. These locks do not stop every application reader or external SQL writer: PostgreSQL upgrades are offline procedures too.

Known scope incompatibilities are checked before the first upgrade. Scopes do **not** form one atomic transaction: a later failure may leave earlier databases upgraded. Keep services stopped, investigate and rerun the same immutable release; already-current scopes are idempotent. Do not promise zero-downtime upgrades.

## Startup and new workspaces

`DOCUPILOT_ENV=production` defaults to, and requires, `DOCUPILOT_SCHEMA_MODE=check`. Existing production schemas are checked without applying upgrades. An empty accounts database must be explicitly initialized using the upgrade CLI before production startup. Development defaults to `auto`; use `check` to rehearse deployment.

Creating a new workspace provisions an empty database/schema at the current revision, including in check mode. This requires DDL privileges for the trusted service and cannot silently upgrade an existing incompatible scope. Signup rolls back account registration on provisioning failure. A failed provisioning/commit can still leave an empty orphan schema/directory; reconciliation remains operational work.

Readiness includes schema versions. API document requests and workers also check the expected revision. Request-time checks are lightweight; full checksums and structure are checked at startup and by the CLI. Billing and email delivery remain disabled.

## Rollback limits

The index revision supports explicit rollback while services are stopped, provided authentication counters are empty and no workspace has accepted uploads with receipt history:

```powershell
.\.venv\Scripts\python.exe -m apps.api.schema downgrade --target 20261115_01
```

The current application expects revision `20261116_04` and refuses normal document operation after this downgrade until re-upgraded. Revision 03 refuses to drop a nonempty upload receipt table. Revision 04 refuses to drop a populated authentication counter table; see [authentication protection](auth-protection.md) for rollback/expiry limits. A downgrade may already have committed earlier scopes before a later scope refuses; keep services stopped and investigate or re-upgrade. The adoption baseline cannot be removed because that would delete customer tables. Restore a verified backup into a new location and validate it with a compatible application version instead. The SQLite restore tool invalidates old sessions/account links. Database rollback alone does not restore original/export objects.

## Verification

SQLite/API tests cover legacy preservation, idempotence, rollback, read-only inspection, checksum/version/index corruption, unsupported layouts/types, service locks, maintenance responses and signup rollback. `tests/postgres_schema_smoke.py` checks legacy adoption, three independent concurrent upgrade processes, rollback of an entire new tenant schema, tenant isolation, index rollback/re-upgrade and production check mode. Set `TEST_POSTGRES_URL` to a disposable loopback PostgreSQL server with test database creation privileges. Synthetic checks do not establish hosted recovery objectives or large-database upgrade duration.

# PostgreSQL metadata backend

`DATABASE_URL` enables SQLAlchemy connection pooling with psycopg. Without it, the app uses the existing local SQLite databases. Both API and worker require the same database configuration. Never put a database URL containing credentials in client code, command-line arguments or Git.

## Isolation and transaction model

Global identity, organization membership and sessions live in an `accounts` schema. Each workspace uses a separate `ws_<opaque UUID>` schema. The API derives the schema only from the active session's verified membership, and all workspace connections set an explicit search path without `public`. Identifiers are server-generated; customer input remains bound query data. This schema-per-workspace implementation differs from the blueprint's suggested shared-table `organization_id` layout. It is not row-level security, and database credentials must remain private to trusted services.

SQLAlchemy pools are bounded per process. Writes that previously depended on SQLite's immediate transaction lock acquire a PostgreSQL transaction-scoped advisory lock per workspace. This preserves approval/version, quota and job-claim invariants while allowing different workspaces to proceed independently. High-concurrency performance within a single workspace remains to be load-tested.

Workers discover workspaces from PostgreSQL rather than scanning local database files. Worker heartbeat records are shared through PostgreSQL. Local single-instance process locks do not apply in PostgreSQL mode; persistent job leases and database transactions coordinate workers. Legacy local artifacts still need shared storage when multiple hosts serve them; use S3-backed artifacts for independently deployed services.

## Provisioning

Use a dedicated database and a non-superuser service role with only the permissions this app needs. Workspace creation currently creates schemas at runtime, so the role requires schema creation privileges in that dedicated database. Do not permit untrusted SQL users to create objects in trusted application schemas. Configure PostgreSQL TLS/certificate validation, private networking, connection budgets, provider backups and monitoring before public hosting.

Accounts and tenant schemas use Alembic revisions and a checksum ledger. Production startup checks existing schemas; run explicit offline upgrades before starting a new release. Development can initialize automatically. New workspace creation provisions an empty scope at the current revision. See [schema upgrades and rollback limits](schema-upgrades.md).

## Offline migration from the current SQLite release

1. Stop source API and worker services and retain a verified backup. Source service locks must be available.
2. Provision an empty PostgreSQL target. Do not run target API/worker services during import.
3. Set `DATABASE_URL` in the operator environment, then run `python -m apps.api.migrate_postgres PATH_TO_SQLITE_DATA PATH_TO_NEW_ARTIFACT_DIRECTORY`.
4. The tool snapshots the source, creates target schemas, copies current metadata transactionally, preserves IDs and local artifact bytes, resets interrupted jobs, preserves shared authentication counters and invalidates old sessions/invitations/account links. It rejects a nonempty target or an existing destination. It does not rewrite source databases or document files.
5. Check `postgres-migration.json`. Start an isolated API/worker pointing at the target database and new artifact directory. Verify login, membership, originals, review and export before switching traffic.

This migration supports the current local-artifact SQLite schema. It rejects source data referencing remote objects because a coordinated remote snapshot is required. Failed imports may leave an empty target schema and a partial new artifact directory; inspect these separately and retry with a new destination. The operator must stop target services; the importer is not an online migration service.

The SQLite snapshot/restore CLI refuses PostgreSQL mode. Use PostgreSQL-native/provider backups and coordinate them with artifact storage. Never assume that copying the artifact directory backs up PostgreSQL.

## Verified so far

The opt-in `tests/postgres_smoke.py` creates disposable local databases and checks account/schema setup, extraction, concurrent edits, approvals/exports, tenant isolation, job claims, lease recovery and shared heartbeat. `tests/postgres_migration_smoke.py` creates a synthetic SQLite workspace, migrates it, and checks source preservation, password login, approved invoice identity, original bytes, export history, audit sequence advancement and nonempty-target refusal. These tests do not establish hosted production readiness or load capacity.

References: [Psycopg transaction behavior](https://www.psycopg.org/psycopg3/docs/basic/transactions.html), [PostgreSQL schema security](https://www.postgresql.org/docs/current/ddl-schemas.html), [transaction advisory locks](https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS).

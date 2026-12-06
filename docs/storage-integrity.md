# Artifact integrity and storage audit

New uploads and saved exports record SHA-256, byte length and storage backend in workspace metadata, in the same transaction as the document/export record. Original preview, extraction workers and saved-export downloads check those trusted values before using or returning bytes. Both local and S3 reads are bounded to 32 MiB. Changing remote bytes together with their S3 checksum metadata does not bypass the database fingerprint.

Revision `20261117_05` adds `artifact_integrity`. Revision `20261117_06` explicitly enrolls older referenced files without fingerprints in `legacy_artifacts`. These are separate immutable migrations. The enrollment records no hash and never asserts that existing bytes are correct. New protected files with a lost fingerprint fail closed; a missing checksum cannot silently switch them to legacy behavior. Legacy originals and exports remain readable but are flagged as unverified by the audit. Purging an original removes its fingerprint/enrollment; saved export copies retain their own metadata.

Fingerprint validation detects changes relative to trusted database metadata. It is not a signature against an attacker controlling both storage and metadata. A failed database write after a storage put can still leave an unreferenced object; the fingerprint/document transaction rolls back together. The audit reports this observation and does not delete or adopt the object.

## Upgrade

Follow the offline [schema procedure](schema-upgrades.md): stop API/workers, drain extraction children, take and verify a coordinated backup, upgrade/check every scope, then restart and check the document workflow. Populated fingerprints or legacy enrollments block downgrade to avoid losing protection metadata. Use a verified restoration into a new directory for rollback rather than deleting integrity records to force an old release to start. PostgreSQL imports preserve both tables; older pre-enrollment sources are explicitly marked unverified without hashing/trusting their current bytes.

The local development directory was upgraded from revision 04 to 06 after a verified snapshot at `D:\PROJECT\DocuPilot AI Backups\pre-artifact-integrity-20261117`. All fifteen pre-existing application-table contents were compared and preserved. It contained zero referenced original/export files, so this local comparison provides no invoice-accuracy or real-customer artifact evidence. The local read-only audit completed with no files to inspect. Synthetic workflows provide the corruption and recovery evidence.

## Read-only audit

From the locked Python environment, select a registered workspace and an unused report path outside the data directory:

```powershell
.\.venv\Scripts\python.exe -m apps.api.storage_audit --root PATH_TO_DATA --workspace WORKSPACE_ID --report PATH_TO_NEW_REPORT.json
```

The command never overwrites a report and never repairs, deletes or establishes trust for a file. SQLite audits acquire the API/worker service locks, so supported services must be stopped. Databases are read through read-only connections. PostgreSQL audit queries use a read-only repeatable-read transaction, but physical files and S3 inventory can change concurrently; those reports are explicitly labeled `live-observation`. They must not be treated as deletion instructions.

The report distinguishes verified, missing, unavailable/invalid, explicitly legacy-unverified, pending-deletion, unsafe, unrecognized and observed-unreferenced entries. A provider access/network error is not asserted to be a missing file. Remote inventory failure makes the report incomplete. Only the selected workspace's current local/S3 objects are considered; bucket versions, other workspaces, backups and downloaded copies are outside its scope. S3 inventory runs when that backend is referenced/configured. Provider credentials must permit current-object listing and reads; no write permission is needed for the audit itself.

Reports include server artifact IDs rather than uploaded filenames or document contents. Findings are capped at 1,000 details while all findings are counted; `details_truncated` identifies the cap. Report files are created exclusively with POSIX mode 0600 where supported; Windows directory ACLs remain the operator's responsibility. Treat reports as confidential operational metadata.

Exit 0 means a complete audit with only verified references; exit 2 means a complete audit with findings, including legacy files; exit 1 means the audit could not complete. An empty registered workspace can exit 0 with no files checked. The JSON always states that deletion is not authorized. Investigate findings using metadata, current services and verified backups before deciding on any recovery or cleanup.

## Evidence and limits

141 backend tests pass on Windows and Linux. Coverage includes same-size byte changes, corrupt saved exports, a separate worker rejecting corruption and retrying after recovery, missing fingerprint rejection, explicit legacy reads, rollback behavior, orphan observations after a failed metadata write, read-only audit, bounded reports and local read limits. The isolated release passes eighteen HTTP checks. Eight PostgreSQL schema checks cover revision/type/rollback behavior; eleven import checks preserve trusted fingerprints; fourteen PostgreSQL workflow checks include the storage audit. Eleven S3 checks include replacing bytes and remote checksum metadata together, recovery of trusted bytes and current-object inventory.

These checks use synthetic data. Managed-provider lifecycle/versioning, coordinated off-host backups, real restoration objectives, full-fleet reconciliation, automated retention and large-inventory performance remain production work. No cleanup, deletion, backfill, email or billing automation was added.

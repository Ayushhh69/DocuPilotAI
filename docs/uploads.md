# Batch uploads and safe retries

The React upload center accepts up to 100 files in its current list. Files transfer sequentially, each with its own waiting, uploading, received, paused or needs-attention state. Invalid files do not stop later files. File transfer progress is measured by XMLHttpRequest; 99% means the bytes are sent and the server response is still pending. Only a successful response marks a file received. Document extraction runs separately and remains visible in the documents list.

Close and reopen the panel to keep using the app while this tab uploads. Keep the tab open; selected File objects and attempt keys are held in memory, not persisted across reloads, sign-out or workspace changes. A before-unload prompt protects a waiting/active queue. Switching workspace aborts its current client request, clears pending files and ignores late progress/responses. Requests carry the original workspace ID, which the API independently validates.

Pause stops the browser transfer or pauses a waiting file. The server may already have accepted an active request. Resume/retry uses the same attempt key, so acceptance is replayed rather than repeated. Removing an item or clearing finished files only changes the browser list; it does not delete a stored document. Selecting a file again creates a new attempt and may intentionally create another document. This is retry protection, not content-based duplicate-invoice detection.

Empty files, unsupported filename extensions and files over 20 MB are rejected before transfer. The API independently validates the content signature, PDF readability/password/page limit, image validity, size and workspace quota. Filenames are limited to 255 characters. Permanent rejections such as invalid PDF or quota errors show an explanation and removal control. Transient/network errors and paused transfers offer retry. All quota and role checks remain server-enforced.

## API contract

`POST /api/v1/documents` accepts the existing multipart `file` and an optional `Idempotency-Key` header containing a canonical UUID. The UI generates a random UUID per selected file and reuses it for retries. `X-Workspace-ID` protects against another tab switching the active workspace.

A transaction locks the workspace, checks any matching upload receipt **before** charging page quota or writing storage, then creates the document, durable job, audit event and receipt together. The receipt records hashed attempt/payload identifiers, document ID and creation time. Payload comparison includes filename and original bytes. Replaying a matching attempt returns the same document without another job, storage write, upload audit event or page charge, including when the workspace is now at quota. Reusing a key for a different payload returns 409. Attempt keys are isolated by workspace. Clients that omit the header retain the previous independent-upload behavior.

Trash, pending deletion and purged documents cannot be revived by a replay; the API returns 409. The receipt's hashes and opaque document ID remain alongside the retained document tombstone, including after permanent original deletion. Current original files, fields and revisions still follow the deletion workflow. Receipt retention/reconciliation must be included in any future customer retention policy; these records are not secure erasure certificates.

Schema revision `20261115_03` adds upload receipts. It refuses rollback if a workspace contains receipts so accepted retry history cannot silently disappear. See [upgrade and rollback procedures](schema-upgrades.md). SQLite-to-PostgreSQL import preserves receipt history; backup/restore includes it.

The metadata and artifact stores are separate transactions. A process/database failure after an artifact write can still leave an orphan object; reconciliation remains open. Retry protection guarantees one committed document per matching key, not that every failed attempt leaves no temporary storage object. Parser OS isolation, distributed throttling, hosted TLS/recovery validation and representative load tests remain production work.

## Verification

Automated checks cover mixed batches, retry-key reuse, active/waiting pause/resume, panel close/reopen, permanent rejection controls, queue bounds and late workspace responses. API checks cover concurrent requests, replay at quota, changed payloads and deleted uploads. Real PostgreSQL checks exercise concurrent receipt creation and workspace isolation. HTTP release checks exercise receipts with private S3 originals and separate workers. Browser checks verify mixed-file success, light/dark presentation, removal/navigation and 390-pixel mobile layout with one modal scroll flow. Fixtures are synthetic.

![Batch upload with a rejected file](upload-batch-preview.png)

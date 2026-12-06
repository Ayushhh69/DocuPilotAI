# Reviewed handoff packs

In **Exports**, select **Reviewed handoff**, choose approved invoices, and create a pack. The initial selection includes all currently approved records; Clear batch, filename search and individual checkboxes allow smaller batches. This selection is independent of document-table selection and does not narrow CSV/Excel all-approved exports.

The ZIP contains:

- `reviewed-invoices.csv`: approved fields and reviewed line items, using the workspace CSV delimiter and existing formula protection.
- `originals/`: unchanged selected source files with unique, bounded, path-safe filenames.
- `review-report.json`: exported record versions, approval timestamps when available, reviewed fields, source evidence, current checks and line items.
- `README.txt`: file meanings and integrity/approval limitations.
- `manifest.json`: SHA-256 and byte length of every other member.

Source bytes are validated using the independent database fingerprint. Explicitly enrolled legacy files remain labeled `legacy-unverified`; their package hash describes the bytes copied now and does not establish a historical baseline. The pack reports approval at export time and has no digital signature. It does not post transactions into accounting software.

The API snapshots approved records, reads original files outside the metadata writer lock, then rechecks approval, record version and saved results before storing the export. Changed invoices produce HTTP 409 with no false saved-export record. Corrupt/missing source integrity produces a storage failure before saving. Viewer accounts cannot create packs but retain existing saved-download permissions; all reads and writes remain workspace-scoped.

The raw total of all members and the finished archive are each capped at 32 MiB. Highly compressible files cannot bypass the raw-content budget. Choose fewer invoices when the content limit is reached. ZIP files use the existing export history, artifact fingerprint and authorized download paths; no database migration was needed. Saved packs remain separate copies when originals are later edited or purged.

## Public product experience

The landing/sign-in story now links to a no-signup prepared sample review. Correct its deliberately mistyped total, compare the source, approve the sample and download a real local CSV. It sends no invoice or credential request. A downloadable fictional PDF can be uploaded into a real workspace; isolated QA verified native extraction of its total/supplier and both line items.

The time-value calculator accepts monthly volume, current minutes, proposed review/import minutes and an optional INR staff cost. It labels assumptions and handles scenarios with additional time, zero volume or invalid inputs without inventing savings. Marketing FAQs distinguish implemented exports/local OCR from unavailable direct accounting connectors and unverified extraction/GSTIN claims. See [launch copy](launch-copy.md) for reviewable, unpublished campaign drafts.

## Verification

The current suites cover ZIP membership and hashes, source equality, safe Unicode/traversal-resistant member paths, raw-content limits, corruption, concurrent edits, legacy labeling, role/scope boundaries, sample approval gating/download/reset, signed time differences, reduced-motion mobile source navigation and custom handoff selection. Browser QA used an isolated synthetic account on a separate localhost origin. The downloaded CSV was read back; the actual ZIP's manifest hashes and original bytes were checked. Desktop and 390-pixel responsive layouts were visually inspected, with no horizontal overflow on sample and handoff views. The new narrow-screen source button scrolls to the selected original total.

These checks establish feature behavior on synthetic inputs, not representative invoice accuracy, time savings, customer demand or production hosting. No paid campaign or external message was published.

On 18 November 2026, all 148 backend tests passed on Windows and Linux, all 98 React tests passed, the production build passed, and all 19 packaged PostgreSQL/S3/API/two-worker HTTP release checks passed. Logs are under `data/standout-*-tests.log` and `data/standout-build.log`. The final browser-selected one-invoice ZIP was independently checked for exact member coverage, every manifest hash/size and byte equality with the fictional source PDF. No schema change was required (head remains 20261117_06).

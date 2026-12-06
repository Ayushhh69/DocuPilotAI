# Possible duplicate invoice comparison

Open an invoice review and choose **Compare invoices**. The panel checks the current invoice number and supplier identity against other active invoices in this workspace. It does not save the draft. Once enabled for that review, changing supplier, GSTIN or invoice number refreshes the comparison after a short typing pause. Check again refreshes candidates if other records have changed.

A candidate has the same normalized invoice number and either the same supplier name or the same GSTIN passing the existing offline shape/check-digit check. Names/numbers use Unicode compatibility normalization, case folding and collapsed whitespace. Punctuation and leading zeroes are preserved: A-01 and A01 remain different numbers. A valid GSTIN can match a different trading-name spelling. When matching by supplier name, different GSTINs remain visible for the reviewer to inspect.

Dates, totals, currency, GSTIN and review status appear on each candidate. Dates/amounts are not used to suppress matches: a supplier may reuse a number across financial years, and an OCR error may change a total. Matching is advisory, without a calibrated probability or proof of duplication. GSTIN registration/ownership is not verified. Approval remains available and no invoice is merged, deleted, marked paid or automatically approved. Page usage and upload receipt behavior are unchanged.

**Compare original** expands that candidate's authenticated original using the local PDF/image viewer. Only one candidate original is expanded at a time. The current invoice/draft stays open; no navigation/discard is needed. Closing a preview or changing the comparison identity releases that viewer through the existing PDF cleanup. Results appear in groups of five with Show more controls. Unknown layouts, OCR spelling differences and similar-but-unequal identities can be missed; this is exact normalized identity matching, not fuzzy or file-byte deduplication.

## Access and consistency

- GET `/api/v1/documents/{id}/duplicates?version=N` compares saved fields and is available to viewers.
- POST `/api/v1/documents/{id}/duplicates/check` accepts `{version,fields}` for reviewer drafts, under the existing workspace/write guards. It does not write data despite using POST for the draft body.
- Responses identify document, version and workspace. The panel rejects mismatches, aborts superseded requests and ignores late responses. A ten-second timeout offers retry while retaining edits.
- Source documents must be approved or ready for review at the requested version. Unknown, stale or unready sources fail explicitly. Candidates exclude self, trash, purging/purged, processing and failed records.
- Queries use the authenticated workspace database/schema. They project identity metadata in SQL rather than returning line items, revisions, source evidence or other workspace data. Original access is separately authenticated.

Both endpoints are non-mutating: document fields, versions, approval, revisions, jobs, audit and usage are unchanged. No comparison choice is recorded as a formal duplicate decision. No email or external provider is involved. No schema migration is needed; revision 20261116_04 remains current.

## Verification and limits

SQLite workflow tests cover current draft values, unchanged database rows, version checks, workspace switching/isolation, viewer access and trash exclusion. Matching tests cover normalization boundaries, GSTIN behavior, differences in dates/totals and excluded statuses. React tests cover opt-in checking, current draft wiring, result groups, a single expanded preview, saved viewer requests, stale replies, timeout/retry and response identity checks. The packaged PostgreSQL/S3 HTTP drill compares extracted records using an unsaved identity and excludes a purged original without changing saved fields.

Matching still scans active identity metadata without a materialized search index. New uploads have the current 300-page lifetime development quota; imported legacy workspaces may contain more records. Representative large-workspace latency, actual browser layout/click testing for this panel, broader fuzzy matching and customer accuracy evaluation remain open. The browser runtime was unavailable during this implementation pass; component/build/HTTP checks do not substitute for rendered desktop/mobile inspection. Synthetic matches do not establish prevention of duplicate payments or full production readiness.

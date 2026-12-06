# Live draft review

The review panel checks an unsaved draft after a 500 ms typing pause. It uses the server's invoice rules, including calendar dates, required details, amount notation, arithmetic and line-item reconciliation. No preview saves a document or changes its approval status, version, revisions or audit history. A full required-details meter means those values are present; it does not establish invoice accuracy.

An error check offers a Fix control that focuses its related input. Invalid row formats identify individual description, quantity or unit-price cells. The check card distinguishes saved checks, unchecked drafts, checks in progress, current draft results and check failures. Edits stay available after errors. Slow checks time out after ten seconds and offer retry; the normal save/approval request always validates again.

Late responses are ignored after newer edits, saving, leaving review or changing invoice/workspace scope. Pending requests are aborted when their draft becomes obsolete. This is validation feedback, not autosave or a reservation of the saved version. Another reviewer can still change a document after a successful preview; saving uses the existing optimistic version check.

## API

`POST /api/v1/documents/{id}/review/validate` is available to editors and requires the authenticated workspace. Viewers continue reading saved checks without editing. `X-Workspace-ID` is checked by the normal stale-workspace guard.

The request contains `version`, a `fields` dictionary and `items`. Draft item `description`, `quantity` and `unit_price` are strings, including incomplete values. Fields/rows retain the existing bounds: at most twenty fields, five hundred rows, five hundred characters per description/field value, and eighty characters for each draft row number. Valid rows are normalized using the save model; invalid formats return actionable checks. The response includes document ID, workspace ID, saved version and `review_checks`.

Invalid business values normally return 200 with check errors so a reviewer can correct the draft. Unknown fields, an unready document, oversized inputs, missing access or a stale version are rejected. Preview does not approve or persist data, including if an extra approval flag is supplied. Saving remains a separate, authoritative operation; the strict save schema still rejects malformed line-item inputs.

## Unsaved changes

Closing a dirty review uses an in-app confirmation rather than a native browser prompt. Keep editing is the default focus. Escape dismisses the confirmation while preserving the draft; Discard changes closes review without saving. Focus stays inside the confirmation, and underlying review controls are inert until it closes. This protects closing the review panel; drafts are not persisted across a tab reload or browser shutdown.

## Verification and limits

Backend checks verify previews leave raw document rows, version, revisions and audit counts unchanged, reject stale/foreign/unready documents, respect viewer roles and agree with subsequent approval checks. React tests cover automatic checks, exact-input focus, obsolete responses, check retry/timeout, saving during an outstanding preview, and keep/discard/Escape behavior. The PostgreSQL/S3 HTTP release drill checks unchanged stored fields/version after an invalid preview and normal approval after correction.

Browser verification uses a synthetic invoice and checks automatic errors, field/row focus, protected approval, correcting and saving, reopening, light/dark appearance and a 390-pixel layout. These are deterministic format/arithmetic checks, not tax-registration verification, calibrated confidence, representative extraction accuracy or a production load benchmark. Distributed throttling, parser isolation and hosted operational validation remain open.

![Live checks beside the original invoice](live-draft-review-preview.png)

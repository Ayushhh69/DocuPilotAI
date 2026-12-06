# Sign-in connection recovery

The public landing story stays available during account lookup. Workspace access waits for a complete account profile, including workspace ID and recognized role.

Initial session lookup has an eight-second deadline. If it fails or stalls, the page offers the sign-in form and an explicit **Check existing sign-in** action. That action checks the session with GET requests; it does not send the form or clear its inputs.

Sign-in and account creation have a fifteen-second deadline covering the credential submission and subsequent profile lookup. Credentials are never retried automatically. Inputs and audience controls are disabled during submission. A confirmed credential response clears the password, but the private workspace opens only after the full profile loads and its email matches the submitted account.

Cancelling a client request does not roll back server work. After a timeout, an account or session may already exist. Check the existing sign-in before submitting again. Late responses from cancelled or expired attempts cannot complete the client transition. Server Retry-After limits still govern manual retries.

Periodic account refresh and workspace switching also validate the full profile. Expired sessions, incomplete profiles, unsupported roles or an account changed in another tab clear private workspace content and offer an explicit session recheck. A late profile response cannot restore a workspace after switching or signing out.

The server independently rejects all workspace reads and writes for unsupported stored roles with HTTP 403 and code `unsupported_role`. Account endpoints remain available to valid session holders, including session management and switching to another membership. Existing owner/admin/reviewer/viewer rules still apply.

Tests cover stalled lookups/submissions, preserved inputs, GET-only recovery, cancellation, late results, accepted login followed by unavailable profile, account changes, incomplete profiles, throttling, expired sessions, unsupported roles and sign-out races. Client checks do not replace backend authorization. A direct visual inspection was attempted through Computer Use, but its URL-verification check stopped automation before the local preview could be inspected; no new desktop/mobile visual evidence is claimed.

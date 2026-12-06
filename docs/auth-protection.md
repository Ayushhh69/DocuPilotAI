# Shared authentication admission

Authentication budgets now live in the accounts database, shared by all API instances using that database. SQLite supports the local single-host installation; PostgreSQL supports the shared deployment. Restarting an API does not clear counters. This replaces the previous per-process IP dictionary.

## Budgets and responses

| Budget | Limit per fixed UTC minute |
| --- | --- |
| Client IP and protected action | 10 admitted requests |
| Client IP across all protected actions | 60 admitted requests |
| Email and sign-in, signup or password recovery | 10 admitted requests per action |
| User ID and password change or verification send | 10 admitted requests per action |

Protected actions are login, signup, forgot-password, send-verification, reset-password, verify-email and change-password. IP admission precedes route validation, so malformed bodies consume that budget too. Identifier admission happens after body validation and before the account lookup/password operation. Known and unknown login/recovery emails use the same budget policy. Email matching uses the same trimming/lowercasing as account lookup. Successful and unsuccessful admitted attempts both count. Logout, session inspection, normal workspace requests and readiness are not subject to these budgets.

These are fixed minute windows, not rolling sixty-second windows: two full budgets can occur close together across a minute boundary. Rejected budgets are not incremented and do not extend their expiry. The database clock controls windows across processes; synchronize database and service clocks. A backwards database-clock adjustment does not reopen an existing counter. This policy can temporarily delay legitimate users behind a shared NAT or a targeted account; it is not a permanent account lockout. Thresholds need a representative deployment load/abuse review before launch.

Exhausted budgets return 429 with an integer Retry-After header. A limiter/database error, lock timeout or full counter store fails closed with 503 and Retry-After: 3. The sign-in/signup form retains its inputs, disables repeated submits for that response interval and reenables submission when it expires. It never automatically resubmits credentials. Reloading the page can reset the displayed countdown but does not clear the server budget. Other account-security clients should honor Retry-After themselves.

## Transactions and bounds

Counters commit independently of authentication success, so rejected credentials cannot roll back their admission. Related IP/action and aggregate budgets are checked and charged together. SQLite uses BEGIN IMMEDIATE and a 1.5-second busy timeout. PostgreSQL uses a short transaction-scoped advisory lock dedicated to authentication admission, with lock/statement timeouts; it does not hold that lock during password hashing or mail delivery. See [SQLite transactions](https://www.sqlite.org/lang_transaction.html) and [PostgreSQL advisory locks](https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS).

There are at most 20,000 rows. Each check can prune up to 256 expired rows using an expiry index. Expired rows can remain during idle periods and in backups; this is not a full retention scheduler. Capacity rejection protects the table bound but can affect availability until expiry/cleanup. The short global PostgreSQL limiter lock is a potential throughput bottleneck that still needs sustained load testing.

Rows store a SHA-256 digest of the policy namespace, action and identity, with the window, count and expiry. They do not contain plaintext email/IP, passwords or tokens. These digests are pseudonymous, not anonymous: predictable identifiers may be guessed offline. Include counters in access, backup and retention policy. Limiter failure logs include an exception class only, without request bodies or database connection strings.

## Proxy and deployment boundary

The application uses the ASGI client address, not a directly parsed X-Forwarded-For header. Uvicorn can replace that address when it trusts a proxy. Configure FORWARDED_ALLOW_IPS / --forwarded-allow-ips for only the actual proxy addresses, and have that proxy replace untrusted incoming forwarding headers. Do not use wildcard trust on a directly reachable API. If no proxy is used, --no-proxy-headers preserves the socket address. See [Uvicorn settings](https://github.com/encode/uvicorn/blob/master/docs/settings.md#http).

This is application admission protection, not DDoS protection. An edge proxy still needs connection, body-size, timeout and request-rate limits, TLS and private database access. Distributed attacks, large bodies, resource exhaustion, MFA, alerting and abuse-response ownership remain broader deployment work. [OWASP authentication guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#login-throttling) discusses throttling alongside the other authentication controls.

## Upgrade and verification

Revision 20261116_04 adds the accounts counter table and expiry index; workspace scopes receive a no-op revision marker. Existing revisions remain immutable. Follow the offline backup/upgrade/check procedure in [schema upgrades](schema-upgrades.md). Downgrade refuses to drop populated counters. Use a coordinated backup/compatible release, or an explicitly reviewed offline expiry cleanup with every API stopped; never clear active counters just to bypass protection. SQLite-to-PostgreSQL import preserves counters, including their expiry. Restores retain snapshot counters, whose windows may have expired.

Tests cover deterministic expiry, backwards clocks, all-or-none admission, table bounds, rollback after a write failure, independent concurrent SQLite/PostgreSQL processes, email budgets across simulated IPs, two app instances, restart persistence, ignored untrusted forwarding headers and failure responses. A two-API HTTP drill proves shared admission and actual restart persistence against the isolated PostgreSQL/S3 stack. Browser testing verifies a real countdown, retained inputs and successful manual sign-in after expiry. Synthetic checks do not prove hosted security or sustained capacity.

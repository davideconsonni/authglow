# Findings

### F-01

Resolution needed: investigation — determine whether concurrent password-hash upgrades during sign-in can overwrite a newer hash.

Search scope: account verification, login route, security helpers, tests and configuration in backend; no lock, compare-and-swap or transaction isolation guard was found. Database isolation defaults were not executed.

Impact: sign-in failure-path row for concurrency; no requirement currently depends on this behavior.

### F-02

Resolution needed: investigation — determine effective database timeout and retry behavior for credential verification.

Search scope: login route, account verification, security helpers and configuration in backend; no explicit request/query timeout or retry setting was found. Database driver and engine defaults were not executed.

Impact: sign-in failure-path row for timeouts; no requirement currently depends on this behavior.

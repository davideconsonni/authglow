# Example workspace

`full-stack-fastapi-template/` is a real feature-scoped retrace workspace generated from
[`fastapi/full-stack-fastapi-template`](https://github.com/fastapi/full-stack-fastapi-template)
at commit `19245037d83a87900fa78a23940a315cc98c8cc4`.

- Scope: `sign in` (feature level, coverage `partial`)
- Capability: `sign-in` spanning the backend login route, token validation, account
  verification and the frontend login form/auth hook
- Open findings: `F-01` (concurrent hash-upgrade investigation), `F-02` (database timeout investigation)
- Validator at generation time: `0 error(s), 0 warning(s)`

Open [`full-stack-fastapi-template/map.html`](full-stack-fastapi-template/map.html) in a browser;
it is self-contained and requires no network access. The Markdown pages and state manifest are
included alongside it. Evidence paths are relative to the source repository at the pinned commit.

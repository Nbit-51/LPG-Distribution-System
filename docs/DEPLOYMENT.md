# Deployment Runbook

The existing deployment reference is
[LPG Distribution on Render](https://lpg-distribution-system-wifr.onrender.com/).
Repository changes and local checks do not establish that this instance is updated.

## Release Gates

1. Run the current unit/static suite and the disposable local integration check
   described in [Integration Checks](INTEGRATION.md) in the fresh isolated
   environment with the updated requirements. Clean `.venv-rebuild` installation,
   `pip check` and the 160-pass/1-skip full suite completed on Python 3.14.2,
   with 159 subtests. All 16 disposable API groups also passed. Newly added request-size
   integration assertions still need the final non-serve rerun before release.
2. Back up the intended deployed database and rehearse restore/migration on a copy.
3. Review the migration diff, supported payment mode, account approvals and legacy
   financial/inventory reconciliation. Obtain approval for production changes.
4. Apply `python -m app.migrations` in an explicit maintenance/release step before
   starting new application workers. Do not add migrations to startup hooks.
5. Verify revision state, readiness and authenticated scoped workflows before traffic.

## Render Configuration

`render.yaml` uses Python with:

```text
Build: pip install -r requirements.txt
Start: python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips=*
Health path: /health
```

The runtime target is Python 3.11.9 in `.python-version`. The verified clean local
environment used Python 3.14.2; that result does not itself verify Python 3.11.9.
Reproduce checks on the intended hosting interpreter and confirm its selection.
Configure the persistent MySQL database separately; do not
rely on an ephemeral web-service filesystem for database or private documents.
The blueprint does not run the migration command automatically. Use a controlled
pre-deploy job where available, or a maintenance shell/release process with the
same release code and explicitly selected database.

Set host-managed secrets instead of deploying a local `.env`:

- `ENVIRONMENT=production` and a persistent random `SECRET_KEY` of at least 32
  characters. Missing/short keys are rejected in production. Keep the same key
  across workers; rotate deliberately because sessions/proofs become invalid.
- Correct `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_POOL_SIZE`.
  Use a separate DDL-capable migration account, not a privileged runtime account.
- `PUBLIC_BASE_URL` to the public HTTPS origin; `CORS_ORIGINS` to an exact JSON
  allowlist only if a different frontend origin is needed. Same-origin needs no
  permissive wildcard. Terminate HTTPS at the trusted ingress.
- `TRUST_PROXY_HEADERS` (`true` on Render behind TLS ingress; `false` by default) and
  `TRUSTED_PROXY_HOSTS` (`*` in `render.yaml` behind Render ingress, or exact proxy IPs).
- `PAYMENT_MODE=sandbox` by default. Only `razorpay_test` and `rzp_test_` keys are
  supported; there is no live-payments deployment configuration.
- Optional SMTP/test-provider credentials as described in [Payments](PAYMENTS.md)
  and [Runbook](RUNBOOK.md), never embedded in frontend files.
- `PRIVATE_UPLOAD_DIR` to an absolute persistent filesystem path outside all
  public/static roots. The blueprint does not provision a private disk; arrange
  storage, restrictive host ACLs and coordinated file/database backups explicitly.
  Multiple instances need the same private bytes; per-instance ephemeral disks
  are not sufficient. No object-storage adapter is implemented.

Non-local DB connections request TLS in the connector configuration. Confirm the
provider's TLS/certificate requirements and connectivity rather than assuming
that configuration alone verifies the connection's security.

## Acceptance Checks

- `/health` returns process liveness; `/health/ready` returns DB connectivity.
  Neither replaces `python -m app.migrations --check` or provider verification.
- Refresh `/login`, `/reset-password`, `/dashboard`, `/consumer-portal`, `/delivery-portal` and
  `/simulator-page`; confirm local assets and role-appropriate API actions load.
- Confirm rebuilt asset URLs retain `?v=20261209-v2` and pages pass under strict
  `script-src 'self'` CSP with no inline executable scripts. Unauthenticated
  HTML/JavaScript/CSS responses should retain `Cache-Control: no-cache` so caches
  revalidate; authenticated responses should retain `no-store`. Do not override
  these with an immutable CDN cache rule.
- Ensure unapproved agents cannot fetch assignments; test consumer approval and
  expiring proof verification using non-customer records in a staging database.
- Confirm same-agency access, cross-agency denial, private invoice access and
  request IDs in failures. Never run the disposable fixture seeder on a remote DB.
- For Razorpay test mode, verify hosted checkout, signed webhook delivery,
  reconciliation and refunds in that environment. Local sandbox success does not
  verify provider connectivity or account configuration.
- Document router registration and disposable-MySQL upload/listing/scoped downloads
  are confirmed; `v005_documents` was included in that run and the full suite passed.
  Rerun the new 411/413 integration assertions without `--serve`. Verify private disk
  persistence and paired DB/file restoration in the deployment environment.
- Confirm `/qr-page` uses the scoped read-only delivery-proof audit API and does
  not display confirmation secrets or provide an administrator delivery bypass.

## Known Boundaries

JPEG/PNG photo API integration, dependency installation and the full suite have
local verification; new request-size integration assertions and persistent hosting
still need their own results. Before
real identity records, establish private storage, backups, retention and access
review; the workflow is not compliance-ready simply because local checks pass. External
identity verification, live location sharing and agent payouts are not implemented.
Photo submission is not automatic KYC or agent approval. Most notifications are in-app;
an SMTP adapter exists for password resets, not a complete alert transport.
External HTML templates all externalize JavaScript to `/static/js/*.js` under strict
`script-src 'self'` CSP, while still relying on browser-stored bearer tokens and
CDN stylesheets/Three.js scripts.
Login throttling and SSE `EventBroker` state are process-local; add shared ingress limits
and a shared message bus if running multiple horizontal workers.
Monitor DB capacity and multiply `DB_POOL_SIZE` by worker/instance count.

On a bad release, pause writes and follow the backup/restore procedure in
[Migrations](MIGRATIONS.md). Do not run historical cleanup scripts, enable live
payments, or delete assignments as a recovery shortcut. Production migrations
and hosted provider verification were not performed as part of the local rebuild.

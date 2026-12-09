# Rebuild Verification - 16 October 2026

## Implemented

The existing FastAPI, MySQL and vanilla JavaScript stack is retained.

- Three connected portals with real role, ownership and agency boundaries.
- Consumer addresses, eligibility, transparent quotes, bookings, history,
  invoices, notifications, feedback and support.
- Integer-paise sandbox wallet ledger, idempotent payments/refunds and
  server-verified Razorpay test-mode integration. No live-money mode.
- Approved-agent dispatch, household approval/rejection, expiring OTP/QR
  confirmation and delivery audit history. No admin confirmation bypass.
- Agency management, inventory movements/transfers/adjustments, protected
  allocation, policy history, crisis controls, refunds and reconciliation views.
- Private validated JPEG/PNG identity photos outside the public static tree.
- One DB-free Algorithm Lab with agency stock snapshots, named custom rows,
  5,000-row stress presets, configurable policies, CSV/JSON and local scenarios.
- An original responsive Three.js city with reduced-motion/static fallbacks.

Historical executable patches and duplicate public templates were archived as
non-executable text. Active code has no hardcoded database/JWT/payment secrets.

## Important Files

- `app/core/access.py`: shared identity and scope authorization.
- `app/database.py`: bounded pool and business-transaction connection reuse.
- `app/bookings/service.py`, `app/payments/service.py`: authoritative booking and
  financial transitions.
- `app/delivery/service.py`: assignment/approval/verification state machine.
- `app/documents/service.py`: private validated storage and scoped retrieval.
- `app/allocation/simulation.py`: pure simulation, separate from live execution.
- `app/admin/operations.py`: persisted operational read models.
- `static/js/operations.js`, `consumer-portal.js`, `network-scene.js` and the
  dedicated HTML pages: integrated interfaces.

## Migration And API Changes

Run `python -m app.migrations` explicitly against a backed-up, intended database.
The five revisions establish the compatible baseline, paise ledger, delivery
state/verification records, inventory accounting and private document metadata.
Startup and HTTP requests never run schema migrations.

Key API families are `/operations`, `/payments`, `/documents`, `/consumer`,
`/agent`, `/consumers/portal`, `/supply` and `/allocation`. See
[API workflows](docs/API_WORKFLOWS.md) and the running `/docs` schema.

Dependencies remain Python-based; supported package pins were refreshed,
`email-validator` is explicit and unused passlib/Jinja2/Gunicorn were removed.
No new frontend framework or payment SDK was added. The test gateway uses the
Razorpay HTTPS API and supported browser Checkout.

## Verification

- Clean dependency installation and `pip check`: passed on Python 3.14.2.
- Full regression suite: 160 passed, 1 optional mocked Playwright fixture skipped,
  plus 159 subtests. One upstream TestClient deprecation warning remains.
- Disposable local MySQL: all 16 end-to-end groups passed; five migrations and
  no-op replay passed. Final upload 411/413 guards and login activation passed.
- Normal non-serve cleanup removed the generated test database and private photos.
- Real-browser checks: all three sign-ins, synthetic-record loading, private-photo
  listing, refund view, agency management, agency stock snapshot and custom Lab
  comparison. Desktop/mobile screenshots confirmed readable, nonblank interfaces.
- Three.js canvas pixels were nonblank and changed between facility selections;
  the inspected scene RGB standard deviations were 49.5, 49.9 and 36.3.
- `git diff --check`: passed with Windows CR-at-EOL handling.

The example Lab scenario used domestic demand 5, commercial demand 6, stock 9,
and equal partial-allocation settings. FCFS allocated 3 domestic/6 commercial;
Smart allocated 5 domestic/4 commercial. Both used 100% of stock. This demonstrates
different priorities, not universal superiority of either algorithm.

![Public supply network](docs/screenshots/landing-desktop.jpg)

## Release Boundaries

No production database migration, reset, remote push or Render deployment was
performed. Razorpay provider credentials, real test callbacks/refunds, SMTP
deliverability, persistent private-photo storage and the pinned Render Python
3.11.9 environment still need staging verification. Do not use real funds or real
identity photos before storage retention, encryption and recovery are established.

Browser-local bearer tokens, CDN assets and process-local login throttling remain
documented hardening work. Email/SMS preferences are not proof of delivery; in-app
preferences are honored. No live driver map or automatic refill is fabricated.

Use the [runbook](docs/RUNBOOK.md), [migration guide](docs/MIGRATIONS.md) and
[Render procedure](docs/DEPLOYMENT.md). Configure `DB_*`, a persistent `SECRET_KEY`
and `PAYMENT_MODE=sandbox`; configure `PRIVATE_UPLOAD_DIR` for retained photos.
Optional `RAZORPAY_*` test credentials and `SMTP_*` settings enable those services.

# LPG Distribution Platform

A FastAPI/MySQL application for consumer refill bookings, agency operations and
verified delivery, with one shared backend and three role-specific portals.
This is independent software, not a government service. No PMUY/NFSA endorsement,
regulatory certification or measured production improvement is claimed.

![LPG landing page with the illustrative supply network](docs/screenshots/landing-desktop.jpg)

Actual desktop browser capture. The public network is illustrative, not live
operational tracking; test screenshots use synthetic records/scenarios.

## Implemented Workflows

- Consumer registration, manually reviewed KYC references, saved addresses,
  eligibility checks, booking history, **priority waitlist opt-in (`allow_waitlist`)**,
  statistical delivery-cadence estimates, invoice PDFs and support tickets.
- Sandbox wallet ledger in integer paise, idempotent settlement/refunds and
  Razorpay **test-mode** order, verification, webhook and reconciliation paths
  with **two-phase lock-free outbound HTTP** (`create_order` releases DB locks before external API calls).
- Agency-scoped inventory intake, reservations, movements, **empty-cylinder return
  accounting (`empty_returned`)**, allocation decisions, policy versions,
  crisis controls, **7-day demand forecasting with rebalancing suggestions**,
  **maintenance sweeps**, and operational read models.
- Agent registration and administrator review (with inactive/suspended 403 login rejection,
  ratings breakdown, dossier inspection and document preview in `/agents-page`),
  consumer assignment approval, expiring OTP/QR delivery confirmation (with QR code
  generation and `BarcodeDetector` camera scanning) and delivery event history.
- Scoped private JPEG/PNG identity/address photos (streamed in bounded chunks) and a
  read-only administrator delivery-confirmation audit, without exposing OTP/QR secrets.
- In-app notifications pushed live over **scoped Server-Sent Events (`GET /events/stream`)**
  and a public illustrative Three.js supply-network scene.
- One Algorithm Lab at `/simulator-page` (including **anonymized live pending-queue
  snapshots** from `/allocation/live-snapshot/{agency_id}`); `/allocation-lab` redirects there.
- **Strict Content-Security-Policy (`script-src 'self'`)**: zero inline executable
  `<script>` blocks, zero inline `on*` handlers, pure DOM construction without `innerHTML`
  sinks, and native `<dialog>` modals replacing browser `prompt()` dialogs.

**Payments are test-only.** No live gateway mode or compliant real-money wallet
is enabled. Existing `consumers.wallet_balance` values are preserved but are not
imported into the trusted paise ledger.

## Allocation

Smart Priority sorts domestic, essential and commercial requests using policy
ranks adjusted by waiting time: `score = rank - ageing_rate * waiting_days`.
It supports crisis caps and partial stock reservation. Operational reservations
retain the original booking quantity, date and invoice; incomplete reservations
or zero-stock waitlisted requests wait for further stock rather than creating
differently priced split bookings.
Ageing improves queue priority but cannot guarantee delivery without supply.

The DB-free simulator compares FCFS and Smart on the same submitted dataset (or an
anonymized live agency snapshot), with configurable partial allocation, crisis caps
and ageing. Results describe that scenario, not measured deployment performance.
Simulation does not update bookings, stock, payments or operational allocation history.

In the inspected two-order scenario, supply was 9 cylinders against domestic demand
of 5 and commercial demand of 6, with partial allocation enabled for both engines:

| Allocated | FCFS | Smart Priority |
| --- | --- | --- |
| Domestic | 3 | 5 |
| Commercial | 6 | 4 |
| Total / utilization | 9 / 100% | 9 / 100% |

This shows a different distribution of scarce stock, not a universal utilization
win. See the [actual Algorithm Lab screenshot](docs/screenshots/algorithm-lab.jpg).

## Architecture

```mermaid
flowchart TD
    Browser["Public site and three portals (strict script-src self, SSE updates)"] --> Proxy["Trusted ProxyHeadersMiddleware (opt-in)"]
    Proxy --> Main["app.main (CSP, Request-ID, routers)"]
    Main --> Access["app.core.access and app.auth (thread-safe lockouts)"]
    Access --> Services["Booking, Supply, Allocation, Delivery, Payment, Support"]
    Services --> DB["app.database (MySQL pool, TX scoping, static cache)"]
    Services --> Broker["app.core.events (DB audit + in-process SSE EventBroker)"]
    Broker --> Browser
    Main --> Sim["app.allocation.simulation (DB-free engine)"]
    Services -.-> Gateway["app.payments.gateway (Razorpay TEST outside DB lock)"]
    Services -.-> Mail["SMTP password reset (outside DB TX)"]
    Migration["Explicit python -m app.migrations (v001..v006)"] --> DB
```

See [Architecture](docs/ARCHITECTURE.md) for detailed module relationships,
real-time SSE/two-phase workflows, entity ownership, and separate booking/payment/delivery states.

Python 3.11 is the deployment target in `.python-version`. Current requirements
pin FastAPI 0.143.2, `python-multipart` 0.0.32 and `python-jose` 3.5.0, alongside
Pydantic 2, `mysql-connector-python`, direct bcrypt and Uvicorn.
The frontend is HTML/CSS/vanilla JavaScript with strict CSP compliance and Three.js
for the public scene.

## Local Start

Use a separate development MySQL 8 database, never a production database.
From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

The copy command is for first setup only; do not overwrite an existing `.env`.
Configure `.env` with the intended `DB_*` connection and a persistent generated
`SECRET_KEY`. Keep `PAYMENT_MODE=sandbox` and `TRUST_PROXY_HEADERS=false` for local
direct uvicorn runs (set `TRUST_PROXY_HEADERS=true` behind reverse proxies such as Render).
Create the empty database separately, then apply versioned migrations explicitly:

```powershell
python -m app.migrations
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Application startup and HTTP requests do not apply migrations. For an existing
database, **back up and rehearse restoration before running migrations**.
See [Runbook](docs/RUNBOOK.md) for first-administrator provisioning.

| Interface | Local URL |
| --- | --- |
| Public site / sign-in | `http://127.0.0.1:8000/` / `/login` |
| Password reset | `http://127.0.0.1:8000/reset-password` |
| Agency operations & agents | `http://127.0.0.1:8000/dashboard` / `/agents-page` |
| Consumer / agent | `/consumer-portal` / `/delivery-portal` |
| Algorithm Lab / API schema | `/simulator-page` / `/docs` |

The existing [Render deployment](https://lpg-distribution-system-wifr.onrender.com/)
is a deployment reference; repository commits do not themselves confirm live redeploy.

## Verification

```powershell
python -m pytest
python -m unittest discover -s tests -p test_security_boundaries.py -v
python -m unittest discover -s tests -p test_static_assets.py -v
```

In `.venv-rebuild` on Python 3.14.2, `python -m pytest` passed **175 tests with 1 skipped**
(optional `RUN_FRONTEND_BROWSER_TESTS=1` Playwright mock-browser fixture), including
**186 subtests** covering strict zero-inline-script CSP contracts, Node `--check` JS syntax
across all external scripts, two-phase lock-free gateway/SMTP behavior, trusted proxy IP
extraction, waitlist bookings, empty cylinder returns, forecasting/rebalancing, SSE scoping,
and `v006_performance_indexes`.

For local MySQL integration checks: `python -m scripts.verify_integration`.
It creates and finally drops its own randomly named database; it requires a
**local test account** with database-creation permissions. Live MySQL (`scripts.verify_integration`
with `v006_performance_indexes`) and live Playwright checks were not executed in this environment
because neither a local MySQL daemon nor Playwright binaries were installed.

Rebuilt frontend assets use `?v=20261209-v2` cache keys. HTML/JavaScript/CSS
responses use `Cache-Control: no-cache` for revalidation; authenticated responses
use `no-store`. See [Deployment](docs/DEPLOYMENT.md) for stale-asset and proxy checks.

## Operations And Limits

- [Runbook](docs/RUNBOOK.md): configuration, account setup and daily operations.
- [Migrations](docs/MIGRATIONS.md): backup, revision review (`v001`–`v006`) and restore strategy.
- [Deployment](docs/DEPLOYMENT.md): Render proxy config, readiness and release gates.
- [Payments](docs/PAYMENTS.md): sandbox/test flows and financial reconciliation.
- [API Workflows](docs/API_WORKFLOWS.md): authenticated booking/delivery, waitlist, SSE, and forecasting workflows.
- [Private Documents](docs/PRIVATE_DOCUMENTS.md): photo contract, storage and current integration status.
- [Security](SECURITY.md) and [Contributing](CONTRIBUTING.md).

External Razorpay test callbacks/refunds, SMTP delivery and hosted deployment
need environment-specific verification. KYC stores masked document references.
Private JPEG/PNG photo routes require a persistent private disk, coordinated backups,
retention rules and access review; it is not compliance-ready identity handling.
Photo submission does not verify identity or approve KYC/agents. Third-party
identity verification, live GPS location sharing and agent payouts are not configured.
Notification preferences do not imply SMS or automated physical refills are sent;
Statistical delivery cadence is an estimate from past delivered bookings, not telemetry.
SSE (`EventBroker`) and process-local login throttling operate per Python worker process;
multi-worker scaling benefits from sticky sessions or a shared Redis pub/sub / rate-limit store.

MIT licensed; see [LICENSE](LICENSE).

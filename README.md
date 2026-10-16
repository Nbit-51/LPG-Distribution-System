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
  eligibility checks, booking history, invoice PDFs and support tickets.
- Sandbox wallet ledger in integer paise, idempotent settlement/refunds and
  Razorpay **test-mode** order, verification, webhook and reconciliation paths.
- Agency-scoped inventory intake, reservations, movements, allocation decisions,
  policy versions, crisis controls and operational read models.
- Agent registration and administrator approval, consumer assignment approval,
  expiring OTP/QR delivery confirmation and delivery event history.
- Scoped private JPEG/PNG identity/address photos and a read-only administrator
  delivery-confirmation audit, without exposing OTP/QR secrets.
- In-app notifications and a public illustrative Three.js supply-network scene.
- One Algorithm Lab at `/simulator-page`; `/allocation-lab` redirects there.

**Payments are test-only.** No live gateway mode or compliant real-money wallet
is enabled. Existing `consumers.wallet_balance` values are preserved but are not
imported into the trusted paise ledger.

## Allocation

Smart Priority sorts domestic, essential and commercial requests using policy
ranks adjusted by waiting time: `score = rank - ageing_rate * waiting_days`.
It supports crisis caps and partial stock reservation. Operational reservations
retain the original booking quantity, date and invoice; incomplete reservations
wait for further stock rather than creating differently priced split bookings.
Ageing improves queue priority but cannot guarantee delivery without supply.

The DB-free simulator compares FCFS and Smart on the same submitted dataset,
with configurable partial allocation, crisis caps and ageing. Results describe
that scenario, not measured deployment performance. Simulation does not update
bookings, stock, payments or operational allocation history.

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
    Browser[Public site and three portals] --> Main[app.main / FastAPI routers]
    Main --> Access[app.core.access / app.auth]
    Access --> Services[Booking, supply, delivery, payment and support services]
    Services --> DB[app.database / MySQL transactions]
    Main --> Sim[app.allocation.simulation / DB-free calculations]
    Services --> Gateway[app.payments.gateway / Razorpay TEST only]
    Migration[Explicit python -m app.migrations] --> DB
```

See [Architecture](docs/ARCHITECTURE.md) for actual service relationships, entity
ownership and separate booking/payment/delivery states.

Python 3.11 is the deployment target in `.python-version`. Current requirements
pin FastAPI 0.143.2, `python-multipart` 0.0.32 and `python-jose` 3.5.0, alongside
Pydantic 2, `mysql-connector-python`, direct bcrypt and Uvicorn. Clean installation
and `pip check` passed in `.venv-rebuild` on Python 3.14.2. The full suite passed
160 tests with 1 optional mock-browser fixture skipped and 159 subtests.
The configured deployment interpreter remains Python 3.11.9; that is a separate
environment from this completed clean-install run.
The frontend is HTML/CSS/vanilla JavaScript, with Three.js for the public scene.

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
`SECRET_KEY`. Keep `PAYMENT_MODE=sandbox`. Create the empty database separately,
then apply versioned migrations explicitly:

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
| Agency operations | `http://127.0.0.1:8000/dashboard` |
| Consumer / agent | `/consumer-portal` / `/delivery-portal` |
| Algorithm Lab / API schema | `/simulator-page` / `/docs` |

The existing [Render deployment](https://lpg-distribution-system-wifr.onrender.com/)
is a deployment reference, not evidence that this rebuild has been deployed.

## Verification

```powershell
python -m pytest
python -m unittest discover -s tests -p test_security_boundaries.py -v
python -m unittest discover -s tests -p test_static_assets.py -v
```

For local MySQL integration checks: `python -m scripts.verify_integration`.
It creates and finally drops its own randomly named database; it requires a
**local test account** with database-creation permissions. Do not use production
credentials. All **16 API check groups passed** on
disposable local MySQL, including `v005_documents`, private-photo access controls
and secret-free delivery-confirmation audit. The final non-serve rerun also passed
411/413 upload-request guards and current-login activation checks, then removed
its exact disposable database and test photos successfully.
No production migrations were applied. `/login` serves the new `login.html`;
`/reset-password` serves the password-reset page.

Actual browser checks confirmed an animated nonblank landing canvas and working
facility selection at desktop
1265 x 712 and mobile 375 x 811, consumer sign-in/loading of synthetic database
records without horizontal overflow at 375 pixels, and adding/comparing a custom
five-cylinder Algorithm Lab request. These are real-browser checks, distinct from
the skipped optional Playwright mock fixture.
See [Integration Checks](docs/INTEGRATION.md) for coverage and limits.

Rebuilt frontend assets use `?v=20261016-rebuild` cache keys. HTML/JavaScript/CSS
responses use `Cache-Control: no-cache` for revalidation; authenticated responses
use `no-store`. See [Deployment](docs/DEPLOYMENT.md) for stale-asset checks.

## Operations And Limits

- [Runbook](docs/RUNBOOK.md): configuration, account setup and daily operations.
- [Migrations](docs/MIGRATIONS.md): backup, revision review and restore strategy.
- [Deployment](docs/DEPLOYMENT.md): Render, readiness and release gates.
- [Payments](docs/PAYMENTS.md): sandbox/test flows and financial reconciliation.
- [API Workflows](docs/API_WORKFLOWS.md): authenticated booking/delivery sequence.
- [Private Documents](docs/PRIVATE_DOCUMENTS.md): photo contract, storage and current integration status.
- [Security](SECURITY.md) and [Contributing](CONTRIBUTING.md).

External Razorpay test callbacks/refunds, SMTP delivery and hosted deployment
need environment-specific verification. KYC stores masked document references.
Private JPEG/PNG photo routes are registered and covered by the disposable API
check. Deployment still requires a persistent private disk, coordinated backups,
retention rules and access review; it is not compliance-ready identity handling.
Photo submission does not verify identity or approve KYC/agents. Third-party
identity verification, live agent location and agent payouts are not configured. Notification
preferences do not imply that SMS, email alerts or automated refills are sent.
CDN assets, browser-stored bearer tokens and process-local login throttling remain
deployment hardening considerations. Historical academic material is not a current
compliance or benchmark statement.

MIT licensed; see [LICENSE](LICENSE).

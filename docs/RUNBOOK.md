# Operator Runbook

Run commands from the repository root with MySQL 8. The configured deployment
target is Python 3.11.9; the completed clean validation used Python 3.14.2 in
`.venv-rebuild`. Never mix development/demo credentials with a production database.

## Configuration

`.env.example` lists supported settings; `.env` is local and must not be committed.
Environment variables override file settings. There is no bundled production
database or default administrator password.

| Setting | Operational meaning |
| --- | --- |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Explicit target database; use separate migration/runtime accounts. |
| `DB_POOL_SIZE` | Connections per process; default 5. Size against the DB connection limit and worker count. |
| `ENVIRONMENT` | Set exactly `production` for hosted production configuration checks. |
| `SECRET_KEY` | Persistent random value; at least 32 characters in production. Rotation invalidates signed tokens. |
| `CORS_ORIGINS` | JSON array of exact allowed cross-origin frontend origins; `[]` supports the same-origin UI. |
| `TRUST_PROXY_HEADERS`, `TRUSTED_PROXY_HOSTS` | Opt-in forwarding trust (`false` and `127.0.0.1` locally; enabled behind Render/Nginx reverse proxies). |
| `PUBLIC_BASE_URL` | Public HTTPS origin for a deployment. |
| `PAYMENT_MODE` | `sandbox` by default; only alternative is `razorpay_test`. |
| `DELIVERY_OTP_MINUTES` | Default 15; delivery verification clamps validity to 1-30 minutes. |
| `RESET_TOKEN_MINUTES` | Default 20 for password-reset tokens. |
| `SMTP_*` | Optional password-reset email transport; not a general SMS/notification service. |
| `PRIVATE_UPLOAD_DIR` | Private photo filesystem root; default `private_uploads`. Deploy with an absolute persistent path outside `static` and any public web root. |

An omitted development signing key is generated in memory. It changes between
processes/restarts and must not be used for deployed or multi-worker sessions.

## Bootstrap

1. Install `requirements-dev.txt` for local checks, or `requirements.txt` for runtime.
2. Create/select a dedicated database and configure its connection.
3. On an existing database, follow [Migrations](MIGRATIONS.md), including backup.
4. Run `python -m app.migrations` before starting the application.
5. Provision the first superadmin through a trusted local administrative session.
   There is no public superadmin signup. For a new database, start `python` and use:

```python
from getpass import getpass
from app.auth.service import register_admin, validate_password_strength

password = getpass("New administrator password: ")
validate_password_strength(password)
register_admin(input("Username: "), password, input("Full name: "),
               input("Email: "), role="superadmin")
del password
```

This explicitly writes one administrator to the configured database. Do not use
it to reset or overwrite an existing account. Additional administrators use the
superadmin-protected `POST /auth/register` workflow.

Start with `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.
Use `--reload` only during local development.
`/login` serves the current `static/login.html`; `/reset-password` serves the reset
form. Reset email still requires configured SMTP; a page alone does not send mail.

## Daily Workflow

1. Create/activate agencies and associate agency administrators with their agency.
2. Review submitted consumer KYC references. Submission sets `pending`, not `verified`;
   independently establish identity before recording administrator approval.
   The private-photo workflow is separate; uploading a photo never
   approves consumer KYC or an agent. See [Private Documents](PRIVATE_DOCUMENTS.md).
3. Review agent registrations. Explicit approval and availability are required for
   assignments; existing agents are not automatically approved by migration.
4. Receive stock, then run authorized agency allocation. Booking submission checks
   stock but does not itself reserve it; the priority allocator performs reservation.
5. Settle test payments before dispatch. Assign only fully allocated bookings to an
   approved available agent. Follow [API Workflows](API_WORKFLOWS.md) for delivery.
6. Review rejected/expired approvals, failed deliveries, support tickets and refunds.
   Approval expires after 24 hours and requires reassignment, not automatic consent.
   Use the dashboard **Run maintenance sweep** button or `POST /operations/maintenance/sweep`
   (or a cron job hitting that operator endpoint) to batch-expire overdue approvals and update shortage alerts.

## Diagnostics And Maintenance

`GET /health` is process liveness and does not require the DB. `GET /health/ready`
checks DB connectivity and returns 503 if unavailable; it does not certify migration
state, payment credentials or external services. Check revisions separately before release.
Use `X-Request-ID` to correlate API failures with server logs. Do not log bearer
tokens, OTPs, KYC references, passwords or provider secrets.

`/qr-page` is now the administrator delivery-verification audit. It reads
`GET /operations/bookings/{booking_id}/delivery-proof` under booking/agency scope:
assignments, approval/confirmation timestamps, attempt counts and events, not OTPs,
QR secrets or hashes. It cannot issue a proof or mark delivery complete as an admin.

`reset_pw.py --kind admin --account-id ID` and
`cleanup_bad_delivery_agents.py --agent-id ID` preview exact accounts by default.
`--apply` is an explicit write opt-in. Reset prompts with `getpass`; cleanup only
deactivates agents after unfinished-delivery checks and preserves assignments.
Historical files in `scripts/archive` must never be run in production.

`demo_seed.py` is disposable-database-only, dry-run by default, and not a migration.
Do not use historical root migration scripts as an alternative to the versioned runner.
For uncertainty about stock or money, pause affected operations and reconcile rather
than editing balances or deleting booking/delivery history.

Private-photo metadata and filesystem bytes require coordinated backups. Do not
serve `PRIVATE_UPLOAD_DIR` with a static mount or place it in a source-controlled
directory. Use a persistent private disk, paired encrypted backups, a documented
retention/deletion policy and regular review of agency/host/backup access. The
disposable API photo checks passed; hosted persistence,
restoration and compliance are not established by that result.

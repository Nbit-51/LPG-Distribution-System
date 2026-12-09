# Rebuild audit

Inspected 16 October 2026. FastAPI, Pydantic 2, MySQL 8 and vanilla HTML/JS are retained.
The working tree was clean when this work started. Existing MySQL table definitions
were inspected read-only; no operational rows were changed during audit.

## Confirmed gaps

- Three simulation interfaces: dashboard, allocation_lab.html, simulator.html.
- Booking, inventory, consumer CRUD, invoice and QR endpoints lack object authorization.
- Wallet top-ups accept browser-supplied amounts without gateway verification.
- Wallet debits, invoice generation and allocations lack atomic transaction boundaries.
- Agent delivery completion and QR scanning permit verification bypasses.
- KYC submission automatically verifies consumers; agent registration activates agents.
- Middleware acquires a database connection for every static page and health request.
- Default database/JWT credentials, unrestricted CORS, and returned password hashes.
- Inventory partial splits reset waiting dates and can diverge from paid invoices.
- Tracking interpolates imaginary coordinates and presents them as live tracking.
- Dashboard metrics disagree with API field names and forecasts invent default demand.
- Legacy migration scripts reseed/delete agency data; reset script resets every admin.
- No committed automated tests; no reproducible clean database baseline.
- English-only name filtering silently hides legitimate non-Latin names.

## Implementation order

1. Security, configuration, transaction helpers and additive migration runner.
2. Isolated simulation engine and one Algorithm Lab.
3. Ledger/payments, delivery state machine, approvals and expiring confirmations.
4. Connected operational portals, inventory, support and notifications.
5. Industrial Three.js landing page, accessibility and responsive checks.
6. Automated domain/API tests, migration validation and deployment documentation.

The deployment and real payment gateway require configured credentials and explicit
migration/deployment steps. They must not be described as verified merely from local tests.

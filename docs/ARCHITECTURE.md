# Architecture And State

These diagrams describe the current modules and persisted fields. Local offline
`pytest` checks pass against isolated/mocked and SQLite test fixtures; live MySQL
integration checks (including `v006_performance_indexes`) remain separate verification
steps documented in [Integration Checks](INTEGRATION.md).

## Module Relationships

```mermaid
flowchart TD
    UI["static portals (HTML/CSS + external JS, zero inline scripts)"] --> Proxy["ProxyHeadersMiddleware (TRUST_PROXY_HEADERS)"]
    Proxy --> Main["app.main (strict script-src self CSP, X-Request-ID)"]
    Main --> Routes["Registered app routers"]
    Routes --> Access["app.core.access"]
    Access --> Auth["app.auth.service (HS256 JWT, bcrypt, bounded lockout)"]
    Auth --> DB["app.database (pooled MySQL TX, TTL ping check, bounded cache)"]
    Routes --> Booking["app.bookings.service (waitlist + idempotency)"]
    Routes --> Allocation["app.allocation.service (queue, sweep, live-snapshot)"]
    Routes --> Delivery["app.delivery.service (OTP/QR + empty_returned)"]
    Routes --> Payments["app.payments.service (two-phase order creation)"]
    Routes --> Other["Consumer, Agency, Support, Admin Forecast, Operations"]
    Routes --> Sim["app.allocation.simulation (DB-free engine)"]
    Booking --> Invoices["app.invoices.service"]
    Booking --> Payments
    Booking --> Supply["app.supply.service"]
    Allocation --> Sim
    Allocation --> Supply
    Delivery --> Supply
    Delivery --> Payments
    Services["Business services"] --> Broker["app.core.events (DB audit + in-process SSE EventBroker)"]
    Broker --> Stream["GET /events/stream (scoped SSE updates)"]
    Stream --> UI
    Supply --> DB
    Booking --> DB
    Invoices --> DB
    Payments --> DB
    Allocation --> DB
    Delivery --> DB
    Other --> DB
    Payments -.->|"Outside DB TX & lock"| Gateway["app.payments.gateway (sandbox or Razorpay TEST)"]
    AuthRoutes["app.auth.reset"] -.->|"Outside DB TX"| SMTP["smtplib relay"]
    Routes --> DocRoutes["app.documents.routes (length guard & scoped routes)"]
    DocRoutes --> Docs["app.documents.service (chunked integrity read)"]
    Docs --> DB
    Docs --> Photo["Pillow decode and clean re-encode"]
    Docs --> Private["PRIVATE_UPLOAD_DIR"]
    Operator["Explicit release command"] --> Runner["app.migrations (v001 through v006)"]
    Runner --> DB
```

`app.core.events` writes `platform_events` and `notifications` rows via `app.database`
and broadcasts lightweight update triggers to scoped channels (`consumer`, `agent`, `agency`,
`global_admin`) via the in-process `EventBroker`, which feeds connected `GET /events/stream`
SSE clients without holding MySQL connections open. Both outbound payment gateway order
creation (`RazorpayTestGateway.create_order`) and password-reset SMTP delivery (`smtplib.SMTP`)
run outside open MySQL transactions/locks so external latency cannot exhaust `DB_POOL_SIZE`.
Read-only static metadata caches (`priority_policies`, `booking_restrictions`) are bounded
(`MAX_STATIC_CACHE = 128`) and explicitly cleared via `invalidate_static_cache()` when
administrators update policies.

The frontend response policy in `app.main` enforces strict CSP (`script-src 'self'`,
no `'unsafe-inline'`), `Cache-Control: no-store` when `Authorization` is present, and
`no-cache` for unauthenticated static HTML/JS/CSS revalidation using `?v=20261209-v2` keys.

## Two-Phase Order & Event Flow

```mermaid
sequenceDiagram
    participant Client as Portal Browser
    participant API as FastAPI Route / Service
    participant DB as MySQL Transaction
    participant Ext as Razorpay TEST / SMTP
    participant SSE as EventBroker (/events/stream)

    Client->>API: POST /payments/orders (with idempotency_key)
    API->>DB: Phase 1 - Lock & insert creating row
    DB-->>API: Commit placeholder & release lock
    API->>Ext: Phase 2 - Create external test order
    Ext-->>API: Provider order ID (or error deletes placeholder)
    API->>DB: Phase 3 - Update status=created, emit audit
    DB-->>SSE: publish_event to scoped agency/consumer channels
    SSE-->>Client: event: update (debounced UI refresh)
```

## Key Entities

```mermaid
erDiagram
    agencies ||--o{ consumers : serves
    agencies ||--o{ delivery_agents : associates
    agencies ||--o{ supply_stock : holds_batches
    consumers ||--o{ bookings : places
    consumers ||--o| wallet_accounts : opens_lazily
    wallet_accounts ||--o{ wallet_ledger : records
    consumers ||--o{ payments : owns
    bookings ||--o{ invoices : references
    bookings o|--o{ payments : may_pay_booking
    bookings ||--o{ allocations : reserves_from_batches
    supply_stock ||--o{ allocations : supplies
    bookings ||--o| inventory_reservations : tracks_quantities
    bookings ||--o{ delivery_assignments : retains_history
    delivery_agents ||--o{ delivery_assignments : performs
    delivery_assignments ||--o{ delivery_events : audits_transitions
    delivery_assignments ||--o{ delivery_verifications : issues_expiring_proofs
    bookings ||--o| refunds : has_refund
    agencies ||--o{ verification_documents : scopes_metadata
```

`inventory_reservations.empty_returned` tracks returned empty cylinder counts captured either
during OTP/QR completion (`POST /agent/bookings/{id}/complete`) or post-delivery
(`POST /agent/bookings/{id}/empty-return`, `POST /supply/bookings/{id}/empty-return`), paired
with `supply_stock.cylinders_returned` and `inventory_movements`.

## Booking And Payment Fields

```mermaid
stateDiagram-v2
    state "bookings.status" as Booking {
        [*] --> pending
        pending --> approved: operator approval after payment
        pending --> allocated: complete stock reservation
        approved --> allocated: complete stock reservation
        pending --> pending: partial reservation or waitlist retains request
        approved --> pending: partial reservation
        pending --> cancelled: eligible cancellation
        approved --> cancelled: eligible cancellation
        allocated --> cancelled: eligible unassigned cancellation and stock release
    }
    state "bookings.payment_status" as Payment {
        [*] --> unpaid
        state "pending" as unpaid
        state "paid" as settled
        state "refunded" as refunded
        unpaid --> settled: wallet debit or confirmed test settlement
        settled --> refunded: cancelled booking refund processed
    }
```

These fields remain independent. Delivery does **not** overwrite `bookings.status`; completion
updates `delivery_assignments` and `bookings.delivery_status` / `delivered_at`. A booking can
be waitlisted (`allow_waitlist=true`) or settled while awaiting stock, while dispatch requires
complete stock reservation and authoritative `paid` status.

## Assignment State

```mermaid
stateDiagram-v2
    [*] --> assigned
    assigned --> agent_accepted: assigned approved agent accepts
    assigned --> agent_rejected: agent rejects with reason
    assigned --> reassignment_required: release or audited reassignment
    agent_accepted --> consumer_approved: owning consumer approves before deadline
    agent_accepted --> consumer_rejected: owning consumer rejects
    agent_accepted --> approval_expired: expire-approval or maintenance sweep after 24h
    agent_accepted --> reassignment_required: release with reason
    consumer_approved --> out_for_delivery: paid booking and dispatch movement
    consumer_approved --> reassignment_required: release before dispatch
    out_for_delivery --> delivered: single-use OTP or scanned QR + empty_returned
    out_for_delivery --> failed: agent reports failure with reason
    failed --> reassignment_required: operator confirms returned stock
    delivered --> disputed: owning consumer raises dispute
```

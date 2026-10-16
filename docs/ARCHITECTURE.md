# Architecture And State

These diagrams describe the current modules and persisted fields, not a proposed
microservice architecture or a claim of deployment verification. Document routes
are registered, and the 16-group disposable-MySQL API run
passed, including `v005_documents`. Full-suite and actual-browser results, and
the pending rerun of new request-size integration assertions, are tracked
separately in [Integration Checks](INTEGRATION.md).

## Module Relationships

```mermaid
flowchart TD
    UI[static / public and role-specific portals] --> Main[app.main]
    Main --> Routes[Registered app routers]
    Routes --> Access[app.core.access]
    Access --> Auth[app.auth.service / JWT and direct bcrypt]
    Auth --> DB[app.database / MySQL transactions]
    Routes --> Booking[app.bookings.service]
    Routes --> Allocation[app.allocation.service]
    Routes --> Delivery[app.delivery.service via delivery_agents and qr routes]
    Routes --> Payments[app.payments.service]
    Routes --> Other[Consumer, agency, support and admin services]
    Routes --> Sim[app.allocation.simulation]
    Booking --> Invoices[app.invoices.service]
    Booking --> Payments
    Booking --> Supply[app.supply.service]
    Allocation --> Sim
    Allocation --> Supply
    Delivery --> Supply
    Delivery --> Payments
    Supply --> DB
    Booking --> DB
    Invoices --> DB
    Payments --> DB
    Allocation --> DB
    Delivery --> DB
    Other --> DB
    Payments --> Gateway[app.payments.gateway / sandbox or Razorpay TEST]
    Routes --> DocRoutes[app.documents.routes / scoped multipart and download]
    DocRoutes --> Docs[app.documents.service]
    Docs --> DB
    Docs --> Photo[Pillow decode and fresh JPEG or PNG encoding]
    Docs --> Private[PRIVATE_UPLOAD_DIR / private filesystem bytes]
    Operator[Explicit release command] --> Runner[app.migrations / v001 through v005]
    Runner --> DB
```

`app.core.events` writes audit/notification records through the database helper;
business services call it when recording operational events. It is not an external
message broker. MySQL transactions are request/business-operation scoped, not a
global transaction covering filesystem writes or payment-provider network calls.
Simulation has no outgoing database edge: `allocation_plan` is a pure calculation
used by both the simulator and the separately authorized operational allocator.
Startup imports routers but does not invoke the migration runner.
Document POST middleware requires numeric Content-Length with a 5 MiB declared
request cap; the photo reader/decoder separately enforces 4 MiB actual photo bytes.
The admin delivery-proof endpoint exposes audit state only, never confirmation
secrets or an administrator completion bypass.

The frontend response policy is also in `app.main`: requests with Authorization
receive `Cache-Control: no-store`; otherwise HTML, JavaScript and CSS responses
receive `no-cache` for revalidation. Rebuilt landing/auth/consumer assets use
`?v=20261016-rebuild` URL versions. This is cache invalidation, not a new backend
or a change to object authorization.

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

The diagram is a relationship summary, not a complete schema. Services require
one authoritative invoice for financial checks; legacy duplicate invoices need
reconciliation. Wallet payments need not reference a booking. `verification_documents`
uses `actor_type` plus `actor_id` for consumer/agent ownership, validated in the
service rather than a polymorphic SQL foreign key. It stores metadata/hash, not
image bytes. `bookings.current_assignment_id` identifies the active assignment;
older assignment/event rows remain history. Legacy wallet fields are not a source
of trusted opening credit for the paise ledger.

## Booking And Payment Fields

```mermaid
stateDiagram-v2
    state "bookings.status" as Booking {
        [*] --> pending
        pending --> approved: operator approval after payment
        pending --> allocated: complete stock reservation
        approved --> allocated: complete stock reservation
        pending --> pending: partial reservation retains request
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

These fields are independent. Delivery does **not** change `bookings.status` to
`delivered`; completion updates delivery/assignment state and timestamps. A booking
can be paid while waiting for stock, or allocated while awaiting gateway payment.
Dispatch requires complete allocation and authoritative settled payment. Refund
provider progress is tracked separately in `refunds.status`.

## Assignment State

```mermaid
stateDiagram-v2
    [*] --> assigned
    assigned --> agent_accepted: assigned approved agent accepts
    assigned --> agent_rejected: agent rejects with reason
    assigned --> reassignment_required: release or audited reassignment
    agent_accepted --> consumer_approved: owning consumer approves before deadline
    agent_accepted --> consumer_rejected: owning consumer rejects
    agent_accepted --> approval_expired: authorized expiry after 24 hours
    agent_accepted --> reassignment_required: release with reason
    consumer_approved --> out_for_delivery: paid booking and dispatch movement
    consumer_approved --> reassignment_required: release before dispatch
    out_for_delivery --> delivered: valid current single-use OTP or QR
    out_for_delivery --> failed: agent reports failure with reason
    failed --> reassignment_required: operator confirms returned stock
    delivered --> disputed: owning consumer raises dispute
```

Release states clear the booking's agent and set its delivery state to
`reassignment_required`; a later assignment creates a **new** assignment row rather
than rewriting the old row to `assigned`. Stale proofs are revoked. Pending agent
approval, photo `submitted` metadata, consumer KYC review and consumer delivery
consent are separate decisions; none implies another.

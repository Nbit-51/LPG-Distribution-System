# API Workflows

The running application's `/docs` and `/openapi.json` define current request
schemas. This guide explains the main sequence, not every route. IDs below are
placeholders returned by earlier requests, never assumed agency IDs.

Protected calls use `Authorization: Bearer <token>`. Admin login uses form fields
`username` and `password` at `POST /auth/login`; consumer/agent login use JSON
`phone` and `password` at `/auth/consumer/login` and `/auth/agent/login`.
Use tokens only in their intended portal. Browser role flags do not grant access.
The browser sign-in route is `/login` (current `login.html`); password-reset UI is
`/reset-password`. Reset API request/confirm routes remain under
`/auth/password-reset`; email delivery requires SMTP configuration.
Authenticated responses use `Cache-Control: no-store`. Unauthenticated HTML,
JavaScript and CSS use `no-cache` revalidation; rebuilt frontend asset URLs carry
`?v=20261209-v2` and run under strict `script-src 'self'` CSP with no inline scripts.

## Authority

| Principal | Boundary |
| --- | --- |
| Superadmin | Authorized global administration. |
| Agency administrator | Operational changes only within its assigned agency. |
| Viewer | Scoped reads; no operator mutations. |
| Consumer | Its own account, bookings, payments, invoices and approvals. |
| Approved active agent | Its current assigned deliveries and permitted transitions. |

Static HTML may be public; the API enforces authorization. Public agency discovery
is limited to signup data, not inventory or internal administration.

## Booking To Delivery

1. `POST /auth/consumer/register` creates an account for an active agency.
   `POST /consumers/kyc/submit` records a masked reference and sets KYC `pending`.
   An authorized operator reviews with `PATCH /admin/consumers/{consumer_id}/kyc`,
   for example `{"status":"verified"}` after independent verification.
2. Use consumer portal/profile, address and quote routes under `/consumers/portal`.
   Booking rules require reviewed KYC, the connection's cylinder type, available
   stock, quota/refill eligibility and no conflicting active refill booking.
3. `POST /bookings/` (or `/consumers/portal/book`) accepts quantity, address selection,
   delivery preferences, `payment_method` (`wallet` or `razorpay`), `idempotency_key`,
   and opt-in `allow_waitlist` (default `false`). When enabled, consumers can queue
   refill requests even while agency stock is `0`; priority allocation reserves stock
   once replenished. Server always determines consumer/agency scope and price.
   Requests are dated today; delivery preferences do not backdate queue priority.
   Follow [Payments](PAYMENTS.md).
4. An operator receives stock with `POST /supply/` and runs
   `POST /allocation/run/{agency_id}`. Reservations consume available stock under
   transaction/agency locking. Partial reservations retain the request/invoice and
   original date; dispatch waits until fully allocated and payment settled.
5. Agents register at `POST /auth/agent/register`. An operator must explicitly
   review `PATCH /admin/delivery-agents/{agent_id}/approval`, using
   `{"status":"approved"}` or `{"status":"rejected"}` and optional reason.
   `approval_status` is also accepted as the field name. Approval is never implied
   by registration or migration. The approved agent sets
   `PATCH /agent/availability` with `{"available":true}`.
6. An operator assigns `POST /admin/bookings/{booking_id}/assign` with
   `{"agent_id":AGENT_ID}`. Retain the returned `assignment_id`.
7. The assigned agent accepts via `PATCH /agent/bookings/{booking_id}/status`
   with `{"status":"agent_accepted"}`. The consumer sees
   `GET /consumer/bookings/{booking_id}/delivery` and decides at
   `POST /consumer/bookings/{booking_id}/agent-approval` with
   `{"approved":true}` or `{"approved":false,"reason":"..."}`.
8. Only after consumer approval can the agent transition to `out_for_delivery`.
   The owning consumer requests a proof at
   `POST /consumer/bookings/{booking_id}/verification`; keep OTP/QR secret.
9. The assigned approved agent calls
   `POST /agent/bookings/{booking_id}/complete` with
   `{"assignment_id":ASSIGNMENT_ID,"method":"otp","code":"CONSUMER_CODE","empty_returned":0}`.
   `method: "qr"` uses the QR token generated from `GET /qr/{booking_id}` (either
   scanned in `/delivery-portal` via browser `BarcodeDetector` or entered directly).
   Post-delivery empty cylinder returns can also be recorded via
   `POST /agent/bookings/{booking_id}/empty-return` or
   `POST /supply/bookings/{booking_id}/empty-return`. Completion verifies the current
   assignment, consent, state, proof, expiry/attempt limits and payment.

The primary assignment path is:

```text
assigned -> agent_accepted -> consumer_approved -> out_for_delivery -> delivered
```

Direct status changes to `delivered` are rejected. OTP/QR verification is expiring,
single-use and capped at five failed attempts. Legacy QR tables/tokens do not
bypass the new verification service. Only the owning consumer can submit consumer
approval; an agent token cannot approve the agent's own assignment.

## Exceptions And History

Consumer rejection releases the assignment for reassignment. Approval deadlines
are 24 hours from agent acceptance; authorized `/expire-approval` actions trigger expiry/reassignment,
not automatic consent. There is no background promise of automatic reassignment.
An out-for-delivery failure needs the appropriate failed/return workflow before
stock can be made available again; do not null out `agent_id` or delete history.

Owners can cancel eligible bookings through `POST /bookings/{booking_id}/cancel`;
settled payments follow the idempotent refund workflow. Delivered bookings are not
ordinary cancellations. Use `/consumer/bookings/{booking_id}/dispute` for delivery
disputes and support tickets for follow-up. Invoice PDFs at
`GET /invoices/{invoice_id}/pdf` are protected by ownership/agency authorization.

Administrators inspect `GET /operations/bookings/{booking_id}/delivery-proof`,
also used by `/qr-page`, for scoped booking/assignment state, confirmation
expiry/use/revocation timestamps, attempts and delivery events. This read-only
response excludes OTPs, QR secrets, nonces and stored hashes. It is not an admin
delivery-completion or proof-generation endpoint and does not bypass consumer consent.

## Operations, Real-Time Streams & Simulation

- `GET /events/stream`: authenticated Server-Sent Events (`text/event-stream`, `Cache-Control: no-store`,
  `X-Accel-Buffering: no`) delivering scoped `audit` / `notification` triggers for consumers, agents,
  and administrators without holding MySQL connections open.
- `GET /admin/demand-forecast[?agency_id=N]`: computes 28-day empirical weekday patterns, 7-day
  demand projections, `days_of_supply`, shortage risk, and (for superadmins) intra-region
  rebalancing transfer suggestions actionable via `POST /supply/transfers`.
- `POST /operations/maintenance/sweep[?agency_id=N]`: operator endpoint to expire overdue 24h
  consumer approvals and upsert current daily `shortage_alerts`.
- `GET /allocation/live-snapshot/{agency_id}`: returns an anonymized snapshot of pending/approved
  bookings, active policy caps, ageing rate and current stock for dry-run comparison in Algorithm Lab.
- `GET /agencies/manage` and `GET /invoices/admin` accept server-side `search` queries (`payment_status` filter as well on `/invoices/admin`).

`POST /allocation/simulate` is a public, validated, bounded in-memory comparison;
it has no database calls and never executes an operational allocation. The lab
may save scenarios in the browser, not as shared production records.
`POST /allocation/run/{agency_id}` is a separate authenticated operator action.

Live GPS location is explicitly unavailable. Statistical cylinder cadence in
`GET /consumers/cylinder-status` computes average cycle days only when >= 2 historical
deliveries exist (`estimate_only: true`) and does not claim live sensor telemetry.
The KYC reference endpoint is distinct from the private-photo modules (`GET /documents/`,
`POST /documents/` and `GET /documents/{document_id}/file`).
For upload POSTs, missing or invalid `Content-Length` yields 411; a declared request over 5 MiB yields 413.
The actual JPEG/PNG photo limit remains 4 MiB after decoding/re-encoding. See
[Private Documents](PRIVATE_DOCUMENTS.md) for the actual multipart/validation
contract. Neither photo submission nor a KYC reference establishes identity or
changes approval automatically. In-app notifications and SSE updates do not imply external SMS/email
delivery; only the configured password-reset SMTP flow sends reset emails.
All payment modes remain test-only. See [Integration Checks](INTEGRATION.md) for current verification scope.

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
`?v=20261016-rebuild` to avoid stale scripts/styles.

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
3. `POST /bookings/` accepts quantity, address selection, delivery preferences,
   `payment_method` (`wallet` or `razorpay`) and an `idempotency_key`. The server
   determines consumer/agency scope and price. Requests are dated today; delivery
   preferences do not backdate queue priority. Follow [Payments](PAYMENTS.md).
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
   `{"assignment_id":ASSIGNMENT_ID,"method":"otp","code":"CONSUMER_CODE"}`.
   `method: "qr"` uses the issued QR token. Completion verifies the current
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

## Simulation And External Services

`POST /allocation/simulate` is a public, validated, bounded in-memory comparison;
it has no database calls and never executes an operational allocation. The lab
may save scenarios in the browser, not as shared production records.
`POST /allocation/run/{agency_id}` is a separate authenticated operator action.

Live location is explicitly unavailable. The KYC reference endpoint is distinct
from the private-photo modules. Their scoped API is `GET /documents/`,
`POST /documents/` and `GET /documents/{document_id}/file`. These routes are registered
and included in the successful 16-group disposable-MySQL API run. The full suite
also passed; new request-size integration assertions await the non-serve rerun.
For upload POSTs, missing
or invalid `Content-Length` yields 411; a declared request over 5 MiB yields 413.
The actual JPEG/PNG photo limit remains 4 MiB after decoding/re-encoding. See
[Private Documents](PRIVATE_DOCUMENTS.md) for the actual multipart/validation
contract. Neither photo submission nor a KYC reference establishes identity or
changes approval automatically. In-app notifications do not imply SMS/email
delivery; only the configured password-reset SMTP flow sends reset emails.
All payment modes remain test-only. See [Integration Checks](INTEGRATION.md) for
what the local end-to-end run actually verified.

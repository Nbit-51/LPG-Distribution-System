# Payments And Wallets

This application supports **test value only**. It is not a licensed stored-value
wallet, a live payment deployment or a claim of financial/tax compliance.

## Modes

| `PAYMENT_MODE` | Behavior |
| --- | --- |
| `sandbox` | Default. Internal test orders/capture with no gateway credentials or real funds. |
| `razorpay_test` | Calls Razorpay's API with `rzp_test_` credentials and uses test Checkout. Requires provider setup and network access. |

No live mode is accepted. Configuration rejects non-test key IDs. Both modes report
`sandbox: true` and `real_money_enabled: false` from `GET /payments/config`.
Changing mode is configuration, not migration or reconciliation of existing orders;
preserve the original mode on each transaction and test a mode change in staging.

## Authoritative Records

Amounts in `payments`, `wallet_accounts`, `wallet_ledger` and `refunds` are integer
paise in INR: 100 paise equals one rupee. Ledger entries have unique references,
directions, categories, linked records and idempotency keys. Wallet mutations lock
the consumer/account and check ledger/account agreement; a mismatch requires
reconciliation, not a manual browser-supplied credit.

The legacy `consumers.wallet_balance` and `wallet_transactions` records are retained
but **not imported** into the trusted paise ledger. New wallet accounts start at
zero. There is no automatic balance-conversion or opening-credit tool. Investigate
legacy liabilities separately and design an audited reconciliation process before
granting value; never copy a mutable old balance directly into the new account.

## Consumer Flow

All requests require the consumer's bearer token. Retain an 8-100 character
idempotency key for retries of the same request; do not reuse it with changed inputs.

1. Wallet top-up: `POST /payments/orders` with
   `{"purpose":"wallet","amount_paise":10000,"idempotency_key":"topup-example-001"}`.
   The response's `order_id` identifies the persisted order.
2. In sandbox only, `POST /payments/sandbox/orders/{order_id}/capture` settles test
   value. Repeating the capture must not duplicate the credit.
3. Wallet booking: `POST /bookings/` with `payment_method: "wallet"` and a booking
   idempotency key. The server prices the booking and debits/creates the invoice
   within the booking transaction.
4. Direct test Checkout: create a booking with `payment_method: "razorpay"`, then
   create a payment order with `purpose: "booking"`, `booking_id`, and an idempotency
   key. **Do not send `amount_paise` for booking orders**; the backend derives it.
5. In `razorpay_test`, open Checkout with the returned order/key ID, then submit
   `order_id`, `razorpay_payment_id`, `razorpay_signature` to `POST /payments/verify`.
   Server HMAC checking plus provider lookup must confirm the captured payment,
   order, amount and currency before settlement. A browser success flag is not proof.

New COD bookings are rejected; legacy COD records remain readable. Fully allocated
stock alone does not authorize dispatch: the trusted booking payment must be paid.
Legacy bookings lacking paise totals require explicit reconciliation.

## Razorpay Test Setup

Set `PAYMENT_MODE=razorpay_test`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and a
separate `RAZORPAY_WEBHOOK_SECRET` through secret management. Only the public key ID
may reach Checkout. Configure an HTTPS webhook at `/payments/webhook` for
`payment.captured`, `payment.failed`, `refund.processed`, and `refund.failed`.

The handler verifies `X-Razorpay-Signature` over the original request bytes and
deduplicates events using their ID/body hash. Do not let a reverse proxy rewrite
the JSON body before signature checking. Checkout verification and webhook delivery
can arrive in either order; idempotent settlement is required in both paths.

Confirm test-mode capture settings, real hosted webhook delivery, callback signatures
and refund behavior with the provider before claiming that integration is verified.
The disposable local integration check uses the internal sandbox, not Razorpay.

## Reconciliation And Refunds

Agency-scoped administrators inspect `GET /payments/admin` and `/payments/refunds`.
Operators can reconcile `POST /payments/{order_id}/reconcile` and
`POST /payments/refunds/{refund_id}/reconcile`. The payment-reconcile route also
accepts an internal numeric payment ID. Keep public order IDs and internal IDs distinct.

Eligible cancellation records one refund per booking. Wallet refunds create a
ledger credit; gateway refunds track provider state. An administrator can request
`POST /payments/bookings/{booking_id}/refund` for an eligible cancelled booking.
Full booking refunds are supported, not arbitrary partial refunds or cash withdrawals.

On a provider timeout, preserve `pending`/`unknown` state and reconcile before
retrying; an unknown response does not establish failure. Do not resubmit a second
refund or mark it processed by editing SQL. Review event history, provider bindings
and ledger totals. Do not clear transaction history as part of migration or recovery.

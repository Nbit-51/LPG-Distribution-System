import hashlib
import json
import re
import secrets
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from app.config import settings
from app.database import execute_query, execute_update, transaction
from app.core.events import audit, notify
from app.payments.gateway import RazorpayTestGateway, GatewayError, verify_hmac


SYSTEM = {"kind": "system", "id": None}


def reference(prefix):
    return prefix + "_" + secrets.token_hex(12)


def money(value):
    return Decimal(int(value)) / Decimal(100)


def paise_from_rupees(value):
    try:
        amount = Decimal(str(value)) * 100
        if not amount.is_finite() or amount != amount.to_integral_value():
            raise ValueError("Amount must have at most two decimal places.")
        return validate_amount(int(amount))
    except (InvalidOperation, TypeError):
        raise ValueError("Invalid currency amount.")


def validate_amount(amount):
    if type(amount) is not int or not 1 <= amount <= 10_000_000:
        raise ValueError("Amount must be integer paise between 1 and 10000000.")
    return amount


def validate_key(key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{8,100}", key):
        raise ValueError("Use an 8-100 character idempotency key (letters, digits, . _ : -).")
    return key


def _lock_consumer(consumer_id):
    rows = execute_query("SELECT consumer_id FROM consumers WHERE consumer_id=%s FOR UPDATE", (consumer_id,))
    if not rows:
        raise ValueError("Consumer not found.")


def _account(consumer_id):
    _lock_consumer(consumer_id)
    execute_query("INSERT INTO wallet_accounts (consumer_id) VALUES (%s) ON DUPLICATE KEY UPDATE consumer_id=VALUES(consumer_id)", (consumer_id,), fetch=False)
    account = execute_query("SELECT * FROM wallet_accounts WHERE consumer_id=%s FOR UPDATE", (consumer_id,))[0]
    total = execute_query("""SELECT COALESCE(SUM(CASE WHEN direction='credit' THEN amount_paise ELSE -amount_paise END),0) AS balance_paise
        FROM wallet_ledger WHERE consumer_id=%s AND status='posted'""", (consumer_id,))[0]["balance_paise"]
    if int(total) != int(account["balance_paise"]):
        raise ValueError("Wallet account and ledger disagree. Financial reconciliation is required.")
    return account


def _post(consumer_id, amount_paise, direction, category, idempotency_key, booking_id=None, payment_id=None):
    validate_amount(amount_paise)
    validate_key(idempotency_key)
    account = _account(consumer_id)
    existing = execute_query("SELECT * FROM wallet_ledger WHERE consumer_id=%s AND idempotency_key=%s", (consumer_id, idempotency_key))
    if existing:
        row = existing[0]
        if any(row.get(k) != v for k, v in {"amount_paise": amount_paise, "direction": direction, "category": category, "booking_id": booking_id, "payment_id": payment_id}.items()):
            raise ValueError("Idempotency key was already used for a different wallet operation.")
        return row
    balance = int(account["balance_paise"]) + (amount_paise if direction == "credit" else -amount_paise)
    if balance < 0:
        raise ValueError("Insufficient sandbox wallet balance.")
    if direction == "debit":
        changed = execute_update("UPDATE wallet_accounts SET balance_paise=balance_paise-%s WHERE consumer_id=%s AND balance_paise >= %s", (amount_paise, consumer_id, amount_paise))
        if changed != 1:
            raise ValueError("Insufficient sandbox wallet balance.")
    else:
        execute_update("UPDATE wallet_accounts SET balance_paise=balance_paise+%s WHERE consumer_id=%s", (amount_paise, consumer_id))
    ledger_id = execute_query("""INSERT INTO wallet_ledger
        (reference,consumer_id,direction,category,amount_paise,balance_after_paise,booking_id,payment_id,idempotency_key,description,metadata)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (reference("LED"), consumer_id, direction, category, amount_paise, balance, booking_id, payment_id,
         idempotency_key, category.replace("_", " ").title(), json.dumps({"sandbox": True})), fetch=False)
    audit(SYSTEM, "wallet." + category, "wallet_ledger", ledger_id, {"consumer_id": consumer_id, "amount_paise": amount_paise, "direction": direction})
    return execute_query("SELECT * FROM wallet_ledger WHERE ledger_id=%s", (ledger_id,))[0]


def debit_wallet(consumer_id, amount_paise, idempotency_key, booking_id=None):
    with transaction():
        return _post(consumer_id, amount_paise, "debit", "booking_payment", idempotency_key, booking_id)


def wallet_history(consumer_id, page=1, page_size=50):
    rows = execute_query("SELECT * FROM wallet_ledger WHERE consumer_id=%s ORDER BY ledger_id DESC LIMIT %s OFFSET %s", (consumer_id, page_size, (page - 1) * page_size))
    for row in rows:
        row["amount"] = money(row["amount_paise"])
        row["transaction_id"] = row["ledger_id"]
        row["transaction_type"] = row["direction"]
    total = execute_query("SELECT COUNT(*) AS total FROM wallet_ledger WHERE consumer_id=%s", (consumer_id,))[0]["total"]
    return {"results": rows, "total": total, "page": page, "page_size": page_size}


def get_wallet(consumer_id):
    with transaction():
        account = _account(consumer_id)
        history = wallet_history(consumer_id)
        return {"balance_paise": int(account["balance_paise"]), "balance": money(account["balance_paise"]),
                "currency": "INR", "mode": settings.payment_mode, "sandbox": True,
                "transactions": history["results"], "total": history["total"]}


def config():
    return {"mode": settings.payment_mode, "sandbox": True, "currency": "INR", "real_money_enabled": False,
            "key_id": settings.razorpay_key_id if settings.payment_mode == "razorpay_test" else None}


def _payment_response(row):
    return {**row, "order_id": row["provider_order_id"], "amount": row["amount_paise"],
            "key_id": settings.razorpay_key_id if row["mode"] == "razorpay_test" else None,
            "sandbox": True, "currency": "INR"}


def get_payment(order_id, consumer_id=None):
    rows = execute_query("SELECT * FROM payments WHERE provider_order_id=%s", (order_id,))
    if not rows:
        raise HTTPException(404, "Payment order not found.")
    if consumer_id is not None and rows[0]["consumer_id"] != consumer_id:
        raise HTTPException(403, "This payment belongs to another account.")
    return rows[0]


def create_order(consumer_id, purpose, idempotency_key, amount_paise=None, booking_id=None):
    validate_key(idempotency_key)
    if purpose not in ("wallet", "booking"):
        raise ValueError("Unsupported payment purpose.")
    consumers = execute_query("SELECT consumer_id,agency_id,is_active FROM consumers WHERE consumer_id=%s", (consumer_id,))
    if not consumers or not consumers[0]["is_active"]:
        raise ValueError("Consumer is inactive.")
    agency_id = consumers[0]["agency_id"]
    ref = reference("PAY")
    creating_payment_id = None
    with transaction():
        execute_query("SELECT agency_id FROM agencies WHERE agency_id=%s FOR UPDATE", (agency_id,))
        _lock_consumer(consumer_id)
        booking = None
        if purpose == "booking":
            rows = execute_query("SELECT * FROM bookings WHERE booking_id=%s FOR UPDATE", (booking_id,))
            if not rows or rows[0]["consumer_id"] != consumer_id or rows[0]["agency_id"] != agency_id:
                raise HTTPException(403, "This booking is not payable by this account.")
            booking = rows[0]
            if booking.get("payment_method") != "razorpay":
                raise ValueError("This booking was not created for gateway payment.")
            amount_paise = booking.get("total_paise")
        elif booking_id is not None:
            raise ValueError("Wallet recharges cannot reference a booking.")
        validate_amount(amount_paise)
        existing = execute_query("SELECT * FROM payments WHERE consumer_id=%s AND idempotency_key=%s", (consumer_id, idempotency_key))
        if existing:
            old = existing[0]
            if (old["amount_paise"], old["purpose"], old.get("booking_id")) != (amount_paise, purpose, booking_id):
                raise ValueError("Idempotency key was already used for another order.")
            if old.get("status") == "creating":
                raise ValueError("Payment order creation is already in progress. Retry shortly.")
            return _payment_response(old)
        if booking:
            if booking["status"] == "cancelled" or booking.get("delivery_status") == "delivered" or booking.get("payment_status") in ("paid", "refunded"):
                raise ValueError("Booking is no longer payable.")
            old = execute_query("SELECT * FROM payments WHERE booking_id=%s ORDER BY payment_id DESC LIMIT 1", (booking_id,))
            if old and old[0].get("status") != "failed":
                if old[0].get("status") == "creating":
                    raise ValueError("Payment order creation is already in progress. Retry shortly.")
                return _payment_response(old[0])
        if settings.payment_mode == "sandbox":
            provider_order_id = reference("order_sandbox")
            payment_id = execute_query("""INSERT INTO payments
                (reference,consumer_id,agency_id,booking_id,purpose,mode,amount_paise,provider_order_id,idempotency_key)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (ref, consumer_id, agency_id, booking_id, purpose, settings.payment_mode, amount_paise, provider_order_id, idempotency_key), fetch=False)
            audit({"kind": "consumer", "id": consumer_id}, "payment.order_created", "payment", payment_id, {"mode": settings.payment_mode, "amount_paise": amount_paise})
            return _payment_response(get_payment(provider_order_id))
        creating_payment_id = execute_query("""INSERT INTO payments
            (reference,consumer_id,agency_id,booking_id,purpose,mode,amount_paise,status,provider_order_id,idempotency_key)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'creating',%s,%s)""",
            (ref, consumer_id, agency_id, booking_id, purpose, settings.payment_mode, amount_paise, "creating_" + ref, idempotency_key), fetch=False)
    # Run outbound gateway HTTP outside DB transactions and agency row locks.
    try:
        order = RazorpayTestGateway().create_order(amount_paise, ref)
        if order.get("amount") != amount_paise or order.get("currency") != "INR" or not order.get("id"):
            raise GatewayError("Provider returned an invalid order.")
        provider_order_id = order["id"]
        with transaction():
            changed = execute_update("UPDATE payments SET status='created',provider_order_id=%s WHERE payment_id=%s AND status='creating'", (provider_order_id, creating_payment_id))
            if changed != 1:
                raise GatewayError("Order reservation changed before provider confirmation.")
            audit({"kind": "consumer", "id": consumer_id}, "payment.order_created", "payment", creating_payment_id, {"mode": settings.payment_mode, "amount_paise": amount_paise})
            return _payment_response(get_payment(provider_order_id))
    except Exception:
        execute_update("DELETE FROM payments WHERE payment_id=%s AND status='creating'", (creating_payment_id,))
        raise


def validate_captured(payment, entity):
    if not entity.get("id") or entity.get("order_id") != payment["provider_order_id"]:
        raise ValueError("Provider payment/order binding does not match.")
    if type(entity.get("amount")) is not int or entity["amount"] != payment["amount_paise"] or entity.get("currency") != "INR":
        raise ValueError("Provider payment amount or currency does not match the server order.")
    if entity.get("status") != "captured" or entity.get("captured") is not True:
        raise ValueError("Payment has not been authoritatively captured.")
    if entity.get("amount_refunded", 0) != 0:
        raise ValueError("Refunded payments cannot grant value.")
    if payment.get("provider_payment_id") and payment["provider_payment_id"] != entity["id"]:
        raise ValueError("Order is already bound to another payment.")


def ensure_booking_paid(booking):
    """Transaction-aware dispatch/completion guard for the delivery service."""
    if booking.get("total_paise") is None:
        raise ValueError("Legacy booking requires explicit financial reconciliation before delivery.")
    if booking.get("payment_status") != "paid":
        raise ValueError("Booking payment must be settled before dispatch or delivery.")
    invoices = execute_query("SELECT total_paise,payment_status FROM invoices WHERE booking_id=%s", (booking["booking_id"],))
    if len(invoices) != 1 or invoices[0]["total_paise"] != booking["total_paise"] or invoices[0]["payment_status"] != "paid":
        raise ValueError("Booking invoice requires reconciliation before delivery.")
    return True


def _lock_payment(payment):
    execute_query("SELECT agency_id FROM agencies WHERE agency_id=%s FOR UPDATE", (payment["agency_id"],))
    _lock_consumer(payment["consumer_id"])
    if payment.get("booking_id"):
        execute_query("SELECT booking_id FROM bookings WHERE booking_id=%s FOR UPDATE", (payment["booking_id"],))
    return execute_query("SELECT * FROM payments WHERE payment_id=%s FOR UPDATE", (payment["payment_id"],))[0]


def settle(payment, entity, event=None):
    with transaction():
        payment = _lock_payment(payment)
        validate_captured(payment, entity)
        if event:
            old = execute_query("SELECT body_hash FROM payment_webhook_events WHERE event_id=%s", (event["id"],))
            if old:
                if old[0]["body_hash"] != event["hash"]:
                    raise ValueError("Webhook event identifier reused with a different body.")
                return _payment_response(payment)
        if payment["status"] not in ("captured", "refunded"):
            if payment["purpose"] == "wallet":
                _post(payment["consumer_id"], payment["amount_paise"], "credit", "gateway_topup", "payment:" + str(payment["payment_id"]), payment_id=payment["payment_id"])
            else:
                booking = execute_query("SELECT * FROM bookings WHERE booking_id=%s", (payment["booking_id"],))[0]
                if booking.get("total_paise") != payment["amount_paise"]:
                    raise ValueError("Invoice amount changed. Payment requires manual reconciliation.")
                execute_update("UPDATE bookings SET payment_status='paid' WHERE booking_id=%s", (payment["booking_id"],))
                execute_update("UPDATE invoices SET payment_status='paid' WHERE booking_id=%s", (payment["booking_id"],))
            execute_update("UPDATE payments SET status='captured',provider_payment_id=%s,settled_at=NOW(),failure_reason=NULL WHERE payment_id=%s", (entity["id"], payment["payment_id"]))
            audit(SYSTEM, "payment.captured", "payment", payment["payment_id"], {"provider_payment_id": entity["id"]})
            notify("consumer", payment["consumer_id"], "Test payment verified", "Your sandbox payment was verified.", payment.get("booking_id"))
            if payment.get("booking_id"):
                if booking["status"] == "cancelled" or booking.get("payment_status") == "paid":
                    # A late/duplicate captured payment is tracked for provider refund, never wallet credit.
                    _queue_gateway_refund({**payment, "provider_payment_id": entity["id"]})
        if event:
            execute_query("INSERT INTO payment_webhook_events (event_id,event_type,body_hash,payment_id) VALUES (%s,%s,%s,%s)", (event["id"], event["type"], event["hash"], payment["payment_id"]), fetch=False)
        return _payment_response(get_payment(payment["provider_order_id"]))


def verify_callback(consumer_id, order_id, payment_id, signature):
    payment = get_payment(order_id, consumer_id)
    if payment["mode"] != "razorpay_test" or settings.payment_mode != "razorpay_test":
        raise ValueError("Use the explicit sandbox capture endpoint for sandbox orders.")
    if not verify_hmac((payment["provider_order_id"] + "|" + payment_id).encode(), signature, settings.razorpay_key_secret):
        raise HTTPException(400, "Invalid payment signature.")
    entity = RazorpayTestGateway().fetch_payment(payment_id)
    if entity.get("id") != payment_id:
        raise ValueError("Provider payment identifier mismatch.")
    return settle(payment, entity)


def sandbox_capture(consumer_id, order_id):
    payment = get_payment(order_id, consumer_id)
    if settings.payment_mode != "sandbox" or payment["mode"] != "sandbox":
        raise HTTPException(403, "Sandbox capture is disabled for gateway orders.")
    return settle(payment, {"id": "pay_sandbox_" + str(payment["payment_id"]), "order_id": order_id,
                            "amount": payment["amount_paise"], "currency": "INR", "status": "captured", "captured": True})


def reconcile_payment(payment):
    if payment["mode"] == "sandbox":
        return _payment_response(payment)
    gateway = RazorpayTestGateway()
    if payment.get("provider_payment_id"):
        entity = gateway.fetch_payment(payment["provider_payment_id"])
        if entity.get("status") == "refunded" or entity.get("amount_refunded", 0):
            return {**_payment_response(payment), "requires_refund_reconciliation": True}
        return settle(payment, entity)
    items = gateway.request("GET", "orders/" + payment["provider_order_id"] + "/payments").get("items", [])
    for entity in items:
        if entity.get("status") == "captured":
            return settle(payment, gateway.fetch_payment(entity["id"]))
    return _payment_response(payment)


def webhook(raw_body, signature, event_id=None):
    if settings.payment_mode != "razorpay_test" or not verify_hmac(raw_body, signature, settings.razorpay_webhook_secret):
        raise HTTPException(400, "Invalid webhook signature or mode.")
    try:
        body = json.loads(raw_body)
        event_type = body["event"]
        if event_type not in ("payment.captured", "payment.failed", "refund.processed", "refund.failed"):
            return {"status": "ignored"}
        if event_type.startswith("refund."):
            entity = body["payload"]["refund"]["entity"]
            rows = execute_query("SELECT * FROM refunds WHERE provider_refund_id=%s", (entity["id"],))
            if not rows:
                receipt = entity.get("receipt") or entity.get("notes", {}).get("internal_reference")
                rows = execute_query("SELECT * FROM refunds WHERE reference=%s", (receipt,)) if receipt else []
            return process_refund(rows[0]["refund_id"]) if rows else {"status": "unmatched"}
        entity = body["payload"]["payment"]["entity"]
        payment = get_payment(entity["order_id"])
    except (KeyError, TypeError, AttributeError, UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(400, "Malformed webhook payload.")
    authoritative = RazorpayTestGateway().fetch_payment(entity["id"])
    if authoritative.get("id") != entity["id"] or authoritative.get("order_id") != payment["provider_order_id"]:
        raise ValueError("Webhook payment binding mismatch.")
    digest = hashlib.sha256(raw_body).hexdigest()
    if event_id is not None and (not event_id or len(event_id) > 120):
        raise ValueError("Invalid webhook event identifier.")
    event = {"id": event_id or digest, "type": event_type, "hash": digest}
    if authoritative.get("status") == "captured":
        return settle(payment, authoritative, event)
    if event_type == "payment.failed" and authoritative.get("status") == "failed":
        with transaction():
            payment = _lock_payment(payment)
            old = execute_query("SELECT body_hash FROM payment_webhook_events WHERE event_id=%s", (event["id"],))
            if old:
                if old[0]["body_hash"] != digest:
                    raise ValueError("Webhook event identifier reused with another body.")
                return {"status": payment["status"]}
            if payment["status"] == "created":
                execute_update("UPDATE payments SET status='failed',failure_reason='Provider confirmed failure' WHERE payment_id=%s", (payment["payment_id"],))
                audit(SYSTEM, "payment.failed", "payment", payment["payment_id"])
            execute_query("INSERT INTO payment_webhook_events (event_id,event_type,body_hash,payment_id) VALUES (%s,%s,%s,%s)", (event["id"], event["type"], digest, payment["payment_id"]), fetch=False)
        return {"status": "failed"}
    return {"status": "pending"}


def _queue_gateway_refund(payment):
    existing = execute_query("SELECT * FROM refunds WHERE booking_id=%s", (payment["booking_id"],))
    if existing:
        if existing[0].get("payment_id") != payment["payment_id"]:
            raise ValueError("Multiple captured payments require manual reconciliation.")
        return existing[0]
    refund_id = execute_query("INSERT INTO refunds (reference,payment_id,booking_id,consumer_id,amount_paise,method) VALUES (%s,%s,%s,%s,%s,'gateway')",
        (reference("REF"), payment["payment_id"], payment["booking_id"], payment["consumer_id"], payment["amount_paise"]), fetch=False)
    audit(SYSTEM, "refund.queued", "refund", refund_id)
    return execute_query("SELECT * FROM refunds WHERE refund_id=%s", (refund_id,))[0]


def refund_booking(booking_id):
    initial = execute_query("SELECT * FROM bookings WHERE booking_id=%s", (booking_id,))
    if not initial:
        raise ValueError("Booking not found.")
    with transaction():
        execute_query("SELECT agency_id FROM agencies WHERE agency_id=%s FOR UPDATE", (initial[0]["agency_id"],))
        _lock_consumer(initial[0]["consumer_id"])
        booking = execute_query("SELECT * FROM bookings WHERE booking_id=%s FOR UPDATE", (booking_id,))[0]
        if booking["status"] != "cancelled":
            raise ValueError("Only cancelled bookings are refundable.")
        old = execute_query("SELECT * FROM refunds WHERE booking_id=%s", (booking_id,))
        if old:
            return old[0]
        if booking.get("payment_status") != "paid":
            return None
        amount = booking.get("total_paise")
        validate_amount(amount)
        if booking["payment_method"] == "wallet":
            debit = execute_query("SELECT * FROM wallet_ledger WHERE consumer_id=%s AND booking_id=%s AND direction='debit' AND category='booking_payment'", (booking["consumer_id"], booking_id))
            if len(debit) != 1 or debit[0]["amount_paise"] != amount:
                raise ValueError("Wallet booking debit could not be reconciled.")
            _post(booking["consumer_id"], amount, "credit", "booking_refund", "refund:booking:" + str(booking_id), booking_id)
            refund_id = execute_query("INSERT INTO refunds (reference,booking_id,consumer_id,amount_paise,method,status,processed_at) VALUES (%s,%s,%s,%s,'wallet','processed',NOW())", (reference("REF"), booking_id, booking["consumer_id"], amount), fetch=False)
            _mark_refunded(booking_id, None)
            return execute_query("SELECT * FROM refunds WHERE refund_id=%s", (refund_id,))[0]
        rows = execute_query("SELECT * FROM payments WHERE booking_id=%s AND status='captured' FOR UPDATE", (booking_id,))
        if len(rows) != 1 or rows[0]["amount_paise"] != amount:
            raise ValueError("Captured booking payment could not be reconciled.")
        return _queue_gateway_refund(rows[0])


def _mark_refunded(booking_id, payment_id):
    execute_update("UPDATE bookings SET payment_status='refunded' WHERE booking_id=%s", (booking_id,))
    execute_update("UPDATE invoices SET payment_status='refunded' WHERE booking_id=%s", (booking_id,))
    if payment_id:
        execute_update("UPDATE payments SET status='refunded' WHERE payment_id=%s", (payment_id,))
    row = execute_query("SELECT consumer_id FROM bookings WHERE booking_id=%s", (booking_id,))[0]
    audit(SYSTEM, "booking.refunded", "booking", booking_id)
    notify("consumer", row["consumer_id"], "Sandbox refund processed", "The cancelled booking payment has been refunded.", booking_id)


def process_refund(refund_id):
    rows = execute_query("SELECT r.*,p.mode,p.provider_payment_id,p.agency_id FROM refunds r LEFT JOIN payments p ON r.payment_id=p.payment_id WHERE r.refund_id=%s", (refund_id,))
    if not rows:
        raise ValueError("Refund not found.")
    row = rows[0]
    if row["status"] == "processed" or row["method"] == "wallet":
        return row
    should_submit = False
    with transaction():
        execute_query("SELECT refund_id FROM refunds WHERE refund_id=%s FOR UPDATE", (refund_id,))
        current = execute_query("SELECT status FROM refunds WHERE refund_id=%s", (refund_id,))[0]["status"]
        if current == "processed":
            return {**row, "status": current}
        if current == "pending":
            should_submit = True
            execute_update("UPDATE refunds SET status='submitting' WHERE refund_id=%s", (refund_id,))
    try:
        if row["mode"] == "sandbox":
            entity = {"id": "rfnd_sandbox_" + str(refund_id), "payment_id": row["provider_payment_id"], "amount": row["amount_paise"], "currency": "INR", "status": "processed"}
        else:
            gateway = RazorpayTestGateway()
            existing = [item for item in gateway.payment_refunds(row["provider_payment_id"]) if item.get("receipt") == row["reference"] or item.get("notes", {}).get("internal_reference") == row["reference"]]
            if existing:
                entity = existing[0]
            elif should_submit:
                entity = gateway.refund(row["provider_payment_id"], row["amount_paise"], row["reference"])
            else:
                # An interrupted/ambiguous POST must never be blindly submitted twice.
                return {**row, "status": "unknown", "last_error": "Provider refund not found yet; reconcile again, do not resubmit."}
        if entity.get("payment_id") != row["provider_payment_id"] or entity.get("amount") != row["amount_paise"] or entity.get("currency") != "INR" or not entity.get("id"):
            raise GatewayError("Provider refund binding mismatch.")
        status = {"processed": "processed", "failed": "failed", "pending": "pending_provider"}.get(entity.get("status"), "unknown")
        with transaction():
            payment = get_payment(execute_query("SELECT provider_order_id FROM payments WHERE payment_id=%s", (row["payment_id"],))[0]["provider_order_id"])
            _lock_payment(payment)
            execute_query("SELECT refund_id FROM refunds WHERE refund_id=%s FOR UPDATE", (refund_id,))
            latest = execute_query("SELECT status FROM refunds WHERE refund_id=%s", (refund_id,))[0]["status"]
            if latest == "processed":
                return {**row, "status": latest}
            execute_update("UPDATE refunds SET status=%s,provider_refund_id=%s,last_error=NULL,processed_at=CASE WHEN %s='processed' THEN NOW() ELSE NULL END WHERE refund_id=%s", (status, entity["id"], status, refund_id))
            if status == "processed":
                _mark_refunded(row["booking_id"], row["payment_id"])
            audit(SYSTEM, "refund." + status, "refund", refund_id)
        return {**row, "status": status, "provider_refund_id": entity["id"]}
    except GatewayError as exc:
        execute_update("UPDATE refunds SET status='unknown',last_error=%s WHERE refund_id=%s AND status!='processed'", (str(exc)[:255], refund_id))
        return {**row, "status": "unknown", "last_error": str(exc)}

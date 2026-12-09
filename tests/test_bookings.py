import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from app.bookings import service
from app.bookings.schemas import BookingCreate
from app.consumers import service as consumers
from app.consumers.schemas import AddressCreate, AddressUpdate
from app.core.access import principal
from app.invoices import service as invoices
from app.payments import service as payments
from app.payments.gateway import GatewayError
from test_payments import FinancialTestCase


class BookingTests(FinancialTestCase):
    def request(self, **kwargs):
        return BookingCreate(consumer_id=1, agency_id=1, payment_method="wallet", idempotency_key="booking-test-key", **kwargs)

    def test_integer_quote_and_decimal_invoice_are_identical(self):
        pricing = invoices.quote(2)
        self.assertEqual(pricing["total_paise"], 205600)
        self.assertEqual(pricing["subtotal_paise"] + pricing["cgst_paise"] + pricing["sgst_paise"] + pricing["delivery_fee_paise"], pricing["total_paise"])
        self.topup(300000)
        booking = service.create_booking(self.request(quantity=2))
        invoice = invoices.get_invoice_by_booking(booking["booking_id"])
        self.assertEqual(invoice["total_paise"], booking["total_paise"])
        self.assertEqual(payments.get_wallet(1)["balance_paise"], 94400)
        self.assertNotEqual(invoice["invoice_number"], "TEMP")
        self.assertEqual(invoice["quantity"], 2)

    def test_booking_idempotency_and_duplicate_active_rejection(self):
        self.topup(300000)
        booking = service.create_booking(self.request())
        retry = service.create_booking(self.request())
        self.assertEqual(booking["booking_id"], retry["booking_id"])
        with self.assertRaises(ValueError):
            service.create_booking(self.request(quantity=2))
        other = self.request().model_copy(update={"idempotency_key": "another-booking-key"})
        with self.assertRaises(ValueError):
            service.create_booking(other)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM invoices")[0]["n"], 1)

    def test_concurrent_booking_requests_create_one_debit(self):
        self.topup(300000)
        def book(index):
            try:
                return service.create_booking(self.request().model_copy(update={"idempotency_key": "parallel-book-" + str(index)}))
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(book, range(2)))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM wallet_ledger WHERE direction='debit'")[0]["n"], 1)

    def test_insufficient_wallet_rolls_back_booking_and_invoice(self):
        with self.assertRaises(ValueError):
            service.create_booking(self.request())
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM bookings")[0]["n"], 0)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM invoices")[0]["n"], 0)

    def test_cross_agency_kyc_date_type_and_stock_validation(self):
        self.topup(300000)
        cases = [self.request().model_copy(update={"agency_id": 2}),
                 self.request().model_copy(update={"booking_date": date.today() - timedelta(days=1)}),
                 self.request().model_copy(update={"cylinder_type": "commercial"})]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(ValueError):
                service.create_booking(data)
        self.db.update("UPDATE consumers SET kyc_status='pending' WHERE consumer_id=1")
        with self.assertRaises(ValueError):
            service.create_booking(self.request())
        self.db.update("UPDATE consumers SET kyc_status='verified' WHERE consumer_id=1")
        self.db.update("UPDATE supply_stock SET cylinders_available=0")
        with self.assertRaises(ValueError):
            service.create_booking(self.request())

    def test_cancellation_refund_exactly_once(self):
        self.topup(300000)
        booking = service.create_booking(self.request())
        result = service.cancel_booking(booking["booking_id"], "Changed plans")
        self.assertEqual(result["payment_status"], "refunded")
        service.cancel_booking(booking["booking_id"], "Retry")
        self.assertEqual(payments.get_wallet(1)["balance_paise"], 300000)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM refunds")[0]["n"], 1)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM wallet_ledger WHERE category='booking_refund'")[0]["n"], 1)

    def test_dispatched_booking_cannot_cancel_or_force_complete(self):
        self.topup()
        booking = service.create_booking(self.request())
        self.db.update("UPDATE bookings SET delivery_status='out_for_delivery' WHERE booking_id=?", (booking["booking_id"],))
        with self.assertRaises(ValueError):
            service.cancel_booking(booking["booking_id"])
        with self.assertRaises(ValueError):
            service.update_status(booking["booking_id"], "allocated")
        with self.assertRaises(ValueError):
            service.rate_agent(booking["booking_id"], 5, "Early")

    def test_gateway_booking_amount_is_server_bound_and_late_capture_refunds(self):
        request = self.request().model_copy(update={"payment_method": "razorpay"})
        booking = service.create_booking(request)
        order = payments.create_order(1, "booking", "booking-payment-order", booking_id=booking["booking_id"])
        self.assertEqual(order["amount_paise"], booking["total_paise"])
        service.cancel_booking(booking["booking_id"])
        payments.sandbox_capture(1, order["order_id"])
        refund = self.db.query("SELECT * FROM refunds")[0]
        self.assertEqual(refund["status"], "pending")
        payments.process_refund(refund["refund_id"])
        self.assertEqual(payments.get_wallet(1)["balance_paise"], 0)
        self.assertEqual(service.get_booking_by_id(booking["booking_id"])["payment_status"], "refunded")

    def test_failed_refund_is_not_blindly_resubmitted(self):
        booking = service.create_booking(self.request().model_copy(update={"payment_method": "razorpay"}))
        order = payments.create_order(1, "booking", "refund-order-key", booking_id=booking["booking_id"])
        payments.sandbox_capture(1, order["order_id"])
        self.db.update("UPDATE payments SET mode='razorpay_test'")
        with patch.object(payments, "RazorpayTestGateway") as gateway:
            gateway.return_value.payment_refunds.return_value = []
            gateway.return_value.refund.side_effect = GatewayError("response lost")
            result = service.cancel_booking(booking["booking_id"])
            self.assertEqual(result["refund"]["status"], "unknown")
            payments.process_refund(result["refund"]["refund_id"])
            gateway.return_value.refund.assert_called_once()
        self.assertEqual(service.get_booking_by_id(booking["booking_id"])["payment_status"], "paid")

    def test_readiness_guard_requires_exact_paid_invoice(self):
        booking = service.create_booking(self.request().model_copy(update={"payment_method": "razorpay"}))
        with self.assertRaises(ValueError):
            payments.ensure_booking_paid(booking)
        order = payments.create_order(1, "booking", "delivery-paid-order", booking_id=booking["booking_id"])
        payments.sandbox_capture(1, order["order_id"])
        self.assertTrue(payments.ensure_booking_paid(service.get_booking_by_id(booking["booking_id"])))
        self.db.update("UPDATE invoices SET total_paise=1")
        with self.assertRaises(ValueError):
            payments.ensure_booking_paid(service.get_booking_by_id(booking["booking_id"]))

    def test_address_scope_defaults_and_immutable_booking_snapshot(self):
        address = consumers.save_address(1, AddressCreate(label="Home", address_line="1 Test Road", city="Test City", postal_code="560001"))
        with self.assertRaises(ValueError):
            consumers.save_address(2, AddressUpdate(label="Hijack"), address["address_id"])
        self.topup()
        booking = service.create_booking(self.request(address_id=address["address_id"]))
        consumers.save_address(1, AddressUpdate(address_line="2 Changed Road"), address["address_id"])
        self.assertIn("1 Test Road", service.get_booking_by_id(booking["booking_id"])["service_address"])
        self.assertTrue(address["is_default"])

    def test_kyc_stays_pending_and_auto_refill_never_inserts_booking(self):
        self.db.update("UPDATE consumers SET kyc_status='unverified' WHERE consumer_id=1")
        result = consumers.submit_kyc(1, "ID", "123456789012")
        self.assertEqual(result["kyc_status"], "pending")
        self.assertEqual(result["kyc_doc_num"], "***9012")
        result = consumers.toggle_auto_refill(1, True, 1)
        self.assertFalse(result["auto_booked"])
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM bookings")[0]["n"], 0)

    def test_api_ownership_admin_scope_and_invoice_pdf(self):
        from app.bookings.routes import router as booking_router
        from app.invoices.routes import router as invoice_router
        app = FastAPI()
        app.include_router(booking_router)
        app.include_router(invoice_router)
        actor = {"kind": "consumer", "id": 1, "consumer_type": "domestic", "agency_id": 1}
        app.dependency_overrides[principal] = lambda: actor
        client = TestClient(app)
        self.topup()
        result = client.post("/bookings/", json={"quantity": 1, "payment_method": "wallet", "idempotency_key": "api-booking-key"})
        self.assertEqual(result.status_code, 201, result.text)
        booking_id = result.json()["booking_id"]
        invoice = invoices.get_invoice_by_booking(booking_id)
        pdf = client.get(f"/invoices/{invoice['invoice_id']}/pdf")
        self.assertEqual(pdf.status_code, 200, pdf.text[:100])
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        actor.update({"id": 2, "agency_id": 2})
        self.assertEqual(client.get(f"/bookings/{booking_id}").status_code, 403)
        self.assertEqual(client.get(f"/invoices/{invoice['invoice_id']}/pdf").status_code, 403)
        actor.update({"kind": "admin", "role": "agency_admin"})
        self.assertEqual(client.get(f"/invoices/{invoice['invoice_id']}").status_code, 403)
        actor.update({"agency_id": 1, "role": "viewer"})
        self.assertEqual(client.post(f"/bookings/{booking_id}/cancel", json={}).status_code, 403)


if __name__ == "__main__":
    unittest.main()

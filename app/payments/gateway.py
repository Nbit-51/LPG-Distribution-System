"""Small Razorpay REST adapter. Live credentials are deliberately unsupported."""
import base64
import hashlib
import hmac
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.config import settings


class GatewayError(ValueError):
    pass


def verify_hmac(message: bytes, signature: str, secret: str) -> bool:
    if not secret or not re.fullmatch(r"[a-fA-F0-9]{64}", signature or ""):
        return False
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.lower())


class RazorpayTestGateway:
    def __init__(self):
        if settings.payment_mode != "razorpay_test" or not settings.razorpay_key_id.startswith("rzp_test_") or not settings.razorpay_key_secret:
            raise GatewayError("Configure Razorpay TEST credentials before using checkout.")

    def request(self, method, path, payload=None):
        if not re.fullmatch(r"[a-zA-Z0-9_/?=&.-]+", path):
            raise GatewayError("Invalid provider resource identifier.")
        auth = base64.b64encode(f"{settings.razorpay_key_id}:{settings.razorpay_key_secret}".encode()).decode()
        req = Request("https://api.razorpay.com/v1/" + path, method=method,
                      data=json.dumps(payload).encode() if payload is not None else None,
                      headers={"Authorization": "Basic " + auth, "Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=15) as response:
                return json.load(response)
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            raise GatewayError("Payment provider could not confirm this operation. Reconcile before retrying.") from exc

    def create_order(self, amount_paise, receipt):
        return self.request("POST", "orders", {"amount": amount_paise, "currency": "INR", "receipt": receipt})

    def fetch_payment(self, payment_id):
        return self.request("GET", "payments/" + payment_id)

    def payment_refunds(self, payment_id):
        # Full refunds only; a payment created here has at most one refund.
        return self.request("GET", "payments/" + payment_id + "/refunds?count=100").get("items", [])

    def refund(self, payment_id, amount_paise, receipt):
        return self.request("POST", "payments/" + payment_id + "/refund", {"amount": amount_paise, "receipt": receipt, "notes": {"internal_reference": receipt}})

import hashlib
import hmac

import httpx

from app.core.config import get_settings
from app.core.errors import AppError


def verify_signature(message: bytes, supplied: str, secret: str) -> bool:
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(expected, supplied)


class RazorpayGateway:
    """Small typed boundary; tests replace it with a fake, never a real charge."""

    def request(self, method: str, path: str, *, data: dict | None = None,
                params: dict | None = None, headers: dict | None = None) -> dict:
        settings = get_settings()
        if not settings.razorpay_key_id or not settings.razorpay_key_secret:
            raise AppError(503, "payments_unconfigured", "Configure Razorpay test credentials first")
        try:
            with httpx.Client(base_url="https://api.razorpay.com/v1/", timeout=10,
                              auth=(settings.razorpay_key_id, settings.razorpay_key_secret)) as client:
                response = client.request(method, path, json=data, params=params, headers=headers)
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AppError(502, "payment_provider_error", "Payment provider request failed; reconcile before retrying") from exc

    def create_order(self, booking_id: str, amount: int, currency: str) -> dict:
        return self.request("POST", "orders", data={"amount": amount, "currency": currency,
                                                    "receipt": booking_id})

    def fetch_payment(self, payment_id: str) -> dict:
        return self.request("GET", f"payments/{payment_id}")

    def fetch_order(self, order_id: str) -> dict:
        return self.request("GET", f"orders/{order_id}")

    def refund(self, payment_id: str, amount: int, request_key: str) -> dict:
        return self.request("POST", f"payments/{payment_id}/refund",
                            data={"amount": amount, "speed": "normal"},
                            headers={"X-Refund-Idempotency": request_key})

    def fetch_refund(self, refund_id: str) -> dict:
        return self.request("GET", f"refunds/{refund_id}")


def get_gateway() -> RazorpayGateway:
    return RazorpayGateway()

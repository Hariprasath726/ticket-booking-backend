import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Request

from app.api.dependencies import Cache, Customer, Db, Gateway
from app.core.config import get_settings
from app.core.errors import AppError
from app.integrations.razorpay_client import verify_signature
from app.integrations.redis_client import rate_limit
from app.repositories.payments import receive_event
from app.schemas.booking import BookingOutput, PaymentVerify
from app.schemas.payment import OrderOutput
from app.services import payment
from app.services.booking import output

router = APIRouter(tags=["Payments"])


@router.post("/bookings/{booking_id}/payment-order", response_model=OrderOutput, status_code=201)
def create_order(booking_id: uuid.UUID, db: Db, gateway: Gateway, user: Customer, cache: Cache):
    rate_limit(cache, "payment", str(user.id), get_settings().booking_rate_limit)
    return payment.create_order(db, gateway, booking_id, user.id)


@router.post("/bookings/{booking_id}/verify-payment", response_model=BookingOutput)
def verify_payment(booking_id: uuid.UUID, data: PaymentVerify, db: Db, cache: Cache,
                   gateway: Gateway, user: Customer):
    rate_limit(cache, "payment", str(user.id), get_settings().booking_rate_limit)
    return output(db, payment.verify_checkout(db, cache, gateway, booking_id, user.id, data))


@router.post("/webhooks/razorpay", status_code=202)
async def webhook(request: Request, db: Db, cache: Cache,
                  x_razorpay_signature: Annotated[str, Header(max_length=128)],
                  x_razorpay_event_id: Annotated[str, Header(min_length=1, max_length=150)]):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 1_048_576:
            raise AppError(413, "payload_too_large", "Webhook payload exceeds 1 MiB")
    if not verify_signature(bytes(raw), x_razorpay_signature, get_settings().razorpay_webhook_secret):
        raise AppError(400, "invalid_signature", "Invalid webhook signature")
    try:
        payload = json.loads(raw)
        event_type = payload["event"]
        if not isinstance(event_type, str) or len(event_type) > 80:
            raise ValueError("Invalid event type")
        entity = payload["payload"]["payment"]["entity"] if event_type == "payment.captured" else {}
        # Store only fields needed for reconciliation, avoiding payer details.
        sanitized = {key: entity.get(key) for key in ("id", "order_id", "amount", "currency", "status")}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise AppError(400, "invalid_webhook", "Malformed webhook payload") from exc
    # SQLAlchemy is synchronous. Keep DB work off the async event loop.
    from starlette.concurrency import run_in_threadpool

    def persist_and_process():
        event = receive_event(db, x_razorpay_event_id, event_type, sanitized)
        return payment.process_webhook(db, cache, event.id)

    status = await run_in_threadpool(persist_and_process)
    return {"accepted": True, "status": status}

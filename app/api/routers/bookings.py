import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Query
from sqlalchemy import select

from app.api.dependencies import Cache, Customer, Db
from app.core.config import get_settings
from app.integrations.redis_client import rate_limit
from app.models import Booking
from app.schemas.booking import BookingInput, BookingOutput
from app.services import booking as service

router = APIRouter(prefix="/bookings", tags=["Bookings"])


@router.post("", response_model=BookingOutput, status_code=201)
def create(data: BookingInput, db: Db, cache: Cache, user: Customer,
           idempotency_key: Annotated[uuid.UUID, Header()]):
    rate_limit(cache, "booking", str(user.id), get_settings().booking_rate_limit)
    return service.output(db, service.create_booking(db, cache, user.id, data, idempotency_key))


@router.get("", response_model=list[BookingOutput])
def history(db: Db, user: Customer, page: Annotated[int, Query(ge=1)] = 1,
            page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    rows = db.scalars(select(Booking).where(Booking.user_id == user.id)
                      .order_by(Booking.created_at.desc(), Booking.id)
                      .offset((page - 1) * page_size).limit(page_size))
    return [service.output(db, item) for item in rows]


@router.get("/{booking_id}", response_model=BookingOutput)
def detail(booking_id: uuid.UUID, db: Db, user: Customer):
    return service.output(db, service.owned(db, booking_id, user.id))


@router.post("/{booking_id}/cancel", response_model=BookingOutput)
def cancel(booking_id: uuid.UUID, db: Db, cache: Cache, user: Customer):
    rate_limit(cache, "booking", str(user.id), get_settings().booking_rate_limit)
    return service.output(db, service.cancel_booking(db, cache, booking_id, user.id))

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class BookingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    show_id: uuid.UUID
    show_seat_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def distinct_seats(self) -> "BookingInput":
        if len(set(self.show_seat_ids)) != len(self.show_seat_ids):
            raise ValueError("Duplicate seats are not allowed")
        return self


class BookingOutput(BaseModel):
    id: uuid.UUID
    show_id: uuid.UUID
    status: str
    total_paise: int
    currency: str
    expires_at: datetime
    created_at: datetime
    show_seat_ids: list[uuid.UUID]


class PaymentVerify(BaseModel):
    razorpay_payment_id: str = Field(min_length=1, max_length=80)
    razorpay_order_id: str = Field(min_length=1, max_length=80)
    razorpay_signature: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]+$")

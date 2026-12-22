import uuid

from pydantic import BaseModel, ConfigDict, Field


class OrderOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    booking_id: uuid.UUID
    provider_order_id: str | None
    amount_paise: int
    currency: str
    status: str


class ReconcileInput(BaseModel):
    provider_order_id: str = Field(pattern=r"^order_[A-Za-z0-9]+$", max_length=80)

import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EventInput(Input):
    kind: Literal["MOVIE", "EVENT"]
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    genre: str = Field(min_length=1, max_length=50)
    language: str = Field(min_length=1, max_length=50)
    duration_minutes: int = Field(gt=0, le=1440)
    is_active: bool = True


class VenueInput(Input):
    name: str = Field(min_length=1, max_length=150)
    city: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=500)
    timezone: str = "Asia/Kolkata"
    is_active: bool = True

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown IANA timezone") from exc
        return value


class ScreenInput(Input):
    venue_id: uuid.UUID
    name: str = Field(min_length=1, max_length=100)
    is_active: bool = True


class SeatInput(Input):
    row_label: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z0-9]+$")
    seat_number: int = Field(gt=0, le=10000)
    category: str = Field(default="STANDARD", min_length=1, max_length=40)


class LayoutInput(Input):
    seats: list[SeatInput] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def no_duplicates(self) -> "LayoutInput":
        labels = [(seat.row_label.upper(), seat.seat_number) for seat in self.seats]
        if len(set(labels)) != len(labels):
            raise ValueError("Duplicate seat labels")
        return self


class ShowInput(Input):
    event_id: uuid.UUID
    screen_id: uuid.UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    booking_closes_at: AwareDatetime
    price_paise: int = Field(gt=0, le=100_000_000)

    @model_validator(mode="after")
    def valid_times(self) -> "ShowInput":
        if self.ends_at <= self.starts_at:
            raise ValueError("Show end must follow start")
        if self.booking_closes_at > self.starts_at:
            raise ValueError("Booking must close by show start")
        return self


class ShowOutput(BaseModel):
    id: uuid.UUID
    title: str
    kind: str
    genre: str
    city: str
    venue: str
    screen: str
    starts_at: datetime
    ends_at: datetime
    booking_closes_at: datetime
    status: str
    timezone: str


class ShowPage(BaseModel):
    items: list[ShowOutput]
    page: int
    page_size: int
    total: int


class EventOutput(EventInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class VenueOutput(VenueInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class ScreenOutput(ScreenInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class SeatOutput(SeatInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    screen_id: uuid.UUID


class ShowRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    event_id: uuid.UUID
    screen_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    booking_closes_at: datetime
    status: str

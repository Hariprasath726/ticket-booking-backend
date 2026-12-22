import uuid

from fastapi import APIRouter

from app.api.dependencies import Admin, Cache, Db, Gateway
from app.models import Event, Screen, Venue
from app.schemas.catalog import EventInput, EventOutput, LayoutInput, ScreenInput, ScreenOutput, SeatOutput, ShowInput, ShowRecord, VenueInput, VenueOutput
from app.schemas.payment import OrderOutput, ReconcileInput
from app.services import catalog
from app.services.booking import cancel_show
from app.services.payment import reconcile_order

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.post("/events", response_model=EventOutput, status_code=201)
def create_event(data: EventInput, db: Db, cache: Cache, admin: Admin):
    return catalog.save_catalog(db, cache, Event, data)


@router.put("/events/{identifier}", response_model=EventOutput)
def update_event(identifier: uuid.UUID, data: EventInput, db: Db, cache: Cache, admin: Admin):
    return catalog.save_catalog(db, cache, Event, data, identifier)


@router.post("/venues", response_model=VenueOutput, status_code=201)
def create_venue(data: VenueInput, db: Db, cache: Cache, admin: Admin):
    return catalog.save_catalog(db, cache, Venue, data)


@router.put("/venues/{identifier}", response_model=VenueOutput)
def update_venue(identifier: uuid.UUID, data: VenueInput, db: Db, cache: Cache, admin: Admin):
    return catalog.save_catalog(db, cache, Venue, data, identifier)


@router.post("/screens", response_model=ScreenOutput, status_code=201)
def create_screen(data: ScreenInput, db: Db, cache: Cache, admin: Admin):
    return catalog.save_catalog(db, cache, Screen, data)


@router.put("/screens/{identifier}", response_model=ScreenOutput)
def update_screen(identifier: uuid.UUID, data: ScreenInput, db: Db, cache: Cache, admin: Admin):
    return catalog.save_catalog(db, cache, Screen, data, identifier)


@router.put("/screens/{identifier}/layout", response_model=list[SeatOutput])
def replace_layout(identifier: uuid.UUID, data: LayoutInput, db: Db, cache: Cache, admin: Admin):
    return catalog.replace_layout(db, cache, identifier, data)


@router.post("/shows", response_model=ShowRecord, status_code=201)
def create_show(data: ShowInput, db: Db, cache: Cache, admin: Admin):
    return catalog.create_show(db, cache, data)


@router.post("/shows/{identifier}/cancel", response_model=ShowRecord)
def cancel(identifier: uuid.UUID, db: Db, cache: Cache, admin: Admin):
    return cancel_show(db, cache, identifier)


@router.post("/payment-orders/{identifier}/reconcile", response_model=OrderOutput)
def reconcile(identifier: uuid.UUID, data: ReconcileInput, db: Db, gateway: Gateway, admin: Admin):
    return reconcile_order(db, gateway, identifier, data.provider_order_id)

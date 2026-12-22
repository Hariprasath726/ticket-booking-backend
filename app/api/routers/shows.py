import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import Cache, Db
from app.schemas.catalog import ShowPage
from app.services import catalog

router = APIRouter(prefix="/shows", tags=["Public shows"])


@router.get("", response_model=ShowPage)
def list_shows(db: Db, cache: Cache,
               city: Annotated[str | None, Query(max_length=100)] = None,
               day: Annotated[date | None, Query(alias="date")] = None,
               genre: Annotated[str | None, Query(max_length=50)] = None,
               search: Annotated[str | None, Query(max_length=100)] = None,
               page: Annotated[int, Query(ge=1, le=10000)] = 1,
               page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    return catalog.list_shows(db, cache, city, day, genre, search, page, page_size)


@router.get("/{show_id}/seats")
def seat_map(show_id: uuid.UUID, db: Db):
    return catalog.seat_map(db, show_id)

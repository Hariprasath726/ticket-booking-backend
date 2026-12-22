import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException

from app.api.dependencies import Cache, Db
from app.api.routers import admin, auth, bookings, payments, shows
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    get_settings()  # Fail immediately for invalid/missing configuration.
    configure_logging()
    application = FastAPI(title="Ticket Booking Backend", version="0.1.0",
                          description="Assigned-seat movie/event booking. Money is integer paise. Razorpay TEST mode only.")

    @application.middleware("http")
    async def request_logging(request: Request, call_next):
        request.state.request_id = str(uuid.uuid4())
        start = time.monotonic()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        logging.getLogger("http").info("method=%s path=%s status=%s duration_ms=%.2f request_id=%s",
                                      request.method, request.url.path, response.status_code,
                                      (time.monotonic() - start) * 1000, request.state.request_id)
        return response

    def error_body(request: Request, code: str, message: str, details=None) -> dict:
        return {"error": {"code": code, "message": message,
                          "request_id": getattr(request.state, "request_id", None), "details": details}}

    @application.exception_handler(AppError)
    async def application_error(request: Request, exc: AppError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else {}
        if exc.status == 429:
            headers["Retry-After"] = str(get_settings().rate_window_seconds)
        return JSONResponse(status_code=exc.status, content=error_body(request, exc.code, exc.message), headers=headers)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Do not echo submitted passwords, tokens, or raw input in validation errors.
        details = [{"location": list(error["loc"]), "type": error["type"], "message": error["msg"]}
                   for error in exc.errors()]
        return JSONResponse(status_code=422, content=error_body(request, "validation_error", "Invalid request", details))

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code,
                            content=error_body(request, "http_error", str(exc.detail)), headers=exc.headers)

    @application.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logging.getLogger("errors").error("unhandled_error type=%s request_id=%s", type(exc).__name__,
                                         getattr(request.state, "request_id", None))
        return JSONResponse(status_code=500, content=error_body(request, "internal_error", "An unexpected error occurred"))

    @application.get("/health/live", tags=["Health"])
    def live():
        return {"status": "ok"}

    @application.get("/health/ready", tags=["Health"])
    def ready(db: Db, cache: Cache):
        try:
            db.execute(text("SELECT 1"))
            cache.ping()
        except Exception as exc:
            raise AppError(503, "dependencies_unavailable", "Database or Redis is unavailable") from exc
        return {"status": "ready"}

    for router in (auth.router, admin.router, shows.router, bookings.router, payments.router):
        application.include_router(router, prefix="/api/v1")
    return application


app = create_app()

import json
import logging
from contextlib import asynccontextmanager
from threading import Event
from time import perf_counter
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .analysis import Gateway
from .development import router as development_router
from .governance import router as governance_router
from .review import router as review_router, settings
from .workflow import start_worker
from .db import database_url, session_factory
from .projects import get_session, router
from .sources import router as sources_router

logger = logging.getLogger("uvicorn.error")


def create_app(sessions=None, gateway=None, *, run_worker=None):
    @asynccontextmanager
    async def lifespan(app):
        stop = Event()
        enabled = run_worker if run_worker is not None else sessions is None
        if enabled:
            start_worker(app.state.sessions, app.state.gateway, stop)
        try:
            yield
        finally:
            stop.set()

    app = FastAPI(title="AI Data Engineering Copilot", version="0.2.0", lifespan=lifespan)
    app.state.gateway = gateway or Gateway()
    app.state.sessions = sessions or session_factory(database_url())
    app.include_router(router)
    app.include_router(sources_router)
    app.include_router(review_router)
    app.include_router(settings)
    app.include_router(governance_router)
    app.include_router(development_router)

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        request.state.request_id = str(uuid4())
        start = perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        logger.info(json.dumps({
            "event": "http_request",
            "request_id": request.state.request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round((perf_counter() - start) * 1000, 2),
        }))
        return response

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, error: SQLAlchemyError):
        logger.error(json.dumps({
            "event": "database_error",
            "request_id": request.state.request_id,
            "error_type": type(error).__name__,
        }))
        return JSONResponse(status_code=503, content={"detail": "Database unavailable"})

    @app.get("/api/health", tags=["Health"])
    def health(db: Session = Depends(get_session)):
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "reachable"}

    return app


app = create_app()

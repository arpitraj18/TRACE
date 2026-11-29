"""FastAPI application entry point.  Run:  uvicorn app.main:app --reload  (from backend/)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api import anomalies, incidents, misc, telemetry
from app.core.config import get_settings
from app.core.errors import TraceError
from app.core.logging import configure_logging
from app.database.init_db import init_db

logger = logging.getLogger("trace.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging(get_settings().log_level)
    init_db()
    logger.info("TRACE API started (LLM=%s, embeddings=%s, jobs=%s)", get_settings().llm_provider,
                get_settings().embedding_provider, get_settings().job_backend)
    yield


app = FastAPI(
    title="TRACE API",
    version=__version__,
    description="Intelligent incident detection and root cause analysis. Interactive docs for every endpoint.",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origin_list, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(TraceError)
async def trace_error_handler(_: Request, exc: TraceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": "Request validation failed", "errors": errors})


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"detail": f"Internal server error: {type(exc).__name__}"})


for router in (telemetry.router, anomalies.router, incidents.router, misc.jobs_router, misc.sim_router,
               misc.dash_router, misc.kb_router, misc.system_router):
    app.include_router(router)

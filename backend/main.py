import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import settings
from blynk_profiles import report_backend_profile
from poller import poller_loop
from ai import router as ai_router
from control import router as control_router
from export import router as export_router
from events import router as events_router
from sharing import router as sharing_router
from route_api import router as route_router
from transports import router as transports_router
from ambulance import router as ambulance_router
from home import router as home_router
from ambulance_demo import router as ambulance_demo_router
from ambulance_sharing import router as ambulance_sharing_router

logging.getLogger("httpx").setLevel(logging.WARNING)


def documentation_urls(environment: str):
    return (None, None, None) if environment == "prod" else ("/docs", "/redoc", "/openapi.json")


DOCS_URL, REDOC_URL, OPENAPI_URL = documentation_urls(settings.env)


@asynccontextmanager
async def lifespan(app: FastAPI):
    report_backend_profile(settings.blynk_backend_profile)
    task = None
    if settings.run_poller_in_api:
        if settings.env == "prod":
            logging.getLogger(__name__).warning("RUN_POLLER_IN_API is enabled in production")
        task = asyncio.create_task(poller_loop())
    yield
    if task:
        task.cancel()


app = FastAPI(
    title="Organ Transport Monitor API",
    lifespan=lifespan,
    docs_url=DOCS_URL,
    redoc_url=REDOC_URL,
    openapi_url=OPENAPI_URL,
)


@app.middleware("http")
async def security_and_body_limit(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > 65536:
        response = JSONResponse({"detail": "request body too large"}, status_code=413)
    else:
        body = await request.body()
        if len(body) > 65536:
            response = JSONResponse({"detail": "request body too large"}, status_code=413)
        else:
            response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Content-Disposition", "X-CSV-Has-Data"],
)

app.include_router(ai_router)
app.include_router(control_router)
app.include_router(export_router)
app.include_router(events_router)
app.include_router(sharing_router)
app.include_router(route_router)
app.include_router(transports_router)
app.include_router(ambulance_router)
app.include_router(home_router)
app.include_router(ambulance_demo_router)
app.include_router(ambulance_sharing_router)


@app.get("/health")
async def health():
    return {"status": "healthy"}


_deep_health_last = 0.0


@app.get("/health/deep")
async def deep_health():
    global _deep_health_last
    import time
    now = time.monotonic()
    if now - _deep_health_last < 1:
        return JSONResponse({"status": "degraded"}, status_code=429)
    _deep_health_last = now
    try:
        import asyncio
        await asyncio.to_thread(lambda: __import__("supabase_client").supabase.table("profiles").select("id").limit(1).execute())
        return {"status": "ok"}
    except Exception:
        return JSONResponse({"status": "degraded"}, status_code=503)

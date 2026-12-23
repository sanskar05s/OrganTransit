import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from poller import poller_loop
from ai import router as ai_router
from control import router as control_router
from transports import router as transports_router

logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = None
    if os.getenv("RUN_POLLER_IN_API", "false").lower() == "true":
        if os.getenv("ENV", "").lower() == "prod":
            logging.getLogger(__name__).warning("RUN_POLLER_IN_API is enabled in production")
        task = asyncio.create_task(poller_loop())
    yield
    if task:
        task.cancel()


app = FastAPI(title="Organ Transport Monitor API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.allowed_origins.split(",") if origin.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(ai_router)
app.include_router(control_router)
app.include_router(transports_router)


@app.get("/health")
async def health():
    return {"status": "healthy"}

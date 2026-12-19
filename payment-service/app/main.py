from contextlib import asynccontextmanager

from fastapi import FastAPI

from rsoi_auth import register_api

from app.config import settings
from app.database import async_engine
from app.routers.payments import router as payment_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await async_engine.dispose()


app = FastAPI(title="Payment Service", lifespan=lifespan)
register_api(app, settings, payment_router, prefix="/internal/v1")


@app.get("/manage/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}

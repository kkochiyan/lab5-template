from contextlib import asynccontextmanager

from fastapi import FastAPI

from rsoi_auth import register_api

from app.config import settings
from app.database import async_engine

from app.routers.hotels import router as hotel_router
from app.routers.reservations import router as reservation_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await async_engine.dispose()

app = FastAPI(title="Reservation Service", lifespan=lifespan)
register_api(app, settings, hotel_router, reservation_router, prefix="/internal/v1")


@app.get("/manage/health")
def health_check():
    return {"status": "ok"}

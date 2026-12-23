from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.database import close_database, connect_database
from app.routes.auth import router as auth_router
from app.routes.drivers import router as drivers_router
from app.routes.rides import router as rides_router
from app.services.auth import driver_profile_status, user_for_token
from app.services.driver_offers import driver_offer_connections


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_database()
    try:
        yield
    finally:
        await close_database()


app = FastAPI(
    title="RishiRides API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8081",
        "http://localhost:8082",
        "http://localhost:19006",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(auth_router, prefix="/api")
app.include_router(drivers_router)
app.include_router(drivers_router, prefix="/api")
app.include_router(rides_router)
app.include_router(rides_router, prefix="/api")


@app.get("/")
async def home():
    return {"message": "RishiRides API is running"}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/health")
async def api_health():
    return {"status": "ok"}


@app.websocket("/api/ws/driver-offers")
async def driver_offers(websocket: WebSocket):
    await websocket.accept()
    try:
        message = await websocket.receive_json()
        token = message.get("token") if isinstance(message, dict) and message.get("type") == "authenticate" else None
        driver = await user_for_token(token) if isinstance(token, str) else None
        if (
            not driver
            or driver.get("role") != "driver"
            or driver_profile_status(driver) != "approved"
            or (driver.get("availability_status") or driver.get("availabilityStatus")) != "online"
        ):
            await websocket.close(code=1008)
            return

        await driver_offer_connections.connect(websocket)
        await websocket.send_json({"type": "authenticated"})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        driver_offer_connections.disconnect(websocket)

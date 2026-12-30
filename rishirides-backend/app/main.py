from contextlib import asynccontextmanager
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from app.database import close_database, connect_database, rides, users
from app.routes.auth import router as auth_router
from app.routes.drivers import DriverLocation, router as drivers_router
from app.routes.platform import (
    admin_router,
    notifications_router,
    passengers_router,
    payments_router,
)
from app.routes.rides import router as rides_router
from app.services.auth import driver_profile_status, user_for_token
from app.services.driver_offers import driver_offer_connections
from app.services.ride_connections import ride_connections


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

app.include_router(auth_router, prefix="/api")
app.include_router(passengers_router, prefix="/api")
app.include_router(drivers_router, prefix="/api")
app.include_router(rides_router, prefix="/api")
app.include_router(payments_router, prefix="/api")
app.include_router(notifications_router, prefix="/api")
app.include_router(admin_router, prefix="/api")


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
            or driver.get("active_ride_id")
        ):
            await websocket.close(code=1008)
            return

        await driver_offer_connections.connect(websocket, driver["_id"])
        await websocket.send_json({"type": "authenticated"})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        driver_offer_connections.disconnect(websocket)


@app.websocket("/api/ws/rides/{ride_id}")
async def ride_updates(websocket: WebSocket, ride_id: str):
    await websocket.accept()
    connected = False
    try:
        if not ObjectId.is_valid(ride_id):
            await websocket.close(code=1008)
            return
        message = await websocket.receive_json()
        token = message.get("token") if isinstance(message, dict) and message.get("type") == "authenticate" else None
        user = await user_for_token(token) if isinstance(token, str) else None
        ride = await rides.find_one({
            "_id": ObjectId(ride_id),
            "ride_status": {"$in": ["searching", "requested", "accepted", "driver_arriving", "driver_arrived", "in_progress"]},
        })
        if not user or not ride:
            await websocket.close(code=1008)
            return
        is_driver = user.get("role") == "driver" and user["_id"] == ride.get("driver_id")
        is_passenger = user.get("role") == "passenger" and user["_id"] == ride.get("passenger_id")
        if not (is_driver or is_passenger):
            await websocket.close(code=1008)
            return
        if is_driver and driver_profile_status(user) != "approved":
            await websocket.close(code=1008)
            return

        await ride_connections.connect(websocket, ride_id)
        connected = True
        await websocket.send_json({"type": "authenticated", "ride_id": ride_id})
        while True:
            event = await websocket.receive_json()
            if not isinstance(event, dict):
                await websocket.close(code=1008)
                return
            active_ride = await rides.find_one({
                "_id": ObjectId(ride_id),
                "ride_status": {"$in": ["searching", "requested", "accepted", "driver_arriving", "driver_arrived", "in_progress"]},
                "passenger_id": ride.get("passenger_id"),
            })
            is_active_driver = user.get("role") == "driver" and user["_id"] == active_ride.get("driver_id") if active_ride else False
            is_active_passenger = user.get("role") == "passenger" and user["_id"] == active_ride.get("passenger_id") if active_ride else False
            if not active_ride or not (is_active_driver or is_active_passenger):
                await websocket.close(code=1008)
                return
            event_type = event.get("type")
            if event_type == "ride:location:subscribe":
                other_user_id = active_ride.get("driver_id") if is_passenger else None
                other_user = await users.find_one({"_id": other_user_id}) if other_user_id else None
                updated_at = (
                    other_user.get("location_updated_at")
                    if is_passenger and other_user
                    else active_ride.get("passenger_location_updated_at")
                )
                await websocket.send_json({
                    "type": "ride:location:updated",
                    "ride_id": ride_id,
                    "role": "driver" if is_passenger else "passenger",
                    "location": (
                        other_user.get("current_location")
                        if is_passenger and other_user
                        else active_ride.get("passenger_location")
                    ),
                    "updated_at": updated_at.isoformat() if isinstance(updated_at, datetime) else updated_at,
                })
                continue
            if event_type == "passenger:location:stop":
                if not is_passenger:
                    await websocket.close(code=1008)
                    return
                await rides.update_one(
                    {"_id": ObjectId(ride_id)},
                    {"$unset": {
                        "passenger_location": "",
                        "passenger_location_updated_at": "",
                    }},
                )
                await ride_connections.broadcast(ride_id, {
                    "type": "ride:location:updated",
                    "ride_id": ride_id,
                    "role": "passenger",
                    "location": None,
                    "updated_at": None,
                })
                continue
            expected_event = "driver:location:update" if is_driver else "passenger:location:update"
            if event_type != expected_event:
                await websocket.close(code=1008)
                return
            if active_ride.get("ride_status") not in {"accepted", "driver_arriving", "driver_arrived", "in_progress"}:
                await websocket.close(code=1008)
                return
            try:
                location = DriverLocation.model_validate(event.get("location"))
            except (ValidationError, TypeError):
                await websocket.close(code=1008)
                return
            updated_at = datetime.now(timezone.utc)
            if is_driver:
                await users.update_one(
                    {"_id": user["_id"]},
                    {"$set": {"current_location": location.model_dump(), "location_updated_at": updated_at}},
                )
            else:
                await rides.update_one(
                    {"_id": ObjectId(ride_id)},
                    {"$set": {
                        "passenger_location": location.model_dump(),
                        "passenger_location_updated_at": updated_at,
                    }},
                )
            await ride_connections.broadcast(ride_id, {
                "type": "ride:location:updated",
                "ride_id": ride_id,
                "role": user["role"],
                "location": location.model_dump(),
                "updated_at": updated_at.isoformat(),
            })
    except WebSocketDisconnect:
        pass
    finally:
        if connected:
            ride_connections.disconnect(websocket)

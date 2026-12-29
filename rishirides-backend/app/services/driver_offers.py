from bson import ObjectId
from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from app.database import rides, users
from app.services.geography import distance_km, ride_search_radius_km
from app.services.notification_service import create_notification


class DriverOfferConnections:
    def __init__(self):
        self._connections: dict[WebSocket, ObjectId] = {}

    async def connect(self, websocket: WebSocket, driver_id: ObjectId) -> None:
        self._connections[websocket] = driver_id

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.pop(websocket, None)

    async def offer_ride(self, ride_id: str) -> None:
        if not ObjectId.is_valid(ride_id):
            return
        ride = await rides.find_one({"_id": ObjectId(ride_id)})
        pickup = ride.get("pickup_coordinates") if ride else None
        if not pickup or ride.get("ride_status") not in ("searching", "requested"):
            return
        driver_ids = list(self._connections.values())
        drivers = users.find({
            "_id": {"$in": driver_ids},
            "role": "driver",
            "$and": [
                {"$or": [
                    {"availability_status": "online"},
                    {"availabilityStatus": "online"},
                ]},
                {"$or": [
                    {"active_ride_id": None},
                    {"active_ride_id": {"$exists": False}},
                ]},
                {"$or": [
                    {"profile_status": "approved"},
                    {"profile_status": {"$exists": False}, "is_verified": True},
                    {"profileStatus": "approved"},
                    {"profileStatus": {"$exists": False}, "isVerified": True},
                ]},
            ],
        })
        nearby_ids = {
            driver["_id"]
            async for driver in drivers
            if driver.get("current_location")
            and distance_km(pickup, driver["current_location"])
            <= ride_search_radius_km(ride.get("requested_at") or ride.get("createdAt"))
        }
        message = {"type": "ride:request:new", "ride_id": ride_id}
        for websocket, driver_id in tuple(self._connections.items()):
            if driver_id not in nearby_ids:
                continue
            await create_notification(
                driver_id,
                f"{ride_id}:ride-request:{driver_id}",
                "New ride nearby",
                "A new ride request is available near you.",
            )
            try:
                await websocket.send_json(message)
            except (WebSocketDisconnect, RuntimeError):
                self.disconnect(websocket)


driver_offer_connections = DriverOfferConnections()

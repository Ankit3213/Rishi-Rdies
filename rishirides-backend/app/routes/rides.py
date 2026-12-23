from datetime import datetime, timezone

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo import ReturnDocument

from app.database import rides
from app.services.auth import current_driver, current_passenger, require_approved_driver
from app.services.driver_offers import driver_offer_connections

router = APIRouter(prefix="/rides", tags=["Rides"])


class Coordinates(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Pickup(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    coordinates: Coordinates | None = None

    @field_validator("label")
    @classmethod
    def trim_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Pickup label cannot be empty.")
        return value


class RideRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    pickup: Pickup
    destination: str = Field(min_length=1, max_length=200)
    passenger_count: int = Field(alias="passengerCount", ge=1, le=6)

    @field_validator("destination")
    @classmethod
    def trim_destination(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Destination cannot be empty.")
        return value


class RideStatusUpdate(BaseModel):
    ride_status: str = Field(pattern=r"^(in_progress|completed|cancelled)$")


def can_transition(previous: str, next_status: str) -> bool:
    return (previous, next_status) in {
        ("accepted", "in_progress"),
        ("in_progress", "completed"),
        ("accepted", "cancelled"),
        ("in_progress", "cancelled"),
    }


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else None


def serialize_ride(ride: dict) -> dict:
    ride_id = str(ride["_id"])
    status = ride.get("ride_status", "requested")
    driver_id = ride.get("driver_id")
    pickup_location = ride.get("pickup_location")
    if not pickup_location:
        pickup_location = (ride.get("pickup") or {}).get("label", "")

    return {
        "id": ride_id,
        "_id": ride_id,
        "pickup_location": pickup_location,
        "pickup_coordinates": ride.get("pickup_coordinates")
        or (ride.get("pickup") or {}).get("coordinates"),
        "destination": ride.get("destination", ""),
        "fare_estimate": ride.get("fare_estimate"),
        "ride_status": status,
        "status": status,
        "driver_id": str(driver_id) if driver_id else None,
        "passenger_id": str(ride.get("passenger_id")) if ride.get("passenger_id") else None,
        "passenger_name": ride.get("passenger_name"),
        "passenger_mobile": ride.get("passenger_mobile"),
        "passenger_count": ride.get("passenger_count"),
        "vehicle_type": ride.get("vehicle_type"),
        "requested_at": _iso(ride.get("requested_at") or ride.get("createdAt")),
        "completed_at": _iso(ride.get("completed_at")),
    }


def _ride_id(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(status_code=400, detail="The ride ID is invalid.")
    return ObjectId(value)


@router.post("")
async def create_ride(data: RideRequest, passenger=Depends(current_passenger)):
    requested_at = datetime.now(timezone.utc)
    ride = {
        "passenger_id": passenger["_id"],
        "passenger_name": passenger.get("name") or passenger.get("full_name"),
        "passenger_mobile": passenger.get("mobile") or passenger.get("phone"),
        "pickup_location": data.pickup.label.strip(),
        "pickup_coordinates": data.pickup.coordinates.model_dump() if data.pickup.coordinates else None,
        "destination": data.destination.strip(),
        "passenger_count": data.passenger_count,
        "vehicle_type": "E-rickshaw" if data.passenger_count <= 3 else "CNG auto-rickshaw",
        "fare_estimate": None,
        "ride_status": "requested",
        "driver_id": None,
        "requested_at": requested_at,
        "updated_at": requested_at,
        "completed_at": None,
    }
    result = await rides.insert_one(ride)
    ride["_id"] = result.inserted_id
    await driver_offer_connections.offer_ride(str(result.inserted_id))
    return {"ride": serialize_ride(ride)}


@router.get("/mine")
async def passenger_rides(passenger=Depends(current_passenger)):
    cursor = rides.find({"passenger_id": passenger["_id"]}).sort("requested_at", -1).limit(50)
    return {"rides": [serialize_ride(ride) async for ride in cursor]}


@router.post("/{ride_id}/cancel")
async def cancel_ride(ride_id: str, passenger=Depends(current_passenger)):
    updated = await rides.find_one_and_update(
        {
            "_id": _ride_id(ride_id),
            "passenger_id": passenger["_id"],
            "ride_status": {"$in": ["requested", "accepted"]},
        },
        {"$set": {"ride_status": "cancelled", "updated_at": datetime.now(timezone.utc)}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="The ride was not found or can no longer be cancelled.")
    return {"ride": serialize_ride(updated)}


@router.get("/available")
async def available_rides(driver=Depends(current_driver)):
    require_approved_driver(driver)
    if (driver.get("availability_status") or driver.get("availabilityStatus")) != "online":
        return []
    cursor = rides.find({"ride_status": "requested", "driver_id": None}).sort("requested_at", 1).limit(50)
    return [serialize_ride(ride) async for ride in cursor]


@router.post("/{ride_id}/accept")
async def accept_ride(ride_id: str, driver=Depends(current_driver)):
    require_approved_driver(driver)
    if (driver.get("availability_status") or driver.get("availabilityStatus")) != "online":
        raise HTTPException(status_code=409, detail="Go online before accepting a ride.")

    updated = await rides.find_one_and_update(
        {"_id": _ride_id(ride_id), "ride_status": "requested", "driver_id": None},
        {
            "$set": {
                "ride_status": "accepted",
                "driver_id": driver["_id"],
                "updated_at": datetime.now(timezone.utc),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="This ride is no longer available.")
    return serialize_ride(updated)


@router.patch("/{ride_id}/status")
async def update_ride_status(
    ride_id: str,
    data: RideStatusUpdate,
    driver=Depends(current_driver),
):
    require_approved_driver(driver)
    current = await rides.find_one({"_id": _ride_id(ride_id), "driver_id": driver["_id"]})
    if not current:
        raise HTTPException(status_code=404, detail="The ride was not found or is not assigned to you.")
    if not can_transition(current.get("ride_status", ""), data.ride_status):
        raise HTTPException(status_code=409, detail="This ride cannot move to that status.")

    now = datetime.now(timezone.utc)
    updated = await rides.find_one_and_update(
        {
            "_id": current["_id"],
            "driver_id": driver["_id"],
            "ride_status": current["ride_status"],
        },
        {
            "$set": {
                "ride_status": data.ride_status,
                "updated_at": now,
                **({"completed_at": now} if data.ride_status == "completed" else {}),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="The ride status changed. Refresh and try again.")
    return serialize_ride(updated)

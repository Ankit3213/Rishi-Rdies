from datetime import datetime, timezone

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator
from pymongo import ReturnDocument

from app.database import rides, users
from app.services.auth import current_driver, current_passenger, current_user, require_approved_driver
from app.services.driver_offers import driver_offer_connections
from app.services.geography import distance_km
from app.services.notification_service import create_notification
from app.services.ride_connections import ride_connections

router = APIRouter(prefix="/rides", tags=["Rides"])


class Coordinates(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Pickup(BaseModel):
    label: str = Field(
        min_length=1,
        max_length=200,
        validation_alias=AliasChoices("label", "address"),
    )
    coordinates: Coordinates | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_coordinates(cls, value):
        if (
            isinstance(value, dict)
            and "coordinates" not in value
            and "latitude" in value
            and "longitude" in value
        ):
            return {
                **value,
                "coordinates": {
                    "latitude": value["latitude"],
                    "longitude": value["longitude"],
                },
            }
        return value

    @field_validator("label")
    @classmethod
    def trim_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Pickup label cannot be empty.")
        return value


class Destination(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    coordinates: Coordinates | None = None

    @field_validator("label")
    @classmethod
    def trim_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Destination label cannot be empty.")
        return value


class RideRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    pickup: Pickup
    destination: Destination | str
    passenger_count: int = Field(default=1, alias="passengerCount", ge=1, le=6)
    vehicle_type: str | None = Field(default=None, max_length=80)
    payment_method: str = Field(default="cash", pattern=r"^(cash|upi|card|wallet)$")

    @model_validator(mode="before")
    @classmethod
    def normalize_destination(cls, value):
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        destination = normalized.get("destination")
        if isinstance(destination, dict):
            normalized["destination"] = {
                "label": destination.get("address") or destination.get("label") or "",
                "coordinates": destination.get("coordinates") or (
                    {"latitude": destination["latitude"], "longitude": destination["longitude"]}
                    if isinstance(destination.get("latitude"), (int, float))
                    and isinstance(destination.get("longitude"), (int, float))
                    else None
                ),
            }
        return normalized

    @field_validator("destination", mode="before")
    @classmethod
    def trim_destination(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Destination cannot be empty.")
        return value


class RideStatusUpdate(BaseModel):
    ride_status: str = Field(pattern=r"^(driver_arriving|driver_arrived|in_progress|completed|cancelled)$")
    fare_estimate: float | None = Field(default=None, ge=0)
    payment_method: str | None = Field(default=None, pattern=r"^(cash|upi|card|wallet)$")


def can_transition(previous: str, next_status: str) -> bool:
    return (previous, next_status) in {
        ("accepted", "driver_arriving"),
        ("driver_arriving", "driver_arrived"),
        ("driver_arrived", "in_progress"),
        ("accepted", "in_progress"),
        ("driver_arriving", "in_progress"),
        ("in_progress", "completed"),
        ("accepted", "cancelled"),
        ("driver_arriving", "cancelled"),
        ("driver_arrived", "cancelled"),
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
        "destination_coordinates": ride.get("destination_coordinates"),
        "fare_estimate": ride.get("fare_estimate"),
        "ride_status": status,
        "status": status,
        "driver_id": str(driver_id) if driver_id else None,
        "passenger_id": str(ride.get("passenger_id")) if ride.get("passenger_id") else None,
        "passenger_name": ride.get("passenger_name"),
        "passenger_mobile": ride.get("passenger_mobile"),
        "passenger_count": ride.get("passenger_count"),
        "vehicle_type": ride.get("vehicle_type"),
        "payment_method": ride.get("payment_method", "cash"),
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
    destination_label = data.destination.label.strip() if isinstance(data.destination, Destination) else data.destination.strip()
    destination_coordinates = data.destination.coordinates.model_dump() if isinstance(data.destination, Destination) and data.destination.coordinates else None
    ride = {
        "passenger_id": passenger["_id"],
        "passenger_name": passenger.get("name") or passenger.get("full_name"),
        "passenger_mobile": passenger.get("mobile") or passenger.get("phone"),
        "pickup_location": data.pickup.label.strip(),
        "pickup_coordinates": data.pickup.coordinates.model_dump() if data.pickup.coordinates else None,
        "destination": destination_label,
        "destination_coordinates": destination_coordinates,
        "passenger_count": data.passenger_count,
        "vehicle_type": data.vehicle_type or ("E-rickshaw" if data.passenger_count <= 3 else "CNG auto-rickshaw"),
        "payment_method": data.payment_method,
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
            "ride_status": {"$in": ["requested", "accepted", "driver_arriving", "driver_arrived"]},
        },
        {"$set": {"ride_status": "cancelled", "updated_at": datetime.now(timezone.utc)}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="The ride was not found or can no longer be cancelled.")
    if updated.get("driver_id"):
        await users.update_one(
            {"_id": updated["driver_id"], "active_ride_id": updated["_id"]},
            {"$unset": {"active_ride_id": ""}},
        )
        await create_notification(
            updated["driver_id"],
            f"{updated['_id']}:cancelled:driver",
            "Ride cancelled",
            "The passenger cancelled the ride.",
        )
    await ride_connections.broadcast(str(updated["_id"]), {
        "type": "ride:cancelled",
        "ride_id": str(updated["_id"]),
    })
    return {"ride": serialize_ride(updated)}


@router.post("/{ride_id}/reject")
async def reject_ride(ride_id: str, driver=Depends(current_driver)):
    require_approved_driver(driver)
    if (driver.get("availability_status") or driver.get("availabilityStatus")) != "online":
        raise HTTPException(status_code=409, detail="Go online before rejecting a ride.")
    updated = await rides.find_one_and_update(
        {
            "_id": _ride_id(ride_id),
            "ride_status": "requested",
            "driver_id": None,
            "rejected_by": {"$ne": driver["_id"]},
        },
        {
            "$addToSet": {"rejected_by": driver["_id"]},
            "$set": {"updated_at": datetime.now(timezone.utc)},
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="This ride is no longer available.")
    await ride_connections.broadcast(str(updated["_id"]), {
        "type": "ride:rejected",
        "ride_id": str(updated["_id"]),
        "driver_id": str(driver["_id"]),
    })
    return {"rejected": True}


@router.get("/available")
async def available_rides(driver=Depends(current_driver)):
    require_approved_driver(driver)
    if (driver.get("availability_status") or driver.get("availabilityStatus")) != "online":
        return []
    if driver.get("active_ride_id") or not driver.get("current_location"):
        return []
    cursor = rides.find({
        "ride_status": "requested",
        "driver_id": None,
        "rejected_by": {"$ne": driver["_id"]},
        "pickup_coordinates": {"$ne": None},
    }).sort("requested_at", 1).limit(100)
    available = []
    async for ride in cursor:
        if distance_km(ride["pickup_coordinates"], driver["current_location"]) <= 10:
            available.append(serialize_ride(ride))
            if len(available) == 50:
                break
    return available


@router.get("/{ride_id}")
async def get_ride(ride_id: str, user=Depends(current_user)):
    ride = await rides.find_one({"_id": _ride_id(ride_id)})
    if not ride:
        raise HTTPException(status_code=404, detail="Ride not found.")
    if user.get("role") == "passenger":
        authorized = ride.get("passenger_id") == user["_id"]
    elif user.get("role") == "driver":
        authorized = ride.get("driver_id") == user["_id"]
    else:
        authorized = user.get("role") == "admin"
    if not authorized:
        raise HTTPException(status_code=403, detail="You are not allowed to view this ride.")
    return {"ride": serialize_ride(ride)}


@router.post("/{ride_id}/accept")
async def accept_ride(ride_id: str, driver=Depends(current_driver)):
    require_approved_driver(driver)
    if (driver.get("availability_status") or driver.get("availabilityStatus")) != "online":
        raise HTTPException(status_code=409, detail="Go online before accepting a ride.")

    object_id = _ride_id(ride_id)
    claimed_driver = await users.find_one_and_update(
        {
            "_id": driver["_id"],
            "role": "driver",
            "$and": [
                {"$or": [{"availability_status": "online"}, {"availabilityStatus": "online"}]},
                {"$or": [
                    {"active_ride_id": None},
                    {"active_ride_id": {"$exists": False}},
                ]},
            ],
        },
        {"$set": {"active_ride_id": object_id}},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed_driver:
        raise HTTPException(status_code=409, detail="You already have an active ride or are unavailable.")

    updated = await rides.find_one_and_update(
        {"_id": object_id, "ride_status": "requested", "driver_id": None},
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
        await users.update_one(
            {"_id": driver["_id"], "active_ride_id": object_id},
            {"$unset": {"active_ride_id": ""}},
        )
        raise HTTPException(status_code=409, detail="This ride is no longer available.")
    await ride_connections.broadcast(str(updated["_id"]), {
        "type": "ride:accepted",
        "ride_id": str(updated["_id"]),
        "driver_id": str(driver["_id"]),
    })
    await create_notification(
        updated["passenger_id"],
        f"{updated['_id']}:accepted:passenger",
        "Driver accepted your ride",
        "A driver has accepted your ride request.",
    )
    return serialize_ride(updated)


@router.get("/{ride_id}/driver")
async def get_assigned_driver(ride_id: str, passenger=Depends(current_passenger)):
    ride = await rides.find_one({
        "_id": _ride_id(ride_id),
        "passenger_id": passenger["_id"],
    })
    if not ride or not ride.get("driver_id"):
        raise HTTPException(status_code=404, detail="No driver is assigned to this ride.")
    driver = await users.find_one({
        "_id": ride["driver_id"],
        "role": "driver",
        "isActive": {"$ne": False},
    })
    if not driver:
        raise HTTPException(status_code=404, detail="The assigned driver could not be found.")
    return {
        "id": str(driver["_id"]),
        "name": driver.get("full_name") or driver.get("name", ""),
        "phone": driver.get("phone") or driver.get("mobile"),
        "vehicle_type": driver.get("vehicle_type"),
        "vehicle_number": driver.get("vehicle_number"),
        "profile_photo_url": driver.get("profile_photo_url") or driver.get("photo_url"),
        "rating": driver.get("rating", driver.get("average_rating")),
        "ride_status": ride.get("ride_status"),
    }


@router.post("/{ride_id}/complete")
async def complete_ride(ride_id: str, driver=Depends(current_driver)):
    return await update_ride_status(
        ride_id,
        RideStatusUpdate(ride_status="completed"),
        driver,
    )


@router.get("/{ride_id}/location")
async def get_ride_location(ride_id: str, user=Depends(current_user)):
    ride = await rides.find_one({
        "_id": _ride_id(ride_id),
        "ride_status": {"$in": ["accepted", "driver_arriving", "driver_arrived", "in_progress"]},
    })
    if not ride:
        raise HTTPException(status_code=404, detail="No active ride was found.")
    passenger_id = ride.get("passenger_id")
    driver_id = ride.get("driver_id")
    if user.get("role") == "passenger":
        authorized = user["_id"] == passenger_id
    elif user.get("role") == "driver":
        authorized = user["_id"] == driver_id
    else:
        authorized = False
    if not authorized:
        raise HTTPException(status_code=403, detail="You are not allowed to view this ride location.")

    driver = await users.find_one({"_id": driver_id}) if driver_id else None
    passenger = await users.find_one({"_id": passenger_id}) if passenger_id else None
    return {
        "ride_id": str(ride["_id"]),
        "driver_location": driver.get("current_location") if driver else None,
        "passenger_location": passenger.get("current_location") if passenger else None,
        "updated_at": driver.get("location_updated_at") if driver else None,
    }


@router.get("/{ride_id}/route")
async def get_ride_route(ride_id: str, user=Depends(current_user)):
    ride = await rides.find_one({"_id": _ride_id(ride_id)})
    if not ride:
        raise HTTPException(status_code=404, detail="Ride not found.")
    is_party = (
        user.get("role") == "passenger" and ride.get("passenger_id") == user["_id"]
    ) or (
        user.get("role") == "driver" and ride.get("driver_id") == user["_id"]
    )
    if not is_party:
        raise HTTPException(status_code=403, detail="You are not allowed to view this ride route.")
    raise HTTPException(status_code=503, detail="Route calculation is unavailable until a maps provider is configured.")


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
                **({"fare_estimate": data.fare_estimate} if data.fare_estimate is not None else {}),
                **({"payment_method": data.payment_method} if data.payment_method is not None else {}),
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="The ride status changed. Refresh and try again.")
    if data.ride_status in ("completed", "cancelled"):
        await users.update_one(
            {"_id": driver["_id"], "active_ride_id": updated["_id"]},
            {"$unset": {"active_ride_id": ""}},
        )
    if data.ride_status == "completed" and data.fare_estimate is not None:
        driver_earning = round(data.fare_estimate, 2)
        await rides.update_one(
            {"_id": updated["_id"]},
            {"$set": {
                "fare_estimate": data.fare_estimate,
                "driver_earning": driver_earning,
            }},
        )
        updated["fare_estimate"] = data.fare_estimate
        updated["driver_earning"] = driver_earning
    await create_notification(
        updated["passenger_id"],
        f"{updated['_id']}:{updated['ride_status']}:passenger",
        "Ride status updated",
        f"Your ride status is now {updated['ride_status']}.",
    )
    if data.ride_status == "cancelled":
        event_type = "ride:cancelled"
    elif data.ride_status == "driver_arrived":
        event_type = "ride:arrived"
    elif data.ride_status == "in_progress":
        event_type = "ride:started"
    elif data.ride_status == "completed":
        event_type = "ride:completed"
    else:
        event_type = "ride:status:updated"
    await ride_connections.broadcast(str(updated["_id"]), {
        "type": event_type,
        "ride_id": str(updated["_id"]),
        "ride_status": updated["ride_status"],
    })
    return serialize_ride(updated)

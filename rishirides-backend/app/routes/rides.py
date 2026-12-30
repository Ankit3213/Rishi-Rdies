from datetime import datetime, timedelta, timezone
import math

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator
from pymongo import ReturnDocument

from app.config import (
    DRIVER_LOCATION_MAX_AGE_SECONDS,
    FALLBACK_SPEED_KPH,
    RISHIKESH_CENTER_LAT,
    RISHIKESH_CENTER_LNG,
    RISHIKESH_SERVICE_RADIUS_KM,
    RIDE_REQUEST_TIMEOUT_SECONDS,
)
from app.database import rides, users
from app.services.auth import current_driver, current_passenger, current_user, require_approved_driver
from app.services.driver_offers import driver_offer_connections
from app.services.fare import calculate_fare, estimate_route
from app.services.geography import distance_km, ride_search_radius_km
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
    luggage_count: int = Field(default=0, ge=0, le=10)
    vehicle_type: str | None = Field(default=None, max_length=80)
    payment_method: str = Field(default="external", pattern=r"^(external|cash|upi)$")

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
    model_config = ConfigDict(extra="forbid")

    ride_status: str = Field(pattern=r"^cancelled$")


def can_transition(previous: str, next_status: str) -> bool:
    return (previous, next_status) in {
        ("in_progress", "completed"),
        ("accepted", "cancelled"),
        ("in_progress", "cancelled"),
    }


def can_start_ride(status: str) -> bool:
    return status == "accepted"


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else None


def serialize_ride(ride: dict, include_passenger_details: bool = True) -> dict:
    ride_id = str(ride["_id"])
    status = ride.get("ride_status", "searching")
    status = {
        "requested": "searching",
        "driver_arriving": "accepted",
        "driver_arrived": "accepted",
    }.get(status, status)
    driver_id = ride.get("driver_id")
    pickup_location = ride.get("pickup_location")
    if not pickup_location:
        pickup_location = (ride.get("pickup") or {}).get("label", "")

    serialized = {
        "id": ride_id,
        "_id": ride_id,
        "ride_id": ride_id,
        "pickup_location": pickup_location,
        "pickup_coordinates": ride.get("pickup_coordinates")
        or (ride.get("pickup") or {}).get("coordinates"),
        "destination": ride.get("destination", ""),
        "destination_coordinates": ride.get("destination_coordinates"),
        "estimatedFare": ride.get("estimated_fare", ride.get("fare_estimate")),
        "finalFare": ride.get("final_fare"),
        "distanceKm": ride.get("distance_km"),
        "durationMin": ride.get("duration_min"),
        "currency": ride.get("currency", "INR"),
        "fare_estimate": ride.get("estimated_fare", ride.get("fare_estimate")),
        "estimated_fare": ride.get("estimated_fare", ride.get("fare_estimate")),
        "final_fare": ride.get("final_fare"),
        "distance_km": ride.get("distance_km"),
        "duration_min": ride.get("duration_min"),
        "ride_status": status,
        "status": status,
        "driver_id": str(driver_id) if driver_id else None,
        "passenger_count": ride.get("passenger_count"),
        "luggage_count": ride.get("luggage_count", 0),
        "vehicle_type": ride.get("vehicle_type"),
        "payment_method": ride.get("payment_method", "external"),
        "paymentMethod": ride.get("payment_method", "external"),
        "payment_status": ride.get("payment_status", "collect_externally"),
        "paymentStatus": ride.get("payment_status", "collect_externally"),
        "requested_at": _iso(ride.get("requested_at") or ride.get("createdAt")),
        "accepted_at": _iso(ride.get("accepted_at")),
        "driver_arrived_at": _iso(ride.get("driver_arrived_at")),
        "started_at": _iso(ride.get("started_at")),
        "completed_at": _iso(ride.get("completed_at")),
        "expires_at": _iso(ride.get("expires_at")),
    }
    if include_passenger_details:
        serialized.update({
            "passenger_id": str(ride.get("passenger_id")) if ride.get("passenger_id") else None,
            "passenger_name": ride.get("passenger_name"),
            "passenger_mobile": ride.get("passenger_mobile"),
        })
    return serialized


def _ride_id(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(status_code=400, detail="The ride ID is invalid.")
    return ObjectId(value)


def validate_rishikesh_location(coordinates: dict | None, location_name: str) -> None:
    if not coordinates:
        raise HTTPException(
            status_code=400,
            detail=f"{location_name} coordinates are required to verify the Rishikesh service area.",
        )
    center = {"latitude": RISHIKESH_CENTER_LAT, "longitude": RISHIKESH_CENTER_LNG}
    if distance_km(center, coordinates) > RISHIKESH_SERVICE_RADIUS_KM:
        raise HTTPException(status_code=400, detail="Service available only in Rishikesh")


async def _expire_requested_ride(ride: dict) -> dict:
    expires_at = ride.get("expires_at")
    if ride.get("ride_status") not in ("searching", "requested") or not isinstance(expires_at, datetime):
        return ride
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if expires_at > now:
        return ride

    updated = await rides.find_one_and_update(
        {
            "_id": ride["_id"],
            "ride_status": {"$in": ["searching", "requested"]},
            "expires_at": {"$lte": now},
        },
        {"$set": {
            "ride_status": "no_driver_found",
            "no_driver_found_at": now,
            "updated_at": now,
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        return await rides.find_one({"_id": ride["_id"]}) or ride

    await create_notification(
        updated["passenger_id"],
        f"{updated['_id']}:no-driver-found:passenger",
        "No driver found",
        "No nearby driver accepted your ride request. You can try again.",
    )
    await ride_connections.broadcast(str(updated["_id"]), {
        "type": "ride:no_driver_found",
        "ride_id": str(updated["_id"]),
        "ride_status": "no_driver_found",
    })
    return updated


@router.post("")
@router.post("/request")
async def create_ride(data: RideRequest, passenger=Depends(current_passenger)):
    requested_at = datetime.now(timezone.utc)
    destination_label = data.destination.label.strip() if isinstance(data.destination, Destination) else data.destination.strip()
    destination_coordinates = data.destination.coordinates.model_dump() if isinstance(data.destination, Destination) and data.destination.coordinates else None
    pickup_coordinates = data.pickup.coordinates.model_dump() if data.pickup.coordinates else None
    validate_rishikesh_location(pickup_coordinates, "Pickup")
    validate_rishikesh_location(destination_coordinates, "Destination")
    route = await estimate_route(
        pickup_coordinates,
        destination_coordinates,
        data.pickup.label,
        destination_label,
    )
    estimated_fare = calculate_fare(
        route.distance_km if route else None,
        route.duration_min if route else None,
    )
    ride = {
        "passenger_id": passenger["_id"],
        "passenger_name": passenger.get("name") or passenger.get("full_name"),
        "passenger_mobile": passenger.get("mobile") or passenger.get("phone"),
        "pickup_location": data.pickup.label.strip(),
        "pickup_coordinates": pickup_coordinates,
        "destination": destination_label,
        "destination_coordinates": destination_coordinates,
        "passenger_count": data.passenger_count,
        "luggage_count": data.luggage_count,
        "vehicle_type": data.vehicle_type or ("E-rickshaw" if data.passenger_count <= 3 else "CNG auto-rickshaw"),
        "payment_method": "external",
        "payment_status": "collect_externally",
        "estimated_fare": estimated_fare,
        "fare_estimate": estimated_fare,
        "final_fare": None,
        "distance_km": route.distance_km if route else None,
        "duration_min": route.duration_min if route else None,
        "currency": "INR",
        "ride_status": "searching",
        "driver_id": None,
        "requested_at": requested_at,
        "expires_at": requested_at + timedelta(seconds=RIDE_REQUEST_TIMEOUT_SECONDS),
        "updated_at": requested_at,
        "accepted_at": None,
        "driver_arrived_at": None,
        "started_at": None,
        "completed_at": None,
    }
    result = await rides.insert_one(ride)
    ride["_id"] = result.inserted_id
    await driver_offer_connections.offer_ride(str(result.inserted_id))
    return {"ride": serialize_ride(ride)}


@router.get("/mine")
async def passenger_rides(passenger=Depends(current_passenger)):
    cursor = rides.find({"passenger_id": passenger["_id"]}).sort("requested_at", -1).limit(50)
    passenger_rides = []
    async for ride in cursor:
        passenger_rides.append(serialize_ride(await _expire_requested_ride(ride)))
    return {"rides": passenger_rides}


@router.post("/{ride_id}/cancel")
async def cancel_ride(ride_id: str, passenger=Depends(current_passenger)):
    updated = await rides.find_one_and_update(
        {
            "_id": _ride_id(ride_id),
            "passenger_id": passenger["_id"],
            "ride_status": {"$in": ["searching", "requested", "accepted", "driver_arriving", "driver_arrived"]},
        },
        {"$set": {
            "ride_status": "cancelled",
            "cancelled_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }},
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
    await rides.update_one(
        {"_id": updated["_id"]},
        {"$unset": {"passenger_location": "", "passenger_location_updated_at": ""}},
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
            "ride_status": {"$in": ["searching", "requested"]},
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
    location_updated_at = driver.get("location_updated_at")
    if not isinstance(location_updated_at, datetime):
        return []
    if location_updated_at.tzinfo is None:
        location_updated_at = location_updated_at.replace(tzinfo=timezone.utc)
    if location_updated_at < datetime.now(timezone.utc) - timedelta(seconds=DRIVER_LOCATION_MAX_AGE_SECONDS):
        return []
    now = datetime.now(timezone.utc)
    expired_requests = rides.find({
        "ride_status": {"$in": ["searching", "requested"]},
        "expires_at": {"$lte": now},
    })
    async for ride in expired_requests:
        await _expire_requested_ride(ride)
    cursor = rides.find({
        "ride_status": {"$in": ["searching", "requested"]},
        "driver_id": None,
        "rejected_by": {"$ne": driver["_id"]},
        "pickup_coordinates": {"$ne": None},
        "expires_at": {"$gt": now},
    }).sort("requested_at", 1).limit(100)
    available = []
    async for ride in cursor:
        distance = distance_km(ride["pickup_coordinates"], driver["current_location"])
        if distance <= ride_search_radius_km(ride.get("requested_at") or ride.get("createdAt"), now):
            available_ride = serialize_ride(ride, include_passenger_details=False)
            available_ride["pickup_distance_km"] = round(distance, 1)
            available_ride["pickup_eta_minutes"] = max(1, math.ceil(distance / FALLBACK_SPEED_KPH * 60))
            available.append(available_ride)
            if len(available) == 50:
                break
    return available


@router.get("/{ride_id}")
async def get_ride(ride_id: str, user=Depends(current_user)):
    ride = await rides.find_one({"_id": _ride_id(ride_id)})
    if not ride:
        raise HTTPException(status_code=404, detail="Ride not found.")
    ride = await _expire_requested_ride(ride)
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
        {"_id": object_id, "ride_status": {"$in": ["searching", "requested"]}, "driver_id": None},
        {
            "$set": {
                "ride_status": "accepted",
                "driver_id": driver["_id"],
                "accepted_at": datetime.now(timezone.utc),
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
        "driver": {
            "id": str(driver["_id"]),
            "name": driver.get("full_name") or driver.get("name", ""),
            "vehicle_type": driver.get("vehicle_type"),
            "vehicle_number": driver.get("vehicle_number"),
        },
    })
    await driver_offer_connections.notify_ride_accepted(str(updated["_id"]), driver["_id"])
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
    require_approved_driver(driver)
    ride_object_id = _ride_id(ride_id)
    current = await rides.find_one({"_id": ride_object_id, "driver_id": driver["_id"]})
    if not current:
        raise HTTPException(status_code=404, detail="The ride was not found or is not assigned to you.")
    if current.get("ride_status") == "completed":
        return serialize_ride(current)
    if current.get("ride_status") != "in_progress":
        raise HTTPException(status_code=409, detail="Only an in-progress ride can be completed.")

    completed_at = datetime.now(timezone.utc)
    started_at = current.get("started_at")
    duration = None
    if isinstance(started_at, datetime):
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        duration = max(0.0, (completed_at - started_at).total_seconds() / 60)
    trip_distance = current.get("trip_distance_km")
    has_trip_tracking = isinstance(trip_distance, (int, float)) and trip_distance > 0
    if has_trip_tracking and duration is not None:
        final_distance = round(float(trip_distance), 2)
        final_duration = round(duration, 2)
        final_fare = calculate_fare(final_distance, final_duration)
    else:
        final_distance = current.get("distance_km")
        final_duration = current.get("duration_min")
        final_fare = max(
            float(current.get("estimated_fare", current.get("fare_estimate")) or 0),
            calculate_fare(None, None),
        )

    updated = await rides.find_one_and_update(
        {
            "_id": ride_object_id,
            "driver_id": driver["_id"],
            "ride_status": "in_progress",
        },
        {"$set": {
            "ride_status": "completed",
            "completed_at": completed_at,
            "final_fare": round(final_fare, 2),
            "distance_km": final_distance,
            "duration_min": final_duration,
            "payment_method": "external",
            "payment_status": "collect_externally",
            "updated_at": completed_at,
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        latest = await rides.find_one({"_id": ride_object_id, "driver_id": driver["_id"]})
        if latest and latest.get("ride_status") == "completed":
            return serialize_ride(latest)
        raise HTTPException(status_code=409, detail="The ride status changed. Refresh and try again.")

    await users.update_one(
        {"_id": driver["_id"], "active_ride_id": updated["_id"]},
        {"$unset": {"active_ride_id": ""}},
    )
    await rides.update_one(
        {"_id": updated["_id"]},
        {"$unset": {
            "passenger_location": "",
            "passenger_location_updated_at": "",
            "trip_last_location": "",
        }},
    )
    await create_notification(
        updated["passenger_id"],
        f"{updated['_id']}:completed:passenger",
        "Ride completed",
        f"Pay ₹{updated['final_fare']:.2f} directly to your driver.",
    )
    await ride_connections.broadcast(str(updated["_id"]), {
        "type": "ride:completed",
        "ride_id": str(updated["_id"]),
        "ride_status": "completed",
        "finalFare": updated["final_fare"],
        "currency": "INR",
        "paymentStatus": "collect_externally",
    })
    return serialize_ride(updated)


@router.post("/{ride_id}/start")
async def start_ride(ride_id: str, driver=Depends(current_driver)):
    require_approved_driver(driver)
    current = await rides.find_one({"_id": _ride_id(ride_id), "driver_id": driver["_id"]})
    if not current:
        raise HTTPException(status_code=404, detail="The ride was not found or is not assigned to you.")
    if not can_start_ride(current.get("ride_status", "")):
        raise HTTPException(status_code=409, detail="Only an accepted ride can be started.")

    started_at = datetime.now(timezone.utc)
    driver_location = await users.find_one({"_id": driver["_id"]}, {"current_location": 1})
    updated = await rides.find_one_and_update(
        {
            "_id": current["_id"],
            "driver_id": driver["_id"],
            "ride_status": current["ride_status"],
        },
        {"$set": {
            "ride_status": "in_progress",
            "started_at": started_at,
            "trip_distance_km": 0.0,
            "trip_last_location": driver_location.get("current_location") if driver_location else None,
            "updated_at": started_at,
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(status_code=409, detail="The ride status changed. Refresh and try again.")

    await create_notification(
        updated["passenger_id"],
        f"{updated['_id']}:in_progress:passenger",
        "Ride started",
        "Your driver has started the ride.",
    )
    await ride_connections.broadcast(str(updated["_id"]), {
        "type": "ride:started",
        "ride_id": str(updated["_id"]),
        "ride_status": "in_progress",
        "started_at": started_at.isoformat(),
    })
    return serialize_ride(updated)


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
    return {
        "ride_id": str(ride["_id"]),
        "driver_location": driver.get("current_location") if driver else None,
        "passenger_location": ride.get("passenger_location"),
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
    if ride.get("ride_status") == "in_progress":
        driver = await users.find_one({"_id": ride.get("driver_id")}, {"current_location": 1})
        origin = driver.get("current_location") if driver else None
        target = {
            "label": ride.get("destination"),
            "coordinates": ride.get("destination_coordinates"),
        }
    else:
        origin = None
        target = {
            "label": ride.get("pickup_location"),
            "coordinates": ride.get("pickup_coordinates"),
        }
    return {
        "ride_id": str(ride["_id"]),
        "ride_status": ride.get("ride_status"),
        "origin": origin,
        "target": target,
        "pickup": {
            "label": ride.get("pickup_location"),
            "coordinates": ride.get("pickup_coordinates"),
        },
        "destination": {
            "label": ride.get("destination"),
            "coordinates": ride.get("destination_coordinates"),
        },
    }


@router.patch("/{ride_id}/status")
async def update_ride_status(
    ride_id: str,
    data: RideStatusUpdate,
    driver=Depends(current_driver),
):
    require_approved_driver(driver)
    if data.ride_status == "completed":
        raise HTTPException(status_code=409, detail="Complete an in-progress ride through POST /complete.")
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
                **({"cancelled_at": now} if data.ride_status == "cancelled" else {}),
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
        await rides.update_one(
            {"_id": updated["_id"]},
            {"$unset": {"passenger_location": "", "passenger_location_updated_at": ""}},
        )
    await create_notification(
        updated["passenger_id"],
        f"{updated['_id']}:{updated['ride_status']}:passenger",
        "Ride status updated",
        f"Your ride status is now {updated['ride_status']}.",
    )
    if data.ride_status == "cancelled":
        event_type = "ride:cancelled"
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

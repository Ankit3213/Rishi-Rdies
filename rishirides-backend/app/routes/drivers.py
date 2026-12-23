from datetime import datetime, time, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument

from app.database import rides, users
from app.services.auth import current_driver, driver_profile_status, require_approved_driver
from app.routes.rides import serialize_ride

router = APIRouter(prefix="/drivers", tags=["Drivers"])


class AvailabilityUpdate(BaseModel):
    availability_status: str = Field(pattern=r"^(online|offline)$")


class DriverLocation(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


def serialize_driver(driver: dict) -> dict:
    profile_status = driver_profile_status(driver)
    return {
        "id": str(driver["_id"]),
        "full_name": driver.get("full_name") or driver.get("fullName") or driver.get("name", ""),
        "email": driver.get("email"),
        "phone": driver.get("phone") or driver.get("mobile", ""),
        "vehicle_type": driver.get("vehicle_type") or driver.get("vehicleType", ""),
        "vehicle_number": driver.get("vehicle_number") or driver.get("vehicleNumber", ""),
        "profile_status": profile_status,
        "availability_status": driver.get("availability_status") or driver.get("availabilityStatus", "offline"),
        "is_verified": profile_status == "approved",
    }


@router.get("/me")
async def get_current_driver(driver=Depends(current_driver)):
    return serialize_driver(driver)


@router.get("/me/rides")
async def get_active_rides(driver=Depends(current_driver)):
    cursor = rides.find({
        "driver_id": driver["_id"],
        "ride_status": {"$in": ["accepted", "in_progress"]},
    }).sort("requested_at", -1).limit(50)
    return [serialize_ride(ride) async for ride in cursor]


@router.get("/me/rides/history")
async def get_ride_history(driver=Depends(current_driver)):
    cursor = rides.find({
        "driver_id": driver["_id"],
        "ride_status": {"$in": ["completed", "cancelled"]},
    }).sort("requested_at", -1).limit(100)
    return [serialize_ride(ride) async for ride in cursor]


@router.get("/me/stats")
async def get_driver_stats(driver=Depends(current_driver)):
    today_start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
    driver_rides = {"driver_id": driver["_id"]}
    completed_count = await rides.count_documents({**driver_rides, "ride_status": "completed"})
    cancelled_count = await rides.count_documents({**driver_rides, "ride_status": "cancelled"})
    today_completed_count = await rides.count_documents({
        **driver_rides,
        "ride_status": "completed",
        "completed_at": {"$gte": today_start},
    })
    fare_summary = await rides.aggregate([
        {
            "$match": {
                **driver_rides,
                "ride_status": "completed",
                "completed_at": {"$gte": today_start},
            }
        },
        {"$group": {"_id": None, "fare": {"$sum": {"$ifNull": ["$fare_estimate", 0]}}}},
    ]).to_list(length=1)
    return {
        "completed_rides": completed_count,
        "cancelled_rides": cancelled_count,
        "today_completed_rides": today_completed_count,
        "today_fare_estimate": fare_summary[0]["fare"] if fare_summary else 0,
    }


@router.patch("/me/location")
async def update_location(data: DriverLocation, driver=Depends(current_driver)):
    await users.update_one(
        {"_id": driver["_id"], "role": "driver"},
        {"$set": {
            "current_location": data.model_dump(),
            "location_updated_at": datetime.now(timezone.utc),
        }},
    )
    return None


@router.patch("/me/availability")
async def update_availability(data: AvailabilityUpdate, driver=Depends(current_driver)):
    require_approved_driver(driver)
    result = await users.find_one_and_update(
        {"_id": driver["_id"], "role": "driver"},
        {"$set": {"availability_status": data.availability_status}},
        return_document=ReturnDocument.AFTER,
    )
    if not result:
        raise HTTPException(status_code=404, detail="The driver account was not found.")
    return serialize_driver(result)

from datetime import datetime, time, timezone

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field
from pymongo import ReturnDocument

from app.database import rides, users
from app.services.auth import current_driver, current_passenger, driver_profile_status, require_approved_driver
from app.routes.rides import serialize_ride
from app.services.ride_connections import ride_connections

router = APIRouter(prefix="/drivers", tags=["Drivers"])


class AvailabilityUpdate(BaseModel):
    availability_status: str = Field(pattern=r"^(online|offline)$")


class DriverLocation(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class DriverProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    email: EmailStr | None = None
    vehicle_type: str | None = Field(default=None, min_length=1, max_length=80)
    vehicle_number: str | None = Field(default=None, min_length=1, max_length=40)
    vehicle_model: str | None = Field(default=None, min_length=1, max_length=80)
    vehicle_colour: str | None = Field(default=None, min_length=1, max_length=50)


class WithdrawalRequest(BaseModel):
    amount: int = Field(gt=0, le=1_000_000)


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


@router.patch("/me")
async def update_current_driver(data: DriverProfileUpdate, driver=Depends(current_driver)):
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    email = changes.pop("email", None)
    changes = {key: value.strip() for key, value in changes.items()}
    if any(not value for value in changes.values()):
        raise HTTPException(status_code=422, detail="Profile fields cannot be empty.")
    if email is not None:
        email = str(email).strip().lower()
        if await users.find_one({"email": email, "_id": {"$ne": driver["_id"]}}):
            raise HTTPException(status_code=409, detail="An account already uses this email.")
        changes["email"] = email
        changes["isEmailVerified"] = False
    if "full_name" in changes:
        changes["name"] = changes["full_name"]
    if changes:
        changes["updatedAt"] = datetime.now(timezone.utc)
        updated = await users.find_one_and_update(
            {"_id": driver["_id"], "role": "driver"},
            {"$set": changes},
            return_document=ReturnDocument.AFTER,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Driver account not found.")
        return serialize_driver(updated)
    return serialize_driver(driver)


@router.post("/me/photo")
async def upload_driver_photo(
    file: UploadFile = File(...),
    driver=Depends(current_driver),
):
    raise HTTPException(
        status_code=503,
        detail="Private file storage is not configured; no photo was accepted.",
    )


@router.post("/me/documents")
async def upload_driver_document(
    document_type: str = Form(pattern=r"^(driving_license|aadhaar|vehicle_registration|insurance)$"),
    file: UploadFile = File(...),
    driver=Depends(current_driver),
):
    raise HTTPException(
        status_code=503,
        detail="Private encrypted document storage is not configured; no document was accepted.",
    )


@router.get("/me/documents")
async def get_driver_documents(driver=Depends(current_driver)):
    return {"documents": driver.get("documents", [])}


@router.get("/me/verification")
async def get_verification_status(driver=Depends(current_driver)):
    return {
        "status": driver_profile_status(driver),
        "reason": driver.get("verification_reason"),
        "updated_at": driver.get("verification_updated_at"),
    }


@router.get("/me/rides")
async def get_active_rides(driver=Depends(current_driver)):
    cursor = rides.find({
        "driver_id": driver["_id"],
        "ride_status": {"$in": ["accepted", "driver_arriving", "driver_arrived", "in_progress"]},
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
    return {
        "completed_rides": completed_count,
        "cancelled_rides": cancelled_count,
        "today_completed_rides": today_completed_count,
    }


def _pricing_unavailable():
    raise HTTPException(
        status_code=503,
        detail="Fares and driver earnings are unavailable until official pricing rules are configured.",
    )


@router.get("/me/earnings")
async def get_total_earnings(driver=Depends(current_driver)):
    _pricing_unavailable()


@router.get("/me/earnings/today")
async def get_today_earnings(driver=Depends(current_driver)):
    _pricing_unavailable()


@router.get("/me/earnings/weekly")
async def get_weekly_earnings(driver=Depends(current_driver)):
    _pricing_unavailable()


@router.get("/me/earnings/monthly")
async def get_monthly_earnings(driver=Depends(current_driver)):
    _pricing_unavailable()


@router.get("/me/transactions")
async def get_driver_transactions(driver=Depends(current_driver)):
    _pricing_unavailable()


@router.get("/me/wallet")
async def get_driver_wallet(driver=Depends(current_driver)):
    _pricing_unavailable()


@router.post("/me/withdraw")
async def request_withdrawal(data: WithdrawalRequest, driver=Depends(current_driver)):
    _pricing_unavailable()


@router.get("/me/withdrawals")
async def get_driver_withdrawals(driver=Depends(current_driver)):
    _pricing_unavailable()


@router.patch("/me/location")
@router.post("/location")
async def update_location(data: DriverLocation, driver=Depends(current_driver)):
    updated_at = datetime.now(timezone.utc)
    await users.update_one(
        {"_id": driver["_id"], "role": "driver"},
        {"$set": {
            "current_location": data.model_dump(),
            "location_updated_at": updated_at,
        }},
    )
    active_ride_id = driver.get("active_ride_id")
    if active_ride_id:
        active_ride = await rides.find_one({
            "_id": active_ride_id,
            "driver_id": driver["_id"],
            "ride_status": {"$in": ["accepted", "driver_arriving", "driver_arrived", "in_progress"]},
        })
        if active_ride:
            await ride_connections.broadcast(str(active_ride_id), {
                "type": "ride:location:updated",
                "ride_id": str(active_ride_id),
                "role": "driver",
                "location": data.model_dump(),
                "updated_at": updated_at.isoformat(),
            })
    return None


@router.get("/{driver_id}/location")
async def get_driver_location(driver_id: str, passenger=Depends(current_passenger)):
    if not ObjectId.is_valid(driver_id):
        raise HTTPException(status_code=404, detail="Driver location not found.")
    active_ride = await rides.find_one({
        "passenger_id": passenger["_id"],
        "driver_id": ObjectId(driver_id),
        "ride_status": {"$in": ["accepted", "driver_arriving", "driver_arrived", "in_progress"]},
    })
    if not active_ride:
        raise HTTPException(status_code=404, detail="Driver location not found.")
    driver = await users.find_one({
        "_id": ObjectId(driver_id),
        "role": "driver",
        "isActive": {"$ne": False},
    })
    if not driver or not driver.get("current_location"):
        raise HTTPException(status_code=404, detail="Driver location is not available.")
    return {
        "driver_id": driver_id,
        "location": driver["current_location"],
        "updated_at": driver.get("location_updated_at"),
    }


@router.patch("/me/availability")
async def update_availability(data: AvailabilityUpdate, driver=Depends(current_driver)):
    require_approved_driver(driver)
    query = {"_id": driver["_id"], "role": "driver"}
    if data.availability_status == "offline":
        query["$or"] = [
            {"active_ride_id": None},
            {"active_ride_id": {"$exists": False}},
        ]
    result = await users.find_one_and_update(
        query,
        {"$set": {"availability_status": data.availability_status}},
        return_document=ReturnDocument.AFTER,
    )
    if not result:
        if data.availability_status == "offline":
            raise HTTPException(status_code=409, detail="Finish or cancel your active ride before going offline.")
        raise HTTPException(status_code=404, detail="The driver account was not found.")
    return serialize_driver(result)

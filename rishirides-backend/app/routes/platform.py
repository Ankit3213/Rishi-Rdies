from datetime import datetime, timezone

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field
from pymongo import ReturnDocument

from app.database import db, rides, users
from app.services.auth import current_passenger, current_user

passengers_router = APIRouter(prefix="/passengers", tags=["Passengers"])
admin_router = APIRouter(prefix="/admin", tags=["Admin"])
notifications_router = APIRouter(prefix="/notifications", tags=["Notifications"])
payments_router = APIRouter(prefix="/payments", tags=["Payments"])


class PassengerProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    email: EmailStr | None = None


class PassengerLocation(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class DeviceToken(BaseModel):
    token: str = Field(min_length=10, max_length=4096)
    platform: str = Field(min_length=2, max_length=20)


class VerificationDecision(BaseModel):
    status: str = Field(pattern=r"^(approved|rejected)$")
    reason: str | None = Field(default=None, max_length=500)


class WithdrawalDecision(BaseModel):
    status: str = Field(pattern=r"^(approved|rejected)$")
    reason: str | None = Field(default=None, max_length=500)


def _admin(user: dict) -> None:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="An admin account is required.")


def _object_id(value: str, resource: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(status_code=400, detail=f"The {resource} ID is invalid.")
    return ObjectId(value)


@passengers_router.get("/me")
async def passenger_profile(passenger=Depends(current_passenger)):
    return {
        "id": str(passenger["_id"]),
        "name": passenger.get("name", ""),
        "email": passenger.get("email"),
        "mobile": passenger.get("mobile", ""),
        "role": "passenger",
        "created_at": passenger.get("createdAt"),
    }


@passengers_router.patch("/me")
async def update_passenger_profile(
    data: PassengerProfileUpdate,
    passenger=Depends(current_passenger),
):
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(status_code=422, detail="Name cannot be empty.")
    if "email" in changes:
        email = str(changes["email"]).strip().lower()
        if await users.find_one({"email": email, "_id": {"$ne": passenger["_id"]}}):
            raise HTTPException(status_code=409, detail="An account already uses this email.")
        changes["email"] = email
        changes["isEmailVerified"] = False
    if changes:
        changes["updatedAt"] = datetime.now(timezone.utc)
        await users.update_one({"_id": passenger["_id"]}, {"$set": changes})
    updated = await users.find_one({"_id": passenger["_id"]})
    if not updated:
        raise HTTPException(status_code=404, detail="Passenger account not found.")
    return await passenger_profile(updated)


@passengers_router.delete("/me", status_code=204)
async def delete_passenger_account(passenger=Depends(current_passenger)):
    await users.update_one(
        {"_id": passenger["_id"]},
        {"$set": {"isActive": False, "deletedAt": datetime.now(timezone.utc)}},
    )
    await db.auth_sessions.delete_many({"userId": str(passenger["_id"])})


@passengers_router.get("/me/rides")
async def passenger_ride_history(passenger=Depends(current_passenger)):
    cursor = rides.find({"passenger_id": passenger["_id"]}).sort("requested_at", -1).limit(100)
    from app.routes.rides import serialize_ride

    return {"rides": [serialize_ride(ride) async for ride in cursor]}

@passengers_router.post("/me/photo")
async def upload_passenger_photo(
    file: UploadFile = File(...),
    passenger=Depends(current_passenger),
):
    raise HTTPException(
        status_code=503,
        detail="Private file storage is not configured; no photo was accepted.",
    )


@passengers_router.patch("/me/location")
async def update_passenger_location(
    data: PassengerLocation,
    passenger=Depends(current_passenger),
):
    await users.update_one(
        {"_id": passenger["_id"], "role": "passenger"},
        {"$set": {
            "current_location": data.model_dump(),
            "location_updated_at": datetime.now(timezone.utc),
        }},
    )
    return {"updated": True}


@admin_router.get("/drivers")
async def list_drivers(user=Depends(current_user)):
    _admin(user)
    cursor = users.find({"role": "driver"}).limit(500)
    return [{
        "id": str(driver["_id"]),
        "name": driver.get("full_name") or driver.get("name", ""),
        "phone": driver.get("phone") or driver.get("mobile", ""),
        "profile_status": driver.get("profile_status", "pending"),
    } async for driver in cursor]


@admin_router.get("/passengers")
async def list_passengers(user=Depends(current_user)):
    _admin(user)
    cursor = users.find({"role": "passenger", "isActive": {"$ne": False}}).limit(500)
    return [{
        "id": str(passenger["_id"]),
        "name": passenger.get("name", ""),
        "email": passenger.get("email"),
        "mobile": passenger.get("mobile", ""),
    } async for passenger in cursor]


@admin_router.patch("/drivers/{driver_id}/verify")
async def verify_driver(
    driver_id: str,
    data: VerificationDecision,
    user=Depends(current_user),
):
    _admin(user)
    update = {
        "profile_status": data.status,
        "is_verified": data.status == "approved",
        "verification_updated_at": datetime.now(timezone.utc),
        "verification_updated_by": str(user["_id"]),
    }
    if data.reason:
        update["verification_reason"] = data.reason
    driver = await users.find_one_and_update(
        {"_id": _object_id(driver_id, "driver"), "role": "driver"},
        {"$set": update},
        return_document=ReturnDocument.AFTER,
    )
    if not driver:
        raise HTTPException(status_code=404, detail="Driver account not found.")
    return {"driver_id": str(driver["_id"]), "verification_status": data.status}


@admin_router.get("/rides")
async def list_all_rides(user=Depends(current_user)):
    _admin(user)
    cursor = rides.find().sort("requested_at", -1).limit(500)
    from app.routes.rides import serialize_ride

    return {"rides": [serialize_ride(ride) async for ride in cursor]}


@admin_router.get("/earnings")
async def platform_earnings(user=Depends(current_user)):
    _admin(user)
    result = await rides.aggregate([
        {"$match": {"ride_status": "completed", "platform_earning": {"$gt": 0}}},
        {"$group": {"_id": None, "earnings": {"$sum": "$platform_earning"}}},
    ]).to_list(length=1)
    return {"earnings": result[0]["earnings"] if result else 0, "currency": "INR"}


@admin_router.get("/withdrawals")
async def list_withdrawals(user=Depends(current_user)):
    _admin(user)
    cursor = db.withdrawals.find().sort("created_at", -1).limit(500)
    return [{
        "id": str(item["_id"]),
        "driver_id": item["driver_id"],
        "amount": item["amount"],
        "status": item["status"],
        "created_at": item["created_at"],
    } async for item in cursor]


@admin_router.patch("/withdrawals/{withdrawal_id}")
async def decide_withdrawal(
    withdrawal_id: str,
    data: WithdrawalDecision,
    user=Depends(current_user),
):
    _admin(user)
    update = {
        "status": data.status,
        "reviewed_at": datetime.now(timezone.utc),
        "reviewed_by": str(user["_id"]),
    }
    if data.reason:
        update["reason"] = data.reason
    withdrawal = await db.withdrawals.find_one_and_update(
        {"_id": _object_id(withdrawal_id, "withdrawal"), "status": "pending"},
        {"$set": update},
        return_document=ReturnDocument.AFTER,
    )
    if not withdrawal:
        raise HTTPException(status_code=409, detail="Withdrawal not found or already reviewed.")
    return {"id": str(withdrawal["_id"]), "status": withdrawal["status"]}


@notifications_router.get("")
async def get_notifications(user=Depends(current_user)):
    cursor = db.notifications.find({"user_id": str(user["_id"])}).sort("created_at", -1).limit(100)
    return [{
        "id": str(item["_id"]),
        "title": item["title"],
        "body": item["body"],
        "read": item.get("read", False),
        "created_at": item["created_at"],
    } async for item in cursor]


@notifications_router.patch("/{notification_id}/read")
async def mark_notification_read(notification_id: str, user=Depends(current_user)):
    result = await db.notifications.update_one(
        {"_id": _object_id(notification_id, "notification"), "user_id": str(user["_id"])},
        {"$set": {"read": True}},
    )
    if result.matched_count != 1:
        raise HTTPException(status_code=404, detail="Notification not found.")
    return {"read": True}


@notifications_router.patch("/read-all")
async def mark_all_notifications_read(user=Depends(current_user)):
    result = await db.notifications.update_many(
        {"user_id": str(user["_id"]), "read": {"$ne": True}},
        {"$set": {"read": True}},
    )
    return {"updated": result.modified_count}


@notifications_router.post("/device-token")
async def register_device_token(data: DeviceToken, user=Depends(current_user)):
    await db.device_tokens.update_one(
        {"user_id": str(user["_id"]), "token": data.token},
        {"$set": {
            "user_id": str(user["_id"]),
            "token": data.token,
            "platform": data.platform,
            "updated_at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    return {"registered": True}


@notifications_router.delete("/device-token")
async def remove_device_token(data: DeviceToken, user=Depends(current_user)):
    await db.device_tokens.delete_one({"user_id": str(user["_id"]), "token": data.token})
    return {"removed": True}


def _payment_unavailable():
    raise HTTPException(
        status_code=503,
        detail="Payment processing is unavailable until a payment gateway is configured.",
    )


@payments_router.post("/create")
async def create_payment(user=Depends(current_user)):
    _payment_unavailable()


@payments_router.post("/verify")
async def verify_payment(user=Depends(current_user)):
    _payment_unavailable()


@payments_router.get("/history")
async def payment_history(user=Depends(current_user)):
    _payment_unavailable()


@payments_router.get("/{payment_id}")
async def payment_details(payment_id: str, user=Depends(current_user)):
    _payment_unavailable()


@payments_router.post("/refund")
async def refund_payment(user=Depends(current_user)):
    _payment_unavailable()


@payments_router.post("/webhook")
async def payment_webhook():
    _payment_unavailable()

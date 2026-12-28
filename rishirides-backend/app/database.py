from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING, DESCENDING
from app.config import MONGODB_URL, DATABASE_NAME

client = AsyncIOMotorClient(MONGODB_URL)
db = client[DATABASE_NAME]

users = db["users"]
otp_sessions = db["otp_sessions"]
rides = db["rides"]

async def connect_database():
    await client.admin.command("ping")
    await rides.create_index(
        [("ride_status", ASCENDING), ("requested_at", ASCENDING)],
        name="fastapi_rides_driver_queue",
    )
    await rides.create_index(
        [("passenger_id", ASCENDING), ("requested_at", DESCENDING)],
        name="fastapi_rides_passenger_history",
    )
    await rides.create_index(
        [("driver_id", ASCENDING), ("ride_status", ASCENDING), ("requested_at", DESCENDING)],
        name="fastapi_rides_driver_history",
    )
    await rides.create_index(
        [("ride_status", ASCENDING), ("expires_at", ASCENDING)],
        name="fastapi_rides_expiring_requests",
    )
    await db.driver_signup_otps.create_index("expiresAt", expireAfterSeconds=0)
    await db.auth_sessions.create_index("tokenHash", unique=True, name="auth_session_token_hash")
    await db.auth_sessions.create_index("sessionId", name="auth_session_family")
    await db.password_reset_sessions.create_index("expiresAt", expireAfterSeconds=0)
    await db.notifications.create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)],
        name="user_notifications_recent",
    )
    await db.notifications.create_index(
        "event_id",
        unique=True,
        sparse=True,
        name="notification_event",
    )
    await db.device_tokens.create_index(
        [("user_id", ASCENDING), ("token", ASCENDING)],
        unique=True,
        name="user_device_token",
    )
    await db.withdrawals.create_index(
        [("driver_id", ASCENDING), ("created_at", DESCENDING)],
        name="driver_withdrawal_history",
    )
    print("MongoDB connected successfully")

async def close_database():
    client.close()

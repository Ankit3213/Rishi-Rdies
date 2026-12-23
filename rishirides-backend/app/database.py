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
    await db.driver_signup_otps.create_index("expiresAt", expireAfterSeconds=0)
    print("MongoDB connected successfully")

async def close_database():
    client.close()

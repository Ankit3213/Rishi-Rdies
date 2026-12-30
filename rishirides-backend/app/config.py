import os
import secrets
from dotenv import load_dotenv

load_dotenv()

MONGODB_URL = os.getenv("MONGODB_URL", "mongodb://127.0.0.1:27017")
DATABASE_NAME = os.getenv("DATABASE_NAME", "rishirides")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
OTP_EXPIRE_MINUTES = int(os.getenv("OTP_EXPIRE_MINUTES", "5"))
RIDE_REQUEST_TIMEOUT_SECONDS = int(os.getenv("RIDE_REQUEST_TIMEOUT_SECONDS", "300"))
RIDE_SEARCH_INITIAL_RADIUS_KM = float(os.getenv("RIDE_SEARCH_INITIAL_RADIUS_KM", "2"))
RIDE_SEARCH_MAX_RADIUS_KM = float(os.getenv("RIDE_SEARCH_MAX_RADIUS_KM", "10"))
DRIVER_LOCATION_MAX_AGE_SECONDS = int(os.getenv("DRIVER_LOCATION_MAX_AGE_SECONDS", "60"))
BASE_FARE = float(os.getenv("BASE_FARE", "30"))
PER_KM_RATE = float(os.getenv("PER_KM_RATE", "12"))
PER_MIN_RATE = float(os.getenv("PER_MIN_RATE", "1"))
MINIMUM_FARE = float(os.getenv("MINIMUM_FARE", "50"))
FALLBACK_SPEED_KPH = float(os.getenv("FALLBACK_SPEED_KPH", "20"))
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "")
RISHIKESH_CENTER_LAT = float(os.getenv("RISHIKESH_CENTER_LAT", "30.1033"))
RISHIKESH_CENTER_LNG = float(os.getenv("RISHIKESH_CENTER_LNG", "78.2947"))
RISHIKESH_SERVICE_RADIUS_KM = float(os.getenv("RISHIKESH_SERVICE_RADIUS_KM", "20"))
OTP_PROVIDER = os.getenv(
    "OTP_PROVIDER",
    "simulator" if ENVIRONMENT == "development" else "email-smtp",
)
OTP_HASH_SECRET = os.getenv("OTP_HASH_SECRET", "")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USER)
SMTP_SECURE = os.getenv("SMTP_SECURE", "true").lower() == "true"

if ENVIRONMENT != "development" and OTP_PROVIDER == "simulator":
    raise ValueError("Non-development environments require a real OTP delivery provider.")
if OTP_PROVIDER not in ("simulator", "email-smtp"):
    raise ValueError("OTP_PROVIDER must be simulator or email-smtp.")
if RIDE_REQUEST_TIMEOUT_SECONDS < 1:
    raise ValueError("RIDE_REQUEST_TIMEOUT_SECONDS must be at least 1.")
if DRIVER_LOCATION_MAX_AGE_SECONDS < 1:
    raise ValueError("DRIVER_LOCATION_MAX_AGE_SECONDS must be at least 1.")
if min(BASE_FARE, PER_KM_RATE, PER_MIN_RATE) < 0 or MINIMUM_FARE <= 0 or FALLBACK_SPEED_KPH <= 0:
    raise ValueError("Fare rates must be non-negative and minimum fare and fallback speed must be positive.")
if RIDE_SEARCH_INITIAL_RADIUS_KM <= 0 or RIDE_SEARCH_MAX_RADIUS_KM < RIDE_SEARCH_INITIAL_RADIUS_KM:
    raise ValueError("Ride search radii must be positive and the maximum must not be smaller than the initial radius.")
if not -90 <= RISHIKESH_CENTER_LAT <= 90 or not -180 <= RISHIKESH_CENTER_LNG <= 180:
    raise ValueError("Rishikesh service center coordinates must be valid latitude and longitude values.")
if RISHIKESH_SERVICE_RADIUS_KM <= 0:
    raise ValueError("RISHIKESH_SERVICE_RADIUS_KM must be positive.")
if OTP_PROVIDER == "email-smtp" and not all((SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM)):
    raise ValueError("Email OTP requires SMTP_HOST, SMTP_USER, SMTP_PASSWORD, and SMTP_FROM.")
if ENVIRONMENT != "development" and len(OTP_HASH_SECRET) < 32:
    raise ValueError("Non-development environments require an OTP_HASH_SECRET of at least 32 characters.")
if not OTP_HASH_SECRET:
    OTP_HASH_SECRET = secrets.token_hex(32)
JWT_SECRET = os.getenv("JWT_SECRET", OTP_HASH_SECRET)
if ENVIRONMENT != "development" and len(JWT_SECRET) < 32:
    raise ValueError("Non-development environments require a JWT_SECRET of at least 32 characters.")

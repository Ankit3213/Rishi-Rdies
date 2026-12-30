import asyncio
import hashlib
import hmac
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from bson import ObjectId
from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, EmailStr, Field
from pwdlib import PasswordHash

from app.config import (
    ENVIRONMENT,
    OTP_EXPIRE_MINUTES,
    OTP_HASH_SECRET,
    OTP_PROVIDER,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_SECURE,
    SMTP_USER,
)
from app.database import db, otp_sessions, users
from app.services.tokens import create_token, decode_token

router = APIRouter(prefix="/auth", tags=["Authentication"])
password_hash = PasswordHash.recommended()


def now():
    return datetime.now(timezone.utc)


def is_expired(expires_at: datetime) -> bool:
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= now()


def hash_value(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_otp(value: str) -> str:
    return hmac.new(
        OTP_HASH_SECRET.encode(),
        value.encode(),
        hashlib.sha256,
    ).hexdigest()


def hash_private_value(value: str) -> str:
    return hmac.new(
        OTP_HASH_SECRET.encode(),
        value.strip().upper().encode(),
        hashlib.sha256,
    ).hexdigest()


def send_otp_email(email: str, otp: str) -> None:
    message = EmailMessage()
    message["From"] = SMTP_FROM
    message["To"] = email
    message["Subject"] = "Your RishiRide verification code"
    message.set_content(
        f"Your RishiRide verification code is {otp}. "
        f"It expires in {OTP_EXPIRE_MINUTES} minutes. "
        "If you did not request this code, you can ignore this email."
    )

    if SMTP_SECURE:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT) as server:
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(message)
        return

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(message)


async def deliver_otp(email: str, otp: str) -> None:
    if OTP_PROVIDER == "simulator":
        return
    try:
        await asyncio.to_thread(send_otp_email, email, otp)
    except (OSError, smtplib.SMTPException) as error:
        raise HTTPException(
            503,
            "Could not send the verification code. Please try again.",
        ) from error


def mask_mobile(mobile: str) -> str:
    return "******" + mobile[-4:]


def mask_email(email: str) -> str:
    name, domain = email.split("@", 1)
    return (name[:1] + "***@" + domain) if name else "***@" + domain


def public_login_response(session, otp=None):
    result = {
        "sessionId": session["sessionId"],
        "mobile": session["mobile"],
        "deliveryMethod": session["deliveryMethod"],
        "role": session["role"],
        "maskedMobile": mask_mobile(session["mobile"]),
    }

    if session.get("email"):
        result["maskedEmail"] = mask_email(session["email"])

    if otp and OTP_PROVIDER == "simulator" and ENVIRONMENT == "development":
        result["developmentOtp"] = otp

    return result


async def create_otp_session(user, role):
    otp = f"{secrets.randbelow(1_000_000):06d}"
    session_id = secrets.token_urlsafe(24)
    created_at = now()

    await otp_sessions.delete_many({"userId": str(user["_id"])})
    session = {
        "sessionId": session_id,
        "userId": str(user["_id"]),
        "mobile": user["mobile"],
        "email": user.get("email"),
        "role": role,
        "otpHash": hash_otp(otp),
        "attempts": 0,
        "resends": 0,
        "expiresAt": created_at + timedelta(minutes=OTP_EXPIRE_MINUTES),
        "createdAt": created_at,
        "deliveryMethod": "email",
    }

    await otp_sessions.insert_one(session)
    try:
        await deliver_otp(session["email"], otp)
    except HTTPException:
        await otp_sessions.delete_one({"sessionId": session_id})
        raise
    return public_login_response(session, otp)


async def issue_auth_tokens(user, session_id=None):
    session_id = session_id or secrets.token_urlsafe(24)
    created_at = now()
    access_lifetime = timedelta(minutes=15)
    refresh_lifetime = timedelta(days=30)
    access_token = create_token(user, "access", int(access_lifetime.total_seconds()), session_id)
    refresh_token = create_token(user, "refresh", int(refresh_lifetime.total_seconds()), session_id)
    await db.auth_sessions.insert_many([
        {
            "userId": str(user["_id"]),
            "sessionId": session_id,
            "tokenType": "access",
            "tokenHash": hash_value(access_token),
            "createdAt": created_at,
            "expiresAt": created_at + access_lifetime,
        },
        {
            "userId": str(user["_id"]),
            "sessionId": session_id,
            "tokenType": "refresh",
            "tokenHash": hash_value(refresh_token),
            "createdAt": created_at,
            "expiresAt": created_at + refresh_lifetime,
        },
    ])
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": int(access_lifetime.total_seconds()),
        "token": access_token,
    }


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    mobile: str = Field(min_length=10, max_length=15)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: str = "passenger"


class LoginRequest(BaseModel):
    email: EmailStr
    mobile: str
    password: str
    role: str


class OtpRequest(BaseModel):
    sessionId: str = Field(min_length=1)
    mobile: str = Field(min_length=10, max_length=15)
    otp: str = Field(pattern=r"^\d{6}$")


class ResendOtpRequest(BaseModel):
    sessionId: str = Field(min_length=1)
    mobile: str = Field(min_length=10, max_length=15)


class DriverLoginRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=15)
    password: str = Field(min_length=8, max_length=128)


class DriverSignupOtpRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=15)


class DriverSignupRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=15)
    email: EmailStr | None = None
    password: str = Field(min_length=8, max_length=128)
    otp: str = Field(pattern=r"^\d{6}$")
    vehicle_type: str = Field(min_length=1, max_length=80)
    vehicle_number: str = Field(min_length=1, max_length=40)
    vehicle_model: str = Field(min_length=1, max_length=80)
    vehicle_colour: str = Field(min_length=1, max_length=50)
    driving_license_number: str = Field(min_length=1, max_length=80)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    session_id: str = Field(min_length=1)
    email: EmailStr
    otp: str = Field(pattern=r"^\d{6}$")
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/register")
async def register(data: RegisterRequest):
    if data.role != "passenger":
        raise HTTPException(400, "Passenger registration is required here.")

    email = str(data.email).strip().lower()
    mobile = data.mobile.strip()

    if await users.find_one({"$or": [{"email": email}, {"mobile": mobile}]}):
        raise HTTPException(409, "An account with this email or mobile already exists.")

    created_at = now()
    user = {
        "name": data.name.strip(),
        "email": email,
        "mobile": mobile,
        "passwordHash": password_hash.hash(data.password),
        "role": "passenger",
        "authProvider": "password",
        "isActive": True,
        "isMobileVerified": False,
        "createdAt": created_at,
        "updatedAt": created_at,
    }

    result = await users.insert_one(user)
    user["_id"] = result.inserted_id

    try:
        return await create_otp_session(user, "passenger")
    except HTTPException:
        await users.delete_one({"_id": user["_id"], "isMobileVerified": False})
        raise


@router.post("/login")
async def login(data: LoginRequest):
    role = data.role.lower().strip()

    if role not in ("passenger", "driver", "admin"):
        raise HTTPException(400, "Invalid account role.")

    mobile = data.mobile.strip()
    email = str(data.email).strip().lower()

    user = await users.find_one({
        "role": role,
        "$or": [{"email": email}, {"mobile": mobile}]
    })

    if (
        not user
        or not user.get("passwordHash")
        or not password_hash.verify(data.password, user["passwordHash"])
        or not user.get("isActive", True)
    ):
        raise HTTPException(401, "Invalid login details.")

    return await create_otp_session(user, role)


@router.post("/driver/login")
async def driver_login(data: DriverLoginRequest):
    phone = data.phone.strip()
    user = await users.find_one({
        "role": "driver",
        "$or": [{"phone": phone}, {"mobile": phone}],
    })
    if (
        not user
        or not user.get("passwordHash")
        or not password_hash.verify(data.password, user["passwordHash"])
        or not user.get("isActive", True)
    ):
        raise HTTPException(401, "Invalid driver login details.")

    return await issue_auth_tokens(user)


@router.post("/passenger/login")
async def passenger_login(data: DriverLoginRequest):
    phone = data.phone.strip()
    user = await users.find_one({
        "role": "passenger",
        "$or": [{"phone": phone}, {"mobile": phone}],
    })
    if (
        not user
        or not user.get("passwordHash")
        or not password_hash.verify(data.password, user["passwordHash"])
        or not user.get("isActive", True)
    ):
        raise HTTPException(401, "Invalid passenger login details.")

    return await issue_auth_tokens(user)

@router.post("/driver/signup/otp")
async def request_driver_signup_otp(data: DriverSignupOtpRequest):
    if ENVIRONMENT != "development" or OTP_PROVIDER != "simulator":
        raise HTTPException(
            503,
            "Driver phone verification is unavailable until an SMS provider is configured.",
        )

    phone = data.phone.strip()
    existing = await users.find_one({"$or": [{"phone": phone}, {"mobile": phone}]})
    if existing:
        raise HTTPException(409, "An account already uses this phone number.")

    otp = f"{secrets.randbelow(1_000_000):06d}"
    await db.driver_signup_otps.update_one(
        {"phone": phone},
        {"$set": {
            "phone": phone,
            "otpHash": hash_otp(otp),
            "attempts": 0,
            "expiresAt": now() + timedelta(minutes=OTP_EXPIRE_MINUTES),
            "createdAt": now(),
        }},
        upsert=True,
    )
    return {"detail": f"Development verification code: {otp}"}


@router.post("/driver/signup")
async def driver_signup(data: DriverSignupRequest):
    phone = data.phone.strip()
    challenge = await db.driver_signup_otps.find_one({
        "phone": phone,
        "expiresAt": {"$gt": now()},
        "attempts": {"$lt": 5},
    })
    if not challenge:
        raise HTTPException(400, "The driver verification code is missing or expired.")

    otp_hash = hash_otp(data.otp.strip())
    if not secrets.compare_digest(challenge["otpHash"], otp_hash):
        await db.driver_signup_otps.update_one(
            {"_id": challenge["_id"], "attempts": {"$lt": 5}},
            {"$inc": {"attempts": 1}},
        )
        raise HTTPException(400, "The driver verification code is incorrect or expired.")

    email = str(data.email).strip().lower() if data.email else None
    duplicate_query = [{"phone": phone}, {"mobile": phone}]
    if email:
        duplicate_query.append({"email": email})
    existing = await users.find_one({"$or": duplicate_query})
    if existing:
        await db.driver_signup_otps.delete_one({"_id": challenge["_id"]})
        raise HTTPException(409, "An account already uses this phone number.")

    consumed = await db.driver_signup_otps.delete_one({
        "_id": challenge["_id"],
        "otpHash": otp_hash,
        "attempts": {"$lt": 5},
        "expiresAt": {"$gt": now()},
    })
    if consumed.deleted_count != 1:
        raise HTTPException(400, "The driver verification code expired or was already used.")

    created_at = now()
    user = {
        "name": data.full_name.strip(),
        "full_name": data.full_name.strip(),
        "phone": phone,
        "mobile": phone,
        **({"email": email} if email else {}),
        "passwordHash": password_hash.hash(data.password),
        "role": "driver",
        "isActive": True,
        "is_verified": False,
        "profile_status": "pending",
        "availability_status": "offline",
        "vehicle_type": data.vehicle_type.strip(),
        "vehicle_number": data.vehicle_number.strip(),
        "vehicle_model": data.vehicle_model.strip(),
        "vehicle_colour": data.vehicle_colour.strip(),
        "driving_license_hash": hash_private_value(data.driving_license_number),
        "createdAt": created_at,
        "updatedAt": created_at,
    }
    result = await users.insert_one(user)
    return {
        "id": str(result.inserted_id),
        "full_name": user["full_name"],
        "phone": phone,
        "profile_status": "pending",
    }


@router.post("/logout", status_code=204)
async def logout(authorization: str | None = Header(default=None)):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and token:
        try:
            claims = decode_token(token)
            await db.auth_sessions.delete_many({"sessionId": claims["sid"]})
        except HTTPException:
            await db.auth_sessions.delete_one({"tokenHash": hash_value(token)})
    return Response(status_code=204)


@router.post("/verify-otp")
async def verify_otp(data: OtpRequest):
    session = await otp_sessions.find_one({
        "sessionId": data.sessionId,
        "mobile": data.mobile.strip(),
    })

    if not session:
        raise HTTPException(404, "OTP session not found.")

    if is_expired(session["expiresAt"]):
        await otp_sessions.delete_one({"_id": session["_id"]})
        raise HTTPException(400, "The OTP has expired. Please request another.")

    if session["attempts"] >= 5:
        await otp_sessions.delete_one({"_id": session["_id"]})
        raise HTTPException(429, "Too many incorrect OTP attempts.")

    otp_hash = hash_otp(data.otp.strip())
    if not secrets.compare_digest(session["otpHash"], otp_hash):
        await otp_sessions.update_one(
            {"_id": session["_id"], "attempts": {"$lt": 5}},
            {"$inc": {"attempts": 1}}
        )
        raise HTTPException(400, "The OTP is incorrect or has expired.")

    consumed = await otp_sessions.delete_one({
        "_id": session["_id"],
        "otpHash": otp_hash,
        "attempts": {"$lt": 5},
        "expiresAt": {"$gt": now()},
    })
    if consumed.deleted_count != 1:
        raise HTTPException(400, "The OTP is incorrect, expired, or already used.")

    user = await users.find_one({"_id": ObjectId(session["userId"])})

    if not user:
        raise HTTPException(404, "User account not found.")

    await users.update_one(
        {"_id": user["_id"]},
        {"$set": {"isEmailVerified": True, "updatedAt": now()}}
    )

    return {"verified": True, **await issue_auth_tokens(user)}


@router.post("/resend-otp")
async def resend_otp(data: ResendOtpRequest):
    session = await otp_sessions.find_one({
        "sessionId": data.sessionId,
        "mobile": data.mobile.strip(),
    })

    if not session:
        raise HTTPException(404, "OTP session not found.")

    if is_expired(session["expiresAt"]):
        await otp_sessions.delete_one({"_id": session["_id"]})
        raise HTTPException(400, "OTP session expired. Please login again.")
    if session.get("resends", 0) >= 5:
        raise HTTPException(429, "Too many OTP resend attempts. Please start again.")

    otp = f"{secrets.randbelow(1_000_000):06d}"
    expires_at = now() + timedelta(minutes=OTP_EXPIRE_MINUTES)

    updated = await otp_sessions.update_one(
        {
            "_id": session["_id"],
            "otpHash": session["otpHash"],
            "$or": [
                {"resends": {"$lt": 5}},
                {"resends": {"$exists": False}},
            ],
        },
        {"$set": {
            "otpHash": hash_otp(otp),
            "attempts": 0,
            "expiresAt": expires_at,
        }, "$inc": {"resends": 1}}
    )
    if updated.modified_count != 1:
        raise HTTPException(429, "The verification session changed. Please start again.")

    try:
        await deliver_otp(session["email"], otp)
    except HTTPException:
        await otp_sessions.delete_one({"_id": session["_id"]})
        raise
    session["otpHash"] = hash_otp(otp)
    session["attempts"] = 0
    session["resends"] = session.get("resends", 0) + 1
    session["expiresAt"] = expires_at
    return public_login_response(session, otp)


@router.post("/refresh-token")
async def refresh_token(data: RefreshTokenRequest):
    claims = decode_token(data.refresh_token, "refresh")
    token_record = await db.auth_sessions.find_one({
        "sessionId": claims["sid"],
        "tokenType": "refresh",
        "tokenHash": hash_value(data.refresh_token),
        "expiresAt": {"$gt": now()},
    })
    if not token_record or token_record.get("userId") != claims["sub"]:
        raise HTTPException(status_code=401, detail="The refresh token is invalid or expired.")

    consumed = await db.auth_sessions.delete_one({"_id": token_record["_id"]})
    if consumed.deleted_count != 1:
        raise HTTPException(status_code=401, detail="The refresh token has already been used.")
    await db.auth_sessions.delete_many({"sessionId": claims["sid"]})
    user = await users.find_one({"_id": ObjectId(claims["sub"]), "isActive": {"$ne": False}})
    if not user:
        raise HTTPException(status_code=401, detail="The account is unavailable.")
    return await issue_auth_tokens(user)


@router.post("/forgot-password")
async def forgot_password(data: ForgotPasswordRequest):
    email = str(data.email).strip().lower()
    user = await users.find_one({"email": email, "isActive": {"$ne": False}})
    if not user or not user.get("mobile"):
        return {"detail": "If an account exists for this email, a verification code has been sent."}

    otp = f"{secrets.randbelow(1_000_000):06d}"
    session_id = secrets.token_urlsafe(24)
    session = {
        "sessionId": session_id,
        "userId": str(user["_id"]),
        "email": email,
        "otpHash": hash_otp(otp),
        "attempts": 0,
        "expiresAt": now() + timedelta(minutes=OTP_EXPIRE_MINUTES),
    }
    await db.password_reset_sessions.delete_many({"userId": str(user["_id"])})
    await db.password_reset_sessions.insert_one(session)
    try:
        await deliver_otp(email, otp)
    except HTTPException:
        await db.password_reset_sessions.delete_one({"sessionId": session_id})
        raise
    response = {
        "session_id": session_id,
        "detail": "If an account exists for this email, a verification code has been sent.",
    }
    if OTP_PROVIDER == "simulator" and ENVIRONMENT == "development":
        response["development_otp"] = otp
    return response


@router.post("/reset-password")
async def reset_password(data: ResetPasswordRequest):
    email = str(data.email).strip().lower()
    session = await db.password_reset_sessions.find_one({
        "sessionId": data.session_id,
        "email": email,
        "expiresAt": {"$gt": now()},
        "attempts": {"$lt": 5},
    })
    if not session:
        raise HTTPException(status_code=400, detail="The password reset session is invalid or expired.")
    if not secrets.compare_digest(session["otpHash"], hash_otp(data.otp)):
        await db.password_reset_sessions.update_one(
            {"_id": session["_id"], "attempts": {"$lt": 5}},
            {"$inc": {"attempts": 1}},
        )
        raise HTTPException(status_code=400, detail="The verification code is incorrect or expired.")

    consumed = await db.password_reset_sessions.delete_one({
        "_id": session["_id"],
        "otpHash": hash_otp(data.otp),
        "attempts": {"$lt": 5},
        "expiresAt": {"$gt": now()},
    })
    if consumed.deleted_count != 1:
        raise HTTPException(status_code=400, detail="The password reset session expired or was already used.")

    user = await users.find_one({"_id": ObjectId(session["userId"]), "email": email})
    if not user:
        raise HTTPException(status_code=404, detail="The account could not be found.")
    await users.update_one(
        {"_id": user["_id"]},
        {"$set": {"passwordHash": password_hash.hash(data.new_password), "updatedAt": now()}},
    )
    await db.auth_sessions.delete_many({"userId": str(user["_id"])})
    return {"reset": True}

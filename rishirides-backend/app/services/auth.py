import hashlib
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.database import db
from app.services.tokens import decode_token

bearer_scheme = HTTPBearer(auto_error=False)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def user_for_token(token: str):
    try:
        claims = decode_token(token, "access")
    except HTTPException:
        return None
    session = await db.auth_sessions.find_one({
        "tokenHash": _token_hash(token),
        "tokenType": "access",
        "sessionId": claims["sid"],
        "expiresAt": {"$gt": datetime.now(timezone.utc)},
    })
    if not session or session.get("userId") != claims["sub"] or not ObjectId.is_valid(claims["sub"]):
        return None

    user = await db.users.find_one({"_id": ObjectId(claims["sub"])})
    if not user or not user.get("isActive", True):
        return None
    return user


async def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)):
    if not credentials:
        raise HTTPException(status_code=401, detail="A valid bearer token is required.")

    user = await user_for_token(credentials.credentials)
    if not user:
        raise HTTPException(status_code=401, detail="The sign-in token is invalid or expired.")
    return user


async def current_passenger(user=Depends(current_user)):
    if user.get("role") != "passenger":
        raise HTTPException(status_code=403, detail="A passenger account is required.")
    return user


async def current_driver(user=Depends(current_user)):
    if user.get("role") != "driver":
        raise HTTPException(status_code=403, detail="A driver account is required.")
    return user


def driver_profile_status(user: dict) -> str:
    return user.get("profile_status") or user.get("profileStatus") or (
        "approved" if user.get("is_verified") or user.get("isVerified") else "pending"
    )


def require_approved_driver(user: dict) -> None:
    if driver_profile_status(user) != "approved":
        raise HTTPException(status_code=403, detail="Your driver profile must be approved before accepting rides.")

import hashlib
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import Depends, Header, HTTPException

from app.database import db


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def user_for_token(token: str):
    session = await db.auth_sessions.find_one({
        "tokenHash": _token_hash(token),
        "expiresAt": {"$gt": datetime.now(timezone.utc)},
    })
    if not session or not ObjectId.is_valid(session.get("userId", "")):
        return None

    user = await db.users.find_one({"_id": ObjectId(session["userId"])})
    if not user or not user.get("isActive", True):
        return None
    return user


async def current_user(authorization: str | None = Header(default=None)):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="A valid bearer token is required.")

    user = await user_for_token(token)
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

import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import HTTPException

from app.config import JWT_SECRET


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_token(user: dict, token_type: str, lifetime_seconds: int, session_id: str) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user["_id"]),
        "role": user["role"],
        "type": token_type,
        "sid": session_id,
        "jti": secrets.token_urlsafe(18),
        "iat": now,
        "exp": now + lifetime_seconds,
    }
    signing_input = f"{_encode(json.dumps(header, separators=(',', ':')).encode())}.{_encode(json.dumps(payload, separators=(',', ':')).encode())}"
    signature = hmac.new(JWT_SECRET.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_encode(signature)}"


def decode_token(token: str, expected_type: str | None = None) -> dict:
    try:
        encoded_header, encoded_payload, encoded_signature = token.split(".")
        signing_input = f"{encoded_header}.{encoded_payload}"
        signature = _decode(encoded_signature)
        expected_signature = hmac.new(
            JWT_SECRET.encode(),
            signing_input.encode(),
            hashlib.sha256,
        ).digest()
        header = json.loads(_decode(encoded_header))
        payload = json.loads(_decode(encoded_payload))
        if (
            not isinstance(header, dict)
            or not isinstance(payload, dict)
            or header != {"alg": "HS256", "typ": "JWT"}
            or not hmac.compare_digest(signature, expected_signature)
            or not isinstance(payload.get("exp"), int)
            or payload["exp"] <= int(time.time())
            or not isinstance(payload.get("sub"), str)
            or not isinstance(payload.get("sid"), str)
            or (expected_type and payload.get("type") != expected_type)
        ):
            raise ValueError("Invalid token claims.")
        return payload
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(status_code=401, detail="The sign-in token is invalid or expired.") from error

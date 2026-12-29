import math
from datetime import datetime, timezone

from app.config import (
    RIDE_REQUEST_TIMEOUT_SECONDS,
    RIDE_SEARCH_INITIAL_RADIUS_KM,
    RIDE_SEARCH_MAX_RADIUS_KM,
)


def distance_km(first: dict, second: dict) -> float:
    latitude_one = math.radians(first["latitude"])
    latitude_two = math.radians(second["latitude"])
    delta_latitude = latitude_two - latitude_one
    delta_longitude = math.radians(second["longitude"] - first["longitude"])
    value = (
        math.sin(delta_latitude / 2) ** 2
        + math.cos(latitude_one) * math.cos(latitude_two)
        * math.sin(delta_longitude / 2) ** 2
    )
    return 6371 * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def ride_search_radius_km(requested_at: datetime | None, now: datetime | None = None) -> float:
    current_time = now or datetime.now(timezone.utc)
    if requested_at is None:
        return RIDE_SEARCH_INITIAL_RADIUS_KM
    if requested_at.tzinfo is None:
        requested_at = requested_at.replace(tzinfo=timezone.utc)
    elapsed_seconds = max(0, (current_time - requested_at).total_seconds())
    progress = min(elapsed_seconds / RIDE_REQUEST_TIMEOUT_SECONDS, 1)
    return RIDE_SEARCH_INITIAL_RADIUS_KM + (
        RIDE_SEARCH_MAX_RADIUS_KM - RIDE_SEARCH_INITIAL_RADIUS_KM
    ) * progress

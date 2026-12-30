import logging
import math
from dataclasses import dataclass

import httpx

from app.config import (
    BASE_FARE,
    FALLBACK_SPEED_KPH,
    GOOGLE_MAPS_API_KEY,
    MINIMUM_FARE,
    PER_KM_RATE,
    PER_MIN_RATE,
)
from app.services.geography import distance_km

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RouteEstimate:
    distance_km: float
    duration_min: float


def calculate_fare(distance: float | None, duration: float | None) -> float:
    distance_value = max(0.0, distance or 0.0)
    duration_value = max(0.0, duration or 0.0)
    fare = max(MINIMUM_FARE, BASE_FARE + distance_value * PER_KM_RATE + duration_value * PER_MIN_RATE)
    return round(fare, 2)


async def estimate_route(
    pickup_coordinates: dict | None,
    destination_coordinates: dict | None,
    pickup_label: str,
    destination_label: str,
) -> RouteEstimate | None:
    if GOOGLE_MAPS_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(
                    "https://maps.googleapis.com/maps/api/directions/json",
                    params={
                        "origin": _route_endpoint(pickup_coordinates, pickup_label),
                        "destination": _route_endpoint(destination_coordinates, destination_label),
                        "key": GOOGLE_MAPS_API_KEY,
                        "mode": "driving",
                    },
                )
            response.raise_for_status()
            payload = response.json()
            leg = payload["routes"][0]["legs"][0]
            if payload.get("status") == "OK":
                distance = float(leg["distance"]["value"]) / 1000
                duration = float(leg["duration"]["value"]) / 60
                if math.isfinite(distance) and math.isfinite(duration):
                    return RouteEstimate(round(distance, 2), round(duration, 2))
            logger.warning("Google Directions returned status %s; using the local route estimate", payload.get("status"))
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
            logger.warning("Google Directions was unavailable; using the local route estimate", exc_info=True)

    if pickup_coordinates and destination_coordinates:
        distance = distance_km(pickup_coordinates, destination_coordinates)
        duration = distance / FALLBACK_SPEED_KPH * 60
        return RouteEstimate(round(distance, 2), round(duration, 2))
    return None


def _route_endpoint(coordinates: dict | None, label: str) -> str:
    if coordinates:
        return f"{coordinates['latitude']},{coordinates['longitude']}"
    return label

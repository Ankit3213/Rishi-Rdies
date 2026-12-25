import math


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

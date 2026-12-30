import asyncio
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx
import websockets
from bson import ObjectId

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ENVIRONMENT
from app.database import close_database, db, rides, users


BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
WS_BASE_URL = BASE_URL.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
EXPECTED_TIMEOUT_SECONDS = int(os.getenv("EXPECTED_TIMEOUT_SECONDS", "300"))

PICKUP = {
    "label": "Triveni Ghat, Rishikesh",
    "coordinates": {"latitude": 30.1033, "longitude": 78.2947},
}
DESTINATION = {
    "label": "Chandrabha, Rishikesh",
    "coordinates": {"latitude": 30.1258, "longitude": 78.3163},
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def require_success(response: httpx.Response) -> dict:
    if not response.is_success:
        raise RuntimeError(f"{response.request.method} {response.request.url} returned "
                           f"{response.status_code}: {response.text}")
    return response.json() if response.content else {}


async def receive_event(socket, event_type: str, *, role: str | None = None, timeout: float = 20):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise TimeoutError(f"Timed out waiting for WebSocket event {event_type!r}.")
        message = json.loads(await asyncio.wait_for(socket.recv(), timeout=remaining))
        if message.get("type") == event_type and (role is None or message.get("role") == role):
            return message


async def authenticate_socket(socket, token: str) -> None:
    await socket.send(json.dumps({"type": "authenticate", "token": token}))
    await receive_event(socket, "authenticated")


async def close_socket(socket) -> None:
    if socket is not None:
        await socket.close()


async def run(cleanup: bool = False) -> None:
    passenger_token = os.getenv("PASSENGER_TOKEN")
    driver_token = os.getenv("DRIVER_TOKEN")
    require(bool(passenger_token), "Set PASSENGER_TOKEN to a passenger access token.")
    require(bool(driver_token), "Set DRIVER_TOKEN to an approved driver access token.")
    require(not cleanup or ENVIRONMENT == "development",
            "--cleanup is permitted only when ENVIRONMENT=development.")

    passenger_headers = {"Authorization": f"Bearer {passenger_token}"}
    driver_headers = {"Authorization": f"Bearer {driver_token}"}
    passenger_socket = None
    driver_socket = None
    offers_socket = None
    ride_id = None
    ride_status = None
    restore_driver_offline = False
    driver_id = None
    original_driver_state = None
    test_completed_successfully = False

    async with httpx.AsyncClient(base_url=f"{BASE_URL}/api/", timeout=20) as client:
        try:
            outside_payload = {
                "pickup": {
                    "label": "Dehradun",
                    "coordinates": {"latitude": 30.3165, "longitude": 78.0322},
                },
                "destination": DESTINATION,
                "passengerCount": 1,
            }
            outside_response = await client.post(
                "rides/request",
                json=outside_payload,
                headers=passenger_headers,
            )
            require(outside_response.status_code == 400,
                    f"Expected out-of-area HTTP 400, got {outside_response.status_code}: "
                    f"{outside_response.text}")
            require(outside_response.json().get("detail") == "Service available only in Rishikesh",
                    f"Unexpected geofence response: {outside_response.text}")
            outside_destination_payload = {
                "pickup": PICKUP,
                "destination": {
                    "label": "Dehradun",
                    "coordinates": {"latitude": 30.3165, "longitude": 78.0322},
                },
                "passengerCount": 1,
            }
            outside_destination_response = await client.post(
                "rides/request",
                json=outside_destination_payload,
                headers=passenger_headers,
            )
            require(outside_destination_response.status_code == 400
                    and outside_destination_response.json().get("detail")
                    == "Service available only in Rishikesh",
                    f"Out-of-area destination was not rejected: {outside_destination_response.text}")
            print("[1] Dehradun pickup and destination rejected by Rishikesh geofence")

            driver = require_success(await client.get("drivers/me", headers=driver_headers))
            require(driver.get("profile_status") == "approved",
                    "The driver account must be approved before running this test.")
            driver_id = driver.get("id")
            require(bool(driver_id), f"Driver response has no ID: {driver}")
            if cleanup:
                original_driver_state = await users.find_one(
                    {"_id": ObjectId(driver_id), "role": "driver"},
                    {"current_location": 1, "location_updated_at": 1},
                )
                require(original_driver_state is not None,
                        "Could not read the test driver's original location.")
            if driver.get("availability_status") != "online":
                require_success(await client.patch(
                    "drivers/me/availability",
                    json={"availability_status": "online"},
                    headers=driver_headers,
                ))
                restore_driver_offline = True

            require_success(await client.post(
                "drivers/location",
                json=PICKUP["coordinates"],
                headers=driver_headers,
            ))
            offers_socket = await websockets.connect(f"{WS_BASE_URL}/api/ws/driver-offers")
            await authenticate_socket(offers_socket, driver_token)

            request_payload = {
                "pickup": PICKUP,
                "destination": DESTINATION,
                "passengerCount": 1,
            }
            created = require_success(await client.post(
                "rides/request",
                json=request_payload,
                headers=passenger_headers,
            ))
            ride = created.get("ride", {})
            ride_id = ride.get("id")
            require(bool(ride_id), f"Ride response has no ID: {created}")
            require(ride.get("ride_status") == "searching", f"Unexpected initial ride: {ride}")
            require(ride.get("currency") == "INR" and isinstance(ride.get("estimatedFare"), (int, float)),
                    f"Ride response is missing its INR estimate: {ride}")
            require(ride.get("paymentMethod") == "external", f"Unexpected payment method: {ride}")
            requested_at = datetime.fromisoformat(ride["requested_at"])
            expires_at = datetime.fromisoformat(ride["expires_at"])
            timeout_seconds = (expires_at - requested_at).total_seconds()
            require(abs(timeout_seconds - EXPECTED_TIMEOUT_SECONDS) <= 2,
                    f"Expected {EXPECTED_TIMEOUT_SECONDS}s search timeout, got {timeout_seconds:.1f}s.")
            print(f"[2] Ride {ride_id} searching | estimate ₹{ride['estimatedFare']:.2f} | "
                  f"expires in {timeout_seconds:.0f}s")

            offer = await receive_event(offers_socket, "ride:request:new")
            require(offer.get("ride_id") == ride_id, f"Driver received a different ride offer: {offer}")
            print("[3] Online driver received ride:request:new")

            passenger_socket = await websockets.connect(f"{WS_BASE_URL}/api/ws/rides/{ride_id}")
            await authenticate_socket(passenger_socket, passenger_token)
            accepted = require_success(await client.post(
                f"rides/{ride_id}/accept",
                headers=driver_headers,
            ))
            require(accepted.get("ride_status") == "accepted",
                    f"Accept should not start the ride: {accepted}")
            await receive_event(passenger_socket, "ride:accepted")
            print("[4] Driver accepted; ride remains accepted")

            driver_socket = await websockets.connect(f"{WS_BASE_URL}/api/ws/rides/{ride_id}")
            await authenticate_socket(driver_socket, driver_token)
            await passenger_socket.send(json.dumps({"type": "ride:location:subscribe"}))
            await driver_socket.send(json.dumps({"type": "ride:location:subscribe"}))
            await receive_event(passenger_socket, "ride:location:updated", role="driver")
            await receive_event(driver_socket, "ride:location:updated", role="passenger")

            driver_location = {"latitude": 30.1040, "longitude": 78.2950}
            require_success(await client.post(
                "drivers/location",
                json=driver_location,
                headers=driver_headers,
            ))
            await receive_event(passenger_socket, "ride:location:updated", role="driver")
            passenger_location = {"latitude": 30.1035, "longitude": 78.2948}
            await passenger_socket.send(json.dumps({
                "type": "passenger:location:update",
                "location": passenger_location,
            }))
            await receive_event(driver_socket, "ride:location:updated", role="passenger")
            print("[5] Driver and passenger location updates relayed over the ride WebSocket")

            started = require_success(await client.post(
                f"rides/{ride_id}/start",
                headers=driver_headers,
            ))
            ride_status = started.get("ride_status")
            require(started.get("ride_status") == "in_progress" and started.get("started_at"),
                    f"Start did not save in_progress/started_at: {started}")
            require_success(await client.post(
                "drivers/location",
                json=DESTINATION["coordinates"],
                headers=driver_headers,
            ))
            await receive_event(passenger_socket, "ride:location:updated", role="driver")
            print("[6] Driver started ride; status=in_progress")

            completed = require_success(await client.post(
                f"rides/{ride_id}/complete",
                headers=driver_headers,
            ))
            require(completed.get("ride_status") == "completed", f"Ride did not complete: {completed}")
            require(isinstance(completed.get("finalFare"), (int, float))
                    and completed.get("currency") == "INR"
                    and completed.get("paymentStatus") == "collect_externally",
                    f"Completion is missing fare/payment fields: {completed}")
            ride_status = "completed"
            completion_event = await receive_event(passenger_socket, "ride:completed")
            require(completion_event.get("finalFare") == completed.get("finalFare"),
                    "Passenger completion event fare does not match the completed ride.")
            test_completed_successfully = True
            print(f"[7] Completed | final fare ₹{completed['finalFare']:.2f} | "
                  "collect externally (Cash / UPI)")
        finally:
            await close_socket(passenger_socket)
            await close_socket(driver_socket)
            await close_socket(offers_socket)
            if ride_id and ride_status != "completed":
                try:
                    if ride_status == "in_progress":
                        await client.post(f"rides/{ride_id}/complete", headers=driver_headers)
                    else:
                        await client.post(f"rides/{ride_id}/cancel", headers=passenger_headers)
                except httpx.HTTPError as error:
                    print(f"Cleanup warning: could not close test ride {ride_id}: {error}")
            if restore_driver_offline:
                try:
                    await client.patch(
                        "drivers/me/availability",
                        json={"availability_status": "offline"},
                        headers=driver_headers,
                    )
                except httpx.HTTPError as error:
                    print(f"Cleanup warning: could not restore driver availability: {error}")
            if cleanup:
                try:
                    if original_driver_state is not None and driver_id:
                        set_fields = {}
                        unset_fields = {}
                        for field in ("current_location", "location_updated_at"):
                            if field in original_driver_state:
                                set_fields[field] = original_driver_state[field]
                            else:
                                unset_fields[field] = ""
                        restore = {}
                        if set_fields:
                            restore["$set"] = set_fields
                        if unset_fields:
                            restore["$unset"] = unset_fields
                        if restore:
                            await users.update_one(
                                {"_id": ObjectId(driver_id), "role": "driver"},
                                restore,
                            )
                    if test_completed_successfully and ride_id and driver_id:
                        deleted = await rides.delete_one({
                            "_id": ObjectId(ride_id),
                            "driver_id": ObjectId(driver_id),
                            "ride_status": "completed",
                            "pickup_location": PICKUP["label"],
                            "destination": DESTINATION["label"],
                        })
                        require(deleted.deleted_count == 1,
                                f"Refusing cleanup: completed test ride {ride_id} was not uniquely matched.")
                        await db.notifications.delete_many({
                            "event_id": {"$regex": f"^{ride_id}:"},
                        })
                        print(f"[cleanup] Removed completed test ride {ride_id}, its notifications, "
                              "and restored the driver's original location.")
                    elif ride_id:
                        print("[cleanup] Ride retained for debugging because the lifecycle did not pass.")
                finally:
                    await close_database()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Exercise the shared Rishi Rides API ride lifecycle.")
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="After a successful run, remove only its completed ride/notifications and restore driver location.",
    )
    arguments = parser.parse_args()
    asyncio.run(run(cleanup=arguments.cleanup))

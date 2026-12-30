from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError
from bson import ObjectId
from fastapi import HTTPException

from app.routes.rides import (
    Destination,
    RideRequest,
    RideStatusUpdate,
    _expire_requested_ride,
    can_start_ride,
    can_transition,
    complete_ride,
    create_ride,
    serialize_ride,
    validate_rishikesh_location,
)
from app.routes.drivers import get_total_earnings
from app.services.fare import RouteEstimate, calculate_fare, estimate_route
from app.services.geography import distance_km
from app.services.geography import ride_search_radius_km
from app.config import RIDE_REQUEST_TIMEOUT_SECONDS


class RideRequestTests(unittest.TestCase):
    def test_request_accepts_passenger_app_payload_and_trims_labels(self):
        request = RideRequest.model_validate({
            "pickup": {
                "label": "  Triveni Ghat ",
                "coordinates": {"latitude": 30.0869, "longitude": 78.2676},
            },
            "destination": " Ram Jhula ",
            "passengerCount": 2,
        })

        self.assertEqual(request.pickup.label, "Triveni Ghat")
        self.assertEqual(request.destination, "Ram Jhula")
        self.assertEqual(request.passenger_count, 2)
        self.assertEqual(request.payment_method, "external")

    def test_request_rejects_invalid_coordinates_and_capacity(self):
        payload = {
            "pickup": {"label": "Pickup"},
            "destination": "Destination",
            "passengerCount": 1,
        }
        with self.assertRaises(ValidationError):
            RideRequest.model_validate({**payload, "passengerCount": 7})
        with self.assertRaises(ValidationError):
            RideRequest.model_validate({
                **payload,
                "pickup": {"label": "Pickup", "coordinates": {"latitude": 91, "longitude": 0}},
            })

    def test_rishikesh_geofence_rejects_dehradun_and_haridwar(self):
        outside_cities = (
            {"latitude": 30.3165, "longitude": 78.0322},
            {"latitude": 29.9457, "longitude": 78.1642},
        )
        for coordinates in outside_cities:
            with self.subTest(coordinates=coordinates):
                with self.assertRaises(HTTPException) as raised:
                    validate_rishikesh_location(coordinates, "Pickup")

                self.assertEqual(raised.exception.status_code, 400)
                self.assertEqual(raised.exception.detail, "Service available only in Rishikesh")

    def test_rishikesh_geofence_requires_coordinates(self):
        with self.assertRaises(HTTPException) as raised:
            validate_rishikesh_location(None, "Destination")

        self.assertEqual(raised.exception.status_code, 400)

    def test_request_accepts_address_and_flat_coordinates_from_driver_integration_contract(self):
        request = RideRequest.model_validate({
            "pickup": {
                "latitude": 30.0869,
                "longitude": 78.2676,
                "address": "Rishikesh Bus Stand",
            },
            "destination": {
                "latitude": 30.1087,
                "longitude": 78.2932,
                "address": "Tapovan, Rishikesh",
            },
            "vehicle_type": "bike",
            "payment_method": "cash",
        })

        self.assertEqual(request.pickup.label, "Rishikesh Bus Stand")
        self.assertEqual(request.pickup.coordinates.latitude, 30.0869)
        self.assertIsInstance(request.destination, Destination)
        self.assertEqual(request.destination.label, "Tapovan, Rishikesh")
        self.assertEqual(request.destination.coordinates.longitude, 78.2932)
        self.assertEqual(request.passenger_count, 1)

    def test_request_accepts_geocoded_destination_object(self):
        request = RideRequest.model_validate({
            "pickup": {
                "label": "Rishikesh Bus Stand",
                "coordinates": {"latitude": 30.0869, "longitude": 78.2676},
            },
            "destination": {
                "label": "Tapovan, Rishikesh",
                "coordinates": {"latitude": 30.1087, "longitude": 78.2932},
            },
            "passengerCount": 2,
        })

        self.assertIsInstance(request.destination, Destination)
        self.assertEqual(request.destination.coordinates.latitude, 30.1087)

    def test_driver_status_transitions_are_sequential(self):
        self.assertTrue(can_transition("accepted", "cancelled"))
        self.assertFalse(can_transition("accepted", "in_progress"))
        self.assertTrue(can_transition("in_progress", "completed"))
        self.assertFalse(can_transition("searching", "completed"))
        self.assertFalse(can_transition("accepted", "completed"))
        self.assertFalse(can_transition("completed", "in_progress"))

    def test_only_accepted_ride_can_start(self):
        self.assertTrue(can_start_ride("accepted"))
        self.assertFalse(can_start_ride("driver_arriving"))
        self.assertFalse(can_start_ride("searching"))
        self.assertFalse(can_start_ride("in_progress"))

    def test_driver_cannot_submit_client_calculated_fare(self):
        with self.assertRaises(ValidationError):
            RideStatusUpdate.model_validate({
                "ride_status": "completed",
                "fare_estimate": 100,
            })
        with self.assertRaises(ValidationError):
            RideStatusUpdate.model_validate({"ride_status": "in_progress"})

    def test_ride_serializer_supports_driver_client_contract(self):
        ride = serialize_ride({
            "_id": "ride-id",
            "pickup_location": "Triveni Ghat",
            "pickup_coordinates": {"latitude": 30.0869, "longitude": 78.2676},
            "destination": "Ram Jhula",
            "destination_coordinates": {"latitude": 30.1087, "longitude": 78.2932},
            "ride_status": "searching",
        })

        self.assertEqual(ride["id"], "ride-id")
        self.assertEqual(ride["pickup_location"], "Triveni Ghat")
        self.assertEqual(ride["destination_coordinates"]["latitude"], 30.1087)
        self.assertEqual(ride["ride_status"], "searching")
        self.assertEqual(ride["ride_id"], "ride-id")

    def test_available_ride_serialization_hides_passenger_identity_but_shows_estimate(self):
        ride = serialize_ride({
            "_id": "ride-id",
            "passenger_id": "passenger-id",
            "passenger_name": "Passenger",
            "passenger_mobile": "1234567890",
            "fare_estimate": 100,
            "ride_status": "requested",
        }, include_passenger_details=False)

        self.assertEqual(ride["ride_status"], "searching")
        self.assertEqual(ride["fare_estimate"], 100)
        self.assertEqual(ride["estimatedFare"], 100)
        self.assertEqual(ride["currency"], "INR")
        self.assertNotIn("passenger_id", ride)
        self.assertNotIn("passenger_name", ride)
        self.assertNotIn("passenger_mobile", ride)

    def test_search_radius_expands_linearly_to_configured_maximum(self):
        requested_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        from app.config import RIDE_SEARCH_INITIAL_RADIUS_KM, RIDE_SEARCH_MAX_RADIUS_KM

        self.assertEqual(ride_search_radius_km(requested_at, requested_at), RIDE_SEARCH_INITIAL_RADIUS_KM)
        self.assertEqual(
            ride_search_radius_km(
                requested_at,
                requested_at + timedelta(seconds=RIDE_REQUEST_TIMEOUT_SECONDS / 2),
            ),
            (RIDE_SEARCH_INITIAL_RADIUS_KM + RIDE_SEARCH_MAX_RADIUS_KM) / 2,
        )
        self.assertEqual(
            ride_search_radius_km(
                requested_at,
                requested_at + timedelta(seconds=RIDE_REQUEST_TIMEOUT_SECONDS),
            ),
            RIDE_SEARCH_MAX_RADIUS_KM,
        )

    def test_fare_uses_configured_distance_and_duration_rates_and_minimum(self):
        from app.config import BASE_FARE, MINIMUM_FARE, PER_KM_RATE, PER_MIN_RATE

        self.assertEqual(
            calculate_fare(5, 10),
            round(max(MINIMUM_FARE, BASE_FARE + 5 * PER_KM_RATE + 10 * PER_MIN_RATE), 2),
        )
        self.assertGreaterEqual(calculate_fare(0, 0), MINIMUM_FARE)


class RideExpiryTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_ride_rejects_out_of_area_before_pricing_or_persisting(self):
        fake_rides = SimpleNamespace(insert_one=AsyncMock())
        data = RideRequest.model_validate({
            "pickup": {
                "label": "Dehradun",
                "coordinates": {"latitude": 30.3165, "longitude": 78.0322},
            },
            "destination": {
                "label": "Chandrabha",
                "coordinates": {"latitude": 30.1258, "longitude": 78.3163},
            },
        })
        estimate = AsyncMock()
        with (
            patch("app.routes.rides.rides", fake_rides),
            patch("app.routes.rides.estimate_route", estimate),
        ):
            with self.assertRaises(HTTPException) as raised:
                await create_ride(data, {"_id": ObjectId(), "name": "Passenger"})

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.detail, "Service available only in Rishikesh")
        estimate.assert_not_awaited()
        fake_rides.insert_one.assert_not_awaited()

    async def test_create_ride_rejects_out_of_area_destination_before_persisting(self):
        fake_rides = SimpleNamespace(insert_one=AsyncMock())
        data = RideRequest.model_validate({
            "pickup": {
                "label": "Triveni Ghat",
                "coordinates": {"latitude": 30.1033, "longitude": 78.2947},
            },
            "destination": {
                "label": "Dehradun",
                "coordinates": {"latitude": 30.3165, "longitude": 78.0322},
            },
        })
        estimate = AsyncMock()
        with (
            patch("app.routes.rides.rides", fake_rides),
            patch("app.routes.rides.estimate_route", estimate),
        ):
            with self.assertRaises(HTTPException) as raised:
                await create_ride(data, {"_id": ObjectId(), "name": "Passenger"})

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.detail, "Service available only in Rishikesh")
        estimate.assert_not_awaited()
        fake_rides.insert_one.assert_not_awaited()

    async def test_create_ride_stores_server_quote_and_external_payment(self):
        ride_id = ObjectId()
        fake_rides = SimpleNamespace(
            insert_one=AsyncMock(return_value=SimpleNamespace(inserted_id=ride_id)),
        )
        data = RideRequest.model_validate({
            "pickup": {
                "label": "Triveni Ghat",
                "coordinates": {"latitude": 30.0869, "longitude": 78.2676},
            },
            "destination": {
                "label": "Chandrabha",
                "coordinates": {"latitude": 30.1087, "longitude": 78.2932},
            },
            "passengerCount": 2,
            "luggage_count": 1,
        })
        with (
            patch("app.routes.rides.rides", fake_rides),
            patch(
                "app.routes.rides.estimate_route",
                new_callable=AsyncMock,
                return_value=RouteEstimate(4.0, 12.0),
            ),
            patch("app.routes.rides.driver_offer_connections.offer_ride", new_callable=AsyncMock),
        ):
            response = await create_ride(data, {"_id": ObjectId(), "name": "Passenger", "phone": "1234567890"})

        stored = fake_rides.insert_one.call_args.args[0]
        self.assertEqual(stored["estimated_fare"], calculate_fare(4.0, 12.0))
        self.assertEqual(stored["payment_method"], "external")
        self.assertEqual(stored["payment_status"], "collect_externally")
        self.assertEqual(stored["luggage_count"], 1)
        self.assertEqual(response["ride"]["currency"], "INR")
        self.assertEqual(response["ride"]["estimatedFare"], stored["estimated_fare"])

    async def test_complete_ride_prices_actual_tracking_and_is_idempotent(self):
        ride_id = ObjectId()
        driver_id = ObjectId()
        passenger_id = ObjectId()
        started_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        current = {
            "_id": ride_id,
            "driver_id": driver_id,
            "passenger_id": passenger_id,
            "ride_status": "in_progress",
            "started_at": started_at,
            "trip_distance_km": 5.0,
            "estimated_fare": 90.0,
            "distance_km": 4.0,
            "duration_min": 12.0,
        }
        completed_at = datetime.now(timezone.utc)
        actual_duration = round((completed_at - started_at).total_seconds() / 60, 2)
        updated = {
            **current,
            "ride_status": "completed",
            "final_fare": calculate_fare(5.0, actual_duration),
            "distance_km": 5.0,
            "duration_min": actual_duration,
            "payment_method": "external",
            "payment_status": "collect_externally",
            "completed_at": completed_at,
        }
        fake_rides = SimpleNamespace(
            find_one=AsyncMock(return_value=current),
            find_one_and_update=AsyncMock(return_value=updated),
            update_one=AsyncMock(),
        )
        fake_users = SimpleNamespace(update_one=AsyncMock())
        with (
            patch("app.routes.rides.rides", fake_rides),
            patch("app.routes.rides.users", fake_users),
            patch("app.routes.rides.create_notification", new_callable=AsyncMock),
            patch("app.routes.rides.ride_connections.broadcast", new_callable=AsyncMock),
        ):
            response = await complete_ride(
                str(ride_id),
                {"_id": driver_id, "profile_status": "approved"},
            )

        self.assertEqual(response["finalFare"], updated["final_fare"])
        self.assertEqual(response["distanceKm"], 5.0)
        self.assertEqual(response["paymentStatus"], "collect_externally")
        self.assertEqual(
            fake_rides.find_one_and_update.call_args.args[1]["$set"]["distance_km"],
            5.0,
        )
        fake_rides.find_one_and_update.assert_awaited_once()

        completed_ride = {**updated, "final_fare": 111.0}
        fake_rides.find_one = AsyncMock(return_value=completed_ride)
        with patch("app.routes.rides.rides", fake_rides):
            repeated = await complete_ride(
                str(ride_id),
                {"_id": driver_id, "profile_status": "approved"},
            )
        self.assertEqual(repeated["finalFare"], 111.0)
        fake_rides.find_one_and_update.assert_awaited_once()

    async def test_driver_earnings_aggregate_completed_fares(self):
        class FakeCursor:
            def __init__(self, rows):
                self.rows = rows

            async def __aiter__(self):
                for row in self.rows:
                    yield row

        fake_rides = SimpleNamespace(find=lambda *_args, **_kwargs: FakeCursor([
            {"final_fare": 125.5},
            {"final_fare": 80},
        ]))
        with patch("app.routes.drivers.rides", fake_rides):
            result = await get_total_earnings({"_id": "driver-id"})

        self.assertEqual(result["total_earnings"], 205.5)
        self.assertEqual(result["completed_rides"], 2)
        self.assertEqual(result["currency"], "INR")

    async def test_route_estimate_uses_haversine_when_maps_provider_is_unconfigured(self):
        pickup = {"latitude": 30.0869, "longitude": 78.2676}
        destination = {"latitude": 30.1087, "longitude": 78.2932}
        with patch("app.services.fare.GOOGLE_MAPS_API_KEY", ""):
            result = await estimate_route(pickup, destination, "Triveni", "Chandrabha")

        self.assertIsNotNone(result)
        self.assertAlmostEqual(result.distance_km, distance_km(pickup, destination), places=2)
        self.assertGreater(result.duration_min, 0)

    async def test_expired_request_becomes_no_driver_found_and_notifies_passenger(self):
        ride_id = "expired-ride"
        requested_ride = {
            "_id": ride_id,
            "passenger_id": "passenger-id",
            "ride_status": "searching",
            "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
        }
        expired_ride = {**requested_ride, "ride_status": "no_driver_found"}
        fake_rides = SimpleNamespace(find_one_and_update=AsyncMock(return_value=expired_ride))

        with (
            patch("app.routes.rides.rides", fake_rides),
            patch("app.routes.rides.create_notification", new_callable=AsyncMock) as notify,
            patch("app.routes.rides.ride_connections.broadcast", new_callable=AsyncMock) as broadcast,
        ):
            result = await _expire_requested_ride(requested_ride)

        self.assertEqual(result["ride_status"], "no_driver_found")
        notify.assert_awaited_once()
        broadcast.assert_awaited_once_with(
            ride_id,
            {
                "type": "ride:no_driver_found",
                "ride_id": ride_id,
                "ride_status": "no_driver_found",
            },
        )


if __name__ == "__main__":
    unittest.main()

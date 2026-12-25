import unittest

from pydantic import ValidationError

from app.routes.rides import Destination, RideRequest, can_transition, serialize_ride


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

    def test_driver_status_transitions_are_sequential(self):
        self.assertTrue(can_transition("accepted", "in_progress"))
        self.assertTrue(can_transition("accepted", "driver_arriving"))
        self.assertTrue(can_transition("driver_arriving", "driver_arrived"))
        self.assertTrue(can_transition("driver_arrived", "in_progress"))
        self.assertTrue(can_transition("in_progress", "completed"))
        self.assertFalse(can_transition("requested", "completed"))
        self.assertFalse(can_transition("accepted", "driver_arrived"))
        self.assertFalse(can_transition("completed", "in_progress"))

    def test_ride_serializer_supports_driver_client_contract(self):
        ride = serialize_ride({
            "_id": "ride-id",
            "pickup_location": "Triveni Ghat",
            "destination": "Ram Jhula",
            "ride_status": "requested",
        })

        self.assertEqual(ride["id"], "ride-id")
        self.assertEqual(ride["pickup_location"], "Triveni Ghat")
        self.assertEqual(ride["ride_status"], "requested")


if __name__ == "__main__":
    unittest.main()

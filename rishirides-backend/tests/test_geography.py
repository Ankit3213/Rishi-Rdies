import unittest

from app.services.geography import distance_km


class GeographyTests(unittest.TestCase):
    def test_distance_is_zero_for_same_coordinates(self):
        location = {"latitude": 30.0869, "longitude": 78.2676}

        self.assertAlmostEqual(distance_km(location, location), 0)

    def test_distance_uses_earth_surface_distance(self):
        first = {"latitude": 30.0869, "longitude": 78.2676}
        second = {"latitude": 30.1, "longitude": 78.2676}

        self.assertGreater(distance_km(first, second), 1)
        self.assertLess(distance_km(first, second), 2)


if __name__ == "__main__":
    unittest.main()

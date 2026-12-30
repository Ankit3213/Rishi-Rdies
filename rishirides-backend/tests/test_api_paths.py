import unittest

from app.main import app
from app.routes.rides import router as rides_router


class ApiPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = app.openapi()["paths"]

    def test_auth_and_core_routes_use_single_api_prefix(self):
        self.assertIn("/api/auth/register", self.paths)
        self.assertIn("/api/auth/forgot-password", self.paths)
        self.assertIn("/api/auth/reset-password", self.paths)
        self.assertIn("/api/auth/refresh-token", self.paths)
        self.assertIn("/api/auth/passenger/login", self.paths)
        self.assertIn("/api/passengers/me", self.paths)
        self.assertIn("/api/drivers/me/earnings", self.paths)
        self.assertIn("/api/rides/{ride_id}/location", self.paths)
        self.assertIn("/api/rides/request", self.paths)
        self.assertIn("/api/rides/{ride_id}/start", self.paths)
        self.assertIn("/api/drivers/location", self.paths)
        self.assertIn("/api/payments/create", self.paths)
        self.assertNotIn("/auth/register", self.paths)
        self.assertTrue(self.paths["/api/passengers/me"]["get"]["security"])

    def test_static_ride_paths_precede_the_ride_id_route(self):
        routes = [route.path for route in rides_router.routes]

        self.assertLess(routes.index("/rides/available"), routes.index("/rides/{ride_id}"))

    def test_authenticated_live_ride_websocket_is_registered(self):
        paths = {
            route.path
            for route in app.routes
            if getattr(route, "path", "").startswith("/api/ws/")
        }

        self.assertIn("/api/ws/rides/{ride_id}", paths)


if __name__ == "__main__":
    unittest.main()

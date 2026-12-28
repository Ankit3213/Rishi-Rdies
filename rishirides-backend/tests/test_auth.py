import unittest
from unittest.mock import AsyncMock, patch

from app.routes.auth import LoginRequest, login


class LoginRoleTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_selects_account_for_requested_role(self):
        driver = {
            "role": "driver",
            "mobile": "5550000000",
            "passwordHash": "driver-hash",
            "isActive": True,
        }
        passenger = {
            "role": "passenger",
            "mobile": "5550000000",
            "email": "passenger@example.com",
            "passwordHash": "passenger-hash",
            "isActive": True,
        }

        async def find_one(query):
            return next(
                (
                    user
                    for user in (driver, passenger)
                    if user["role"] == query["role"]
                    and (
                        user.get("email") == query["$or"][0]["email"]
                        or user.get("mobile") == query["$or"][1]["mobile"]
                    )
                ),
                None,
            )

        with (
            patch("app.routes.auth.users.find_one", side_effect=find_one),
            patch("app.routes.auth.password_hash.verify", return_value=True),
            patch(
                "app.routes.auth.create_otp_session",
                new_callable=AsyncMock,
                return_value={"sessionId": "passenger-session"},
            ) as create_session,
        ):
            result = await login(LoginRequest(
                email="passenger@example.com",
                mobile="5550000000",
                password="test-password",
                role="passenger",
            ))

        self.assertEqual(result["sessionId"], "passenger-session")
        self.assertEqual(create_session.await_args.args[0], passenger)
        self.assertEqual(create_session.await_args.args[1], "passenger")


if __name__ == "__main__":
    unittest.main()

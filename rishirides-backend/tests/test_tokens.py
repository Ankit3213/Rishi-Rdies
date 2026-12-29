import unittest

from fastapi import HTTPException

from app.services.tokens import create_token, decode_token


class JwtTests(unittest.TestCase):
    def test_signed_access_token_round_trips_and_checks_type(self):
        user = {"_id": "0123456789abcdef01234567", "role": "passenger"}
        token = create_token(user, "access", 60, "session-1")

        claims = decode_token(token, "access")

        self.assertEqual(claims["sub"], user["_id"])
        self.assertEqual(claims["role"], "passenger")
        self.assertEqual(claims["sid"], "session-1")
        with self.assertRaises(HTTPException):
            decode_token(token, "refresh")

    def test_modified_token_is_rejected(self):
        token = create_token(
            {"_id": "0123456789abcdef01234567", "role": "driver"},
            "access",
            60,
            "session-2",
        )
        signing_input, signature = token.rsplit(".", 1)
        tampered_signature = ("A" if signature[0] != "A" else "B") + signature[1:]

        with self.assertRaises(HTTPException):
            decode_token(f"{signing_input}.{tampered_signature}", "access")


if __name__ == "__main__":
    unittest.main()

# Shared Rishi Rides backend

The passenger and Expo driver apps should use this FastAPI service and the same MongoDB database. Both authenticate with the API's bearer tokens and use `/api` REST routes plus authenticated WebSockets under `/api/ws`.

Copy `.env.example` to `.env`, configure MongoDB and a stable JWT secret, and optionally set `GOOGLE_MAPS_API_KEY` for Google Directions route distance and duration. If Directions is unavailable, coordinates are used for a Haversine distance estimate and a configurable fallback speed.

Fare rates are in INR and are controlled by `BASE_FARE`, `PER_KM_RATE`, `PER_MIN_RATE`, and `MINIMUM_FARE`. `RIDE_REQUEST_TIMEOUT_SECONDS` defaults to 300 seconds. A new ride is dispatched with an estimated fare and `payment_status=collect_externally`; the driver collects the final fare directly in cash or UPI. No payment gateway is used.

Ride pickup and destination must both include coordinates and fall within the configurable Rishikesh service circle (`RISHIKESH_CENTER_LAT`, `RISHIKESH_CENTER_LNG`, `RISHIKESH_SERVICE_RADIUS_KM`, default radius 20 km). Out-of-area requests return HTTP 400 with `Service available only in Rishikesh`.

Set the passenger and driver API URL settings to this service's origin:

- Expo: `EXPO_PUBLIC_API_URL` (without `/api`)
- Flutter: `--dart-define=API_BASE_URL=http://<host>:8000/api`

Passenger and driver login use the same users collection and JWT verification. Ride state changes are `searching` → `accepted` → `in_progress` → `completed`; only the assigned driver can start or complete an accepted ride. The completion endpoint is idempotent and reports the final fare in the ride record used for driver earnings.

Run the API from this directory with `uvicorn app.main:app --host 0.0.0.0 --port 8000`. Run tests with `python -m unittest discover -s tests`.

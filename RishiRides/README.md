# Welcome to your Expo app 👋

This is an [Expo](https://expo.dev) project created with [`create-expo-app`](https://www.npmjs.com/package/create-expo-app).

## Shared FastAPI and MongoDB backend

The passenger and driver apps use `rishirides-backend/`, which stores accounts and rides in the same MongoDB database. All application APIs use the `/api` prefix (for example, `/api/auth/register` and `/api/rides`). Start the backend from the repository root:

```bash
cd rishirides-backend
source venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

The Python backend reads its MongoDB connection from `MONGODB_URL` and database name from `DATABASE_NAME` in its local environment. Keep database credentials out of app variables. The passenger app defaults to `http://localhost:8000` on web and `http://10.0.2.2:8000` on an Android emulator. On a physical phone, set `EXPO_PUBLIC_API_URL` to the computer's current LAN address (for example, `http://<computer-LAN-IP>:8000`) and restart Expo after changing it.

Passenger signup and login use the FastAPI OTP endpoints. Passwords are hashed, OTP challenges expire, and verified sessions issue short-lived HS256 JWT bearer access tokens plus rotating refresh tokens. Set a stable `JWT_SECRET` (at least 32 characters) for deployments; development may use a process-local generated secret. Development can use the configured OTP simulator; production must use a real delivery provider, TLS-enabled MongoDB, and HTTPS.

Ride pickup and destination must both include coordinates within the backend's configurable Rishikesh service circle (`RISHIKESH_CENTER_LAT`, `RISHIKESH_CENTER_LNG`, `RISHIKESH_SERVICE_RADIUS_KM`; defaults to a 20 km radius). Out-of-area requests return HTTP 400 with `Service available only in Rishikesh`.

The backend exposes `/docs` for the live OpenAPI contract. Ride fares are calculated centrally in INR using configured base, distance, duration, and minimum rates; Google Directions is used when `GOOGLE_MAPS_API_KEY` is configured, with a Haversine fallback. Payment is external cash or direct UPI to the driver; no in-app payment gateway is used. Profile/document uploads and bank payouts are not configured.

## Connecting the passenger and driver apps

The passenger app and the Expo driver app in `Ankit420pro/rishirides-driver` use this FastAPI backend and MongoDB `rishirides` database. Configure both clients to the same backend origin. Expo uses `EXPO_PUBLIC_API_URL` without `/api`; Flutter uses `API_BASE_URL` with `/api`. Use the development computer's current LAN IP on physical phones, `http://10.0.2.2:8000` on Android emulators, and `http://localhost:8000` on web and iOS simulators.

The shared ride flow is:

1. The passenger selects a pickup and destination. The authenticated passenger creates a ride with `POST /api/rides/request`; the backend assigns the ride ID and derives the passenger ID from the bearer token. Pickup coordinates are required for nearby driver matching, and both endpoints must be inside the Rishikesh service circle.
2. The backend saves the ride as `searching`. The matching radius expands linearly from `RIDE_SEARCH_INITIAL_RADIUS_KM` (2 km by default) to `RIDE_SEARCH_MAX_RADIUS_KM` (10 km) over `RIDE_REQUEST_TIMEOUT_SECONDS` (300 seconds by default). The driver app receives authenticated offer events and polls `GET /api/rides/available`.
3. A driver accepts with `POST /api/rides/{ride_id}/accept`. The backend derives the driver from the bearer token and atomically claims the ride with a conditional database update; the client must not send a driver ID.
4. Both apps join the same authenticated ride WebSocket using the server-issued ride ID. The passenger fetches `GET /api/rides/{ride_id}/driver`; passenger GPS sharing requires device permission and remains controlled by the passenger app. Only the passenger and assigned driver can read or publish ride locations.
5. Accepting does not start the ride. Only the assigned driver can call `POST /api/rides/{ride_id}/start` from `accepted`, which stores `started_at` and emits `ride:started`. The driver then navigates to the destination and ends the ride through `POST /api/rides/{ride_id}/complete`. Driver GPS updates use `POST /api/drivers/location` (the legacy `PATCH /api/drivers/me/location` remains supported).

Unaccepted ride requests expire after five minutes by default (`RIDE_REQUEST_TIMEOUT_SECONDS`); passenger polling and driver availability checks mark them `no_driver_found`. Canonical ride states are `searching`, `accepted`, `in_progress`, `completed`, `cancelled`, and `no_driver_found`. Nearby request cards include the server-calculated estimated fare, trip distance/duration, and straight-line pickup distance/ETA. The passenger map uses OpenStreetMap tiles and Photon address search, while navigation opens Google Maps externally. Backend fare rates are configured with `BASE_FARE`, `PER_KM_RATE`, `PER_MIN_RATE`, and `MINIMUM_FARE`; all values are INR. Completion returns `finalFare` in INR and records that fare once on the ride for driver earnings. Drivers collect it directly in cash or UPI.

The passenger client currently sends:

```json
{
  "pickup": {
    "label": "Rishikesh Bus Stand",
    "coordinates": { "latitude": 30.0869, "longitude": 78.2676 }
  },
  "destination": {
    "label": "Tapovan, Rishikesh",
    "coordinates": { "latitude": 30.1087, "longitude": 78.2932 }
  },
  "passengerCount": 2
}
```

The API also accepts pickup/destination objects with `address` and flat `latitude`/`longitude` fields, as well as `label` and nested `coordinates`. Destination coordinates are required for service-area validation. `passengerCount` defaults to 1 if omitted. Ride states are lowercase: `searching`, `accepted`, `in_progress`, `completed`, `cancelled`, and `no_driver_found`.

### REST endpoints

Authenticated routes use `Authorization: Bearer <access_token>`, except public authentication routes and the payment webhook.

| Area | Methods and paths |
| --- | --- |
| Health | `GET /`, `GET /health`, `GET /api/health` |
| Authentication | `POST /api/auth/register`, `/api/auth/login`, `/api/auth/driver/login`, `/api/auth/driver/signup/otp`, `/api/auth/driver/signup`, `/api/auth/verify-otp`, `/api/auth/resend-otp`, `/api/auth/refresh-token`, `/api/auth/logout`, `/api/auth/forgot-password`, `/api/auth/reset-password` |
| Passenger | `GET`, `PATCH`, `DELETE /api/passengers/me`; `GET /api/passengers/me/rides`; `POST /api/passengers/me/photo`; `PATCH /api/passengers/me/location` |
| Driver | `GET`, `PATCH /api/drivers/me`; `POST /api/drivers/location`; `PATCH /api/drivers/me/location` (legacy alias), `/api/drivers/me/availability`; `GET /api/drivers/me/rides`, `/api/drivers/me/rides/history`, `/api/drivers/me/stats`, `/api/drivers/me/earnings`, `/api/drivers/{driver_id}/location`; earnings are summed from completed rides' final fares; in-app withdrawals are unavailable |
| Rides | `POST /api/rides/request` (`POST /api/rides` legacy alias); `GET /api/rides/mine`, `/api/rides/available`, `/api/rides/{ride_id}`, `/api/rides/{ride_id}/driver`, `/api/rides/{ride_id}/location`, `/api/rides/{ride_id}/route`; `POST /api/rides/{ride_id}/accept`, `/api/rides/{ride_id}/reject`, `/api/rides/{ride_id}/cancel`, `/api/rides/{ride_id}/start`, `/api/rides/{ride_id}/complete` |
| Notifications | `GET /api/notifications`; `PATCH /api/notifications/{notification_id}/read`, `/api/notifications/read-all`; `POST`, `DELETE /api/notifications/device-token` |
| Payments | `POST /api/payments/create`, `/api/payments/verify`, `/api/payments/refund`, `/api/payments/webhook`; `GET /api/payments/history`, `/api/payments/{payment_id}` |
| Admin | `GET /api/admin/drivers`, `/api/admin/passengers`, `/api/admin/rides`, `/api/admin/earnings`, `/api/admin/withdrawals`; `PATCH /api/admin/drivers/{driver_id}/verify`, `/api/admin/withdrawals/{withdrawal_id}` |

### Realtime WebSocket events

This backend uses authenticated **WebSockets**, not Socket.IO. Connect using `ws://<host>:8000` in development (or `wss://` behind HTTPS). Send `{"type":"authenticate","token":"<access_token>"}` as the first JSON message.

| Connection | Direction | Event / purpose |
| --- | --- | --- |
| `/api/ws/driver-offers` | Backend → driver | `ride:request:new` includes pickup/destination, estimated fare, trip distance/duration, pickup distance, and ETA; fetch the ride from `/api/rides/available` before accepting. Only approved online drivers without an active ride can connect. |
| `/api/ws/rides/{ride_id}` | Backend → participant | `authenticated`, then authorized ride updates. Only the passenger and assigned driver can join an active ride. |
| Ride WebSocket | Passenger → backend | `ride:location:subscribe` requests the other participant's latest location; `passenger:location:update` shares opt-in passenger coordinates; `passenger:location:stop` clears them. |
| Driver → backend | Driver app | `POST /api/drivers/location` updates driver GPS (the legacy `PATCH /api/drivers/me/location` remains supported); the backend relays updates to the assigned passenger. The WebSocket also accepts `driver:location:update` with `{"location":{"latitude":...,"longitude":...}}`. |
| Ride WebSocket | Backend → passenger and driver | `ride:location:updated` carries the other participant's location; `ride:accepted` includes assigned driver/vehicle details; `ride:started`, `ride:completed`, `ride:cancelled`, `ride:no_driver_found`, and `ride:status:updated` carry ride changes. |

`POST /api/rides/{ride_id}/reject` records a driver's decline; the passenger app should keep waiting while other drivers may still accept. REST responses and the ride WebSocket use the canonical lowercase states listed above. Ride payloads expose `estimatedFare`, `finalFare`, `distanceKm`, `durationMin`, and `currency: "INR"` along with snake_case compatibility fields.

The backend stores notification/device-token records, but outbound FCM delivery is not configured. Payment gateway and refund routes are not used by the ride flow. Final fares are server-calculated and stored on the completed ride; `/api/drivers/me/earnings` aggregates those records idempotently. Optional driver photo/rating fields are returned only when present in the driver record.

### Headless ride smoke test

With MongoDB and the API running locally, provide access tokens for a passenger and an approved driver account using `PASSENGER_TOKEN` and `DRIVER_TOKEN`, then run `PASSENGER_TOKEN=... DRIVER_TOKEN=... venv/bin/python scripts/smoke_test_ride_flow.py` from `rishirides-backend/`. It checks pickup and destination geofence rejection, driver offer, accept/start/complete lifecycle, and both directions of authenticated WebSocket location updates. It creates a completed ride and earnings record and leaves the driver's location at its test destination; use disposable development accounts. Records are intentionally retained, not deleted. The script uses the API's native WebSocket handshake, not Socket.IO.

## Get started

1. Install app dependencies with `npm install`.
2. Start MongoDB and the shared FastAPI backend using the steps above.
3. Start the app with `npx expo start --web`.

In the output, you'll find options to open the app in a

- [development build](https://docs.expo.dev/develop/development-builds/introduction/)
- [Android emulator](https://docs.expo.dev/workflow/android-studio-emulator/)
- [iOS simulator](https://docs.expo.dev/workflow/ios-simulator/)
- [Expo Go](https://expo.dev/go), a limited sandbox for trying out app development with Expo

You can start developing by editing the files inside the **app** directory. This project uses [file-based routing](https://docs.expo.dev/router/introduction).

## Get a fresh project

When you're ready, run:

```bash
npm run reset-project
```

This command will move the starter code to the **app-example** directory and create a blank **app** directory where you can start developing.

### Other setup steps

- To set up ESLint for linting, run `npx expo lint`, or follow our guide on ["Using ESLint and Prettier"](https://docs.expo.dev/guides/using-eslint/)
- If you'd like to set up unit testing, follow our guide on ["Unit Testing with Jest"](https://docs.expo.dev/develop/unit-testing/)
- Learn more about the TypeScript setup in this template in our guide on ["Using TypeScript"](https://docs.expo.dev/guides/typescript/)

## Learn more

To learn more about developing your project with Expo, look at the following resources:

- [Expo documentation](https://docs.expo.dev/): Learn fundamentals, or go into advanced topics with our [guides](https://docs.expo.dev/guides).
- [Learn Expo tutorial](https://docs.expo.dev/tutorial/introduction/): Follow a step-by-step tutorial where you'll create a project that runs on Android, iOS, and the web.

## Join the community

Join our community of developers creating universal apps.

- [Expo on GitHub](https://github.com/expo/expo): View our open source platform and contribute.
- [Discord community](https://chat.expo.dev): Chat with Expo users and ask questions.

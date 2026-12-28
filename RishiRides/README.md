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

The backend exposes `/docs` for the live OpenAPI contract. Payments and refunds, route calculation, and profile/document uploads explicitly return `503` until their payment gateway, maps provider, or private encrypted file storage is configured; they do not simulate success. FCM device tokens are stored, but outbound push delivery and bank payouts are not configured. Driver earnings are based only on completed rides with a recorded `driver_earning`; withdrawal requests are queued for admin review.

## Connecting the passenger and driver apps

The passenger and driver screens in this project use the same FastAPI backend and MongoDB `rishirides` database. Configure `EXPO_PUBLIC_API_URL` to the backend origin only, without `/api`; API clients append that prefix. Use the development computer's current LAN IP on a physical phone, `http://10.0.2.2:8000` on Android emulators, and `http://localhost:8000` on web and iOS simulators.

The shared ride flow is:

1. The passenger searches for and selects a pickup and destination. The passenger creates a ride with `POST /api/rides`; pickup coordinates are needed for nearby driver matching.
2. The backend saves a `requested` ride and offers it to connected, approved, online drivers within 10 km. The driver app also polls `GET /api/rides/available`.
3. A driver accepts with `POST /api/rides/{ride_id}/accept`. The backend derives the driver from the bearer token and atomically claims the ride with a conditional database update; the client must not send a driver ID.
4. The passenger refreshes ride state, fetches `GET /api/rides/{ride_id}/driver`, and joins the ride WebSocket for status/location updates. Passengers can opt in to sharing live GPS with the assigned driver.
5. The assigned driver advances the ride in order: `driver_arriving`, `driver_arrived`, `in_progress`, then `completed`. Driver GPS updates are sent through `PATCH /api/drivers/me/location` and relayed to the passenger over the authenticated ride WebSocket.

Unaccepted ride requests expire after five minutes by default (`RIDE_REQUEST_TIMEOUT_SECONDS`); passenger polling and driver availability checks mark them `no_driver_found`. The passenger map uses OpenStreetMap tiles and Photon address search, while navigation opens Google Maps externally. In-app route/ETA calculation and fare estimates remain unavailable until their providers and rates are configured.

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

The API also accepts pickup/destination objects with `address` and flat `latitude`/`longitude` fields, as well as `label` and nested `coordinates`; destination may also be a plain address string. `passengerCount` defaults to 1 if omitted. Ride states are lowercase: `requested`, `accepted`, `driver_arriving`, `driver_arrived`, `in_progress`, `completed`, `cancelled`, and `no_driver_found`.

### REST endpoints

Authenticated routes use `Authorization: Bearer <access_token>`, except public authentication routes and the payment webhook.

| Area | Methods and paths |
| --- | --- |
| Health | `GET /`, `GET /health`, `GET /api/health` |
| Authentication | `POST /api/auth/register`, `/api/auth/login`, `/api/auth/driver/login`, `/api/auth/driver/signup/otp`, `/api/auth/driver/signup`, `/api/auth/verify-otp`, `/api/auth/resend-otp`, `/api/auth/refresh-token`, `/api/auth/logout`, `/api/auth/forgot-password`, `/api/auth/reset-password` |
| Passenger | `GET`, `PATCH`, `DELETE /api/passengers/me`; `GET /api/passengers/me/rides`; `POST /api/passengers/me/photo`; `PATCH /api/passengers/me/location` |
| Driver | `GET`, `PATCH /api/drivers/me`; `POST /api/drivers/me/photo`; `GET`, `POST /api/drivers/me/documents`; `GET /api/drivers/me/verification`; `GET /api/drivers/me/rides`, `/api/drivers/me/rides/history`, `/api/drivers/me/stats`, `/api/drivers/me/earnings`, `/api/drivers/me/earnings/today`, `/api/drivers/me/earnings/weekly`, `/api/drivers/me/earnings/monthly`, `/api/drivers/me/transactions`, `/api/drivers/me/wallet`, `/api/drivers/me/withdrawals`; `POST /api/drivers/me/withdraw`; `PATCH /api/drivers/me/location`, `/api/drivers/me/availability`; `GET /api/drivers/{driver_id}/location` |
| Rides | `POST /api/rides`; `GET /api/rides/mine`, `/api/rides/available`, `/api/rides/{ride_id}`, `/api/rides/{ride_id}/driver`, `/api/rides/{ride_id}/location`, `/api/rides/{ride_id}/route`; `POST /api/rides/{ride_id}/accept`, `/api/rides/{ride_id}/reject`, `/api/rides/{ride_id}/cancel`, `/api/rides/{ride_id}/complete`; `PATCH /api/rides/{ride_id}/status` |
| Notifications | `GET /api/notifications`; `PATCH /api/notifications/{notification_id}/read`, `/api/notifications/read-all`; `POST`, `DELETE /api/notifications/device-token` |
| Payments | `POST /api/payments/create`, `/api/payments/verify`, `/api/payments/refund`, `/api/payments/webhook`; `GET /api/payments/history`, `/api/payments/{payment_id}` |
| Admin | `GET /api/admin/drivers`, `/api/admin/passengers`, `/api/admin/rides`, `/api/admin/earnings`, `/api/admin/withdrawals`; `PATCH /api/admin/drivers/{driver_id}/verify`, `/api/admin/withdrawals/{withdrawal_id}` |

### Realtime WebSocket events

This backend uses authenticated **WebSockets**, not Socket.IO. Connect using `ws://<host>:8000` in development (or `wss://` behind HTTPS). Send `{"type":"authenticate","token":"<access_token>"}` as the first JSON message.

| Connection | Direction | Event / purpose |
| --- | --- | --- |
| `/api/ws/driver-offers` | Backend → driver | `ride:request:new` with `ride_id`; fetch the ride from `/api/rides/available` before accepting. Only approved online drivers without an active ride can connect. |
| `/api/ws/rides/{ride_id}` | Backend → participant | `authenticated`, then authorized ride updates. Only the passenger and assigned driver can join an active ride. |
| Ride WebSocket | Passenger → backend | `ride:location:subscribe` requests the other participant's latest location; `passenger:location:update` shares opt-in passenger coordinates; `passenger:location:stop` clears them. |
| Driver → backend | Driver app | `PATCH /api/drivers/me/location` updates driver GPS; the backend relays updates to the assigned passenger. The WebSocket also accepts `driver:location:update` with `{"location":{"latitude":...,"longitude":...}}`. |
| Ride WebSocket | Backend → passenger and driver | `ride:location:updated` carries the other participant's location; `ride:accepted`, `ride:arrived`, `ride:started`, `ride:completed`, `ride:cancelled`, `ride:no_driver_found`, and `ride:status:updated` carry ride changes. |

`POST /api/rides/{ride_id}/reject` records a driver's decline; the passenger app should keep waiting while other drivers may still accept. REST responses and the ride WebSocket use the lowercase state values listed above.

The backend stores notification/device-token records, but outbound FCM delivery is not configured. Payment/refund routes, route calculation, and profile/photo/document storage explicitly return `503` until their providers are configured. The backend does not calculate a fare or provide driver ratings by default; optional driver photo/rating fields are returned only when present in the driver record. Do not treat client-submitted fares as payment verification.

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

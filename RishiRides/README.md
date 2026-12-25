# Welcome to your Expo app 👋

This is an [Expo](https://expo.dev) project created with [`create-expo-app`](https://www.npmjs.com/package/create-expo-app).

## Shared FastAPI and MongoDB backend

The passenger and driver apps use `rishirides-backend/`, which stores accounts and rides in the same MongoDB database. All application APIs use the `/api` prefix (for example, `/api/auth/register` and `/api/rides`). Start the backend from the repository root:

```bash
cd rishirides-backend
source venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

The Python backend reads its MongoDB connection from `MONGODB_URL` and database name from `DATABASE_NAME` in its local environment. Keep database credentials out of app variables. The passenger app defaults to `http://localhost:8000` on web and `http://10.0.2.2:8000` on an Android emulator. On a physical phone, set `EXPO_PUBLIC_API_URL` to the computer's LAN address, such as `http://192.168.0.122:8000`.

Passenger signup and login use the FastAPI OTP endpoints. Passwords are hashed, OTP challenges expire, and verified sessions issue short-lived HS256 JWT bearer access tokens plus rotating refresh tokens. Set a stable `JWT_SECRET` (at least 32 characters) for deployments; development may use a process-local generated secret. Development can use the configured OTP simulator; production must use a real delivery provider, TLS-enabled MongoDB, and HTTPS.

The backend exposes `/docs` for the live OpenAPI contract. Payments and refunds, route calculation, and profile/document uploads explicitly return `503` until their payment gateway, maps provider, or private encrypted file storage is configured; they do not simulate success. FCM device tokens are stored, but outbound push delivery and bank payouts are not configured. Driver earnings are based only on completed rides with a recorded `driver_earning`; withdrawal requests are queued for admin review.

## Ride request API

The passenger app submits a ride to `POST /rides` with its sign-in token:

```json
{
  "pickup": {
    "label": "Triveni Ghat",
    "coordinates": { "latitude": 30.0869, "longitude": 78.2676 }
  },
  "destination": "Ram Jhula",
  "passengerCount": 2
}
```

Pickup coordinates are optional. The FastAPI backend validates the request, saves it in the shared `rides` collection, and returns it with status `requested`. It also assigns the vehicle type based on passenger count. The passenger can list their rides with `GET /rides/mine` or cancel a ride that is still requested/accepted with `POST /rides/:rideId/cancel`.

The driver app can poll `/api/rides/available` or receive `ride:request:new` notifications over `/api/ws/driver-offers`, accept a ride with `POST /api/rides/:rideId/accept`, and advance it with `PATCH /api/rides/:rideId/status` using `driver_arriving`, `driver_arrived`, `in_progress`, and `completed`. Active ride participants can use `/api/ws/rides/:rideId` for authorized location updates and `ride:location:updated` events. These endpoints use the same MongoDB ride records and require a bearer token for an approved driver account. Only the assigned driver can change a ride's status.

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

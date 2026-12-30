import AsyncStorage from '@react-native-async-storage/async-storage';
import { API_BASE_URL } from './config';
import { refreshAuthToken } from './otp';
import { authenticatedRequest } from './authenticated-request';

export type RideRequest = {
  pickup: {
    label: string;
    coordinates?: {
      latitude: number;
      longitude: number;
    };
  };
  destination: string | {
    label: string;
    coordinates?: {
      latitude: number;
      longitude: number;
    };
  };
  passengerCount: number;
};

export type CreatedRide = {
  _id: string;
  status: 'searching';
  estimatedFare: number;
  distanceKm: number | null;
  durationMin: number | null;
  currency: 'INR';
};

export type PassengerRide = {
  id: string;
  pickup_location: string;
  pickup_coordinates?: RideCoordinates | null;
  destination: string;
  destination_coordinates?: RideCoordinates | null;
  ride_status: string;
  driver_id?: string | null;
  passenger_count: number;
  requested_at: string;
  passenger_name?: string | null;
  vehicle_type?: string | null;
  fare_estimate?: number | null;
  estimated_fare?: number | null;
  estimatedFare?: number | null;
  final_fare?: number | null;
  finalFare?: number | null;
  distance_km?: number | null;
  distanceKm?: number | null;
  duration_min?: number | null;
  durationMin?: number | null;
  currency?: 'INR';
  payment_status?: string;
  paymentStatus?: string;
  pickup_distance_km?: number | null;
  pickup_eta_minutes?: number | null;
  payment_method?: string;
};

export type RideCoordinates = {
  latitude: number;
  longitude: number;
};

export type AssignedDriver = {
  id: string;
  name: string;
  phone: string | null;
  vehicle_type: string | null;
  vehicle_number: string | null;
  profile_photo_url?: string | null;
  rating?: number | null;
  ride_status: string;
};

async function postRide(token: string, ride: RideRequest): Promise<Response> {
  return fetch(`${API_BASE_URL}/api/rides/request`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(ride),
  });
}

export async function requestRide(token: string, ride: RideRequest): Promise<CreatedRide> {
  if (!API_BASE_URL) {
    throw new Error('Ride booking is unavailable because the API URL is not configured.');
  }

  let response = await postRide(token, ride).catch(() => {
    throw new Error('Could not connect to the ride service. Your request was not sent.');
  });
  if (response.status === 401) {
    const refreshToken = await AsyncStorage.getItem('refreshToken');
    if (refreshToken) {
      const refreshed = await refreshAuthToken(refreshToken);
      await AsyncStorage.multiSet([
        ['authToken', refreshed.access_token],
        ['refreshToken', refreshed.refresh_token],
      ]);
      response = await postRide(refreshed.access_token, ride).catch(() => {
        throw new Error('Could not connect to the ride service. Your request was not sent.');
      });
    }
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null) as {
      error?: { message?: string };
      detail?: string;
    } | null;
    throw new Error(body?.error?.message || body?.detail || 'The ride request could not be completed.');
  }

  const body = await response.json() as {
    ride?: Partial<CreatedRide> & {
      id?: string;
      ride_id?: string;
      ride_status?: string;
      estimated_fare?: number;
      fare_estimate?: number;
      distance_km?: number | null;
      duration_min?: number | null;
    };
    id?: string;
    _id?: string;
    ride_id?: string;
    status?: string;
    ride_status?: string;
  };
  const rideId = body.ride?.ride_id || body.ride?.id || body.ride?._id || body.ride_id || body.id || body._id;
  const rideStatus = body.ride?.ride_status || body.ride?.status || body.ride_status || body.status;
  const estimatedFare = body.ride?.estimatedFare ?? body.ride?.estimated_fare ?? body.ride?.fare_estimate;
  if (!rideId || typeof estimatedFare !== 'number'
    || (rideStatus && !['searching', 'requested'].includes(rideStatus))) {
    throw new Error('The ride service returned an invalid response.');
  }
  return {
    _id: rideId,
    status: 'searching',
    estimatedFare,
    distanceKm: body.ride?.distanceKm ?? body.ride?.distance_km ?? null,
    durationMin: body.ride?.durationMin ?? body.ride?.duration_min ?? null,
    currency: 'INR',
  };
}

async function passengerRideRequest<T>(
  token: string,
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await authenticatedRequest(token, path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string; error?: { message?: string } } | null;
    throw new Error(body?.detail || body?.error?.message || 'The ride request could not be completed.');
  }
  return response.status === 204 ? (null as T) : response.json() as Promise<T>;
}

export function getMyRides(token: string): Promise<PassengerRide[]> {
  return passengerRideRequest<{ rides: PassengerRide[] }>(token, '/api/rides/mine')
    .then((response) => response.rides);
}

export function cancelRide(token: string, rideId: string): Promise<PassengerRide> {
  return passengerRideRequest<{ ride: PassengerRide }>(
    token,
    `/api/rides/${encodeURIComponent(rideId)}/cancel`,
    { method: 'POST' },
  ).then((response) => response.ride);
}

export function getAssignedDriver(token: string, rideId: string): Promise<AssignedDriver> {
  return passengerRideRequest(
    token,
    `/api/rides/${encodeURIComponent(rideId)}/driver`,
  );
}

export function getRideLocation(token: string, rideId: string): Promise<{
  ride_id: string;
  driver_location: { latitude: number; longitude: number } | null;
  passenger_location: { latitude: number; longitude: number } | null;
  updated_at: string | null;
}> {
  return passengerRideRequest(token, `/api/rides/${encodeURIComponent(rideId)}/location`);
}

export function getRide(token: string, rideId: string): Promise<PassengerRide> {
  return passengerRideRequest<{ ride: PassengerRide }>(token, `/api/rides/${encodeURIComponent(rideId)}`)
    .then((response) => response.ride);
}

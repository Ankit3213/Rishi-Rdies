import AsyncStorage from '@react-native-async-storage/async-storage';
import { API_BASE_URL } from './config';
import { refreshAuthToken } from './otp';

export type RideRequest = {
  pickup: {
    label: string;
    coordinates?: {
      latitude: number;
      longitude: number;
    };
  };
  destination: string;
  passengerCount: number;
};

export type CreatedRide = {
  _id: string;
  status: 'requested';
};

async function postRide(token: string, ride: RideRequest): Promise<Response> {
  return fetch(`${API_BASE_URL}/api/rides`, {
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

  const body = await response.json() as { ride?: Partial<CreatedRide> & { id?: string } };
  const rideId = body.ride?._id || body.ride?.id;
  if (!rideId || (body.ride?.status !== 'requested' && body.ride?.status !== undefined)) {
    throw new Error('The ride service returned an invalid response.');
  }
  return { _id: rideId, status: 'requested' };
}

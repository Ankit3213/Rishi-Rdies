import { API_BASE_URL } from './config';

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

export async function requestRide(token: string, ride: RideRequest): Promise<CreatedRide> {
  if (!API_BASE_URL) {
    throw new Error('Ride booking is unavailable because the API URL is not configured.');
  }

  const response = await fetch(`${API_BASE_URL}/rides`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(ride),
  }).catch(() => {
    throw new Error('Could not connect to the ride service. Your request was not sent.');
  });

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

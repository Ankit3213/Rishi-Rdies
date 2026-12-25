import { API_BASE_URL } from './config';
import type { PassengerRide, RideCoordinates } from './rides';

export type DriverProfile = {
  id: string;
  full_name: string;
  phone: string;
  vehicle_type: string;
  vehicle_number: string;
  profile_status: 'pending' | 'approved' | 'rejected' | string;
  availability_status: 'online' | 'offline' | string;
  is_verified: boolean;
};

export type RideStatus =
  | 'accepted'
  | 'driver_arriving'
  | 'driver_arrived'
  | 'in_progress'
  | 'completed'
  | 'cancelled';

async function driverRequest<T>(
  token: string,
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      Authorization: `Bearer ${token}`,
      ...options.headers,
    },
  }).catch(() => {
    throw new Error('Could not connect to the driver service.');
  });

  if (!response.ok) {
    const body = await response.json().catch(() => null) as {
      detail?: string;
      error?: { message?: string };
    } | null;
    throw new Error(body?.detail || body?.error?.message || 'The driver request could not be completed.');
  }

  if (response.status === 204) return null as T;
  return response.json() as Promise<T>;
}

export function getDriverProfile(token: string): Promise<DriverProfile> {
  return driverRequest(token, '/api/drivers/me');
}

export function setDriverAvailability(
  token: string,
  availabilityStatus: 'online' | 'offline',
): Promise<DriverProfile> {
  return driverRequest(token, '/api/drivers/me/availability', {
    method: 'PATCH',
    body: JSON.stringify({ availability_status: availabilityStatus }),
  });
}

export function updateDriverLocation(
  token: string,
  location: RideCoordinates,
): Promise<null> {
  return driverRequest(token, '/api/drivers/me/location', {
    method: 'PATCH',
    body: JSON.stringify(location),
  });
}

export function getAvailableRides(token: string): Promise<PassengerRide[]> {
  return driverRequest(token, '/api/rides/available');
}

export function getActiveDriverRides(token: string): Promise<PassengerRide[]> {
  return driverRequest(token, '/api/drivers/me/rides');
}

export function acceptRide(token: string, rideId: string): Promise<PassengerRide> {
  return driverRequest(token, `/api/rides/${encodeURIComponent(rideId)}/accept`, {
    method: 'POST',
  });
}

export function rejectRide(token: string, rideId: string): Promise<{ rejected: boolean }> {
  return driverRequest(token, `/api/rides/${encodeURIComponent(rideId)}/reject`, {
    method: 'POST',
  });
}

export function updateRideStatus(
  token: string,
  rideId: string,
  rideStatus: Exclude<RideStatus, 'accepted'>,
): Promise<PassengerRide> {
  return driverRequest(token, `/api/rides/${encodeURIComponent(rideId)}/status`, {
    method: 'PATCH',
    body: JSON.stringify({ ride_status: rideStatus }),
  });
}

export type DriverEarnings = {
  total_earnings: number;
  today_earnings: number;
  weekly_earnings: number;
  monthly_earnings: number;
  completed_rides: number;
  currency: string;
};

export function getDriverEarnings(token: string): Promise<DriverEarnings> {
  return driverRequest(token, '/api/drivers/me/earnings');
}

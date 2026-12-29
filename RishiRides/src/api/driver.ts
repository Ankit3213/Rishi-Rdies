import { authenticatedRequest } from './authenticated-request';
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
  | 'in_progress'
  | 'completed'
  | 'cancelled';

async function driverRequest<T>(
  token: string,
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await authenticatedRequest(token, path, options);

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
  return driverRequest(token, '/api/drivers/location', {
    method: 'POST',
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
  if (rideStatus === 'in_progress' || rideStatus === 'completed') {
    return driverRequest(
      token,
      `/api/rides/${encodeURIComponent(rideId)}/${rideStatus === 'in_progress' ? 'start' : 'complete'}`,
      { method: 'POST' },
    );
  }
  return driverRequest(token, `/api/rides/${encodeURIComponent(rideId)}/status`, {
    method: 'PATCH',
    body: JSON.stringify({ ride_status: rideStatus }),
  });
}

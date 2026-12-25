import { API_BASE_URL, authenticationServiceError } from './config';

export type UserRole = 'passenger' | 'driver';

export type LoginResponse = {
  sessionId: string;
  mobile: string;
  maskedEmail?: string;
  deliveryMethod: 'email' | 'sms';
  role: UserRole;
  maskedMobile: string;
  developmentOtp?: string;
};

type LoginRequest = {
  email: string;
  mobile: string;
  password: string;
  role: UserRole;
};

export type DriverLoginResponse = {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
};

export async function loginDriver(request: {
  phone: string;
  password: string;
}): Promise<DriverLoginResponse> {
  if (!API_BASE_URL) {
    throw new Error('Driver sign-in is unavailable because the authentication service is not configured.');
  }

  const response = await fetch(`${API_BASE_URL}/api/auth/driver/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  }).catch(() => {
    throw authenticationServiceError();
  });

  if (!response.ok) {
    const body = await response.json().catch(() => null) as {
      detail?: string;
      message?: string;
    } | null;
    throw new Error(body?.detail || body?.message || 'Unable to sign in with those driver details.');
  }

  const result = await response.json() as Partial<DriverLoginResponse>;
  if (!result.access_token || !result.refresh_token || result.token_type !== 'bearer') {
    throw new Error('The driver sign-in service returned an invalid response.');
  }
  return {
    access_token: result.access_token,
    refresh_token: result.refresh_token,
    token_type: 'bearer',
  };
}

export async function loginUser(
  request: LoginRequest
): Promise<LoginResponse> {
  if (!API_BASE_URL) {
    throw new Error('Sign-in is unavailable because the authentication service is not configured.');
  }

  const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  }).catch(() => {
    throw authenticationServiceError();
  });

  if (!response.ok) {
    const body = await response.json().catch(() => null) as {
      error?: { message?: string };
      message?: string;
      detail?: string;
    } | null;
    throw new Error(body?.error?.message || body?.message || body?.detail || 'Unable to login with the supplied details.');
  }

  return response.json() as Promise<LoginResponse>;
}
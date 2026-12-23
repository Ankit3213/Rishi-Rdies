import { API_BASE_URL, authenticationServiceError } from './config';

export type OtpResponse = {
  verified: boolean;
  token?: string;
};

export type ResendOtpResponse = {
  sessionId: string;
  developmentOtp?: string;
};

type OtpRequest = {
  sessionId: string;
  mobile: string;
  otp: string;
};

async function errorMessage(response: Response, fallback: string): Promise<string> {
  const body = await response.json().catch(() => null) as {
    error?: { message?: string };
    message?: string;
    detail?: string;
  } | null;
  return body?.error?.message || body?.message || body?.detail || fallback;
}

export async function verifyOtp(
  request: OtpRequest
): Promise<OtpResponse> {
  if (!API_BASE_URL) {
    throw new Error('Verification is unavailable because the authentication service is not configured.');
  }

  const response = await fetch(`${API_BASE_URL}/auth/verify-otp`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  }).catch(() => {
    throw authenticationServiceError();
  });

  if (!response.ok) {
    throw new Error(await errorMessage(response, 'The OTP is incorrect or has expired.'));
  }

  return response.json() as Promise<OtpResponse>;
}

export async function resendOtp(
  sessionId: string,
  mobile: string
): Promise<ResendOtpResponse> {
  if (!API_BASE_URL) {
    throw new Error('OTP delivery is unavailable because the authentication service is not configured.');
  }

  const response = await fetch(`${API_BASE_URL}/auth/resend-otp`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sessionId, mobile }),
  }).catch(() => {
    throw authenticationServiceError();
  });

  if (!response.ok) {
    throw new Error(await errorMessage(response, 'Unable to resend the OTP.'));
  }
  return response.json() as Promise<ResendOtpResponse>;
}
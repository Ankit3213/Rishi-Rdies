import { Platform } from 'react-native';

const configuredApiUrl = process.env.EXPO_PUBLIC_API_URL;

export const API_BASE_URL = (
  (configuredApiUrl || (
    Platform.OS === 'android'
      ? 'http://10.0.2.2:8000'
      : 'http://localhost:8000'
  ))
    .replace(/\/+$/, '')
    .replace(/\/api$/, '')
);

export function authenticationServiceError(): Error {
  return new Error(
    `Could not connect to the authentication server at ${API_BASE_URL || 'EXPO_PUBLIC_API_URL'}. Start the auth server and MongoDB, then try again.`,
  );
}

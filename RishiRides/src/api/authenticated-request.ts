import AsyncStorage from '@react-native-async-storage/async-storage';
import { API_BASE_URL } from './config';
import { refreshAuthToken } from './otp';

export async function authenticatedRequest(
  token: string,
  path: string,
  options: RequestInit = {},
): Promise<Response> {
  const url = `${API_BASE_URL}${path}`;
  const headers = {
    ...(options.body ? { 'Content-Type': 'application/json' } : {}),
    Authorization: `Bearer ${token}`,
    ...options.headers,
  };
  let response: Response;
  try {
    response = await fetch(url, { ...options, headers });
  } catch {
    throw new Error('Could not connect to the API service.');
  }
  if (response.status !== 401) return response;

  const refreshToken = await AsyncStorage.getItem('refreshToken');
  if (!refreshToken) return response;

  const refreshed = await refreshAuthToken(refreshToken);
  await AsyncStorage.multiSet([
    ['authToken', refreshed.access_token],
    ['refreshToken', refreshed.refresh_token],
  ]);
  try {
    return await fetch(url, {
      ...options,
      headers: {
        ...headers,
        Authorization: `Bearer ${refreshed.access_token}`,
      },
    });
  } catch {
    throw new Error('Could not connect to the API service.');
  }
}

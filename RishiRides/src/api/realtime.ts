import { API_BASE_URL } from './config';

export type RealtimeEvent = {
  type: string;
  [key: string]: unknown;
};

export function connectAuthenticatedWebSocket(
  path: string,
  token: string,
  onEvent: (event: RealtimeEvent, socket: WebSocket) => void,
  onError: (error: Error) => void,
): WebSocket {
  const socketUrl = `${API_BASE_URL.replace(/^http/, 'ws')}${path}`;
  const socket = new WebSocket(socketUrl);

  socket.onopen = () => {
    socket.send(JSON.stringify({ type: 'authenticate', token }));
  };
  socket.onmessage = (message) => {
    try {
      const event: unknown = JSON.parse(String(message.data));
      if (!event || typeof event !== 'object' || !('type' in event) || typeof event.type !== 'string') {
        onError(new Error('The realtime service sent an invalid event.'));
        return;
      }
      onEvent(event as RealtimeEvent, socket);
    } catch (error) {
      onError(error instanceof Error ? error : new Error('Could not read a realtime event.'));
    }
  };
  socket.onerror = () => onError(new Error('Could not connect to realtime ride updates.'));
  return socket;
}

export function connectDriverOffers(
  token: string,
  onEvent: (event: RealtimeEvent, socket: WebSocket) => void,
  onError: (error: Error) => void,
): WebSocket {
  return connectAuthenticatedWebSocket('/api/ws/driver-offers', token, onEvent, onError);
}

export function connectRideUpdates(
  token: string,
  rideId: string,
  onEvent: (event: RealtimeEvent, socket: WebSocket) => void,
  onError: (error: Error) => void,
): WebSocket {
  return connectAuthenticatedWebSocket(
    `/api/ws/rides/${encodeURIComponent(rideId)}`,
    token,
    onEvent,
    onError,
  );
}

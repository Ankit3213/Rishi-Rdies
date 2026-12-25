from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect


class RideConnections:
    def __init__(self):
        self._connections: dict[WebSocket, str] = {}

    async def connect(self, websocket: WebSocket, ride_id: str) -> None:
        self._connections[websocket] = ride_id

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.pop(websocket, None)

    async def broadcast(self, ride_id: str, message: dict) -> None:
        for websocket, connected_ride_id in tuple(self._connections.items()):
            if connected_ride_id != ride_id:
                continue
            try:
                await websocket.send_json(message)
            except (WebSocketDisconnect, RuntimeError):
                self.disconnect(websocket)


ride_connections = RideConnections()

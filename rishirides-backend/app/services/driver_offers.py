from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect


class DriverOfferConnections:
    def __init__(self):
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def offer_ride(self, ride_id: str) -> None:
        message = {"type": "ride_available", "ride_id": ride_id}
        for websocket in tuple(self._connections):
            try:
                await websocket.send_json(message)
            except (WebSocketDisconnect, RuntimeError):
                self.disconnect(websocket)


driver_offer_connections = DriverOfferConnections()

from fastapi import Request, WebSocket

from app.services.hardware_manager import HardwareManager


def get_manager(request: Request) -> HardwareManager:
    return request.app.state.hardware


def get_manager_ws(websocket: WebSocket) -> HardwareManager:
    return websocket.app.state.hardware

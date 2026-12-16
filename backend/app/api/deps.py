from fastapi import Request, WebSocket

from app.ker.service import KERService
from app.leaders.manager import LeaderManager
from app.services.hardware_manager import HardwareManager


def get_manager(request: Request) -> HardwareManager:
    return request.app.state.hardware


def get_manager_ws(websocket: WebSocket) -> HardwareManager:
    return websocket.app.state.hardware


def get_ker(request: Request) -> KERService:
    return request.app.state.hardware.ker


def get_ker_ws(websocket: WebSocket) -> KERService:
    return websocket.app.state.hardware.ker


def get_hardware(request: Request) -> HardwareManager:
    return request.app.state.hardware


def get_hardware_ws(websocket: WebSocket) -> HardwareManager:
    return websocket.app.state.hardware


def get_leaders(request: Request) -> LeaderManager:
    return request.app.state.leaders


def get_leaders_ws(websocket: WebSocket) -> LeaderManager:
    return websocket.app.state.leaders

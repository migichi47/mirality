from fastapi import Request, WebSocket

from app.cameras.service import CameraService
from app.ker.service import KERService
from app.leaders.manager import LeaderManager
from app.recording.service import RecordingService
from app.services.device_readiness import DeviceReadinessService
from app.services.hardware_manager import HardwareManager


def get_manager(request: Request) -> HardwareManager:
    return request.app.state.hardware


def get_manager_ws(websocket: WebSocket) -> HardwareManager:
    return websocket.app.state.hardware


def get_ker(request: Request) -> KERService:
    return request.app.state.hardware.ker


def get_ker_ws(websocket: WebSocket) -> KERService:
    return websocket.app.state.hardware.ker


def get_leaders(request: Request) -> LeaderManager:
    return request.app.state.leaders


def get_cameras(request: Request) -> CameraService:
    return request.app.state.hardware.cameras


def get_cameras_ws(websocket: WebSocket) -> CameraService:
    return websocket.app.state.hardware.cameras


def get_devices(request: Request) -> DeviceReadinessService:
    return request.app.state.devices


def get_devices_ws(websocket: WebSocket) -> DeviceReadinessService:
    return websocket.app.state.devices


def get_recording(request: Request) -> RecordingService:
    return request.app.state.recording

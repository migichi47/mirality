"""Leader-device API: pairing offers, phone redemption, leader listing, WS.

Dashboard endpoints create pairing offers and manage paired phones. The only
unauthenticated endpoint is ``POST /api/leaders/phone/pair`` — it IS the
authentication bootstrap, protected by short-lived single-use codes and rate
limits. All control traffic goes through ``WS /ws/phone-leader``, which
requires a session token in its first message.
"""

import json

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket

from app.api.deps import get_hardware_ws, get_leaders, get_leaders_ws
from app.leaders.base import LeaderKind
from app.leaders.manager import LeaderManager, RoutingError
from app.leaders.network import local_addresses
from app.leaders.phone.pairing import PairingError
from app.leaders.phone.service import PhoneLeaderProvider
from app.leaders.phone.schemas import PROTOCOL_VERSION
from app.schemas.leader import (
    AddressCandidate,
    LeaderListResponse,
    NetworkAddressesResponse,
    PairRequest,
    PairResponse,
    PairingOfferResponse,
)
from app.services.hardware_manager import HardwareManager

router = APIRouter(prefix="/api/leaders", tags=["leaders"])
ws_router = APIRouter()

PHONE_WS_PATH = "/ws/phone-leader"


def _phone(manager: LeaderManager) -> PhoneLeaderProvider:
    provider = manager.provider(LeaderKind.PHONE)
    assert isinstance(provider, PhoneLeaderProvider)
    return provider


def _remote(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post(
    "/phone/offers",
    response_model=PairingOfferResponse,
    summary="Create a short-lived pairing code (dashboard)",
)
async def create_offer(
    request: Request,
    leaders: LeaderManager = Depends(get_leaders),
) -> PairingOfferResponse:
    offer = _phone(leaders).pairing.create_offer()
    candidates = local_addresses()
    base_url = str(request.base_url).rstrip("/")
    payload = json.dumps(
        {
            "v": PROTOCOL_VERSION,
            "code": offer.code,
            "api": base_url,
            "instance": "mirality-core",
        }
    )
    return PairingOfferResponse(
        offer_id=offer.id,
        code=offer.code,
        expires_at=offer.expires_at.isoformat(),
        expires_in_s=leaders.settings.pairing_code_ttl_s,
        pairing_payload=payload,
        address_candidates=[AddressCandidate(**vars(c)) for c in candidates],
    )


@router.post("/phone/pair", response_model=PairResponse, summary="Redeem a pairing code (phone)")
async def pair_phone(
    body: PairRequest,
    request: Request,
    leaders: LeaderManager = Depends(get_leaders),
) -> PairResponse:
    try:
        leader, token = _phone(leaders).pairing.redeem(
            body.code, label=body.device_name, remote=_remote(request)
        )
    except PairingError as exc:
        status = 429 if exc.code == "rate_limited" else 403 if exc.code == "invalid_code" else 410
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return PairResponse(
        leader_id=leader.id,
        token=token,
        expires_at=leader.expires_at.isoformat(),
        protocol_version=PROTOCOL_VERSION,
        ws_path=PHONE_WS_PATH,
    )


@router.get("", response_model=LeaderListResponse, summary="List known leader devices")
async def list_leaders(leaders: LeaderManager = Depends(get_leaders)) -> LeaderListResponse:
    return LeaderListResponse(leaders=leaders.list_leaders())


@router.delete("/phone/{leader_id}", summary="Unpair a phone (revoke + disconnect)")
async def revoke_phone(leader_id: str, leaders: LeaderManager = Depends(get_leaders)) -> dict:
    revoked = await leaders.revoke(LeaderKind.PHONE, leader_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="unknown or already-revoked leader")
    return {"ok": True}


@router.post("/phone/{leader_id}/disconnect", summary="Drop a phone's live connection")
async def disconnect_phone(leader_id: str, leaders: LeaderManager = Depends(get_leaders)) -> dict:
    dropped = await leaders.disconnect(LeaderKind.PHONE, leader_id)
    if not dropped:
        raise HTTPException(status_code=404, detail="leader is not connected")
    return {"ok": True}


@router.get(
    "/network/addresses",
    response_model=NetworkAddressesResponse,
    summary="Candidate LAN addresses a phone could reach this host on",
)
async def network_addresses(leaders: LeaderManager = Depends(get_leaders)) -> NetworkAddressesResponse:
    return NetworkAddressesResponse(
        candidates=[AddressCandidate(**vars(c)) for c in local_addresses()],
        host=leaders.settings.host,
        port=leaders.settings.port,
    )


@ws_router.websocket(PHONE_WS_PATH)
async def phone_socket(
    websocket: WebSocket,
    leaders: LeaderManager = Depends(get_leaders_ws),
    hardware: HardwareManager = Depends(get_hardware_ws),
) -> None:
    origin = websocket.headers.get("origin")
    if origin is not None and origin.rstrip("/") not in leaders.settings.cors_origins:
        await websocket.close(code=1008, reason="origin not allowed")
        return
    await _phone(leaders).handle_socket(websocket, leaders, hardware)

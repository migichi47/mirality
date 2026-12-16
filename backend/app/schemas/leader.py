"""Leader-device management schemas (dashboard and phone pairing API)."""

from pydantic import BaseModel, Field

from app.leaders.base import LeaderInfo


class AddressCandidate(BaseModel):
    address: str
    interface: str | None = None
    source: str
    note: str | None = None


class PairingOfferResponse(BaseModel):
    """What the dashboard shows: the code, its expiry, and candidate base URLs.

    ``pairing_payload`` is the JSON string encoded in the QR code — it carries
    the code and the API base URL the phone should reach. It contains no
    reusable secret: the code is single-use and short-lived.
    """

    offer_id: str
    code: str
    expires_at: str
    expires_in_s: float
    pairing_payload: str
    address_candidates: list[AddressCandidate]


class PairRequest(BaseModel):
    """Phone redeems a pairing code."""

    code: str = Field(min_length=4, max_length=32)
    device_name: str | None = Field(default=None, max_length=80)


class PairResponse(BaseModel):
    leader_id: str
    token: str
    expires_at: str
    protocol_version: int
    ws_path: str


class LeaderListResponse(BaseModel):
    leaders: list[LeaderInfo]


class NetworkAddressesResponse(BaseModel):
    candidates: list[AddressCandidate]
    host: str
    port: int

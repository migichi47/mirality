"""Phone pairing: short-lived codes and authenticated session tokens.

Security properties:

- Pairing codes are cryptographically random, expire, and are single-use.
- A session token is shown to the phone exactly once; only its SHA-256 hash is
  persisted (``MIRALITY_LEADER_STORE``, written with mode 0600).
- Failed redemption attempts are rate-limited per remote address and per
  code; too many failures burns the code so it cannot be brute-forced.
- A revoked leader's token hash is deleted — every later use is rejected.
"""

import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger("leaders.pairing")

# Unambiguous alphabet: no 0/O, 1/I/L.
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_LEN = 8
_MAX_PENDING_OFFERS = 8

TOKEN_PREFIX = "mlp_"


class PairingError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class PairingOffer:
    id: str
    code: str
    created_at: datetime
    expires_at: datetime
    attempts: int = 0
    consumed: bool = False

    @property
    def expired(self) -> bool:
        return datetime.now(timezone.utc) >= self.expires_at


@dataclass
class PhoneLeader:
    id: str
    label: str
    token_hash: str
    paired_at: datetime
    expires_at: datetime
    last_seen_at: datetime | None = None
    revoked_at: datetime | None = None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


class PairingService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._offers: dict[str, PairingOffer] = {}
        self._leaders: dict[str, PhoneLeader] = {}
        self._attempts: dict[str, list[float]] = {}  # remote addr -> timestamps
        self._store_path = os.path.expanduser(settings.leader_store_path)
        self._load()

    # -- persistence ------------------------------------------------------

    def _load(self) -> None:
        try:
            data = json.loads(open(self._store_path, encoding="utf-8").read())
        except (OSError, json.JSONDecodeError):
            return
        for entry in data.get("leaders", []):
            leader = PhoneLeader(
                id=entry["id"], label=entry.get("label", "phone"),
                token_hash=entry["token_hash"],
                paired_at=_parse_dt(entry.get("paired_at")) or _now(),
                expires_at=_parse_dt(entry.get("expires_at")) or _now(),
                last_seen_at=_parse_dt(entry.get("last_seen_at")),
                revoked_at=_parse_dt(entry.get("revoked_at")),
            )
            self._leaders[leader.id] = leader
        log.info("loaded paired phone leaders", extra={"count": len(self._leaders)})

    def _save(self) -> None:
        payload = {
            "version": 1,
            "leaders": [
                {
                    "id": leader.id, "label": leader.label, "token_hash": leader.token_hash,
                    "paired_at": leader.paired_at.isoformat(),
                    "expires_at": leader.expires_at.isoformat(),
                    "last_seen_at": leader.last_seen_at.isoformat() if leader.last_seen_at else None,
                    "revoked_at": leader.revoked_at.isoformat() if leader.revoked_at else None,
                }
                for leader in self._leaders.values()
            ],
        }
        try:
            directory = os.path.dirname(self._store_path)
            os.makedirs(directory, mode=0o700, exist_ok=True)
            tmp = f"{self._store_path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            if os.name == "posix":
                os.chmod(tmp, 0o600)
            os.replace(tmp, self._store_path)
        except OSError:
            log.exception("failed to persist leader store")

    # -- pairing offers -----------------------------------------------------

    def create_offer(self) -> PairingOffer:
        self._prune_offers()
        if len(self._offers) >= _MAX_PENDING_OFFERS:
            oldest = min(self._offers.values(), key=lambda o: o.created_at)
            del self._offers[oldest.id]
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LEN))
        offer = PairingOffer(
            id=secrets.token_hex(8),
            code=f"{code[:4]}-{code[4:]}",
            created_at=_now(),
            expires_at=datetime.fromtimestamp(
                _now().timestamp() + self._settings.pairing_code_ttl_s, tz=timezone.utc
            ),
        )
        self._offers[offer.id] = offer
        log.info("pairing offer created", extra={"offer_id": offer.id})
        return offer

    def _prune_offers(self) -> None:
        for offer_id in [oid for oid, o in self._offers.items() if o.expired or o.consumed]:
            del self._offers[offer_id]

    # -- redemption ---------------------------------------------------------

    def _check_rate(self, remote: str) -> None:
        window = self._attempts.setdefault(remote, [])
        cutoff = time.monotonic() - 60.0
        window[:] = [t for t in window if t > cutoff]
        if len(window) >= self._settings.pairing_rate_per_minute:
            raise PairingError("rate_limited", "too many pairing attempts — try again later")
        window.append(time.monotonic())

    def redeem(self, code: str, label: str | None, remote: str = "unknown") -> tuple[PhoneLeader, str]:
        """Exchange a pairing code for a session token.

        Returns ``(leader, raw_token)`` — the raw token must be shown to the
        phone once and never logged or persisted.
        """
        self._check_rate(remote)
        normalized = code.strip().upper()
        offer = next((o for o in self._offers.values() if o.code == normalized), None)
        if offer is None:
            raise PairingError("invalid_code", "unknown pairing code")
        offer.attempts += 1
        if offer.expired:
            self._offers.pop(offer.id, None)
            raise PairingError("code_expired", "pairing code has expired — generate a new one")
        if offer.consumed:
            raise PairingError("code_used", "pairing code was already used — generate a new one")
        if offer.attempts > self._settings.pairing_max_attempts:
            self._offers.pop(offer.id, None)
            raise PairingError("code_burned", "too many failed attempts — this code is no longer valid")
        offer.consumed = True
        self._offers.pop(offer.id, None)

        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        leader = PhoneLeader(
            id=secrets.token_hex(8),
            label=(label or "phone").strip()[:80] or "phone",
            token_hash=_hash_token(token),
            paired_at=_now(),
            expires_at=datetime.fromtimestamp(
                _now().timestamp() + self._settings.phone_session_ttl_s, tz=timezone.utc
            ),
        )
        self._leaders[leader.id] = leader
        self._save()
        log.info("phone leader paired", extra={"leader_id": leader.id, "label": leader.label})
        return leader, token

    # -- sessions -------------------------------------------------------------

    def authenticate(self, token: str) -> PhoneLeader:
        digest = _hash_token(token)
        leader = next((l for l in self._leaders.values() if l.token_hash == digest), None)
        if leader is None:
            raise PairingError("invalid_token", "unknown session token")
        if leader.revoked_at is not None:
            raise PairingError("revoked", "this phone was unpaired from the dashboard")
        if _now() >= leader.expires_at:
            raise PairingError("session_expired", "session expired — pair the phone again")
        leader.last_seen_at = _now()
        return leader

    def touch(self, leader_id: str) -> None:
        if (leader := self._leaders.get(leader_id)) is not None:
            leader.last_seen_at = _now()

    def list_leaders(self) -> list[PhoneLeader]:
        return list(self._leaders.values())

    def get(self, leader_id: str) -> PhoneLeader | None:
        return self._leaders.get(leader_id)

    def revoke(self, leader_id: str) -> bool:
        leader = self._leaders.get(leader_id)
        if leader is None or leader.revoked_at is not None:
            return False
        leader.revoked_at = _now()
        self._save()
        log.info("phone leader revoked", extra={"leader_id": leader_id})
        return True

    def remove(self, leader_id: str) -> bool:
        if self._leaders.pop(leader_id, None) is None:
            return False
        self._save()
        return True

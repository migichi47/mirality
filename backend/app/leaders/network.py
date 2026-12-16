"""Local-network address discovery for the pairing flow.

The backend must never *guess* a reachable address: the dashboard shows the
candidate addresses this host reports and lets the user pick. In WSL2 NAT mode
the WSL interface address is NOT reachable from the LAN — the Windows host
address (which appears here as the default gateway) is the one a phone can
reach once ``netsh interface portproxy`` or WSL mirrored networking is set up.
"""

import json
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from app.core.logging import get_logger

log = get_logger("leaders.network")


@dataclass(frozen=True)
class AddressCandidate:
    address: str
    interface: str | None = None
    source: str = "local"          # local | gateway | hostname
    note: str | None = None


def _is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _ip_addr() -> list[AddressCandidate]:
    """IPv4 addresses of non-loopback interfaces via ``ip -j addr`` (Linux)."""
    try:
        proc = subprocess.run(
            ["ip", "-j", "-4", "addr", "show", "scope", "global"],
            capture_output=True, text=True, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    out: list[AddressCandidate] = []
    try:
        interfaces = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []
    for iface in interfaces:
        for info in iface.get("addr_info", []):
            address = info.get("local")
            if address:
                out.append(AddressCandidate(
                    address=address, interface=iface.get("ifname"), source="local",
                ))
    return out


def _default_gateways() -> list[str]:
    """IPv4 default gateways from /proc/net/route (Linux)."""
    gateways: list[str] = []
    try:
        lines = Path("/proc/net/route").read_text().splitlines()[1:]
    except OSError:
        return []
    for line in lines:
        fields = line.split()
        if len(fields) >= 3 and fields[1] == "00000000":
            raw = int(fields[2], 16)
            gateways.append(".".join(str((raw >> (8 * i)) & 0xFF) for i in range(4)))
    return gateways


def _outbound_address() -> str | None:
    """Primary outbound IPv4 via a UDP connect (no traffic is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
    except OSError:
        return None


def local_addresses() -> list[AddressCandidate]:
    """All IPv4 candidates a phone could try, best first, deduplicated."""
    wsl = _is_wsl()
    wsl_note = (
        "WSL2 internal address — not directly reachable from other devices on the LAN"
        if wsl else None
    )
    candidates = [
        AddressCandidate(c.address, c.interface, c.source, c.note or wsl_note)
        for c in _ip_addr()
    ]
    known = {c.address for c in candidates}

    if (outbound := _outbound_address()) and outbound not in known:
        candidates.append(AddressCandidate(
            address=outbound, source="local",
            note=wsl_note or "primary outbound interface",
        ))
        known.add(outbound)

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if address not in known and not address.startswith("127."):
                candidates.append(AddressCandidate(address=address, source="hostname"))
                known.add(address)
    except OSError:
        pass

    if wsl:
        for gateway in _default_gateways():
            if gateway not in known:
                candidates.append(AddressCandidate(
                    address=gateway, source="gateway",
                    note="Windows host (WSL2 NAT): reachable from the LAN once a "
                         "portproxy or mirrored networking forwards this port — see docs",
                ))
                known.add(gateway)
    return candidates

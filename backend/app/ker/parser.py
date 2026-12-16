"""Parsers for ``openarm-ker-cli`` output.

Formats verified against upstream ``openarm_ker/src/openarm_ker/cli.py``
(repo ``enactic/openarm_ker``, main branch):

``ping`` (stdout)::

    OpenArm KER   USB 303a:4002

      Firmware   v1.0.0
      Hardware   KER-v1.0.0
      Updated    2026-05-25

      Stream packet   73 bytes  (2 header + 70 payload + 1 checksum)

      Field           Type      Count
      --------------------------------
      angles          FLOAT        16

A JSON object ``{"fw": ..., "hw": ..., "updated": ...}`` (shown in the PyPI
README) is also accepted. On failure the CLI writes
``Error: no response from the device.`` to stderr and exits 1.

``stream`` (stdout, only when NOT on a terminal)::

    249.8Hz recv=480 lost=0 badsum=0 angles=['0.10', '-1.23', 'nan', ...]

Angles are Python-repr'd strings formatted ``%.2f`` (degrees); ``'nan'``
means the channel has no live reading. On connect failure the CLI writes
``Error: cannot connect: ...`` to stderr and exits 1.
"""

import json
import math
import re
from dataclasses import dataclass, field

PING_USB_RE = re.compile(r"\bUSB\s+([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\b")
PING_FIELD_RE = re.compile(r"^\s*(Firmware|Hardware|Updated)\s+(\S.*)$", re.MULTILINE)
PING_PACKET_RE = re.compile(r"Stream packet\s+(\d+)\s+bytes")
PING_SCHEMA_RE = re.compile(r"^\s*(\S+)\s+(UINT32|UINT16|UINT8|INT32|INT16|FLOAT|BOOL|\?)\s+(\d+)\s*$", re.MULTILINE)

# The piped stream line. Angles are a Python list repr of '%.2f' strings.
STREAM_LINE_RE = re.compile(
    r"^(?P<rate>\d+(?:\.\d+)?)Hz\s+recv=(?P<recv>\d+)\s+lost=(?P<lost>\d+)\s+"
    r"badsum=(?P<badsum>\d+)\s+angles=\[(?P<angles>[^\]]*)\]"
)

# Encoder channel layout (docs/openarm-reference.md): 7 joints + J8 trigger
# per arm; right arm channels are IDs 1-8, left arm IDs 9-16.
EXPECTED_CHANNELS = 16
ARM_JOINT_NAMES = ("J1", "J2", "J3", "J4", "J5", "J6", "J7", "GRIP")


@dataclass(frozen=True)
class KerPingData:
    usb_id: str | None
    firmware: str | None
    hardware: str | None
    updated: str | None
    packet_size_bytes: int | None
    fields: tuple[dict[str, object], ...] = ()


@dataclass(frozen=True)
class KerChannel:
    """One encoder channel. ``angle_deg`` is None when the reading is NaN."""

    id: int            # encoder ID: right arm 1-8, left arm 9-16
    arm: str           # "right" | "left"
    joint: str         # J1..J7, GRIP, or CH<n> for unexpected channel counts
    angle_deg: float | None


@dataclass(frozen=True)
class KerFrameData:
    rate_hz: float
    received: int
    lost: int
    checksum_errors: int
    angles: tuple[float | None, ...]
    channels: tuple[KerChannel, ...] = field(default_factory=tuple)


def parse_ping_output(stdout: str) -> KerPingData | None:
    """Parse ``openarm-ker-cli ping`` stdout. None when nothing is recognisable."""
    text = stdout.strip()
    if not text:
        return None

    # JSON variant from the PyPI README: {"fw": ..., "hw": ..., "updated": ...}
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict) and any(k in data for k in ("fw", "hw", "updated")):
            return KerPingData(
                usb_id=None,
                firmware=data.get("fw"),
                hardware=data.get("hw"),
                updated=data.get("updated"),
                packet_size_bytes=None,
            )

    fields: dict[str, str] = {}
    for match in PING_FIELD_RE.finditer(stdout):
        key = match.group(1).lower()
        if key not in fields:
            fields[key] = match.group(2).strip()
    usb = PING_USB_RE.search(stdout)
    packet = PING_PACKET_RE.search(stdout)
    if usb is None and not fields:
        return None
    schema = tuple(
        {"key": m.group(1), "type": m.group(2), "count": int(m.group(3))}
        for m in PING_SCHEMA_RE.finditer(stdout)
    )
    return KerPingData(
        usb_id=f"{usb.group(1).lower()}:{usb.group(2).lower()}" if usb else None,
        firmware=fields.get("firmware"),
        hardware=fields.get("hardware"),
        updated=fields.get("updated"),
        packet_size_bytes=int(packet.group(1)) if packet else None,
        fields=schema,
    )


def _parse_angle(raw: str) -> float | None:
    raw = raw.strip().strip("'\"")
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return None if math.isnan(value) else value


def _channel(index: int, angle: float | None, count: int) -> KerChannel:
    encoder_id = index + 1
    if count == EXPECTED_CHANNELS:
        arm = "right" if encoder_id <= 8 else "left"
        joint = ARM_JOINT_NAMES[encoder_id - (1 if arm == "right" else 9)]
        return KerChannel(id=encoder_id, arm=arm, joint=joint, angle_deg=angle)
    return KerChannel(
        id=encoder_id,
        arm="right" if encoder_id <= (count + 1) // 2 else "left",
        joint=f"CH{encoder_id}",
        angle_deg=angle,
    )


def parse_stream_line(line: str) -> KerFrameData | None:
    """Parse one piped ``stream`` line. None for any other output."""
    match = STREAM_LINE_RE.match(line.strip())
    if match is None:
        return None
    angles = tuple(
        _parse_angle(raw)
        for raw in match.group("angles").split(",")
        if raw.strip()
    )
    channels = tuple(_channel(i, angle, len(angles)) for i, angle in enumerate(angles))
    return KerFrameData(
        rate_hz=float(match.group("rate")),
        received=int(match.group("recv")),
        lost=int(match.group("lost")),
        checksum_errors=int(match.group("badsum")),
        angles=angles,
        channels=channels,
    )

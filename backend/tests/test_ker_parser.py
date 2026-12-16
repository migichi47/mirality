"""Parsers for openarm-ker-cli output.

Formats mirror upstream openarm_ker cli.py: the text ping block, the
documented JSON variant, and the piped `stream` stats line whose angles are
quoted '%.2f' strings that may be 'nan'.
"""

from app.ker.parser import parse_ping_output, parse_stream_line

PING_TEXT = """OpenArm KER   USB 303a:4002

  Firmware   v1.0.0
  Hardware   KER-v1.0.0
  Updated    2026-05-25

  Stream packet   73 bytes  (2 header + 70 payload + 1 checksum)

  Field           Type      Count
  --------------------------------
  angles          FLOAT        16
  errors          BOOL         16
"""


def stream_line(rate="249.8", recv=480, angles=None) -> str:
    if angles is None:
        angles = [f"{i * 0.5:.2f}" for i in range(16)]
    return f"{rate}Hz recv={recv} lost=0 badsum=0 angles={angles!r}"


def test_ping_text_output():
    parsed = parse_ping_output(PING_TEXT)
    assert parsed is not None
    assert parsed.usb_id == "303a:4002"
    assert parsed.firmware == "v1.0.0"
    assert parsed.hardware == "KER-v1.0.0"
    assert parsed.updated == "2026-05-25"
    assert parsed.packet_size_bytes == 73
    assert {"key": "angles", "type": "FLOAT", "count": 16} in parsed.fields


def test_ping_json_output():
    parsed = parse_ping_output('{"fw": "v1.0.0", "hw": "KER-v1.0.0", "updated": "2026-05-25"}')
    assert parsed is not None
    assert parsed.firmware == "v1.0.0"
    assert parsed.hardware == "KER-v1.0.0"
    assert parsed.usb_id is None


def test_ping_unrecognised_output():
    assert parse_ping_output("") is None
    assert parse_ping_output("some unrelated text\n") is None
    assert parse_ping_output("{not json") is None


def test_stream_line_parsed():
    frame = parse_stream_line(stream_line())
    assert frame is not None
    assert frame.rate_hz == 249.8
    assert frame.received == 480
    assert frame.lost == 0
    assert frame.checksum_errors == 0
    assert len(frame.channels) == 16
    assert frame.channels[0].id == 1
    assert frame.channels[0].arm == "right"
    assert frame.channels[0].joint == "J1"
    assert frame.channels[0].angle_deg == 0.0
    assert frame.channels[7].id == 8 and frame.channels[7].joint == "GRIP"
    assert frame.channels[8].id == 9 and frame.channels[8].arm == "left"
    assert frame.channels[15].id == 16 and frame.channels[15].joint == "GRIP"


def test_stream_nan_becomes_none():
    angles = ["0.10"] * 15 + ["nan"]
    frame = parse_stream_line(stream_line(angles=angles))
    assert frame is not None
    assert frame.channels[15].angle_deg is None
    assert frame.channels[0].angle_deg == 0.10


def test_stream_unquoted_and_empty_angles():
    frame = parse_stream_line("0.0Hz recv=1 lost=0 badsum=0 angles=[0.5, -1.25]")
    assert frame is not None
    assert frame.angles == (0.5, -1.25)
    assert frame.channels[0].joint == "CH1"  # unexpected channel count: generic names
    empty = parse_stream_line("0.0Hz recv=0 lost=0 badsum=0 angles=[]")
    assert empty is not None and empty.channels == ()


def test_stream_rejects_non_frame_lines():
    assert parse_stream_line("Stream ended: the session was closed.") is None
    assert parse_stream_line("received 480 frames in 3.0 s (avg 160.0 Hz) lost 0") is None
    assert parse_stream_line("Error: cannot connect: device busy") is None
    assert parse_stream_line("") is None

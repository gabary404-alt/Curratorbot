"""Check controller telemetry over USB before enabling movement."""
from __future__ import annotations

import argparse
import json
import re
import time
from collections.abc import Iterator

from .models import SensorTelemetry

MAX_FRAME_BYTES = 512


class Frames:
    """Decode bounded newline-delimited records across serial read boundaries."""

    def __init__(self):
        self.pending = bytearray()
        self.discarding = False

    def feed(self, chunk: bytes) -> Iterator[bytes]:
        for byte in chunk:
            if byte == 10:
                if self.pending and not self.discarding:
                    yield bytes(self.pending)
                self.pending.clear()
                self.discarding = False
            elif not self.discarding:
                if len(self.pending) == MAX_FRAME_BYTES:
                    self.pending.clear()
                    self.discarding = True
                else:
                    self.pending.append(byte)


def decode_frame(frame: bytes) -> SensorTelemetry | None:
    try:
        payload = json.loads(frame)
        if not isinstance(payload, dict):
            return None
        # Require explicit flags on the wire even though the HTTP model has defaults.
        flags = ("bumper_pressed", "emergency_stop")
        if not all(type(payload.get(name)) is bool for name in flags):
            return None
        return SensorTelemetry.model_validate(payload, strict=True)
    except ValueError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("port", nargs="?", help="Serial port such as COM3 or /dev/ttyUSB0")
    target.add_argument("--choose", action="store_true", help="Choose a Windows COM port")
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()
    try:
        import serial
    except ImportError:
        parser.exit(2, "Install currator-bot[serial] to check the USB connection.\n")

    port_name = args.port
    if args.choose:
        from serial.tools import list_ports

        try:
            ports = sorted(
                (port for port in list_ports.comports()
                 if re.fullmatch(r"COM[0-9]+", port.device, re.I)),
                key=lambda port: int(port.device[3:]),
            )
        except OSError as exc:
            parser.exit(2, f"Could not list COM ports: {exc}\n")
        if not ports:
            parser.exit(1, "No COM ports found. Connect the USB controller and try again.\n")
        for index, port in enumerate(ports, start=1):
            print(f"{index}. {port.device} ({port.description})")
        try:
            choice = input("Choose the controller port number, or press Enter to cancel: ").strip()
        except (EOFError, KeyboardInterrupt):
            choice = ""
        if not choice:
            parser.exit(1, "USB check cancelled.\n")
        options = {str(index): port.device for index, port in enumerate(ports, start=1)}
        if choice not in options:
            parser.exit(2, "Choose a number from the COM port list.\n")
        port_name = options[choice]

    frames = Frames()
    count = 0
    try:
        with serial.Serial(port_name, args.baud, timeout=0.2) as port:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and count < 3:
                for frame in frames.feed(port.read(256)):
                    telemetry = decode_frame(frame)
                    if telemetry is not None:
                        print(telemetry.model_dump_json(), flush=True)
                        count += 1
                        if count == 3:
                            break
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Could not read controller port: {exc}\n")
    if count < 3:
        parser.exit(1, f"Received {count}/3 valid telemetry frames. Check the port and firmware.\n")
    print("PASS: received three valid telemetry frames over USB.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

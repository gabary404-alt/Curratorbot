import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from currator.usb_check import MAX_FRAME_BYTES, Frames, decode_frame, main

VALID = (
    b'{"front_cm":80,"left_cm":90,"right_cm":100,'
    b'"bumper_pressed":false,"emergency_stop":true}'
)


def test_serial_frames_reassemble_and_recover_after_overflow():
    frames = Frames()
    assert list(frames.feed(VALID[:20])) == []
    assert list(frames.feed(VALID[20:] + b"\r\n")) == [VALID + b"\r"]
    overlong = b"x" * MAX_FRAME_BYTES + VALID
    assert list(frames.feed(overlong + b"\n" + VALID + b"\n")) == [VALID]


@pytest.mark.parametrize("frame", [
    b"boot message", b"[]", b'{"cmd":"stop","status":"ok"}',
    VALID.replace(b',"emergency_stop":true', b''),
    VALID.replace(b'80', b'NaN'),
    VALID.replace(b'false', b'"false"'),
])
def test_rejects_invalid_telemetry(frame):
    assert decode_frame(frame) is None


def test_decodes_explicit_hardware_stop():
    telemetry = decode_frame(VALID)
    assert telemetry is not None
    assert telemetry.emergency_stop is True
    assert telemetry.front_cm == 80


@pytest.fixture
def usb_ports(monkeypatch):
    ports = [
        SimpleNamespace(device="COM10", description="Controller"),
        SimpleNamespace(device="/dev/ttyUSB0", description="Non-Windows port"),
        SimpleNamespace(device="COM2", description="Other port"),
    ]
    opened = []

    def open_serial(name, baud, *, timeout):
        opened.append((name, baud, timeout))
        return nullcontext(SimpleNamespace(read=lambda size: (VALID + b"\n") * 3))

    list_ports = SimpleNamespace(comports=lambda: ports)
    monkeypatch.setitem(sys.modules, "serial", SimpleNamespace(Serial=open_serial))
    monkeypatch.setitem(sys.modules, "serial.tools", SimpleNamespace(list_ports=list_ports))
    return ports, opened


def test_choose_opens_only_selected_com_port(monkeypatch, usb_ports, capsys):
    _, opened = usb_ports
    monkeypatch.setattr(sys, "argv", ["usb_check", "--choose"])
    monkeypatch.setattr("builtins.input", lambda prompt: "2")

    assert main() == 0
    assert opened == [("COM10", 115200, 0.2)]
    assert "/dev/ttyUSB0" not in capsys.readouterr().out


@pytest.mark.parametrize(("selection", "status"), [("", 1), ("3", 2), ("COM10", 2)])
def test_choose_skips_invalid_or_empty_input(monkeypatch, usb_ports, selection, status):
    _, opened = usb_ports
    monkeypatch.setattr(sys, "argv", ["usb_check", "--choose"])
    monkeypatch.setattr("builtins.input", lambda prompt: selection)

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == status
    assert opened == []


def test_choose_does_not_open_port_or_prompt_when_list_is_empty(monkeypatch, usb_ports):
    ports, opened = usb_ports
    ports.clear()
    monkeypatch.setattr(sys, "argv", ["usb_check", "--choose"])
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("No port to select"))

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    assert opened == []


def test_explicit_port_and_baud_still_work(monkeypatch, usb_ports):
    _, opened = usb_ports
    monkeypatch.setattr(sys, "argv", ["usb_check", "/dev/ttyUSB0", "--baud", "9600"])
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("Port already specified"))

    assert main() == 0
    assert opened == [("/dev/ttyUSB0", 9600, 0.2)]

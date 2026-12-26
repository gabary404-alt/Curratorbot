import asyncio
import json
import threading

import pytest

from currator.config import Settings
from currator.models import RobotCommand, SensorTelemetry
from currator.robot import RobotBridge


class FakeController:
    def __init__(self, bridge):
        self.bridge = bridge
        self.loop = asyncio.get_running_loop()
        self.writes = []
        self.acknowledge = True

    def write(self, wire):
        command = json.loads(wire)
        self.writes.append(command)
        if self.acknowledge:
            acknowledgement = {
                "type": "ack", "id": command["id"], "cmd": command["cmd"], "accepted": True,
            }
            self.loop.call_soon_threadsafe(
                self.bridge._receive_frame, json.dumps(acknowledgement).encode(),
            )
        return len(wire)


@pytest.mark.asyncio
async def test_serial_motion_requires_fresh_telemetry_and_matching_acknowledgement():
    bridge = RobotBridge(Settings(enable_motion=True, robot_transport="serial"))
    controller = FakeController(bridge)
    bridge.port = controller
    drive = RobotCommand(action="drive")
    with pytest.raises(PermissionError, match="telemetry"):
        await bridge.send(drive)
    assert not controller.writes

    telemetry = SensorTelemetry(front_cm=120, left_cm=100, right_cm=100)
    bridge._receive_frame(telemetry.model_dump_json().encode())
    assert (await bridge.send(drive))["cmd"] == "drive"

    controller.acknowledge = False
    with pytest.raises(TimeoutError):
        await bridge.send(drive)
    with pytest.raises(PermissionError, match="confirmation"):
        await bridge.send(drive)

    controller.acknowledge = True
    assert (await bridge.send(RobotCommand(action="stop")))["cmd"] == "stop"
    assert not bridge.motion_uncertain


@pytest.mark.asyncio
async def test_usb_loss_requires_acknowledged_stop_on_reconnect(monkeypatch):
    import sys
    from types import SimpleNamespace

    disconnected = asyncio.Event()
    class LostPort:
        def read(self, size):
            raise OSError("USB unplugged")
        def close(self):
            disconnected.set()

    monkeypatch.setitem(sys.modules, "serial", SimpleNamespace(Serial=lambda *a, **kw: LostPort()))
    bridge = RobotBridge(Settings(enable_motion=True, robot_transport="serial"))
    receiver = asyncio.create_task(bridge.receive_serial())
    try:
        await asyncio.wait_for(disconnected.wait(), 1)
    finally:
        receiver.cancel()
        await asyncio.gather(receiver, return_exceptions=True)
    assert bridge.port is None and bridge.motion_uncertain
    bridge.port = FakeController(bridge)
    bridge.update_telemetry(SensorTelemetry(front_cm=100, left_cm=100, right_cm=100))
    with pytest.raises(PermissionError, match="confirmation"):
        await bridge.send(RobotCommand(action="drive"))
    await bridge.send(RobotCommand(action="stop"))
    assert (await bridge.send(RobotCommand(action="drive")))["cmd"] == "drive"


def connected_bridge():
    bridge = RobotBridge(Settings(enable_motion=True, robot_transport="serial"))
    bridge.port = FakeController(bridge)
    bridge.update_telemetry(SensorTelemetry(front_cm=100, left_cm=100, right_cm=100))
    return bridge


@pytest.mark.asyncio
async def test_stop_recovers_from_unterminated_drive_without_actuating_it():
    bridge = connected_bridge()
    port = bridge.port
    acknowledge = port.write
    pending = bytearray()
    drop_newline = True

    def write(wire):
        nonlocal drop_newline
        if drop_newline:
            assert json.loads(wire)["cmd"] == "drive"
            assert wire.endswith(b"\n")
            drop_newline = False
            pending.extend(wire[:-1])
            return len(wire) - 1

        pending.extend(wire)
        while b"\n" in pending:
            end = pending.index(b"\n") + 1
            frame = bytes(pending[:end])
            del pending[:end]
            try:
                command = json.loads(frame)
            except ValueError:
                continue
            if isinstance(command, dict):
                acknowledge(frame)
        return len(wire)

    port.write = write
    with pytest.raises(OSError, match="Incomplete serial write"):
        await bridge.send(RobotCommand(action="drive"))
    assert bridge.motion_uncertain
    assert not port.writes

    assert await bridge.send(RobotCommand(action="stop")) == {"cmd": "stop"}
    assert [command["cmd"] for command in port.writes] == ["stop"]
    assert not bridge.motion_uncertain


@pytest.mark.asyncio
async def test_cancelled_drive_finishes_writing_before_stop_even_on_repeat_cancel():
    bridge = connected_bridge()
    started, release = asyncio.Event(), threading.Event()
    port = bridge.port
    write = port.write

    def delay(wire):
        if json.loads(wire)["cmd"] == "drive":
            port.loop.call_soon_threadsafe(started.set)
            assert release.wait(2)
        return write(wire)

    port.write = delay
    drive = asyncio.create_task(bridge.send(RobotCommand(action="drive")))
    await asyncio.wait_for(started.wait(), 1)
    try:
        drive.cancel()
        stop = asyncio.create_task(bridge.send(RobotCommand(action="stop")))
        await asyncio.sleep(0)
        drive.cancel()
        await asyncio.sleep(0.02)
        assert not stop.done() and not port.writes
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await drive
    assert (await asyncio.wait_for(stop, 1))["cmd"] == "stop"
    assert [p["cmd"] for p in port.writes] == ["drive", "stop"]
    assert not bridge.pending and not bridge.motion_uncertain


@pytest.mark.asyncio
async def test_old_ack_cannot_release_new_connection():
    bridge = connected_bridge()
    port = bridge.port
    write = port.write

    def disconnect():
        bridge.motion_uncertain = True
        bridge.port = FakeController(bridge)

    def lose_after_ack(wire):
        size = write(wire)
        port.loop.call_soon_threadsafe(disconnect)
        return size

    port.write = lose_after_ack
    with pytest.raises(RuntimeError, match="disconnected"):
        await bridge.send(RobotCommand(action="stop"))
    assert bridge.motion_uncertain
    with pytest.raises(PermissionError):
        await bridge.send(RobotCommand(action="drive"))
    await bridge.send(RobotCommand(action="stop"))
    assert not bridge.motion_uncertain


@pytest.mark.asyncio
async def test_old_timeout_does_not_undo_later_confirmed_stop():
    bridge = connected_bridge()
    bridge.port.acknowledge = False
    drive = asyncio.create_task(bridge.send(RobotCommand(action="drive")))
    async with asyncio.timeout(1):
        while not bridge.port.writes:
            await asyncio.sleep(0.005)
    bridge.port.acknowledge = True
    await bridge.send(RobotCommand(action="stop"))
    with pytest.raises(TimeoutError):
        await drive
    assert not bridge.motion_uncertain

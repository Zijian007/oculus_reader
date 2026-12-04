"""Background Quest ADB discovery, HMI filtering, and reconnect tests for OculusSession."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from oculus_reader.session import LINK_SEARCHING, LINK_WAITING_POSE, OculusSession


class _FakeReader:
    def __init__(self, device, *, transforms=None, buttons=None, on_sample=None) -> None:
        self.device = device
        self.last_transforms = transforms if transforms is not None else {}
        self.last_buttons = buttons if buttons is not None else {}
        self._on_sample = on_sample
        self.running = False
        self.stopped = False

    def device_info(self):
        model = self.device.shell("getprop ro.product.model")
        return {"serial": self.device.serial, "model": model, "is_quest": "quest" in model.lower()}

    def run(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False
        self.stopped = True


def _device(serial: str, model: str):
    return SimpleNamespace(serial=serial, shell=lambda cmd: model if "model" in cmd else "")


def test_searching_and_rejects_non_quest_hmi_then_connects_quest():
    hmi = _FakeReader(_device("0123456789ABCDEF", "public"))
    quest = _FakeReader(_device("340YC10G9N02MK", "Quest 3S"))
    responses = iter([RuntimeError("Oculus device not found over USB"), hmi, quest])

    def factory(**kwargs):
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    session = OculusSession(reader_factory=factory, connect_retry_s=0.0)
    assert not session._ensure_reader()
    session._refresh_link_detail({})
    assert session.status()[0] == LINK_SEARCHING
    assert "未连上 Quest ADB" in session.status()[1]

    assert not session._ensure_reader()
    session._refresh_link_detail({})
    assert session.reader is None
    assert hmi.stopped
    assert "0123456789ABCDEF" in session.status()[1]

    assert session._ensure_reader()
    session._refresh_link_detail({})
    assert session.reader is quest
    assert session.status()[0] == LINK_WAITING_POSE
    assert "340YC10G9N02MK" in session.status()[1]
    assert "logcat 尚无手柄位姿" in session.status()[1]
    session.stop()


def test_background_session_reconnects_and_notifies_callbacks():
    events: list[str] = []
    samples: list[tuple] = []
    connected = (threading.Event(), threading.Event())
    readers: list[_FakeReader] = []
    quest_dev = _device("340YC10G9N02MK", "Quest 3S")

    def factory(**kwargs):
        reader = _FakeReader(quest_dev, transforms={"l": [[1]]}, buttons={"Y": False}, on_sample=kwargs["on_sample"])
        idx = len(readers)
        readers.append(reader)

        def run():
            reader.running = True
            kwargs["on_sample"](reader.last_transforms, reader.last_buttons, time.monotonic())
            connected[idx].set()

        reader.run = run
        return reader

    session = OculusSession(
        reader_factory=factory,
        on_sample=lambda t, b, ts: samples.append((t, b, ts)),
        on_connect=lambda reconnected: events.append(f"connect:{reconnected}"),
        on_disconnect=lambda: events.append("disconnect"),
        connect_retry_s=0.0,
        poll_interval_s=0.01,
    )
    try:
        session.start()
        assert connected[0].wait(2.0)
        readers[0].running = False
        assert connected[1].wait(2.0)
    finally:
        session.stop()
    assert all(r.stopped for r in readers)
    assert events == ["connect:False", "disconnect", "connect:True"]
    assert len(samples) == 2

    # Session can be cleanly restarted after stop().
    restarted = threading.Event()
    readers.clear()

    def restart_factory(**kwargs):
        reader = _FakeReader(quest_dev, on_sample=kwargs["on_sample"])
        readers.append(reader)
        restarted.set()
        return reader

    session._reader_factory = restart_factory
    try:
        session.start()
        assert restarted.wait(2.0)
    finally:
        session.stop()
    assert len(readers) == 1 and readers[0].stopped

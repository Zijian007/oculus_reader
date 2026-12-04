"""Background ADB discovery, Quest validation, and reconnect session for OculusReader."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from .reader import OculusReader

LINK_SEARCHING = "searching_quest"
LINK_WAITING_POSE = "waiting_pose"


def _hmi_only_adb_error(message: str) -> bool:
    return "only non-Quest" in message or "non-Quest attached" in message


class OculusSession:
    """Own an ``OculusReader`` with background Quest ADB discovery and reconnect."""

    def __init__(
        self,
        *,
        ip_address: str | None = None,
        port: int = 5555,
        print_FPS: bool = False,
        on_sample: Callable[[dict, dict, float], None] | None = None,
        on_connect: Callable[[bool], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
        thread_target: Callable[[Callable[[], None]], Callable[[], None]] = lambda target: target,
        reader_factory: Callable[..., Any] = OculusReader,
        connect_retry_s: float = 1.0,
        poll_interval_s: float = 0.1,
    ) -> None:
        self.ip_address = ip_address
        self.port = port
        self.print_FPS = print_FPS
        self._on_sample = on_sample
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._thread_target = thread_target
        self._reader_factory = reader_factory
        self._connect_retry_s = float(connect_retry_s)
        self._poll_interval_s = float(poll_interval_s)

        self.reader: Any = None
        self._device_info: dict[str, object] | None = None
        self._next_connect_ts = 0.0
        self._connect_logged = False
        self._last_connect_error: str | None = None
        self._has_connected = False
        self._link_state = LINK_SEARCHING
        self._link_detail = "等待 Quest ADB 设备（请插 USB、开开发者模式）"
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None

    @property
    def is_connected(self) -> bool:
        return self.reader is not None and self._device_info is not None

    @property
    def device_info(self) -> dict[str, object] | None:
        return self._device_info

    def status(self) -> tuple[str, str]:
        return self._link_state, self._link_detail

    def start(self) -> None:
        with self._lock:
            if self._worker is not None:
                return
            self._stop.clear()
            self._next_connect_ts = 0.0
            worker = threading.Thread(
                target=self._thread_target(self._run),
                name="oculus-connect",
                daemon=True,
            )
            worker.start()
            self._worker = worker

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            worker = self._worker
        if worker is not None:
            worker.join(timeout=2.0)
            if worker.is_alive():
                raise TimeoutError("Oculus reconnect worker is still running")
            with self._lock:
                if self._worker is worker:
                    self._worker = None
        self._release_reader()

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                if self.reader is not None and not self.reader.running:
                    self._release_reader(notify=True)
                if self._ensure_reader():
                    self._refresh_link_detail(getattr(self.reader, "last_transforms", {}))
                else:
                    self._refresh_link_detail({})
                self._stop.wait(self._poll_interval_s)
        finally:
            self._release_reader(notify=False)

    def _release_reader(self, *, notify: bool = False) -> None:
        reader = self.reader
        had_reader = reader is not None
        self.reader = None
        self._device_info = None
        if reader is not None:
            reader.stop()
        if notify and had_reader and self._on_disconnect is not None:
            self._on_disconnect()

    def _ensure_reader(self) -> bool:
        if self.reader is not None:
            return True
        now = time.monotonic()
        if now < self._next_connect_ts:
            return False
        self._next_connect_ts = now + self._connect_retry_s
        try:
            reader = self._reader_factory(
                ip_address=self.ip_address,
                port=self.port,
                print_FPS=self.print_FPS,
                quiet=True,
                run=False,
                on_sample=self._handle_sample,
                thread_target=self._thread_target,
            )
            info = reader.device_info()
            self._last_connect_error = None
            if not info.get("is_quest"):
                serial = info.get("serial", "?")
                model = info.get("model", "?")
                reader.stop()
                raise RuntimeError(f"Connected non-Quest ADB device serial={serial} model={model}")
            if self._stop.is_set():
                reader.stop()
                return False
            self.reader = reader
            self._device_info = info
            reader.run()
            reconnected = self._has_connected
            self._has_connected = True
            if self._on_connect is not None:
                self._on_connect(reconnected)
            return True
        except (RuntimeError, OSError) as exc:
            self._release_reader(notify=False)
            self._last_connect_error = str(exc)
            if not self._connect_logged:
                self._connect_logged = True
                print(f"[oculus] Quest not ready yet, retrying: {exc}", file=sys.stderr)
            return False

    def _handle_sample(self, transforms: dict, buttons: dict, received_at: float) -> None:
        if self._stop.is_set() or not self.is_connected:
            return
        if self._on_sample is not None:
            self._on_sample(transforms, buttons, received_at)

    def _searching_detail(self) -> str:
        error = self._last_connect_error
        if not error:
            return "等待 Quest ADB 设备（请插 USB、开开发者模式；`lsusb | grep 2833`）"
        if _hmi_only_adb_error(error):
            return f"等待 Quest 插入（当前 adb 里只有非 Quest 设备）；{error}"
        return f"未连上 Quest ADB: {error}"

    def _refresh_link_detail(self, controller_poses: object) -> None:
        if self.reader is None:
            self._link_state = LINK_SEARCHING
            self._link_detail = self._searching_detail()
            return
        info = self._device_info or {}
        serial = str(info.get("serial") or "?")
        model = str(info.get("model") or "?")
        self._link_state = LINK_WAITING_POSE
        keys = tuple(sorted(controller_poses)) if isinstance(controller_poses, dict) else ()
        if keys:
            self._link_detail = (
                f"已连 Quest serial={serial} model={model}，logcat 已有手柄键 {keys}，等待左右 4x4 齐全"
            )
            return
        self._link_detail = (
            f"已连 Quest serial={serial} model={model}，但 logcat 尚无手柄位姿 "
            f"（戴上头显、允许 USB 调试、确认 com.rail.oculus.teleop 在前台）"
        )

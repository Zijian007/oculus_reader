from __future__ import annotations

import os
import socket
import sys
import threading
import time
from collections.abc import Callable

import numpy as np
from ppadb.client import Client as AdbClient

from .buttons_parser import parse_buttons
from .FPS_counter import FPSCounter


def eprint(*args, **kwargs):
    red = "\033[1;31m"
    sys.stderr.write(red)
    print(*args, file=sys.stderr, **kwargs)
    reset = "\033[0;0m"
    sys.stderr.write(reset)


class OculusReader:
    def __init__(
        self,
        ip_address=None,
        port=5555,
        APK_name='com.rail.oculus.teleop',
        print_FPS=False,
        run=True,
        quiet=False,
        on_sample: Callable[[dict, dict, float], None] | None = None,
        thread_target: Callable[[Callable[[], None]], Callable[[], None]] = lambda target: target,
    ):
        self.running = False
        self.last_transforms = {}
        self.last_buttons = {}
        self._lock = threading.Lock()
        self._connection = None
        self.on_sample = on_sample
        self._thread_target = thread_target
        self.tag = 'wE9ryARX'

        self.ip_address = ip_address
        self.port = port
        self.APK_name = APK_name
        self.print_FPS = print_FPS
        self.quiet = quiet
        if self.print_FPS:
            self.fps_counter = FPSCounter()

        self.device = self.get_device()
        self.install(verbose=False)
        if run:
            self.run()

    def __del__(self):
        try:
            self.stop()
        except TimeoutError:
            pass

    def run(self):
        self.running = True
        self.device.shell('am start -n "com.rail.oculus.teleop/com.rail.oculus.teleop.MainActivity" -a android.intent.action.MAIN -c android.intent.category.LAUNCHER')
        self.thread = threading.Thread(
            target=self._thread_target(self._read_logcat),
            name="oculus-logcat-recv",
            daemon=True,
        )
        self.thread.start()

    def _read_logcat(self):
        try:
            self.device.shell("logcat -T 0", self.read_logcat_by_line)
        finally:
            self.running = False

    def stop(self):
        self.running = False
        connection = getattr(self, '_connection', None)
        if connection is not None:
            try:
                connection.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if hasattr(self, 'thread'):
            self.thread.join(timeout=1.0)
            if self.thread.is_alive():
                raise TimeoutError("Quest ADB logcat thread is still running")

    def _fail(self, *lines, error, cause=None):
        if not self.quiet:
            for line in lines:
                eprint(line)
        if cause is None:
            raise RuntimeError(error)
        raise RuntimeError(error) from cause

    @staticmethod
    def _is_usb_permission_error(exc: BaseException) -> bool:
        text = str(exc).lower()
        return "insufficient permissions" in text or "no permissions" in text or "udev" in text

    def get_network_device(self, client, retry=0):
        try:
            client.remote_connect(self.ip_address, self.port)
        except RuntimeError:
            os.system('adb devices')
            client.remote_connect(self.ip_address, self.port)
        device = client.device(self.ip_address + ':' + str(self.port))

        if device is None:
            if retry == 1:
                os.system('adb tcpip ' + str(self.port))
            if retry == 2:
                self._fail(
                    'Make sure that device is running and is available at the IP address specified as the OculusReader argument `ip_address`.',
                    f'Currently provided IP address: {self.ip_address}',
                    'Run `adb shell ip route` to verify the IP address.',
                    error='Oculus device not found over network ADB',
                )
            return self.get_network_device(client, retry=retry + 1)
        return device

    @staticmethod
    def _is_usb_serial(serial: str) -> bool:
        # Network ADB looks like "10.42.6.102:5555" (three dots); USB serials do not.
        return str(serial).count('.') < 3

    @staticmethod
    def _read_device_identity(device) -> tuple[str, str, str]:
        try:
            model = (device.shell('getprop ro.product.model') or '').strip()
            manufacturer = (device.shell('getprop ro.product.manufacturer') or '').strip()
            brand = (device.shell('getprop ro.product.brand') or '').strip()
        except Exception:
            return '', '', ''
        return model, manufacturer, brand

    @staticmethod
    def _identity_looks_like_quest(model: str, manufacturer: str, brand: str) -> bool:
        blob = f'{model} {manufacturer} {brand}'.lower()
        return any(token in blob for token in ('quest', 'oculus'))

    @staticmethod
    def describe_adb_device(device) -> dict[str, object]:
        """Return serial + Android identity for precheck / operator logs."""
        model, manufacturer, brand = OculusReader._read_device_identity(device)
        serial = str(getattr(device, 'serial', '') or '')
        return {
            'serial': serial,
            'model': model,
            'manufacturer': manufacturer,
            'brand': brand,
            'is_quest': OculusReader._identity_looks_like_quest(model, manufacturer, brand),
        }

    @classmethod
    def _device_looks_like_quest(cls, device) -> bool:
        """Prefer Meta/Oculus Quest when several USB ADB devices are attached."""
        model, manufacturer, brand = cls._read_device_identity(device)
        if not any((model, manufacturer, brand)):
            return False
        return cls._identity_looks_like_quest(model, manufacturer, brand)

    def get_usb_device(self, client):
        try:
            devices = client.devices()
        except RuntimeError:
            os.system('adb devices')
            devices = client.devices()

        usb_devices = [d for d in devices if self._is_usb_serial(d.serial)]
        if not usb_devices:
            self._fail(
                'Device not found. Make sure that device is running and is connected over USB',
                'Run `adb devices` to verify that the device is visible.',
                error='Oculus device not found over USB',
            )

        preferred_serial = (
            os.environ.get('OCULUS_ADB_SERIAL') or os.environ.get('ANDROID_SERIAL') or ''
        ).strip()
        if preferred_serial:
            for device in usb_devices:
                if device.serial == preferred_serial:
                    return device
            serials = ', '.join(d.serial for d in usb_devices)
            self._fail(
                f'Pinned serial {preferred_serial!r} is not among USB ADB devices: {serials}',
                'Unset OCULUS_ADB_SERIAL / ANDROID_SERIAL, or pass the Quest serial from `adb devices`.',
                error=f'Oculus ADB serial not found: {preferred_serial}',
            )

        if len(usb_devices) == 1:
            only = usb_devices[0]
            if not self._device_looks_like_quest(only):
                identity = self.describe_adb_device(only)
                serial = identity.get('serial', only.serial)
                model = identity.get('model', '?')
                self._fail(
                    f'Only non-Quest USB ADB device attached: serial={serial} model={model}',
                    'Plug in Quest (lsusb | grep 2833) or set OCULUS_ADB_SERIAL to the Quest serial.',
                    error='Oculus/Quest USB device not found (only non-Quest attached)',
                )
            return only

        quests = [d for d in usb_devices if self._device_looks_like_quest(d)]
        if len(quests) == 1:
            chosen = quests[0]
            if not self.quiet:
                others = ', '.join(d.serial for d in usb_devices if d.serial != chosen.serial)
                print(
                    f'[oculus] selected Quest serial={chosen.serial} '
                    f'(ignored other USB ADB: {others})'
                )
            return chosen
        if len(quests) > 1:
            serials = ', '.join(d.serial for d in quests)
            self._fail(
                f'Multiple Quest USB devices: {serials}',
                'Set OCULUS_ADB_SERIAL=<serial> (from `adb devices`) to pin one.',
                error='Multiple Quest USB devices',
            )

        serials = ', '.join(d.serial for d in usb_devices)
        self._fail(
            f'No Quest among USB ADB devices: {serials}',
            'Unplug other phones/modems, or set OCULUS_ADB_SERIAL to the Quest serial.',
            error='Oculus/Quest USB device not found among multiple ADB devices',
        )

    @classmethod
    def quest_usb_available(cls) -> bool:
        try:
            devices = AdbClient(host="127.0.0.1", port=5037).devices()
            return any(cls._device_looks_like_quest(device) for device in devices if cls._is_usb_serial(device.serial))
        except Exception:
            return False

    def device_info(self) -> dict[str, object]:
        return self.describe_adb_device(self.device)

    def get_device(self):
        client = AdbClient(host="127.0.0.1", port=5037)
        if self.ip_address is not None:
            return self.get_network_device(client)
        return self.get_usb_device(client)

    def install(self, APK_path=None, verbose=True, reinstall=False):
        try:
            installed = self.device.is_installed(self.APK_name)
            if not installed or reinstall:
                if APK_path is None:
                    APK_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'APK', 'teleop-debug.apk')
                success = self.device.install(APK_path, test=True, reinstall=reinstall)
                installed = self.device.is_installed(self.APK_name)
                if installed and success:
                    print('APK installed successfully.')
                elif not self.quiet:
                    eprint('APK install failed.')
            elif verbose:
                print('APK is already installed.')
        except RuntimeError as exc:
            if self._is_usb_permission_error(exc):
                self._fail(
                    'ADB 看得到 Quest，但 USB 节点没有写权限（udev）。',
                    'lsusb 应有 ID 2833:xxxx（Oculus / Quest）。节点常是 root:root 只读；在 plugdev 组也不够。',
                    '配置 USB udev 规则后，以普通用户运行 Reader。',
                    f'原始错误: {exc}',
                    error=f'Oculus ADB 无 USB 写权限（udev）: {exc}',
                    cause=exc,
                )
            self._fail(
                'Device is visible but could not be accessed.',
                'Run `adb devices` to verify that the device is visible and accessible.',
                'If you see "unauthorized", put on the Quest and allow USB debugging.',
                f'原始错误: {exc}',
                error=f'Oculus device is visible but could not be accessed: {exc}',
                cause=exc,
            )

    @staticmethod
    def process_data(string):
        try:
            transforms_string, buttons_string = string.split('&')
        except ValueError:
            return None, None
        split_transform_strings = transforms_string.split('|')
        transforms = {}
        for pair_string in split_transform_strings:
            transform = np.empty((4, 4))
            pair = pair_string.split(':')
            if len(pair) != 2:
                continue
            left_right_char = pair[0]
            transform_string = pair[1]
            values = transform_string.split(' ')
            c = 0
            r = 0
            count = 0
            for value in values:
                if not value:
                    continue
                transform[r][c] = float(value)
                c += 1
                if c >= 4:
                    c = 0
                    r += 1
                count += 1
            if count == 16:
                transforms[left_right_char] = transform
        buttons = parse_buttons(buttons_string)
        return transforms, buttons

    def extract_data(self, line):
        output = ''
        if self.tag in line:
            try:
                output += line.split(self.tag + ': ')[1]
            except ValueError:
                pass
        return output

    def get_transformations_and_buttons(self):
        with self._lock:
            return self.last_transforms, self.last_buttons

    def read_logcat_by_line(self, connection):
        self._connection = connection
        file_obj = None
        try:
            file_obj = connection.socket.makefile()
            while self.running:
                try:
                    line = file_obj.readline()
                except UnicodeDecodeError:
                    continue
                if not line:
                    break
                data = self.extract_data(line.strip())
                if data:
                    try:
                        transforms, buttons = OculusReader.process_data(data)
                    except (ValueError, IndexError):
                        continue
                    if transforms is None or buttons is None:
                        continue
                    received_at = time.monotonic()
                    with self._lock:
                        self.last_transforms, self.last_buttons = transforms, buttons
                    if self.on_sample is not None:
                        self.on_sample(transforms, buttons, received_at)
                    if self.print_FPS:
                        self.fps_counter.getAndPrintFPS()
        except OSError:
            # USB removal and stop() both interrupt the blocking read.
            pass
        finally:
            self.running = False
            self._connection = None
            if file_obj is not None:
                file_obj.close()
            connection.close()

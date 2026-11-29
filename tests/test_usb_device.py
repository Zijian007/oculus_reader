"""USB ADB device selection when multiple Android devices are attached."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from oculus_reader import OculusReader


class _FakeDevice:
    def __init__(self, serial: str, *, model: str = '', manufacturer: str = '', brand: str = ''):
        self.serial = serial
        self._props = {
            'ro.product.model': model,
            'ro.product.manufacturer': manufacturer,
            'ro.product.brand': brand,
        }

    def shell(self, cmd: str) -> str:
        prefix = 'getprop '
        if not cmd.startswith(prefix):
            return ''
        return self._props.get(cmd[len(prefix) :], '')


def _reader_for_selection() -> OculusReader:
    # Bypass __init__ ADB connect; only exercise selection helpers.
    reader = OculusReader.__new__(OculusReader)
    reader.quiet = True
    return reader


class TestOculusUsbDeviceSelection:
    def test_is_usb_serial(self) -> None:
        assert OculusReader._is_usb_serial('340YC10G9N02MK')
        assert OculusReader._is_usb_serial('0123456789ABCDEF')
        assert not OculusReader._is_usb_serial('10.42.6.102:5555')

    def test_device_looks_like_quest(self) -> None:
        quest = _FakeDevice('Q1', model='Quest 3S', manufacturer='Oculus', brand='oculus')
        other = _FakeDevice('P1', model='public', manufacturer='public', brand='public')
        assert OculusReader._device_looks_like_quest(quest)
        assert not OculusReader._device_looks_like_quest(other)

    def test_prefers_quest_when_multiple_usb(self) -> None:
        modem = _FakeDevice('0123456789ABCDEF', model='public', manufacturer='public')
        quest = _FakeDevice('340YC10G9N02MK', model='Quest 3S', manufacturer='Oculus', brand='oculus')
        client = SimpleNamespace(devices=lambda: [modem, quest])
        reader = _reader_for_selection()
        assert reader.get_usb_device(client).serial == '340YC10G9N02MK'

    def test_single_usb_quest_device(self) -> None:
        only = _FakeDevice('ONLY1', model='Quest 3S', manufacturer='Oculus', brand='oculus')
        client = SimpleNamespace(devices=lambda: [only])
        reader = _reader_for_selection()
        assert reader.get_usb_device(client).serial == 'ONLY1'

    def test_single_non_quest_usb_fails(self) -> None:
        only = _FakeDevice('ONLY1', model='public', manufacturer='public')
        client = SimpleNamespace(devices=lambda: [only])
        reader = _reader_for_selection()
        with pytest.raises(RuntimeError, match='only non-Quest'):
            reader.get_usb_device(client)

    def test_oculus_adb_serial_pins_device(self) -> None:
        modem = _FakeDevice('0123456789ABCDEF', model='public')
        quest = _FakeDevice('340YC10G9N02MK', model='Quest 3S', manufacturer='Oculus')
        client = SimpleNamespace(devices=lambda: [modem, quest])
        reader = _reader_for_selection()
        with patch.dict('os.environ', {'OCULUS_ADB_SERIAL': '340YC10G9N02MK'}, clear=False):
            assert reader.get_usb_device(client).serial == '340YC10G9N02MK'

    def test_no_quest_among_many_fails(self) -> None:
        a = _FakeDevice('A', model='phone')
        b = _FakeDevice('B', model='tablet')
        client = SimpleNamespace(devices=lambda: [a, b])
        reader = _reader_for_selection()
        with pytest.raises(RuntimeError, match='not found among multiple'):
            reader.get_usb_device(client)

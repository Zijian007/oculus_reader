"""ADB logcat callbacks and device identity with a hermetic connection."""

import threading
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from oculus_reader import OculusReader


def test_reader_eof_marks_disconnect_and_closes_connection():
    import io
    from unittest.mock import Mock

    reader = OculusReader.__new__(OculusReader)
    reader.running, reader.print_FPS = True, False
    reader._lock = threading.Lock()
    reader.tag = 'wE9ryARX'
    reader.on_sample = Mock()
    connection = Mock()
    connection.socket.makefile.return_value = io.StringIO('wE9ryARX: malformed\nwE9ryARX: payload\n')
    with patch.object(OculusReader, 'process_data', side_effect=[(None, None), ({'l': np.eye(4)}, {'Y': False})]):
        reader.read_logcat_by_line(connection)
    assert not reader.running
    reader.on_sample.assert_called_once()
    connection.close.assert_called_once()


def test_reader_stop_interrupts_a_blocked_read():
    from unittest.mock import Mock

    entered, release = threading.Event(), threading.Event()
    reader = OculusReader.__new__(OculusReader)
    reader.running = True
    reader._connection = None
    connection = Mock()

    def read():
        entered.set()
        assert release.wait(3)
        return ''

    connection.socket.makefile.return_value.readline.side_effect = read
    connection.socket.shutdown.side_effect = lambda how: release.set()
    reader.thread = threading.Thread(target=reader.read_logcat_by_line, args=(connection,))
    try:
        reader.thread.start()
        assert entered.wait(1)
        reader.stop()
        assert not reader.thread.is_alive()
        assert not reader.running
    finally:
        release.set()
        reader.thread.join(timeout=1)


class TestDescribeAdbDevice:
    def test_describe_quest(self) -> None:
        quest = SimpleNamespace(
            serial='340YC10G9N02MK',
            shell=lambda cmd: {
                'getprop ro.product.model': 'Quest 3S',
                'getprop ro.product.manufacturer': 'Oculus',
                'getprop ro.product.brand': 'oculus',
            }.get(cmd, ''),
        )
        info = OculusReader.describe_adb_device(quest)
        assert info['serial'] == '340YC10G9N02MK'
        assert info['is_quest'] is True

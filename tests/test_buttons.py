"""APK wire button and pose parsing."""

from oculus_reader import OculusReader
from oculus_reader.buttons_parser import parse_buttons

_IDENTITY = "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"

def test_parse_buttons_maps_lj_rj_to_unified_click_keys():
    idle = parse_buttons('R,rightJS 0.0 0.0,L,leftJS 0.0 0.0')
    assert idle['LJ'] is False and idle['RJ'] is False
    clicked = parse_buttons('R,RJ,rightJS 0.1 0.2,L,LJ,leftJS 0.0 0.0')
    assert clicked['LJ'] is True and clicked['RJ'] is True
    assert clicked['leftJS'] == (0.0, 0.0)
    assert clicked['rightJS'] == (0.1, 0.2)


def test_parse_buttons_missing_controller_is_not_clicked():
    left_only = parse_buttons('L,LJ,leftJS 0.0 0.0')
    assert left_only['LJ'] is True
    assert 'RJ' not in left_only


def test_process_data_keeps_click_through_logcat_payload():
    payload = f'l:{_IDENTITY}|r:{_IDENTITY}&L,LJ,leftJS 0.0 0.0,R,RJ,rightJS 0.0 0.0'
    transforms, buttons = OculusReader.process_data(payload)
    assert set(transforms) == {'l', 'r'}
    assert buttons['LJ'] is True
    assert buttons['RJ'] is True


"""
tests/test_touchpad_media.py - Unit tests for TouchpadMedia (no hardware required).
"""

from pathlib import Path
import sys

# Allow importing from project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import (
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PLAY_PAUSE,
    VK_MEDIA_PREV_TRACK,
    VK_VOLUME_MUTE,
)
from main import DEFAULT_CONFIG, GestureController, get_corner, load_config, validate_config
from touchpad import ContactEvent, normalize_coord


class FakeActions:
    def __init__(self):
        self.events = []

    def volume_up(self):
        self.events.append("VOL_UP")
        return True

    def volume_down(self):
        self.events.append("VOL_DOWN")
        return True

    def send_tap_action(self, vk):
        self.events.append(("TAP", vk))
        return True


class FakeBlocker:
    def __init__(self):
        self.blocking = False

    def block(self):
        self.blocking = True

    def unblock(self):
        self.blocking = False


def test_normalize_coord_bounds_and_clamping():
    assert normalize_coord(0, 0, 3234) == 0.0
    assert normalize_coord(3234, 0, 3234) == 1.0
    assert abs(normalize_coord(1617, 0, 3234) - 0.5) < 1e-6
    assert normalize_coord(-50, 0, 1000) == 0.0
    assert normalize_coord(1500, 0, 1000) == 1.0


def test_get_corner_detection():
    assert get_corner(0.05, 0.05, 0.12) == "top_left"
    assert get_corner(0.95, 0.05, 0.12) == "top_right"
    assert get_corner(0.05, 0.95, 0.12) == "bottom_left"
    assert get_corner(0.95, 0.95, 0.12) == "bottom_right"
    assert get_corner(0.50, 0.50, 0.12) is None
    assert get_corner(0.95, 0.50, 0.12) is None


def test_quick_corner_taps_trigger_once():
    actions = FakeActions()
    blocker = FakeBlocker()
    ctrl = GestureController(actions, blocker, DEFAULT_CONFIG)

    cases = [
        (0.03, 0.03, VK_MEDIA_PLAY_PAUSE),
        (0.95, 0.03, VK_VOLUME_MUTE),
        (0.03, 0.95, VK_MEDIA_PREV_TRACK),
        (0.95, 0.95, VK_MEDIA_NEXT_TRACK),
    ]
    t = 10.0
    for x, y, expected_vk in cases:
        ctrl.handle_contact(ContactEvent(0, x, y, True, t, 1))
        assert blocker.blocking is True
        ctrl.handle_contact(ContactEvent(0, x + 0.005, y + 0.005, False, t + 0.10, 0))
        assert blocker.blocking is False
        t += 1.0

    assert actions.events == [("TAP", vk) for _, _, vk in cases]


def test_slow_hold_or_drag_in_corner_does_not_trigger():
    actions = FakeActions()
    blocker = FakeBlocker()
    ctrl = GestureController(actions, blocker, DEFAULT_CONFIG)

    # Hold > 200ms
    ctrl.handle_contact(ContactEvent(0, 0.03, 0.03, True, 1.0, 1))
    ctrl.handle_contact(ContactEvent(0, 0.03, 0.03, False, 1.35, 0))
    assert actions.events == []
    assert blocker.blocking is False

    # Drag out of corner
    ctrl.handle_contact(ContactEvent(0, 0.03, 0.03, True, 2.0, 1))
    ctrl.handle_contact(ContactEvent(0, 0.25, 0.25, True, 2.05, 1))
    ctrl.handle_contact(ContactEvent(0, 0.25, 0.25, False, 2.08, 0))
    assert actions.events == []
    assert blocker.blocking is False


def test_right_edge_volume_slide_and_lift_release():
    actions = FakeActions()
    blocker = FakeBlocker()
    ctrl = GestureController(actions, blocker, DEFAULT_CONFIG)

    ctrl.handle_contact(ContactEvent(0, 0.95, 0.60, True, 1.0, 1))
    assert blocker.blocking is True
    ctrl.handle_contact(ContactEvent(0, 0.95, 0.53, True, 1.05, 1))  # -0.07 -> 2 steps up
    ctrl.handle_contact(ContactEvent(0, 0.95, 0.53, False, 1.10, 0))
    assert blocker.blocking is False
    assert actions.events == ["VOL_UP", "VOL_UP"]


def test_config_validation_and_corrupted_file_recovery(tmp_path):
    bad_cfg = {
        "right_edge_x": 5.0,       # out of range -> default 0.90
        "tap_timeout_ms": "fast",  # wrong type -> default 200
        "corner_size": 0.15,       # valid
    }
    validated = validate_config(bad_cfg)
    assert validated["right_edge_x"] == 0.90
    assert validated["tap_timeout_ms"] == 200
    assert validated["corner_size"] == 0.15

    corrupt_file = tmp_path / "config.json"
    corrupt_file.write_text("{not valid json", encoding="utf-8")
    recovered = load_config(corrupt_file)
    assert recovered["right_edge_x"] == 0.90
"""
actions.py - Windows SendInput media key simulator with rate limiting.
"""

import ctypes
from ctypes import wintypes
import logging
import time

logger = logging.getLogger("TouchpadMedia.actions")

user32 = ctypes.windll.user32

# Virtual-Key codes
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_F = 0x46

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("_pad", ctypes.c_byte * 32),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT


class ActionSender:
    """Sends media/keyboard actions via SendInput with rate limiting."""

    def __init__(
        self,
        max_vol_per_sec: float = 20.0,
        max_seek_per_sec: float = 12.0,
        tap_cooldown_ms: int = 300,
    ):
        self._min_vol_interval = 1.0 / max(1.0, max_vol_per_sec)
        self._min_seek_interval = 1.0 / max(1.0, max_seek_per_sec)
        self._tap_cooldown = tap_cooldown_ms / 1000.0
        self._last_vol_time = 0.0
        self._last_seek_time = 0.0
        self._last_tap_time = 0.0

    def _send_vk(self, vk: int) -> bool:
        try:
            down = INPUT(type=INPUT_KEYBOARD)
            down.u.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=None)

            up = INPUT(type=INPUT_KEYBOARD)
            up.u.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=None)

            arr = (INPUT * 2)(down, up)
            sent = user32.SendInput(2, arr, ctypes.sizeof(INPUT))
            if sent != 2:
                logger.warning("SendInput sent %d/2 events for VK 0x%02X", sent, vk)
                return False
            return True
        except Exception as exc:
            logger.error("Failed to send VK 0x%02X: %s", vk, exc)
            return False

    def volume_up(self) -> bool:
        now = time.monotonic()
        if now - self._last_vol_time < self._min_vol_interval:
            return False
        self._last_vol_time = now
        return self._send_vk(VK_VOLUME_UP)

    def volume_down(self) -> bool:
        now = time.monotonic()
        if now - self._last_vol_time < self._min_vol_interval:
            return False
        self._last_vol_time = now
        return self._send_vk(VK_VOLUME_DOWN)

    def seek_left(self) -> bool:
        now = time.monotonic()
        if now - self._last_seek_time < self._min_seek_interval:
            return False
        self._last_seek_time = now
        return self._send_vk(VK_LEFT)

    def seek_right(self) -> bool:
        now = time.monotonic()
        if now - self._last_seek_time < self._min_seek_interval:
            return False
        self._last_seek_time = now
        return self._send_vk(VK_RIGHT)

    def fullscreen(self) -> bool:
        return self.send_tap_action(VK_F)

    def send_tap_action(self, vk: int) -> bool:
        now = time.monotonic()
        if now - self._last_tap_time < self._tap_cooldown:
            return False
        self._last_tap_time = now
        return self._send_vk(vk)
"""
touchpad.py - Windows Precision Touchpad Raw Input reader + safe WH_MOUSE_LL cursor hook.
"""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import logging
import time
from typing import Callable, Dict, List, Optional

logger = logging.getLogger("TouchpadMedia.touchpad")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
hid = ctypes.windll.hid

# Win32 & HID constants
WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x00FE
WM_TIMER = 0x0113
WM_HOTKEY = 0x0312
WM_POWERBROADCAST = 0x0218
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_APMRESUMESUSPEND = 0x0007
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_ENDSESSION = 0x0016
WM_MOUSEMOVE = 0x0200
HWND_MESSAGE = wintypes.HWND(-3)

WH_MOUSE_LL = 14
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_T = 0x54
EMERGENCY_HOTKEY_ID = 1

RIM_TYPEHID = 2
RID_INPUT = 0x10000003
RIDI_PREPARSEDDATA = 0x20000005
RIDI_DEVICEINFO = 0x2000000B
RIDEV_INPUTSINK = 0x00000100
RIDEV_DEVNOTIFY = 0x00002000
RIDEV_REMOVE = 0x00000001

HID_USAGE_PAGE_GENERIC = 0x01
HID_USAGE_GENERIC_X = 0x30
HID_USAGE_GENERIC_Y = 0x31

HID_USAGE_PAGE_DIGITIZER = 0x0D
HID_USAGE_DIGITIZER_TOUCHPAD = 0x05
HID_USAGE_DIGITIZER_TIP_SWITCH = 0x42
HID_USAGE_DIGITIZER_CONTACT_ID = 0x51

HIDP_INPUT = 0
HIDP_STATUS_SUCCESS = 0x00110000

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class RAWINPUTDEVICELIST(ctypes.Structure):
    _fields_ = [("hDevice", wintypes.HANDLE), ("dwType", wintypes.DWORD)]


class RID_DEVICE_INFO_HID(ctypes.Structure):
    _fields_ = [
        ("dwVendorId", wintypes.DWORD),
        ("dwProductId", wintypes.DWORD),
        ("dwVersionNumber", wintypes.DWORD),
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
    ]


class _RID_DEVICE_INFO_UNION(ctypes.Union):
    _fields_ = [("hid", RID_DEVICE_INFO_HID), ("_pad", ctypes.c_byte * 24)]


class RID_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("dwType", wintypes.DWORD),
        ("u", _RID_DEVICE_INFO_UNION),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RAWHID(ctypes.Structure):
    _fields_ = [("dwSizeHid", wintypes.DWORD), ("dwCount", wintypes.DWORD)]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


class _HIDP_NOT_RANGE(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("Reserved1", wintypes.USHORT),
        ("StringIndex", wintypes.USHORT),
        ("Reserved2", wintypes.USHORT),
        ("DesignatorIndex", wintypes.USHORT),
        ("Reserved3", wintypes.USHORT),
        ("DataIndex", wintypes.USHORT),
        ("Reserved4", wintypes.USHORT),
    ]


class HIDP_VALUE_CAPS(ctypes.Structure):
    _fields_ = [
        ("UsagePage", wintypes.USHORT),
        ("ReportID", ctypes.c_ubyte),
        ("IsAlias", ctypes.c_ubyte),
        ("BitField", wintypes.USHORT),
        ("LinkCollection", wintypes.USHORT),
        ("LinkUsage", wintypes.USHORT),
        ("LinkUsagePage", wintypes.USHORT),
        ("IsRange", ctypes.c_ubyte),
        ("IsStringRange", ctypes.c_ubyte),
        ("IsDesignatorRange", ctypes.c_ubyte),
        ("IsAbsolute", ctypes.c_ubyte),
        ("HasNull", ctypes.c_ubyte),
        ("Reserved", ctypes.c_ubyte),
        ("BitSize", wintypes.USHORT),
        ("ReportCount", wintypes.USHORT),
        ("Reserved2", wintypes.USHORT * 5),
        ("UnitsExp", wintypes.ULONG),
        ("Units", wintypes.ULONG),
        ("LogicalMin", wintypes.LONG),
        ("LogicalMax", wintypes.LONG),
        ("PhysicalMin", wintypes.LONG),
        ("PhysicalMax", wintypes.LONG),
        ("NotRange", _HIDP_NOT_RANGE),
    ]


# Function prototypes for 64-bit safety
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.GetRawInputData.argtypes = [
    wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT
]
user32.GetRawInputDeviceInfoW.argtypes = [
    wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT)
]
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL

hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidP_GetCaps.restype = ctypes.c_ulong
hid.HidP_GetValueCaps.argtypes = [
    ctypes.c_int, ctypes.POINTER(HIDP_VALUE_CAPS), ctypes.POINTER(wintypes.USHORT), ctypes.c_void_p
]
hid.HidP_GetValueCaps.restype = ctypes.c_ulong
hid.HidP_GetUsageValue.argtypes = [
    ctypes.c_int, wintypes.USHORT, wintypes.USHORT, wintypes.USHORT,
    ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.c_char_p, wintypes.ULONG
]
hid.HidP_GetUsageValue.restype = ctypes.c_ulong
hid.HidP_GetUsages.argtypes = [
    ctypes.c_int, wintypes.USHORT, wintypes.USHORT, ctypes.POINTER(wintypes.USHORT),
    ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.c_char_p, wintypes.ULONG
]
hid.HidP_GetUsages.restype = ctypes.c_ulong


@dataclass
class ContactEvent:
    contact_id: int
    x: float
    y: float
    tip_down: bool
    timestamp: float
    active_count: int


def normalize_coord(raw: int, logical_min: int, logical_max: int) -> float:
    span = max(1, logical_max - logical_min)
    val = (raw - logical_min) / span
    return max(0.0, min(1.0, val))


def find_precision_touchpads() -> List[tuple]:
    num_devices = wintypes.UINT(0)
    user32.GetRawInputDeviceList(None, ctypes.byref(num_devices), ctypes.sizeof(RAWINPUTDEVICELIST))
    if num_devices.value == 0:
        return []
    dev_list = (RAWINPUTDEVICELIST * num_devices.value)()
    user32.GetRawInputDeviceList(dev_list, ctypes.byref(num_devices), ctypes.sizeof(RAWINPUTDEVICELIST))

    found = []
    for dev in dev_list:
        if dev.dwType != RIM_TYPEHID:
            continue
        info = RID_DEVICE_INFO()
        info.cbSize = ctypes.sizeof(RID_DEVICE_INFO)
        size = wintypes.UINT(info.cbSize)
        if user32.GetRawInputDeviceInfoW(dev.hDevice, RIDI_DEVICEINFO, ctypes.byref(info), ctypes.byref(size)) != 0xFFFFFFFF:
            if (
                info.u.hid.usUsagePage == HID_USAGE_PAGE_DIGITIZER
                and info.u.hid.usUsage == HID_USAGE_DIGITIZER_TOUCHPAD
            ):
                found.append((dev.hDevice, info.u.hid.dwVendorId, info.u.hid.dwProductId))
    return found


class CursorBlocker:
    """
    Low-level mouse hook (WH_MOUSE_LL) that blocks cursor movement during gestures.
    Failsafe: auto-releases after max_block_s (2.0s), on any exception, or on uninstall.
    """

    def __init__(self, max_block_s: float = 2.0):
        self.max_block_s = max_block_s
        self._hook_id = None
        self._hook_proc_ref = None
        self._blocking = False
        self._block_start = 0.0

    @property
    def is_blocking(self) -> bool:
        return self._blocking

    def install(self) -> bool:
        if self._hook_id:
            return True

        def _low_level_mouse_proc(n_code, wparam, lparam):
            try:
                if n_code >= 0 and self._blocking:
                    if (time.monotonic() - self._block_start) > self.max_block_s:
                        self._blocking = False
                        logger.warning("Cursor block auto-released (2s failsafe timeout)")
                    elif wparam == WM_MOUSEMOVE:
                        return 1
            except Exception as exc:
                self._blocking = False
                logger.error("Mouse hook exception (auto-released): %s", exc)
            return user32.CallNextHookEx(self._hook_id, n_code, wparam, lparam)

        self._hook_proc_ref = HOOKPROC(_low_level_mouse_proc)
        self._hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc_ref, None, 0)
        if not self._hook_id:
            logger.error("Failed to install WH_MOUSE_LL hook.")
            return False
        return True

    def uninstall(self):
        self._blocking = False
        if self._hook_id:
            user32.UnhookWindowsHookEx(self._hook_id)
            self._hook_id = None

    def block(self):
        if not self._blocking:
            self._blocking = True
            self._block_start = time.monotonic()

    def unblock(self):
        self._blocking = False

    def check_timeout(self):
        if self._blocking and (time.monotonic() - self._block_start) > self.max_block_s:
            self._blocking = False
            logger.warning("Cursor block auto-released by watchdog timer (2s max)")


class TouchpadReader:
    """Listens to Precision Touchpad Raw Input, runs the mouse hook and emergency hotkey."""

    def __init__(
        self,
        on_contact: Callable[[ContactEvent], None],
        cursor_blocker: Optional[CursorBlocker] = None,
        on_emergency_toggle: Optional[Callable[[], None]] = None,
    ):
        self.on_contact = on_contact
        self.cursor_blocker = cursor_blocker
        self.on_emergency_toggle = on_emergency_toggle
        self._device_cache: Dict[int, dict] = {}
        self._active_contacts: Dict[int, float] = {}
        self._hwnd: Optional[wintypes.HWND] = None
        self._wnd_proc_ref = None

    def stop(self):
        """Thread-safe request to exit the Win32 message loop cleanly."""
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)

    def _get_device_info(self, h_device) -> Optional[dict]:
        key = int(h_device)
        if key in self._device_cache:
            return self._device_cache[key]

        size = wintypes.UINT(0)
        user32.GetRawInputDeviceInfoW(h_device, RIDI_PREPARSEDDATA, None, ctypes.byref(size))
        if size.value == 0:
            return None

        preparsed = ctypes.create_string_buffer(size.value)
        if user32.GetRawInputDeviceInfoW(h_device, RIDI_PREPARSEDDATA, preparsed, ctypes.byref(size)) == 0xFFFFFFFF:
            return None

        caps = HIDP_CAPS()
        if hid.HidP_GetCaps(preparsed, ctypes.byref(caps)) != HIDP_STATUS_SUCCESS:
            return None

        val_len = wintypes.USHORT(caps.NumberInputValueCaps)
        val_caps = (HIDP_VALUE_CAPS * val_len.value)()
        if hid.HidP_GetValueCaps(HIDP_INPUT, val_caps, ctypes.byref(val_len), preparsed) != HIDP_STATUS_SUCCESS:
            return None

        collections = {}
        for vc in val_caps[: val_len.value]:
            lc = vc.LinkCollection
            if vc.UsagePage == HID_USAGE_PAGE_GENERIC and vc.NotRange.Usage == HID_USAGE_GENERIC_X:
                collections.setdefault(lc, {})["x"] = (vc.LogicalMin, vc.LogicalMax)
            elif vc.UsagePage == HID_USAGE_PAGE_GENERIC and vc.NotRange.Usage == HID_USAGE_GENERIC_Y:
                collections.setdefault(lc, {})["y"] = (vc.LogicalMin, vc.LogicalMax)

        contact_collections = {
            lc: data for lc, data in collections.items() if "x" in data and "y" in data
        }
        entry = {"preparsed": preparsed, "collections": contact_collections}
        self._device_cache[key] = entry
        return entry

    def _handle_raw_input(self, lparam):
        try:
            size = wintypes.UINT(0)
            header_size = ctypes.sizeof(RAWINPUTHEADER)
            user32.GetRawInputData(lparam, RID_INPUT, None, ctypes.byref(size), header_size)
            if size.value == 0:
                return

            buf = ctypes.create_string_buffer(size.value)
            if user32.GetRawInputData(lparam, RID_INPUT, buf, ctypes.byref(size), header_size) != size.value:
                return

            header = RAWINPUTHEADER.from_buffer(buf)
            if header.dwType != RIM_TYPEHID:
                return

            dev_info = self._get_device_info(header.hDevice)
            if not dev_info or not dev_info["collections"]:
                return

            rawhid = RAWHID.from_buffer(buf, header_size)
            raw_offset = header_size + ctypes.sizeof(RAWHID)
            preparsed = dev_info["preparsed"]
            now = time.monotonic()

            stale = [cid for cid, ts in self._active_contacts.items() if now - ts > 0.5]
            for cid in stale:
                del self._active_contacts[cid]

            for i in range(rawhid.dwCount):
                report_start = raw_offset + i * rawhid.dwSizeHid
                report = buf.raw[report_start : report_start + rawhid.dwSizeHid]
                if len(report) < rawhid.dwSizeHid:
                    continue

                for lc, bounds in dev_info["collections"].items():
                    x_val = wintypes.ULONG(0)
                    y_val = wintypes.ULONG(0)
                    cid_val = wintypes.ULONG(0)

                    if (
                        hid.HidP_GetUsageValue(
                            HIDP_INPUT, HID_USAGE_PAGE_GENERIC, lc, HID_USAGE_GENERIC_X,
                            ctypes.byref(x_val), preparsed, report, len(report)
                        )
                        != HIDP_STATUS_SUCCESS
                    ):
                        continue
                    if (
                        hid.HidP_GetUsageValue(
                            HIDP_INPUT, HID_USAGE_PAGE_GENERIC, lc, HID_USAGE_GENERIC_Y,
                            ctypes.byref(y_val), preparsed, report, len(report)
                        )
                        != HIDP_STATUS_SUCCESS
                    ):
                        continue

                    hid.HidP_GetUsageValue(
                        HIDP_INPUT, HID_USAGE_PAGE_DIGITIZER, lc, HID_USAGE_DIGITIZER_CONTACT_ID,
                        ctypes.byref(cid_val), preparsed, report, len(report)
                    )

                    usages = (wintypes.USHORT * 8)()
                    usage_len = wintypes.ULONG(8)
                    tip_down = False
                    if (
                        hid.HidP_GetUsages(
                            HIDP_INPUT, HID_USAGE_PAGE_DIGITIZER, lc, usages,
                            ctypes.byref(usage_len), preparsed, report, len(report)
                        )
                        == HIDP_STATUS_SUCCESS
                    ):
                        tip_down = HID_USAGE_DIGITIZER_TIP_SWITCH in usages[: usage_len.value]

                    cid = int(cid_val.value)
                    if tip_down:
                        self._active_contacts[cid] = now
                    else:
                        self._active_contacts.pop(cid, None)

                    nx = normalize_coord(x_val.value, bounds["x"][0], bounds["x"][1])
                    ny = normalize_coord(y_val.value, bounds["y"][0], bounds["y"][1])

                    event = ContactEvent(
                        contact_id=cid,
                        x=nx,
                        y=ny,
                        tip_down=tip_down,
                        timestamp=now,
                        active_count=len(self._active_contacts),
                    )
                    self.on_contact(event)
        except Exception as exc:
            if self.cursor_blocker:
                self.cursor_blocker.unblock()
            logger.warning("Ignored malformed HID packet: %s", exc)

    def _register_raw_input(self, hwnd) -> bool:
        rid = RAWINPUTDEVICE(
            usUsagePage=HID_USAGE_PAGE_DIGITIZER,
            usUsage=HID_USAGE_DIGITIZER_TOUCHPAD,
            dwFlags=RIDEV_INPUTSINK | RIDEV_DEVNOTIFY,
            hwndTarget=hwnd,
        )
        return bool(user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(RAWINPUTDEVICE)))

    def _unregister_raw_input(self):
        rid = RAWINPUTDEVICE(
            usUsagePage=HID_USAGE_PAGE_DIGITIZER,
            usUsage=HID_USAGE_DIGITIZER_TOUCHPAD,
            dwFlags=RIDEV_REMOVE,
            hwndTarget=None,
        )
        user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(RAWINPUTDEVICE))

    def run(self):
        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_INPUT:
                self._handle_raw_input(lparam)
                return 0
            if msg == WM_INPUT_DEVICE_CHANGE:
                # Clear cache so reconnected touchpads re-query HID bounds cleanly
                self._device_cache.clear()
                self._active_contacts.clear()
                if self.cursor_blocker:
                    self.cursor_blocker.unblock()
                logger.info("HID device change detected; refreshed touchpad cache.")
                return 0
            if msg == WM_POWERBROADCAST and wparam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                self._device_cache.clear()
                self._active_contacts.clear()
                if self.cursor_blocker:
                    self.cursor_blocker.unblock()
                self._register_raw_input(hwnd)
                logger.info("System resumed from sleep; re-registered Raw Input.")
                return 0
            if msg == WM_TIMER:
                if self.cursor_blocker:
                    self.cursor_blocker.check_timeout()
                return 0
            if msg == WM_HOTKEY and wparam == EMERGENCY_HOTKEY_ID:
                if self.cursor_blocker:
                    self.cursor_blocker.unblock()
                if self.on_emergency_toggle:
                    self.on_emergency_toggle()
                return 0
            if msg in (WM_CLOSE, WM_ENDSESSION):
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wnd_proc_ref = WNDPROC(wnd_proc)
        h_instance = kernel32.GetModuleHandleW(None)
        class_name = "TouchpadMediaWindow"

        wc = WNDCLASSEXW(
            cbSize=ctypes.sizeof(WNDCLASSEXW),
            lpfnWndProc=self._wnd_proc_ref,
            hInstance=h_instance,
            lpszClassName=class_name,
        )
        user32.RegisterClassExW(ctypes.byref(wc))

        # Top-level invisible window (not HWND_MESSAGE) so it receives WM_POWERBROADCAST
        self._hwnd = user32.CreateWindowExW(
            0, class_name, "TouchpadMedia", 0, 0, 0, 0, 0, None, None, h_instance, None
        )
        if not self._register_raw_input(self._hwnd):
            raise RuntimeError("Failed to register Precision Touchpad Raw Input.")

        if self.cursor_blocker:
            self.cursor_blocker.install()

        if not user32.RegisterHotKey(
            self._hwnd,
            EMERGENCY_HOTKEY_ID,
            MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT,
            VK_T,
        ):
            logger.warning("Could not register emergency hotkey Ctrl+Alt+Shift+T.")

        user32.SetTimer(self._hwnd, 1, 100, None)
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self.cursor_blocker:
                self.cursor_blocker.uninstall()
            user32.UnregisterHotKey(self._hwnd, EMERGENCY_HOTKEY_ID)
            self._unregister_raw_input()
            user32.KillTimer(self._hwnd, 1)
            self._hwnd = None
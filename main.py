"""
main.py - TouchpadMedia (Step 6: Tray icon, config.json, zone overlay & reliability)
"""

import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from typing import Any, Dict, Optional

from PIL import Image, ImageDraw
import pystray

from actions import (
    ActionSender,
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PLAY_PAUSE,
    VK_MEDIA_PREV_TRACK,
    VK_VOLUME_MUTE,
)
from touchpad import ContactEvent, CursorBlocker, TouchpadReader, find_precision_touchpads

APP_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "touchpad_media.log"

DEFAULT_CONFIG: Dict[str, Any] = {
    "right_edge_x": 0.90,
    "vol_step_height": 0.03,
    "corner_size": 0.12,
    "tap_timeout_ms": 200,
    "tap_max_move": 0.04,
    "tap_cooldown_ms": 300,
    "max_vol_per_sec": 20.0,
    "debug_mode": False,
    "enabled_gestures": {
        "right_edge_volume": True,
        "top_left_play_pause": True,
        "top_right_mute": True,
        "bottom_left_prev": True,
        "bottom_right_next": True,
    },
}

CORNER_ACTIONS = {
    "top_left": ("PLAY/PAUSE", VK_MEDIA_PLAY_PAUSE, "top_left_play_pause"),
    "top_right": ("MUTE", VK_VOLUME_MUTE, "top_right_mute"),
    "bottom_left": ("PREV TRACK", VK_MEDIA_PREV_TRACK, "bottom_left_prev"),
    "bottom_right": ("NEXT TRACK", VK_MEDIA_NEXT_TRACK, "bottom_right_next"),
}

logger = logging.getLogger("TouchpadMedia")


def setup_logging(debug_mode: bool = False):
    logger.setLevel(logging.DEBUG if debug_mode else logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")

    file_handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)
    logger.addHandler(console_handler)


def validate_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and clamp config values, falling back to defaults for bad entries."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))

    def _clamp_float(key: str, lo: float, hi: float):
        val = raw.get(key, cfg[key])
        if isinstance(val, (int, float)) and lo <= float(val) <= hi:
            cfg[key] = float(val)
        else:
            logger.warning("Invalid config '%s'=%r; using default %s", key, val, cfg[key])

    def _clamp_int(key: str, lo: int, hi: int):
        val = raw.get(key, cfg[key])
        if isinstance(val, int) and not isinstance(val, bool) and lo <= val <= hi:
            cfg[key] = val
        else:
            logger.warning("Invalid config '%s'=%r; using default %s", key, val, cfg[key])

    _clamp_float("right_edge_x", 0.70, 0.98)
    _clamp_float("vol_step_height", 0.01, 0.20)
    _clamp_float("corner_size", 0.05, 0.30)
    _clamp_float("tap_max_move", 0.01, 0.15)
    _clamp_float("max_vol_per_sec", 1.0, 50.0)
    _clamp_int("tap_timeout_ms", 80, 500)
    _clamp_int("tap_cooldown_ms", 50, 2000)

    if isinstance(raw.get("debug_mode"), bool):
        cfg["debug_mode"] = raw["debug_mode"]

    raw_gestures = raw.get("enabled_gestures")
    if isinstance(raw_gestures, dict):
        for k in cfg["enabled_gestures"]:
            if isinstance(raw_gestures.get(k), bool):
                cfg["enabled_gestures"][k] = raw_gestures[k]
    return cfg


def load_config(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    if not path.exists():
        path.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        logger.info("Created default config at %s", path)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Root JSON must be an object")
        return validate_config(data)
    except Exception as exc:
        logger.warning("Corrupted config.json (%s); recreating defaults.", exc)
        path.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        return json.loads(json.dumps(DEFAULT_CONFIG))


def acquire_single_instance_mutex():
    """Ensure only one instance of TouchpadMedia runs at a time."""
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\TouchpadMediaSingleInstanceMutex")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return mutex


def get_corner(x: float, y: float, corner_size: float = 0.12) -> Optional[str]:
    left = x < corner_size
    right = x > (1.0 - corner_size)
    top = y < corner_size
    bottom = y > (1.0 - corner_size)

    if left and top:
        return "top_left"
    if right and top:
        return "top_right"
    if left and bottom:
        return "bottom_left"
    if right and bottom:
        return "bottom_right"
    return None


class GestureController:
    """Handles right-edge volume slider and four-corner quick taps."""

    def __init__(self, actions: ActionSender, blocker: CursorBlocker, config: Dict[str, Any]):
        self.actions = actions
        self.blocker = blocker
        self.enabled = True
        self.config: Dict[str, Any] = {}
        self.apply_config(config)

        # Latest finger state for the visual zone overlay
        self.last_finger = (0.5, 0.5, False, "idle")

        self._seen_cids: set = set()
        self._vol_cid: Optional[int] = None
        self._vol_anchor_y: float = 0.0
        self._tap_cid: Optional[int] = None
        self._tap_corner: Optional[str] = None
        self._tap_start_x: float = 0.0
        self._tap_start_y: float = 0.0
        self._tap_start_t: float = 0.0
        self._tap_can_promote_vol: bool = False

    def apply_config(self, config: Dict[str, Any]):
        self.config = config
        self.right_edge_x = config["right_edge_x"]
        self.step_height = config["vol_step_height"]
        self.corner_size = config["corner_size"]
        self.tap_timeout_s = config["tap_timeout_ms"] / 1000.0
        self.tap_max_move = config["tap_max_move"]
        self.debug_mode = config["debug_mode"]
        self.enabled_gestures = config["enabled_gestures"]

    def toggle_enabled(self, source: str = "tray"):
        self.enabled = not self.enabled
        self._cancel_all(source)
        state = "ENABLED" if self.enabled else "DISABLED"
        logger.warning("TouchpadMedia %s (%s)", state, source)

    def _cancel_all(self, reason: str):
        if self._vol_cid is not None:
            logger.info("Volume gesture cancelled (%s)", reason)
            self._vol_cid = None
        self._tap_cid = None
        self._tap_corner = None
        self.blocker.unblock()

    def handle_contact(self, ev: ContactEvent):
        zone_label = get_corner(ev.x, ev.y, self.corner_size) or (
            "right_edge" if ev.x > self.right_edge_x else "normal"
        )
        self.last_finger = (ev.x, ev.y, ev.tip_down, zone_label)

        if self.debug_mode:
            logger.debug(
                "ID=%d %s (%.3f, %.3f) fingers=%d zone=%s",
                ev.contact_id, "DOWN" if ev.tip_down else "UP", ev.x, ev.y, ev.active_count, zone_label
            )

        if not self.enabled:
            self.blocker.unblock()
            return

        # Reject multi-finger / 3+ finger touches
        if ev.active_count >= 2:
            self._cancel_all("multi-finger")
            if not ev.tip_down:
                self._seen_cids.discard(ev.contact_id)
            return

        # Finger lifted -> always release cursor block immediately
        if not ev.tip_down:
            self._seen_cids.discard(ev.contact_id)
            self.blocker.unblock()

            if self._vol_cid == ev.contact_id:
                logger.info("Volume gesture ended (lift-off)")
                self._vol_cid = None
                return

            if self._tap_cid == ev.contact_id:
                dt = ev.timestamp - self._tap_start_t
                dist = math.hypot(ev.x - self._tap_start_x, ev.y - self._tap_start_y)
                end_corner = get_corner(ev.x, ev.y, self.corner_size)

                if dt <= self.tap_timeout_s and dist <= self.tap_max_move and end_corner == self._tap_corner:
                    label, vk, cfg_key = CORNER_ACTIONS[self._tap_corner]
                    if self.enabled_gestures.get(cfg_key, True) and self.actions.send_tap_action(vk):
                        logger.info(
                            "CORNER TAP [%s] -> %s (dt=%dms, move=%.3f)",
                            self._tap_corner, label, int(dt * 1000), dist,
                        )
                self._tap_cid = None
                self._tap_corner = None
            return

        # New finger touchdown
        is_new_touch = ev.contact_id not in self._seen_cids
        self._seen_cids.add(ev.contact_id)

        if is_new_touch and self._vol_cid is None and self._tap_cid is None:
            corner = get_corner(ev.x, ev.y, self.corner_size)
            if corner is not None:
                _, _, cfg_key = CORNER_ACTIONS[corner]
                can_vol = self.enabled_gestures.get("right_edge_volume", True) and ev.x > self.right_edge_x
                if self.enabled_gestures.get(cfg_key, True) or can_vol:
                    self._tap_cid = ev.contact_id
                    self._tap_corner = corner
                    self._tap_start_x = ev.x
                    self._tap_start_y = ev.y
                    self._tap_start_t = ev.timestamp
                    self._tap_can_promote_vol = can_vol
                    self.blocker.block()
                return

            if self.enabled_gestures.get("right_edge_volume", True) and ev.x > self.right_edge_x:
                self._vol_cid = ev.contact_id
                self._vol_anchor_y = ev.y
                self.blocker.block()
                logger.info("Volume gesture LOCKED (start x=%.3f, y=%.3f)", ev.x, ev.y)
            return

        # Ongoing touch: corner tap candidate
        if self._tap_cid == ev.contact_id:
            dy = ev.y - self._tap_start_y
            dist = math.hypot(ev.x - self._tap_start_x, dy)

            if self._tap_can_promote_vol and abs(dy) >= self.step_height:
                self._vol_cid = ev.contact_id
                self._vol_anchor_y = self._tap_start_y
                self._tap_cid = None
                self._tap_corner = None
                logger.info("Volume gesture LOCKED (promoted from right corner)")
                self._process_volume(ev.y)
                return

            if dist > self.tap_max_move or (ev.timestamp - self._tap_start_t) > self.tap_timeout_s:
                self._tap_cid = None
                self._tap_corner = None
                self.blocker.unblock()
            return

        # Active volume slide
        if self._vol_cid == ev.contact_id:
            if ev.x < (self.right_edge_x - 0.08):
                self._cancel_all("left right-edge zone")
                return
            self._process_volume(ev.y)

    def _process_volume(self, y: float):
        dy = y - self._vol_anchor_y
        while dy <= -self.step_height:
            if self.actions.volume_up():
                logger.info("VOLUME UP   (y=%.3f)", y)
            self._vol_anchor_y -= self.step_height
            dy = y - self._vol_anchor_y

        while dy >= self.step_height:
            if self.actions.volume_down():
                logger.info("VOLUME DOWN (y=%.3f)", y)
            self._vol_anchor_y += self.step_height
            dy = y - self._vol_anchor_y


def show_zone_overlay(controller: GestureController):
    """Open a small translucent window showing active touchpad zones and live finger dot."""
    try:
        w, h = 440, 240
        root = tk.Tk()
        root.title("TouchpadMedia - Zone Overlay (close when done)")
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.90)
        root.resizable(False, False)

        # Center on screen so it's immediately visible
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        canvas = tk.Canvas(root, width=w, height=h, bg="#1e1e2e", highlightthickness=0)
        canvas.pack()

        def draw_zones():
            canvas.delete("all")
            cs = controller.corner_size
            rx = controller.right_edge_x

            # Right-edge volume zone
            canvas.create_rectangle(rx * w, 0, w, h, fill="#2d4a7c", outline="#5c8df6", width=2)
            canvas.create_text((rx + (1 - rx) / 2) * w, h / 2, text="VOL", fill="white", font=("Segoe UI", 9, "bold"))

            # Four corners
            corners = [
                (0, 0, cs * w, cs * h, "PLAY"),
                ((1 - cs) * w, 0, w, cs * h, "MUTE"),
                (0, (1 - cs) * h, cs * w, h, "PREV"),
                ((1 - cs) * w, (1 - cs) * h, w, h, "NEXT"),
            ]
            for x0, y0, x1, y1, lbl in corners:
                canvas.create_rectangle(x0, y0, x1, y1, fill="#3b7a57", outline="#7bd88f", width=2)
                canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=lbl, fill="white", font=("Segoe UI", 8, "bold"))

            # Live finger dot
            fx, fy, down, zone = controller.last_finger
            if down:
                r = 8
                canvas.create_oval(
                    fx * w - r, fy * h - r, fx * w + r, fy * h + r,
                    fill="#ff6b6b", outline="white", width=2,
                )
            canvas.create_text(
                w / 2, h / 2,
                text=f"Zone: {zone}\n({fx:.2f}, {fy:.2f})" if down else "Touch pad to test zones",
                fill="#cdd6f4", font=("Segoe UI", 10),
            )
            root.after(33, draw_zones)

        root.lift()
        root.focus_force()
        draw_zones()
        root.mainloop()
    except Exception as exc:
        logger.error("Failed to open Zone Overlay: %s", exc)


def create_tray_icon_image(enabled: bool) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (46, 160, 67, 255) if enabled else (130, 130, 130, 255)
    draw.rounded_rectangle([4, 10, 60, 54], radius=8, fill=bg, outline=(255, 255, 255, 230), width=3)
    draw.line([48, 16, 48, 48], fill=(255, 255, 255, 220), width=4)
    return img


def main():
    if sys.platform != "win32" or sys.version_info < (3, 10):
        print("Error: TouchpadMedia requires Windows 10/11 and Python 3.10+.")
        sys.exit(1)

    mutex = acquire_single_instance_mutex()
    if not mutex:
        print("TouchpadMedia is already running (check the system tray).")
        sys.exit(0)

    config = load_config()
    setup_logging(debug_mode=config["debug_mode"])

    if not find_precision_touchpads():
        logger.error("No Windows Precision Touchpad detected. Exiting cleanly.")
        print("Error: No Windows Precision Touchpad (HID 0x0D/0x05) detected.")
        sys.exit(1)

    actions = ActionSender(
        max_vol_per_sec=config["max_vol_per_sec"],
        tap_cooldown_ms=config["tap_cooldown_ms"],
    )
    blocker = CursorBlocker(max_block_s=2.0)
    controller = GestureController(actions, blocker, config)

    ui_queue: queue.Queue = queue.Queue()
    tray_icon_ref = {"icon": None}

    def on_emergency():
        controller.toggle_enabled("Ctrl+Alt+Shift+T")
        if tray_icon_ref["icon"]:
            tray_icon_ref["icon"].icon = create_tray_icon_image(controller.enabled)
            tray_icon_ref["icon"].update_menu()

    reader = TouchpadReader(
        on_contact=controller.handle_contact,
        cursor_blocker=blocker,
        on_emergency_toggle=on_emergency,
    )

    reader_thread = threading.Thread(target=reader.run, name="TouchpadReaderThread", daemon=True)
    reader_thread.start()

    def on_toggle(icon, item):
        controller.toggle_enabled("tray")
        icon.icon = create_tray_icon_image(controller.enabled)
        icon.update_menu()

    def on_show_overlay(icon, item):
        ui_queue.put("show_overlay")

    def on_open_config(icon, item):
        os.startfile(str(CONFIG_PATH))

    def on_reload_config(icon, item):
        new_cfg = load_config()
        controller.apply_config(new_cfg)
        setup_logging(debug_mode=new_cfg["debug_mode"])
        logger.info("Reloaded config.json.")

    def on_exit(icon, item):
        ui_queue.put("exit")

    menu = pystray.Menu(
        pystray.MenuItem(
            lambda item: "Disable" if controller.enabled else "Enable",
            on_toggle,
            default=True,
        ),
        pystray.MenuItem("Zone Overlay", on_show_overlay),
        pystray.MenuItem("Open config.json", on_open_config),
        pystray.MenuItem("Reload config.json", on_reload_config),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Exit", on_exit),
    )

    icon = pystray.Icon(
        "TouchpadMedia",
        create_tray_icon_image(True),
        "TouchpadMedia (Ctrl+Alt+Shift+T to toggle)",
        menu,
    )
    tray_icon_ref["icon"] = icon
    icon.run_detached()

    logger.info("TouchpadMedia started in system tray.")
    try:
        while True:
            try:
                cmd = ui_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if cmd == "show_overlay":
                show_zone_overlay(controller)
            elif cmd == "exit":
                logger.info("Shutting down TouchpadMedia...")
                break
    except KeyboardInterrupt:
        logger.info("Shutting down TouchpadMedia (Ctrl+C)...")
    finally:
        icon.stop()
        reader.stop()
        reader_thread.join(timeout=2.0)
        logger.info("Exited cleanly.")


if __name__ == "__main__":
    main()
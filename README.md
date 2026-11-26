# TouchpadMedia
![TouchpadMedia gestures](guide.png)
A lightweight Windows 10/11 background utility that turns your **Windows Precision Touchpad** into a dedicated media controller—without accidental cursor jumping.

## Features

- **Right-Edge Volume Slider (`x > 0.90`):** Slide up or down along the right edge of the touchpad to adjust system volume smoothly.
- **Four Corner Taps:**
  - **Top-Left Corner:** Play / Pause
  - **Top-Right Corner:** Mute / Unmute
  - **Bottom-Left Corner:** Previous Track
  - **Bottom-Right Corner:** Next Track
- **Cursor Blocking (`WH_MOUSE_LL`):** Prevents cursor jumps while performing gestures, backed by a hard 2-second failsafe, instant release on lift-off, and a global emergency toggle (`Ctrl + Alt + Shift + T`).
- **System Tray Icon:** Quickly Enable/Disable gestures, display a live Zone Overlay, open or reload `config.json`, or exit the app.

## Requirements

- Windows 10 or Windows 11 with a **Windows Precision Touchpad**
- Python 3.10+ (for running from source)

## Installation & Usage

1. **Clone the repository**
   ```powershell
   git clone https://github.com/sumit2005-na/touch_trick.git
   
   ```

2. **Install dependencies**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Run the application**
   ```powershell
   python main.py
   ```

## Configuration

All gesture zones, sensitivities, and toggles can be customized in `config.json`:

| Key | Default | Description |
| :--- | :---: | :--- |
| `right_edge_x` | `0.9` | Normalized X threshold (`0.0`–`1.0`) for the right-edge volume strip |
| `vol_step_height` | `0.03` | Vertical slide distance per volume step |
| `corner_size` | `0.12` | Size of each corner tap zone (`0.0`–`1.0`) |
| `tap_timeout_ms` | `200` | Maximum duration (ms) for a touch to count as a tap |
| `tap_max_move` | `0.04` | Maximum finger drift allowed during a tap |
| `tap_cooldown_ms` | `300` | Cooldown (ms) between consecutive tap actions |
| `max_vol_per_sec` | `20.0` | Rate limit for volume steps per second |
| `debug_mode` | `false` | Enables verbose logging to `touchpad_media.log` |
| `enabled_gestures` | all `true` | Individually enable/disable each edge or corner gesture |

After editing `config.json`, use the system tray menu to reload the configuration without restarting.

## Running Tests

Unit tests run without requiring touchpad hardware:

```powershell
pip install pytest
pytest tests/
```

## Building a Standalone `.exe`

Package the application into a single Windows executable using PyInstaller:

```powershell
pip install pyinstaller
python -m PyInstaller TouchpadMedia.spec
```

The compiled executable will be generated at `dist/TouchpadMedia.exe`.

## Emergency Stop

If cursor blocking ever interferes with normal touchpad use, press **`Ctrl + Alt + Shift + T`** at any time to immediately toggle/release it.

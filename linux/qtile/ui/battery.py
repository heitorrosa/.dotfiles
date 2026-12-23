"""Battery: sysfs reading, aggregation, power modes and the battery flyout.

config.py keeps the ``SysBattery`` wiring and ``_battery()`` factory and imports
the logic from here; the battery flyout rows and the power-mode actions live
here too.
"""

import os
import re
import shutil
import subprocess

try:  # pragma: no cover - libqtile is absent in standalone checks
    from libqtile.log_utils import logger
except Exception:  # pragma: no cover
    import logging

    logger = logging.getLogger("battery")

try:  # pragma: no cover - libqtile is absent in standalone checks
    from libqtile.widget import base as widget_base
except Exception:  # pragma: no cover
    widget_base = None

try:  # pragma: no cover - qtile-extras is optional
    from qtile_extras.popup.toolkit import PopupGridLayout, PopupText
except Exception:  # pragma: no cover
    PopupGridLayout = None
    PopupText = None

from . import flyout as ui_flyout
from .flyout import Flyout
from .volume import CHECK_ICON, clamp_percent


# Default row palette; config.py passes its rice palette explicitly.
PALETTE = {
    "FONT": "JetBrainsMono Nerd Font",
    "FG": "#f2eee8",
    "FG_DIM": "#b3aba0",
    "FG_MUTED": "#8a8276",
    "ACCENT": "#d2b48c",
    "TRANSPARENT": "#00000000",
}

def _detect_battery_name():
    root = "/sys/class/power_supply"
    try:
        names = sorted(
            name for name in os.listdir(root)
            if name.startswith("BAT") and os.path.isdir(os.path.join(root, name))
        )
    except OSError:
        names = []
    if "BAT0" in names:
        return "BAT0"
    return names[0] if names else "BAT0"


BATTERY_NAME = _detect_battery_name()

BATTERY_ROW_HEIGHT = 26
BATTERY_PROGRESS_CELLS = 12

POWER_SUPPLY_ROOT = "/sys/class/power_supply"

class SysBattery(widget_base.InLoopPollText):
    """Single sysfs battery readout; avoids UPower DBus errors and duplicate devices."""

    SYSFS = "/sys/class/power_supply"

    def __init__(self, battery_name=None, sysfs_root=None, **config):
        config.setdefault("font", PALETTE["FONT"])
        config.setdefault("fontsize", 10)
        config.setdefault("background", PALETTE["TRANSPARENT"])
        config.setdefault("foreground", PALETTE["FG"])
        config.setdefault("padding", 4)
        config.setdefault("update_interval", 60)
        self.battery_name = battery_name or BATTERY_NAME
        self.sysfs_root = sysfs_root or self.SYSFS
        super().__init__("BAT --", **config)

    def _read(self, device, name):
        return _sysfs_text(self.sysfs_root, device, name)

    def _devices(self):
        return _battery_device_names(self.sysfs_root)

    def _battery_device(self):
        names = self._devices()
        if self.battery_name in names:
            return self.battery_name
        return names[0] if names else None

    def _device_states(self):
        return [
            _battery_device_state(self.sysfs_root, name)
            for name in self._devices()
        ]

    def _present(self):
        return _battery_present(self.sysfs_root)

    def _summary(self):
        return _battery_summary(self._device_states(), self._ac_online())

    def _ac_online(self):
        try:
            names = sorted(
                name for name in os.listdir(self.sysfs_root)
                if name.startswith(("AC", "ADP"))
            )
        except OSError:
            names = []
        for name in names:
            if self._read(name, "online") == "1":
                return True
        return False

    def poll(self):
        if not self._present():
            return ""
        summary = self._summary()
        percent = summary.get("percent")
        if percent is None:
            return "BAT --"
        suffix = ""
        status = summary.get("status") or ""
        if status == "charging":
            suffix = " CHG"
        elif summary.get("ac_online") and status in ("full", "not charging"):
            suffix = " AC"
        return f"BAT {percent}%{suffix}"

    def calculate_length(self):
        if not self._present():
            return 0
        return int(self.padding * 2 + 28)

    def draw(self):
        try:
            self.drawer.clear(self.background or PALETTE["TRANSPARENT"])
        except Exception:
            pass
        if not self._present():
            return
        text = getattr(self, "text", "") or ""
        match = re.search(r"(\d+)%", text)
        capacity = None
        if match:
            try:
                capacity = max(0, min(100, int(match.group(1))))
            except Exception:
                capacity = None
        charging = "CHG" in text
        glyph = _battery_glyph(capacity)
        colour = PALETTE["ACCENT"] if charging else self.foreground
        layout = None
        try:
            # One bar status scale: 16 px matches the tray slot and the volume
            # icon (config.py), so all three status glyphs read the same size.
            size = 16
            layout = self.drawer.textlayout(glyph, colour, self.font, size, None, wrap=False)
            cx = float(self.width) / 2.0
            cy = float(self.height) / 2.0
            layout.draw(cx - layout.width / 2.0, cy - layout.height / 2.0)
            if charging:
                bolt = self.drawer.textlayout("\uf0e7", PALETTE["ACCENT"], self.font, 9, None, wrap=False)
                try:
                    bolt.draw(cx + 4.0, cy - 10.0)
                finally:
                    bolt.finalize()
        except Exception:
            logger.debug("SysBattery: icon draw failed", exc_info=True)
        finally:
            if layout is not None:
                try:
                    layout.finalize()
                except Exception:
                    pass
        try:
            self.draw_at_default_position()
        except Exception:
            pass


def _sysfs_text(root, device, name):
    try:
        with open(os.path.join(root, device, name), "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except (OSError, TypeError):
        return None


def _sysfs_int(root, device, name):
    try:
        return int(_sysfs_text(root, device, name))
    except (TypeError, ValueError):
        return None


def _battery_device_names(sysfs_root=None):
    """System battery names; peripheral batteries (hidpp mouse) are excluded."""
    root = sysfs_root or POWER_SUPPLY_ROOT
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return []
    names = []
    for name in entries:
        if not os.path.isdir(os.path.join(root, name)):
            continue
        present = _sysfs_text(root, name, "present")
        if present is not None and present != "1":
            continue
        kind = (_sysfs_text(root, name, "type") or "").lower()
        scope = (_sysfs_text(root, name, "scope") or "system").lower()
        if name.startswith("BAT") or (kind == "battery" and scope != "device"):
            names.append(name)
    return names


def _battery_present(sysfs_root=None):
    return bool(_battery_device_names(sysfs_root))


def _battery_device_state(root, name):
    return {
        "name": name,
        "capacity": clamp_percent(_sysfs_text(root, name, "capacity")),
        "status": (_sysfs_text(root, name, "status") or "").strip().lower(),
        "energy_now": _sysfs_int(root, name, "energy_now"),
        "energy_full": _sysfs_int(root, name, "energy_full"),
        "charge_now": _sysfs_int(root, name, "charge_now"),
        "charge_full": _sysfs_int(root, name, "charge_full"),
        "power_now": _sysfs_int(root, name, "power_now"),
        "current_now": _sysfs_int(root, name, "current_now"),
        "voltage_now": _sysfs_int(root, name, "voltage_now"),
    }


def _battery_percent(devices):
    """Charge-weighted percentage across batteries (energy, then charge, then capacity)."""
    devices = [d for d in devices or () if isinstance(d, dict)]
    if not devices:
        return None
    for now_key, full_key in (("energy_now", "energy_full"), ("charge_now", "charge_full")):
        if all(
            d.get(now_key) is not None and (d.get(full_key) or 0) > 0
            for d in devices
        ):
            now = sum(d[now_key] for d in devices)
            full = sum(d[full_key] for d in devices)
            return max(0, min(100, (100 * now + full // 2) // full))
    caps = [d["capacity"] for d in devices if d.get("capacity") is not None]
    if not caps:
        return None
    return (sum(caps) + len(caps) // 2) // len(caps)


def _battery_status(devices, ac_online=False):
    statuses = [
        d.get("status") or "" for d in devices or () if isinstance(d, dict)
    ]
    percent = _battery_percent(devices)
    if percent is not None and percent >= 100:
        return "full"
    if any(s == "charging" for s in statuses):
        return "charging"
    if any(s == "discharging" for s in statuses):
        return "discharging"
    if any(s in ("full", "fully-charged") for s in statuses):
        return "full" if ac_online else "discharging"
    if any(s == "not charging" for s in statuses):
        return "not charging"
    if any(s == "empty" for s in statuses):
        return "empty"
    for status in statuses:
        if status:
            return status
    return "unknown"


def _battery_seconds_left(devices, status):
    """Estimated seconds remaining (discharging) or to full (charging), when reported."""
    devices = [d for d in devices or () if isinstance(d, dict)]
    charging = status == "charging"
    if not devices or not (charging or status == "discharging"):
        return None
    for now_key, full_key, rate_key in (
        ("energy_now", "energy_full", "power_now"),
        ("charge_now", "charge_full", "current_now"),
    ):
        if not all(
            d.get(now_key) is not None and d.get(rate_key) is not None
            for d in devices
        ):
            continue
        rate = sum(max(0, d[rate_key]) for d in devices)
        if rate <= 0:
            continue
        if charging:
            remaining = sum(
                max(0, (d.get(full_key) or d[now_key]) - d[now_key])
                for d in devices
            )
        else:
            remaining = sum(d[now_key] for d in devices)
        return remaining * 3600 // rate
    return None


def _battery_summary(devices, ac_online=False):
    devices = [d for d in devices or () if isinstance(d, dict)]
    status = _battery_status(devices, ac_online)
    return {
        "devices": devices,
        "percent": _battery_percent(devices),
        "status": status,
        "ac_online": bool(ac_online),
        "seconds_left": _battery_seconds_left(devices, status),
    }


def _format_battery_status(status):
    if not status:
        return "Unknown"
    normalized = str(status).strip().lower()
    if normalized in ("full", "fully-charged"):
        return "Full"
    return normalized.capitalize() or "Unknown"


def _battery_glyph(percent):
    capacity = clamp_percent(percent)
    if capacity is None:
        return "\uf244"
    if capacity >= 90:
        return "\uf240"
    if capacity >= 70:
        return "\uf241"
    if capacity >= 45:
        return "\uf242"
    if capacity >= 20:
        return "\uf243"
    return "\uf244"


def _battery_progress_cells(percent, cells=BATTERY_PROGRESS_CELLS):
    capacity = clamp_percent(percent)
    if capacity is None or cells <= 0:
        return 0
    return max(0, min(cells, (capacity * cells + 50) // 100))


def _battery_progress_bar(percent, cells=BATTERY_PROGRESS_CELLS):
    filled = _battery_progress_cells(percent, cells)
    return "\u2588" * filled + "\u2591" * (cells - filled)


def _format_battery_duration(seconds):
    if seconds is None:
        return None
    minutes = max(0, int(seconds)) // 60
    hours, minutes = divmod(minutes, 60)
    if hours >= 24:
        return f"{hours // 24}d {hours % 24}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def _battery_status_line(summary):
    summary = summary if isinstance(summary, dict) else {}
    status = str(summary.get("status") or "").lower()
    duration = _format_battery_duration(summary.get("seconds_left"))
    if status == "charging" and duration:
        return f"Charging \u00b7 {duration} to full"
    if status == "discharging" and duration:
        return f"Discharging \u00b7 {duration} left"
    if status == "full":
        label = _format_battery_status(status)
        return f"{label} \u00b7 plugged in" if summary.get("ac_online") else label
    if summary.get("ac_online") and status == "not charging":
        return f"{_format_battery_status(status)} \u00b7 plugged in"
    return _format_battery_status(status)


def _battery_device_line(device):
    name = device.get("name") or "BAT"
    capacity = clamp_percent(device.get("capacity"))
    cap_text = f"{capacity}%" if capacity is not None else "--"
    return f"{name}  {cap_text}  {_format_battery_status(device.get('status'))}"


def _read_text_file(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except (OSError, TypeError):
        return None


def _parse_powerprofiles_list(text):
    modes = []
    for line in str(text or "").splitlines():
        match = re.match(r"^\s*\*?\s*([a-z][a-z0-9-]+):\s*$", line)
        if match and match.group(1) not in modes:
            modes.append(match.group(1))
    return modes


def _parse_platform_profile(choices, current):
    modes = [mode for mode in str(choices or "").split() if mode]
    current = str(current or "").strip()
    if current and current not in modes:
        modes.append(current)
    return modes


def _power_mode_label(name):
    return str(name or "").replace("_", " ").replace("-", " ").title()


def _power_mode_state(sysfs_root=None, which=None, run=None):
    """Detect an available power daemon; never invents modes that do not exist."""
    root = sysfs_root or "/sys"
    which = which or shutil.which
    run = run or subprocess.run
    exe = which("powerprofilesctl")
    if exe:
        current = ""
        modes = []
        try:
            got = run(
                [exe, "get"],
                capture_output=True, text=True, timeout=1.5, check=False,
            )
            current = (getattr(got, "stdout", "") or "").strip()
            listed = run(
                [exe, "list"],
                capture_output=True, text=True, timeout=1.5, check=False,
            )
            modes = _parse_powerprofiles_list(getattr(listed, "stdout", ""))
        except Exception:
            logger.debug("powerprofilesctl query failed", exc_info=True)
        if current and modes:
            return {
                "available": True,
                "source": "powerprofilesctl",
                "current": current,
                "modes": modes,
                "target": exe,
            }
    profile_path = os.path.join(root, "firmware", "acpi", "platform_profile")
    choices_path = os.path.join(root, "firmware", "acpi", "platform_profile_choices")
    current = _read_text_file(profile_path) or ""
    choices = _read_text_file(choices_path) or ""
    modes = _parse_platform_profile(choices, current)
    if current and modes:
        return {
            "available": True,
            "source": "platform_profile",
            "current": current,
            "modes": modes,
            "target": profile_path,
        }
    return {
        "available": False,
        "source": None,
        "current": None,
        "modes": [],
        "reason": "No power daemon (powerprofilesctl or platform_profile)",
    }


def _set_power_mode(mode, power_mode=None):
    mode = str(mode or "").strip()
    power_mode = power_mode if isinstance(power_mode, dict) else _power_mode_state()
    if not power_mode.get("available") or mode not in (power_mode.get("modes") or ()):
        return False
    source = power_mode.get("source")
    try:
        if source == "powerprofilesctl":
            result = subprocess.run(
                [power_mode.get("target") or "powerprofilesctl", "set", mode],
                capture_output=True, text=True, timeout=3, check=False,
            )
            if result.returncode != 0:
                return False
        elif source == "platform_profile":
            with open(power_mode.get("target"), "w", encoding="utf-8") as fh:
                fh.write(mode)
        else:
            return False
    except Exception:
        logger.debug("power mode set failed", exc_info=True)
        return False
    power_mode["current"] = mode
    return True


def _apply_power_mode(power_mode, holder, mode):
    applied = _set_power_mode(mode, power_mode)
    popup = holder.get("popup") if isinstance(holder, dict) else None
    updates = {}
    if applied:
        for index, name in enumerate(power_mode.get("modes") or ()):
            updates[f"power_mode_mark_{index}"] = CHECK_ICON if name == mode else ""
        updates["power_mode_note"] = f"Mode: {_power_mode_label(mode)}"
    else:
        updates["power_mode_note"] = f"Could not set {_power_mode_label(mode)}"
    if popup is not None:
        try:
            popup.update_controls(**updates)
        except Exception:
            logger.debug("battery flyout update failed", exc_info=True)
    return applied


def _battery_popup_lines(summary, power_mode=None):
    """Flyout rows as dicts: name/text/row/col/span/colour/size."""
    summary = summary if isinstance(summary, dict) else {}
    power_mode = (
        power_mode if isinstance(power_mode, dict) else _power_mode_state()
    )
    percent = clamp_percent(summary.get("percent"))
    percent_text = f"{percent}%" if percent is not None else "--"
    status = str(summary.get("status") or "").lower()
    accent = PALETTE["ACCENT"] if status == "charging" or summary.get("ac_online") else PALETTE["FG"]
    rows = []

    def add(name, text, row, col=0, span=4, colour=PALETTE["FG"], size=10, row_span=1, mode=None):
        rows.append({
            "name": name,
            "text": text,
            "row": row,
            "col": col,
            "span": span,
            "row_span": row_span,
            "colour": colour,
            "size": size,
            "action": ("power_mode", mode) if mode is not None else None,
        })

    add("battery_big_icon", _battery_glyph(percent), 0, 0, 1, accent, 30, 2)
    add("battery_big_percent", percent_text, 0, 1, 3, PALETTE["FG"], 22, 2)
    add("battery_progress", _battery_progress_bar(percent), 2, 0, 4, accent, 12)
    add("battery_status", _battery_status_line(summary), 3)
    add(
        "battery_ac",
        "AC online" if summary.get("ac_online") else "On battery",
        4, 0, 4, PALETTE["FG_DIM"], 9,
    )
    row = 5
    devices = [d for d in (summary.get("devices") or ()) if isinstance(d, dict)]
    if len(devices) > 1:
        for index, device in enumerate(devices):
            add(
                f"battery_device_{index}",
                _battery_device_line(device),
                row, 0, 4, PALETTE["FG_DIM"], 9,
            )
            row += 1
    add("power_mode_header", "Power mode", row, 0, 4, PALETTE["FG_DIM"], 9)
    row += 1
    if power_mode.get("available"):
        current = power_mode.get("current")
        for index, mode in enumerate(power_mode.get("modes") or ()):
            is_current = mode == current
            add(
                f"power_mode_mark_{index}",
                CHECK_ICON if is_current else "",
                row, 0, 1, PALETTE["ACCENT"], 10,
            )
            add(
                f"power_mode_label_{index}",
                _power_mode_label(mode),
                row, 1, 3, PALETTE["ACCENT"] if is_current else PALETTE["FG"], 10,
                mode=mode,
            )
            row += 1
        add(
            "power_mode_note",
            f"via {power_mode.get('source')}",
            row, 0, 4, PALETTE["FG_MUTED"], 8,
        )
        row += 1
    else:
        add(
            "power_mode_hint",
            power_mode.get("reason") or "Power modes unavailable",
            row, 0, 4, PALETTE["FG_MUTED"], 9,
        )
        row += 1
    return rows


def _battery_popup_data(widget):
    devices = []
    ac_online = False
    if widget is not None:
        try:
            devices = widget._device_states()
        except Exception:
            devices = []
        try:
            ac_online = bool(widget._ac_online())
        except Exception:
            ac_online = False
    return _battery_summary(devices, ac_online)


class BatteryFlyout(Flyout):
    """Battery flyout: charge progression, device rows and power modes (T156)."""

    KIND = "battery"
    COLS = 4
    WIDTH = 300
    ROW_HEIGHT = BATTERY_ROW_HEIGHT
    POLL_INTERVAL = None

    def ready(self):
        return PopupGridLayout is not None and PopupText is not None

    def query_state(self):
        self.holder["power_mode"] = _power_mode_state()
        return {
            "summary": _battery_popup_data(self.widget),
            "power_mode": self.holder["power_mode"],
        }

    def lines(self, state):
        """Rows as dicts: name/text/row/col/span/colour/size (T156 interface)."""
        state = state if isinstance(state, dict) else {}
        return _battery_popup_lines(state.get("summary"), state.get("power_mode"))

    def on_action(self, action, value=None):
        if isinstance(action, tuple) and action and action[0] == "power_mode":
            return _apply_power_mode(
                self.holder.get("power_mode"), self.holder, action[1]
            )
        return False


def _show_battery_popup(widget):
    """Open or close the battery flyout (thin wrapper over BatteryFlyout).

    Cross-close goes through the single ``ui_flyout`` registry (T158): the
    legacy ``_network_popup`` holder is gone.
    """
    active = ui_flyout.active_flyout()
    if isinstance(active, BatteryFlyout) and active.is_open():
        active.close()
        return True
    if active is not None:
        ui_flyout.close_active_flyout()
    if not widget._present():
        return False
    return BatteryFlyout(widget).open()



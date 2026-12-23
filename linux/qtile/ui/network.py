"""Network: sysfs/nmcli reading, the network flyout rows and actions.

config.py keeps the ``SysNetwork`` wiring and ``_network()`` factory and
imports the logic from here.
"""

import os
import re
import shutil
import subprocess

try:  # pragma: no cover - libqtile is absent in standalone checks
    from libqtile.log_utils import logger
except Exception:  # pragma: no cover
    import logging

    logger = logging.getLogger("network")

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
from .flyout import popup_is_active as _popup_is_active


# Default row palette; config.py passes its rice palette explicitly.
PALETTE = {
    "FONT": "JetBrainsMono Nerd Font",
    "FG": "#f2eee8",
    "FG_DIM": "#b3aba0",
    "FG_MUTED": "#8a8276",
    "ACCENT": "#d2b48c",
    "TRANSPARENT": "#00000000",
}

NETWORK_POPUP_WIDTH = 300
NETWORK_ROW_HEIGHT = 26
NETWORK_POLL_INTERVAL = 2.0
NETWORK_MAX_DEVICE_ROWS = 3
NETWORK_PACKAGE = "networkmanager"
NETWORK_EDITOR_PACKAGE = "network-manager-applet"

# Polls run on Qtile's event loop, so queries get a short timeout; actions
# (a connect can legitimately take a while) keep the old, longer one.
NMCLI_QUERY_TIMEOUT = 0.2
NMCLI_ACTION_TIMEOUT = 2.0


def _run_nmcli(*args, timeout=NMCLI_QUERY_TIMEOUT):
    """Run one nmcli query with a short timeout; None on failure.

    A hung NetworkManager must not freeze the WM for seconds.
    """
    try:
        result = subprocess.run(
            ["nmcli", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception:
        logger.debug("nmcli %s failed", " ".join(args), exc_info=True)
        return None
    if result.returncode != 0:
        logger.debug("nmcli %s exited %s", " ".join(args), result.returncode)
        return None
    return result.stdout or ""


def _run_nmcli_action(*args):
    """Run one nmcli action with the longer timeout a connect may need."""
    return _run_nmcli(*args, timeout=NMCLI_ACTION_TIMEOUT)


def _nmcli_split(line):
    """Split one ``nmcli -t`` line on unescaped ':' and unescape '\\:' / '\\\\'."""
    fields = []
    current = []
    escaped = False
    for char in str(line):
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    fields.append("".join(current))
    return fields


def _parse_nmcli_device_status(text):
    """Parse ``nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status``."""
    devices = []
    for line in str(text or "").splitlines():
        parts = _nmcli_split(line)
        if len(parts) < 4:
            continue
        device, kind, state, connection = parts[:4]
        if not device or kind in ("loopback", "wifi-p2p"):
            continue
        devices.append(
            {
                "device": device,
                "type": kind,
                "state": state,
                "connection": connection,
            }
        )
    return devices


def _device_connected(device):
    if not isinstance(device, dict):
        return False
    return str(device.get("state") or "").lower().startswith("connected")


def _parse_nmcli_addresses(text):
    """Parse ``nmcli -t -f IP4.ADDRESS,IP6.ADDRESS device show`` key:value lines."""
    addresses = {"ipv4": [], "ipv6": []}
    for line in str(text or "").splitlines():
        key, sep, value = line.partition(":")
        if not sep or not value:
            continue
        if key.startswith("IP4.ADDRESS"):
            addresses["ipv4"].append(value)
        elif key.startswith("IP6.ADDRESS"):
            addresses["ipv6"].append(value)
    return addresses


def _parse_nmcli_wifi_list(text):
    """Parse ``nmcli -t -f IN-USE,SSID,SIGNAL device wifi list``."""
    networks = []
    for line in str(text or "").splitlines():
        parts = _nmcli_split(line)
        if len(parts) < 3:
            continue
        try:
            signal = int(parts[2])
        except ValueError:
            signal = None
        networks.append(
            {
                "in_use": parts[0].strip() in ("*", "yes"),
                "ssid": parts[1],
                "signal": signal,
            }
        )
    return networks


def _network_primary_device(devices):
    """Prefer a connected wifi/ethernet device; fall back to the first device."""
    devices = [d for d in devices or () if isinstance(d, dict)]
    connected = [d for d in devices if _device_connected(d)]
    for kind in ("wifi", "ethernet"):
        for device in connected:
            if device.get("type") == kind:
                return device
    if connected:
        return connected[0]
    return devices[0] if devices else None


def _nmcli_available(which=None):
    return bool((which or shutil.which)("nmcli"))


def _connection_editor_available(which=None):
    return bool((which or shutil.which)("nm-connection-editor"))


def _query_network_flyout_state(run=None, which=None):
    """Collect devices, addresses, wifi info and tool availability for the flyout."""
    run = run or _run_nmcli
    which = which or shutil.which
    state = {
        "available": _nmcli_available(which),
        "editor": _connection_editor_available(which),
        "devices": [],
        "primary": None,
        "ipv4": [],
        "ipv6": [],
        "wifi_radio": None,
        "wifi_ssid": None,
        "wifi_signal": None,
    }
    if not state["available"]:
        return state
    devices = _parse_nmcli_device_status(
        run("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status")
    )
    state["devices"] = devices
    primary = _network_primary_device(devices)
    state["primary"] = primary
    if primary is not None and primary.get("device"):
        addresses = _parse_nmcli_addresses(
            run(
                "-t",
                "-f",
                "IP4.ADDRESS,IP6.ADDRESS",
                "device",
                "show",
                primary["device"],
            )
        )
        state["ipv4"] = addresses["ipv4"]
        state["ipv6"] = [
            address
            for address in addresses["ipv6"]
            if not address.lower().startswith("fe80")
        ]
    radio = run("radio", "wifi")
    if radio is not None:
        state["wifi_radio"] = radio.strip().lower() == "enabled"
    if any(
        d.get("type") == "wifi" and _device_connected(d) for d in devices
    ):
        networks = _parse_nmcli_wifi_list(
            run(
                "-t",
                "-f",
                "IN-USE,SSID,SIGNAL",
                "device",
                "wifi",
                "list",
                "--rescan",
                "no",
            )
        )
        active = [network for network in networks if network.get("in_use")]
        if active:
            state["wifi_ssid"] = active[0].get("ssid") or None
            state["wifi_signal"] = active[0].get("signal")
    return state


def _network_flyout_signature(state):
    """Structure fingerprint; a change means the popup rows must be rebuilt."""
    if not isinstance(state, dict):
        return None
    primary = state.get("primary") or {}
    return (
        state.get("available"),
        state.get("editor"),
        state.get("wifi_radio"),
        primary.get("device"),
        primary.get("state"),
        tuple(
            (d.get("device"), d.get("type"), d.get("state"))
            for d in state.get("devices") or ()
        ),
        state.get("wifi_ssid"),
        len(state.get("ipv4") or ()),
        len(state.get("ipv6") or ()),
    )


def _network_state_label(device):
    if not isinstance(device, dict) or not device.get("device"):
        return "No network device"
    return f"{device['device']}  {device.get('state') or 'unknown'}"


def _network_device_line(device):
    device = device if isinstance(device, dict) else {}
    parts = [str(device.get("device") or "net"), str(device.get("state") or "unknown")]
    if device.get("connection"):
        parts.append(str(device["connection"]))
    return "  ".join(parts)


def _network_address_line(label, addresses):
    values = [str(address) for address in addresses or () if address]
    if not values:
        return f"{label}: none"
    text = f"{label}: {values[0]}"
    if len(values) > 1:
        text += f"  +{len(values) - 1}"
    return text


def _wifi_action_label(radio):
    if radio is True:
        return "Disable Wi-Fi"
    if radio is False:
        return "Enable Wi-Fi"
    return "Toggle Wi-Fi"


def _network_popup_lines(state):
    """Flyout rows as dicts: name/text/row/col/span/colour/size/action."""
    state = state if isinstance(state, dict) else {}
    rows = []

    def add(name, text, row, col=0, span=4, colour=PALETTE["FG"], size=10, action=None):
        rows.append(
            {
                "name": name,
                "text": text,
                "row": row,
                "col": col,
                "span": span,
                "colour": colour,
                "size": size,
                "action": action,
            }
        )

    if not state.get("available"):
        add("network_header", "NetworkManager not found", 0, 0, 4, PALETTE["FG"], 12)
        add(
            "network_hint",
            f"Install {NETWORK_PACKAGE} (nmcli) to manage networking",
            1,
            0,
            4,
            PALETTE["FG_MUTED"],
            9,
        )
        return rows

    primary = state.get("primary") or {}
    devices = [d for d in state.get("devices") or () if isinstance(d, dict)]
    add(
        "network_header",
        _network_state_label(primary),
        0,
        0,
        4,
        PALETTE["ACCENT"] if _device_connected(primary) else PALETTE["FG_MUTED"],
        12,
    )
    row = 1
    for index, device in enumerate(devices[:NETWORK_MAX_DEVICE_ROWS]):
        add(f"network_device_{index}", _network_device_line(device), row, 0, 4, PALETTE["FG_DIM"], 9)
        row += 1
    if not devices:
        add("network_empty", "No network devices", row, 0, 4, PALETTE["FG_MUTED"], 9)
        row += 1
    add("network_ipv4", _network_address_line("IPv4", state.get("ipv4")), row, 0, 4, PALETTE["FG"], 9)
    row += 1
    add("network_ipv6", _network_address_line("IPv6", state.get("ipv6")), row, 0, 4, PALETTE["FG"], 9)
    row += 1
    radio = state.get("wifi_radio")
    if state.get("wifi_ssid"):
        signal = state.get("wifi_signal")
        wifi_text = f"Wi-Fi: {state['wifi_ssid']}"
        if signal is not None:
            wifi_text += f"  {signal}%"
    else:
        wifi_text = (
            "Wi-Fi: " + ("on" if radio else ("off" if radio is False else "unknown"))
        )
    add(
        "network_wifi",
        wifi_text,
        row,
        0,
        4,
        PALETTE["ACCENT"] if state.get("wifi_ssid") else PALETTE["FG_DIM"],
        9,
    )
    row += 1
    add("network_action_wifi", _wifi_action_label(radio), row, 0, 4, PALETTE["FG"], 10, action="wifi")
    row += 1
    wired = next((d for d in devices if d.get("type") == "ethernet"), None)
    if wired is not None:
        verb = "Disconnect" if _device_connected(wired) else "Connect"
        add(
            "network_action_wired",
            f"{verb} {wired.get('device')}",
            row,
            0,
            4,
            PALETTE["FG"],
            10,
            action="wired",
        )
        row += 1
    if state.get("editor"):
        add(
            "network_action_editor",
            "Open connection editor",
            row,
            0,
            4,
            PALETTE["FG"],
            10,
            action="editor",
        )
        row += 1
    else:
        add(
            "network_hint_editor",
            f"nm-connection-editor not found (install {NETWORK_EDITOR_PACKAGE})",
            row,
            0,
            4,
            PALETTE["FG_MUTED"],
            9,
        )
        row += 1
    return rows


def _set_wifi_radio(enabled, run=None):
    run = run or _run_nmcli_action
    return run("radio", "wifi", "on" if enabled else "off") is not None


def _set_device_connected(device, connect, run=None):
    if not device:
        return False
    run = run or _run_nmcli_action
    return run("device", "connect" if connect else "disconnect", str(device)) is not None


def _open_connection_editor(which=None, popen=None):
    which = which or shutil.which
    popen = popen or subprocess.Popen
    exe = which("nm-connection-editor")
    if not exe:
        return False
    try:
        popen([exe], start_new_session=True)
        return True
    except Exception:
        logger.debug("nm-connection-editor launch failed", exc_info=True)
        return False


def _apply_network_action(holder, action):
    holder = holder if isinstance(holder, dict) else {}
    state = holder.get("state") or {}
    if action == "wifi":
        radio = state.get("wifi_radio")
        if radio is None:
            # Unknown radio state: refresh instead of guessing. A blind
            # toggle treated None as off and always turned Wi-Fi on.
            _rebuild_network_popup()
            return True
        applied = _set_wifi_radio(not radio)
    elif action == "wired":
        wired = next(
            (d for d in state.get("devices") or () if d.get("type") == "ethernet"),
            None,
        )
        applied = wired is not None and _set_device_connected(
            wired.get("device"), not _device_connected(wired)
        )
    elif action == "editor":
        return _open_connection_editor()
    else:
        applied = False
    if applied:
        _rebuild_network_popup()
    return applied


def _network_action_self_test():
    """Offline assertions for the flyout actions: an unknown radio never toggles."""
    global _set_wifi_radio
    calls = []
    original = _set_wifi_radio
    _set_wifi_radio = lambda enabled, run=None: calls.append(enabled) or True
    try:
        assert _apply_network_action({"state": {"wifi_radio": None}}, "wifi") is True
        assert calls == [], calls
        _apply_network_action({"state": {"wifi_radio": False}}, "wifi")
        assert calls == [True], calls
        _apply_network_action({"state": {"wifi_radio": True}}, "wifi")
        assert calls == [True, False], calls
    finally:
        _set_wifi_radio = original
    return True


def _update_network_flyout(holder, state):
    """Push polled values into an open flyout without rebuilding its rows."""
    popup = holder.get("popup") if isinstance(holder, dict) else None
    if not _popup_is_active(popup) or not isinstance(state, dict):
        return False
    names = set((holder.get("controls") or {}).keys())
    updates = {
        row["name"]: row["text"]
        for row in _network_popup_lines(state)
        if row["name"] in names
    }
    try:
        popup.update_controls(**updates)
    except Exception:
        logger.debug("network flyout update failed", exc_info=True)
        return False
    holder["state"] = state
    return True


class NetworkFlyout(Flyout):
    """Network flyout: device states, addresses, wifi info and action rows."""

    KIND = "network"
    COLS = 4
    WIDTH = NETWORK_POPUP_WIDTH
    ROW_HEIGHT = NETWORK_ROW_HEIGHT
    POLL_INTERVAL = NETWORK_POLL_INTERVAL

    def ready(self):
        return PopupGridLayout is not None and PopupText is not None

    def query_state(self):
        return _query_network_flyout_state()

    def signature(self, state):
        return _network_flyout_signature(state)

    def lines(self, state):
        """Rows as dicts: name/text/row/col/span/colour/size/action."""
        return _network_popup_lines(state)

    def apply_update(self, state):
        return _update_network_flyout(self.holder, state)

    def on_action(self, action, value=None):
        return _apply_network_action(self.holder, action)


def _rebuild_network_popup():
    """Reopen the flyout with the same anchor after a structural change."""
    flyout = ui_flyout.active_flyout()
    if not isinstance(flyout, NetworkFlyout):
        return False
    return flyout.rebuild()


def _show_network_popup(widget):
    """Open or close the network flyout (thin wrapper over NetworkFlyout).

    Cross-close goes through the single ``ui_flyout`` registry (T158).
    """
    active = ui_flyout.active_flyout()
    if isinstance(active, NetworkFlyout) and active.is_open():
        active.close()
        return True
    if active is not None:
        ui_flyout.close_active_flyout()
    return NetworkFlyout(widget).open()


class SysNetwork(widget_base.InLoopPollText):
    """Single sysfs network readout: Wi-Fi/Ethernet/VPN glyph with status fallback."""

    SYSFS = "/sys/class/net"
    VPN_PREFIXES = ("tun", "tap", "wg", "vpn", "ppp", "tailscale", "zt")
    VIRTUAL_PREFIXES = ("docker", "br-", "veth", "virbr", "vmnet", "bond", "dummy")
    GLYPHS = {
        "wifi": "\uf1eb",
        "ethernet": "\U000f0200",
        "vpn": "\uf023",
        "offline": "\uf127",
    }

    def __init__(self, interface=None, **config):
        config.setdefault("font", PALETTE["FONT"])
        config.setdefault("fontsize", 10)
        config.setdefault("background", PALETTE["TRANSPARENT"])
        config.setdefault("foreground", PALETTE["FG"])
        config.setdefault("padding", 4)
        config.setdefault("update_interval", 30)
        self.interface = interface
        super().__init__("NET --", **config)

    def _read(self, device, name):
        try:
            with open(os.path.join(self.SYSFS, device, name), "r", encoding="utf-8") as fh:
                return fh.read().strip()
        except (OSError, TypeError):
            return None

    def _interfaces(self):
        try:
            names = sorted(
                name for name in os.listdir(self.SYSFS)
                if os.path.isdir(os.path.join(self.SYSFS, name))
            )
        except OSError:
            return []
        if self.interface:
            return [name for name in names if name == self.interface]
        return names

    def _source_kind(self, name, device_type):
        if name == "lo" or device_type == "772":
            return None
        if name.startswith(self.VPN_PREFIXES):
            return "vpn"
        if (
            os.path.isdir(os.path.join(self.SYSFS, name, "wireless"))
            or name.startswith(("wl", "wifi", "wlan"))
        ):
            return "wifi"
        if name.startswith(self.VIRTUAL_PREFIXES):
            return None
        if device_type == "1" or name.startswith(("eth", "en")):
            return "ethernet"
        return None

    def _interface_up(self, name, kind):
        state = (self._read(name, "operstate") or "").lower()
        if state == "up":
            return True
        if state in ("down", "dormant", "lowerlayerdown", "notpresent", "testing"):
            return False
        if self._read(name, "carrier") == "1":
            return True
        if state == "unknown" and kind == "vpn":
            raw = self._read(name, "flags") or ""
            try:
                return bool(int(raw, 16) & 0x1)
            except ValueError:
                return False
        return False

    def _probe(self):
        present = {}
        active = {}
        for name in self._interfaces():
            kind = self._source_kind(name, self._read(name, "type") or "")
            if kind is None:
                continue
            present[kind] = True
            if self._interface_up(name, kind):
                active[kind] = True
        for kind in ("vpn", "wifi", "ethernet"):
            if active.get(kind):
                return kind, True
        for kind in ("vpn", "wifi", "ethernet"):
            if present.get(kind):
                return kind, False
        return None, False

    def poll(self):
        kind, up = self._probe()
        if kind is None:
            return "NET --"
        return f"NET {kind} {'up' if up else 'down'}"

    def calculate_length(self):
        return int(self.padding * 2 + 24)

    def draw(self):
        try:
            self.drawer.clear(self.background or PALETTE["TRANSPARENT"])
        except Exception:
            pass
        text = getattr(self, "text", "") or ""
        kind = "offline"
        for candidate in ("wifi", "ethernet", "vpn"):
            if candidate in text:
                kind = candidate
                break
        up = " up" in text
        glyph = self.GLYPHS.get(kind, self.GLYPHS["offline"])
        colour = self.foreground if up else PALETTE["FG_MUTED"]
        layout = None
        try:
            layout = self.drawer.textlayout(glyph, colour, self.font, 16, None, wrap=False)
            cx = float(self.width) / 2.0
            cy = float(self.height) / 2.0
            layout.draw(cx - layout.width / 2.0, cy - layout.height / 2.0)
        except Exception:
            logger.debug("SysNetwork: icon draw failed", exc_info=True)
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


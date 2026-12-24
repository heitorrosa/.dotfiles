"""Volume: the one home for parsing, pactl commands and the volume flyout.

config.py keeps the ``VolumeFlyout`` declaration and the widget wiring and
imports the logic from here; dock.py inherits :class:`VolumeIconMixin` for the
bar volume item; osd.py imports the pure parsers from here.
"""

import re
import subprocess
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

try:  # pragma: no cover - libqtile is absent in standalone OSD use
    from libqtile.log_utils import logger
except Exception:  # pragma: no cover
    import logging

    logger = logging.getLogger("volume")

try:  # pragma: no cover - qtile-extras is optional
    from qtile_extras.popup.toolkit import PopupSlider
except Exception:  # pragma: no cover
    PopupSlider = None


# Icons, layout and palette used by the volume flyout rows.
VOLUME_ICON = "\uf028"
MUTE_ICON = "\uf026"
CHECK_ICON = "\uf00c"
APPS_OPEN_ICON = "\uf0d7"
APPS_CLOSED_ICON = "\uf0da"
VOLUME_ROW_HEIGHT = 26
VOLUME_MAX_DEVICE_ROWS = 5
VOLUME_MAX_STREAM_ROWS = 6
VOLUME_POLL_INTERVAL = 1.0
PACTL_TIMEOUT = 0.2

# Default row palette; config.py passes its rice palette explicitly.
PALETTE = {
    "fg": "#f2eee8",
    "fg_dim": "#b3aba0",
    "fg_muted": "#8a8276",
    "accent": "#d2b48c",
}

_PACTL_VOLUME_RE = re.compile(r"(\d+)%")
_WPCTL_VOLUME_RE = re.compile(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)")


# ---------------------------------------------------------------------------
# Pure parsing (shared by config.py, dock.py and osd.py)


def parse_pactl_volume(text):
    """First percentage in ``pactl get-sink-volume`` output, clamped to 0..100."""
    if not text:
        return None
    match = _PACTL_VOLUME_RE.search(str(text))
    if not match:
        return None
    return max(0, min(100, int(match.group(1))))


def parse_pactl_mute(text):
    """True/False from ``pactl get-sink-mute`` output; None when unreadable."""
    if text is None:
        return None
    lowered = str(text).strip().lower()
    if not lowered:
        return None
    if "yes" in lowered:
        return True
    if "no" in lowered:
        return False
    if lowered.endswith(("1", "true")):
        return True
    if lowered.endswith(("0", "false")):
        return False
    return None


def clamp_percent(value):
    """Clamp a percentage to 0..100; unparsable values are None."""
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, min(100, number))


def parse_wpctl_volume(text):
    """Parse ``wpctl get-volume`` output into ``(percent, muted)``.

    Example inputs: ``Volume: 0.50`` and ``Volume: 0.42 [MUTED]``.
    """
    if not text:
        return None, False
    upper = str(text).upper()
    muted = "[MUTED]" in upper or bool(re.search(r"\bMUTED\b", upper))
    match = _WPCTL_VOLUME_RE.search(str(text))
    if not match:
        return None, muted
    try:
        value = Decimal(match.group(1)) * 100
        percent = int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None, muted
    return clamp_percent(percent), muted


# ---------------------------------------------------------------------------
# Default sink via pactl


def _run_pactl_raw(*args):
    """Run pactl with the shared short timeout; raises like subprocess.run."""
    return subprocess.run(
        ["pactl", *args],
        capture_output=True,
        text=True,
        timeout=PACTL_TIMEOUT,
        check=False,
    )


def run_pactl(*args):
    """Run one pactl command; stdout on success, None when unavailable.

    The timeout is short on purpose: pactl runs on Qtile's event loop, so a
    hung pipewire must not freeze the WM for seconds.
    """
    try:
        result = _run_pactl_raw(*args)
    except Exception:
        logger.debug("pactl %s failed", " ".join(args), exc_info=True)
        return None
    if result.returncode != 0:
        logger.debug("pactl %s exited %s", " ".join(args), result.returncode)
        return None
    return result.stdout or ""


def query_pactl_volume_mute(run=None):
    """(volume, muted) from a pactl runner; None fields when unknown."""
    run = run or run_pactl
    volume = parse_pactl_volume(run("get-sink-volume", "@DEFAULT_SINK@"))
    muted = parse_pactl_mute(run("get-sink-mute", "@DEFAULT_SINK@"))
    return volume, muted


def query_volume_state(widget=None):
    """Current default-sink volume/mute, falling back to the widget state."""
    volume, muted = query_pactl_volume_mute()
    if volume is None and widget is not None:
        volume = clamp_percent(getattr(widget, "_volume", None))
    if muted is None and widget is not None:
        muted = bool(getattr(widget, "_muted", False))
    return volume if volume is not None else 0, bool(muted)


def set_default_sink_volume(value):
    percent = clamp_percent(value)
    if percent is None:
        return None
    if run_pactl("set-sink-volume", "@DEFAULT_SINK@", f"{percent}%") is None:
        return None
    return percent


def volume_popup_label(volume, muted):
    percent = clamp_percent(volume)
    text = f"Volume {percent if percent is not None else 0}%"
    if muted:
        text += " (muted)"
    return text


def sync_dock_volume(widget, volume=None, muted=None):
    if widget is None:
        return
    try:
        if volume is not None:
            widget._volume = int(volume)
        if muted is not None:
            widget._muted = bool(muted)
    except Exception:
        return
    try:
        refresh = getattr(widget, "refresh", None)
        if callable(refresh):
            refresh()
            return
        redraw = getattr(widget, "_redraw", None)
        if callable(redraw):
            redraw()
    except Exception:
        logger.debug("volume widget refresh failed", exc_info=True)


# ---------------------------------------------------------------------------
# Devices, streams and flyout state


def parse_short_devices(text):
    """Parse ``pactl list short sinks|sources`` into ``{index, name}`` dicts."""
    devices = []
    for line in str(text or "").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            index = int(parts[0])
        except ValueError:
            continue
        name = parts[1]
        if name.endswith(".monitor"):
            continue
        devices.append({"index": index, "name": name})
    return devices


def parse_pactl_default(text):
    """Parse ``pactl info`` into ``{sink: name, source: name}``."""
    defaults = {}
    for line in str(text or "").splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip().lower()
        if key == "default sink":
            defaults["sink"] = value.strip()
        elif key == "default source":
            defaults["source"] = value.strip()
    return defaults


def parse_pactl_sinks(text):
    """Parse ``pactl list sinks`` into device dicts plus ``{name: (volume, muted)}``.

    One ``pactl list sinks`` call replaces the former short-sink listing and the
    separate ``get-sink-volume``/``get-sink-mute`` queries for the default sink.
    """
    devices = []
    states = {}
    for block in re.split(r"(?m)^(?=Sink #)", str(text or "")):
        index = re.search(r"(?m)^Sink #(\d+)", block)
        name = re.search(r"(?m)^\s*Name:\s*(.+?)\s*$", block)
        if not index or not name:
            continue
        device_name = name.group(1)
        if not device_name or device_name.endswith(".monitor"):
            continue
        devices.append({"index": int(index.group(1)), "name": device_name})
        volume = re.search(r"(?m)^\s*Volume:.*$", block)
        muted = re.search(r"(?m)^\s*Mute:\s*(\S+)", block)
        states[device_name] = (
            parse_pactl_volume(volume.group(0)) if volume else None,
            parse_pactl_mute(muted.group(1)) if muted else None,
        )
    return devices, states


def parse_sink_inputs(text):
    """Parse ``pactl list sink-inputs`` into playback stream dicts."""
    streams = []
    current = None
    for line in str(text or "").splitlines():
        stripped = line.strip()
        match = re.match(r"Sink Input #(\d+)", stripped)
        if match:
            current = {
                "index": int(match.group(1)),
                "app": None,
                "media": None,
                "volume": None,
                "muted": None,
            }
            streams.append(current)
            continue
        if current is None:
            continue
        if stripped.startswith("Volume:"):
            current["volume"] = parse_pactl_volume(stripped)
        elif stripped.startswith("Mute:"):
            current["muted"] = parse_pactl_mute(stripped)
        elif stripped.startswith("application.name") or stripped.startswith("media.name"):
            key, _, value = stripped.partition("=")
            value = value.strip().strip('"')
            if not value:
                continue
            if key.strip() == "application.name":
                current["app"] = value
            elif current["media"] is None:
                current["media"] = value
    result = []
    for stream in streams:
        result.append(
            {
                "index": stream["index"],
                "app": stream["app"] or stream["media"] or f"Stream {stream['index']}",
                "volume": stream["volume"] if stream["volume"] is not None else 0,
                "muted": bool(stream["muted"]),
            }
        )
    return result


def query_volume_flyout_state(widget=None):
    """Collect sinks, sources, streams and volumes for the volume flyout."""
    defaults = parse_pactl_default(run_pactl("info"))
    sinks, sink_states = parse_pactl_sinks(run_pactl("list", "sinks"))
    sources = parse_short_devices(run_pactl("list", "short", "sources"))
    streams = parse_sink_inputs(run_pactl("list", "sink-inputs"))
    # The default sink is queried once: volume and mute share the sinks output.
    sink_state = sink_states.get(defaults.get("sink"))
    if sink_state is None and sinks:
        sink_state = sink_states.get(sinks[0]["name"])
    volume, muted = sink_state or (None, None)
    if volume is None and widget is not None:
        volume = clamp_percent(getattr(widget, "_volume", None))
    if muted is None and widget is not None:
        muted = bool(getattr(widget, "_muted", False))
    source_volume = parse_pactl_volume(
        run_pactl("get-source-volume", "@DEFAULT_SOURCE@")
    )
    default_source = defaults.get("source")
    if (not default_source or default_source.startswith("@")) and len(sources) == 1:
        default_source = sources[0]["name"]
    return {
        "sink_volume": volume if volume is not None else 0,
        "sink_muted": bool(muted),
        "source_volume": source_volume if source_volume is not None else 0,
        "default_sink": defaults.get("sink"),
        "default_source": default_source,
        "sinks": sinks,
        "sources": sources,
        "streams": streams,
    }


def volume_flyout_signature(state):
    """Structure fingerprint; a change means the popup rows must be rebuilt."""
    if not isinstance(state, dict):
        return None
    return (
        state.get("default_sink"),
        state.get("default_source"),
        tuple(d.get("name") for d in state.get("sinks") or ()),
        tuple(d.get("name") for d in state.get("sources") or ()),
        tuple((s.get("index"), s.get("app")) for s in state.get("streams") or ()),
    )


def volume_stream_rows(streams):
    """Map parsed streams to app-mixer rows (label + slider value)."""
    rows = []
    for stream in streams or ():
        rows.append(
            {
                "index": stream.get("index"),
                "label": str(stream.get("app") or "Application"),
                "value": clamp_percent(stream.get("volume")) or 0,
                "muted": bool(stream.get("muted")),
            }
        )
    return rows


def short_device_name(name):
    text = str(name or "")
    for prefix in ("alsa_output.", "alsa_input."):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    if len(text) > 30:
        text = text[:29] + "..."
    return text or "Device"


def short_app_name(name):
    text = str(name or "").strip() or "Application"
    if len(text) > 16:
        text = text[:15] + "..."
    return text


# ---------------------------------------------------------------------------
# Volume commands


def set_sink_mute(muted):
    if run_pactl("set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0") is None:
        return None
    return bool(muted)


def set_source_volume(value):
    percent = clamp_percent(value)
    if percent is None:
        return None
    if run_pactl("set-source-volume", "@DEFAULT_SOURCE@", f"{percent}%") is None:
        return None
    return percent


def set_sink_input_volume(index, value):
    percent = clamp_percent(value)
    if index is None or percent is None:
        return None
    if run_pactl("set-sink-input-volume", str(index), f"{percent}%") is None:
        return None
    return percent


def set_default_device(kind, name):
    if not name:
        return False
    if kind == "sink":
        command = "set-default-sink"
    elif kind == "source":
        command = "set-default-source"
    else:
        return False
    return run_pactl(command, str(name)) is not None


def toggle_volume_icon(holder, widget=None):
    """Windows-style mute: mute zeroes the slider and remembers the level."""
    holder = holder if isinstance(holder, dict) else {}
    volume, muted = query_volume_state(widget)
    if muted:
        restore = holder.get("mute_memory")
        set_sink_mute(False)
        if restore:
            set_default_sink_volume(restore)
        holder["mute_memory"] = None
    else:
        holder["mute_memory"] = volume
        set_sink_mute(True)
        set_default_sink_volume(0)
    new_volume, new_muted = query_volume_state(widget)
    sync_dock_volume(widget, new_volume, new_muted)
    return new_volume, new_muted


# ---------------------------------------------------------------------------
# Live flyout updates


def volume_control_dragging(holder, name):
    control = (holder.get("controls") or {}).get(name) if isinstance(holder, dict) else None
    return bool(getattr(control, "_drag", False))


def any_volume_slider_dragging(holder):
    if PopupSlider is None or not isinstance(holder, dict):
        return False
    for control in (holder.get("controls") or {}).values():
        if isinstance(control, PopupSlider) and getattr(control, "_drag", False):
            return True
    return False


def update_volume_flyout(holder, state):
    """Push polled values into an open flyout without rebuilding its rows."""
    popup = holder.get("popup") if isinstance(holder, dict) else None
    # Local import keeps this module importable without libqtile (standalone OSD).
    from .flyout import popup_is_active

    if not popup_is_active(popup) or not isinstance(state, dict):
        return False
    previous = holder.get("state") or {}
    volume = clamp_percent(state.get("sink_volume")) or 0
    muted = bool(state.get("sink_muted"))
    updates = {
        "volume_label": volume_popup_label(volume, muted),
        "volume_icon": MUTE_ICON if muted else VOLUME_ICON,
    }
    if not volume_control_dragging(holder, "volume_slider"):
        updates["volume_slider"] = volume
    source_volume = clamp_percent(state.get("source_volume"))
    if source_volume is not None and not volume_control_dragging(holder, "source_slider"):
        updates["source_slider"] = source_volume
    streams = (state.get("streams") or ())[:VOLUME_MAX_STREAM_ROWS]
    for index, stream in enumerate(streams):
        slider_name = f"app_slider_{index}"
        if not volume_control_dragging(holder, slider_name):
            updates[slider_name] = clamp_percent(stream.get("volume")) or 0
        updates[f"app_name_{index}"] = short_app_name(stream.get("app"))
    try:
        popup.update_controls(**updates)
    except Exception:
        logger.debug("volume flyout update failed", exc_info=True)
        return False
    if (
        volume != (clamp_percent(previous.get("sink_volume")) or 0)
        or muted != bool(previous.get("sink_muted"))
    ):
        sync_dock_volume(holder.get("widget"), volume, muted)
    holder["state"] = state
    return True


# ---------------------------------------------------------------------------
# Slider actions


def apply_sink_volume(holder, widget, value):
    percent = set_default_sink_volume(value)
    if percent is None:
        return None
    holder["mute_memory"] = None
    _unused, muted = query_volume_state(widget)
    if muted:
        set_sink_mute(False)
        muted = False
    sync_dock_volume(widget, percent, muted)
    update_volume_flyout(holder, query_volume_flyout_state(widget))
    return percent


def apply_source_volume(holder, widget, value):
    percent = set_source_volume(value)
    if percent is None:
        return None
    update_volume_flyout(holder, query_volume_flyout_state(widget))
    return percent


def apply_stream_volume(holder, index, value):
    percent = set_sink_input_volume(index, value)
    if percent is None:
        return None
    update_volume_flyout(holder, query_volume_flyout_state(holder.get("widget")))
    return percent


# ---------------------------------------------------------------------------
# Rows


def volume_popup_rows(state, expanded=False, palette=None):
    """Volume flyout rows as dicts: name/kind/text/value/row/col/span/colour/size/action."""
    state = state if isinstance(state, dict) else {}
    palette = palette if isinstance(palette, dict) else {}
    fg = palette.get("fg", PALETTE["fg"])
    fg_dim = palette.get("fg_dim", PALETTE["fg_dim"])
    fg_muted = palette.get("fg_muted", PALETTE["fg_muted"])
    accent = palette.get("accent", PALETTE["accent"])
    rows = []

    def add(name, text, row, col=0, span=1, colour=fg, size=10,
            action=None, kind="text", value=None):
        rows.append({
            "name": name,
            "kind": kind,
            "text": text,
            "value": value,
            "row": row,
            "col": col,
            "span": span,
            "colour": colour,
            "size": size,
            "action": action,
        })

    volume = clamp_percent(state.get("sink_volume")) or 0
    muted = bool(state.get("sink_muted"))
    row = 0
    add("volume_icon", MUTE_ICON if muted else VOLUME_ICON, row, 0, 1, accent, 13, "mute")
    add("volume_label", volume_popup_label(volume, muted), row, 1, 2)
    row += 1
    add("volume_slider", "", row, 0, 3, action="sink_volume", kind="slider", value=volume)
    row += 1

    def _device_section(title, kind, devices, default):
        nonlocal row
        add(f"{kind}_header", title, row, 0, 3, fg_dim, 9)
        row += 1
        shown = list(devices or ())[:VOLUME_MAX_DEVICE_ROWS]
        if not shown:
            add(f"{kind}_empty", f"No {kind} devices", row, 0, 3, fg_muted, 9)
            row += 1
        for index, device in enumerate(shown):
            name = device.get("name") or ""
            action = ("device", kind, name)
            add(f"{kind}_mark_{index}", CHECK_ICON if name == default else "",
                row, 0, 1, accent, 10, action)
            add(f"{kind}_name_{index}", short_device_name(name),
                row, 1, 2, action=action)
            row += 1
        overflow = len(devices or ()) - len(shown)
        if overflow > 0:
            add(f"{kind}_overflow", f"+{overflow} more", row, 1, 2, fg_muted, 9)
            row += 1

    _device_section("Output", "sink", state.get("sinks"), state.get("default_sink"))
    _device_section("Input", "source", state.get("sources"), state.get("default_source"))
    if state.get("sources"):
        add("source_volume_label", "Mic", row, 0, 1)
        add("source_slider", "", row, 1, 2, kind="slider",
            value=clamp_percent(state.get("source_volume")) or 0,
            action="source_volume")
        row += 1
    add("apps_toggle", f"{APPS_OPEN_ICON if expanded else APPS_CLOSED_ICON} Applications",
        row, 0, 3, fg if expanded else fg_dim, 10, "apps")
    row += 1
    if expanded:
        streams = volume_stream_rows(state.get("streams"))
        shown = streams[:VOLUME_MAX_STREAM_ROWS]
        if not shown:
            add("apps_empty", "No applications playing", row, 0, 3, fg_muted, 9)
            row += 1
        for index, stream in enumerate(shown):
            add(f"app_name_{index}", short_app_name(stream.get("label")), row, 0, 1)
            add(f"app_slider_{index}", "", row, 1, 2, kind="slider",
                value=stream.get("value"),
                action=("stream", stream.get("index")))
            row += 1
        overflow = len(streams) - len(shown)
        if overflow > 0:
            add("apps_overflow", f"+{overflow} more", row, 0, 3, fg_muted, 9)
            row += 1
    return rows


# ---------------------------------------------------------------------------
# Dock volume item


class VolumeIconMixin:
    """Dock volume item: pactl access, wheel adjust, mute toggle and glyph.

    The host widget provides ``_focused_window_fullscreen()``, ``_redraw()``,
    ``_auto_hidden`` and the ``_volume``/``_muted``/``_pactl_warned`` state.
    """

    def _pactl(self, *args):
        cmd = ["pactl", *args]
        try:
            res = _run_pactl_raw(*args)
        except Exception as exc:
            if not self._pactl_warned:
                self._pactl_warned = True
                logger.warning("DockWidget: pactl unavailable (%s); volume controls disabled", exc)
            return None
        if res.returncode != 0 and not self._pactl_warned:
            self._pactl_warned = True
            logger.warning(
                "DockWidget: pactl failed (%s): %s",
                " ".join(cmd),
                (res.stderr or "").strip(),
            )
        return res

    def _query_volume_state(self):
        def _run(*args):
            res = self._pactl(*args)
            if res is None or res.returncode != 0:
                return None
            return res.stdout or ""

        return query_pactl_volume_mute(_run)

    def _initial_volume_query(self):
        if getattr(self, "finalized", False) or not self.volume_enabled:
            return
        try:
            volume, muted = self._query_volume_state()
            changed = False
            if volume is not None and volume != self._volume:
                self._volume = volume
                changed = True
            if muted is not None and muted != self._muted:
                self._muted = muted
                changed = True
            if changed and not self._auto_hidden:
                self._redraw()
        except Exception:
            logger.exception("DockWidget: initial volume query failed")

    def _adjust_volume(self, delta):
        if self._focused_window_fullscreen():
            return
        res = self._pactl("set-sink-volume", "@DEFAULT_SINK@", f"{int(delta):+d}%")
        if res is None or res.returncode != 0:
            return
        volume, muted = self._query_volume_state()
        if volume is None and self._volume is not None:
            volume = max(0, min(100, int(round(self._volume)) + int(delta)))
        if volume is not None:
            self._volume = volume
        if muted is not None:
            self._muted = muted
        self._redraw()

    def _toggle_mute(self):
        if self._focused_window_fullscreen():
            return
        res = self._pactl("set-sink-mute", "@DEFAULT_SINK@", "toggle")
        if res is None or res.returncode != 0:
            return
        volume, muted = self._query_volume_state()
        if volume is not None:
            self._volume = volume
        if muted is not None:
            self._muted = muted
        else:
            self._muted = not self._muted
        self._redraw()

    def _volume_glyph(self):
        """Icon for the volume item: muted glyph when muted, else volume."""
        return self.mute_glyph if self._muted else self.volume_glyph

"""Standalone volume/brightness OSD popup for Qtile (X11, no new packages).

Public API::

    import osd

    # config.py key bindings (lazy.function passes qtile first; both call styles work)
    Key(..., lazy.function(osd.show_volume, -5))
    Key(..., lazy.function(osd.show_volume, 5))
    Key(..., lazy.function(osd.show_brightness, -5))
    Key(..., lazy.function(osd.show_brightness, 5))
    # Direct style also works and falls back to a transient X11 window:
    osd.show_volume(5)

    osd.get_volume_state()       # VolumeState(percent, muted)
    osd.get_brightness_state()   # BrightnessState(percent, device)

The OSD prefers ``qtile_extras.popup.toolkit.PopupRelativeLayout`` when a
Qtile instance is available.  If qtile-extras is missing, no Qtile instance is
passed, or popup creation fails, it launches a tiny dependency-free X11 window
via ctypes/libX11.  Every popup auto-closes after ``OSD_TIMEOUT`` seconds and
failures are logged without raising.

Volume uses ``pactl`` when available (``set-sink-volume @DEFAULT_SINK@ +N%``,
``get-sink-volume``/``get-sink-mute``) and falls back to ``wpctl``.  Brightness
reads/writes ``/sys/class/backlight/<dev>/{brightness,max_brightness}`` and
falls back to ``brightnessctl`` when sysfs is not writable (for example after
group membership changes).

Parsing helpers (``parse_pactl_volume``, ``parse_pactl_mute``,
``parse_wpctl_volume``, ``parse_brightness_percent``) and
``compute_brightness_target`` are pure functions; ``python3 osd.py --self-test``
exercises them offline with fake strings and a temporary backlight tree.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import NamedTuple, Optional

try:  # pragma: no cover - depends on the live Qtile session
    from libqtile.log_utils import logger
except Exception:  # pragma: no cover
    import logging

    logger = logging.getLogger("osd")

try:  # pragma: no cover - qtile-extras is optional
    from qtile_extras.popup.toolkit import PopupRelativeLayout, PopupText
except Exception:  # pragma: no cover
    PopupRelativeLayout = None
    PopupText = None


__all__ = [
    "VolumeState",
    "BrightnessState",
    "show_volume",
    "show_brightness",
    "get_volume_state",
    "get_brightness_state",
    "get_volume",
    "get_brightness",
    "apply_volume_delta",
    "apply_brightness_delta",
    "parse_pactl_volume",
    "parse_pactl_mute",
    "parse_wpctl_volume",
    "parse_brightness_percent",
    "compute_brightness_target",
    "pick_backlight_device",
    "clamp_percent",
]


class VolumeState(NamedTuple):
    percent: Optional[int]
    muted: bool


class BrightnessState(NamedTuple):
    percent: Optional[int]
    device: Optional[str]


# Visual tokens match config.py / switcher.py.
BG = "#1a1714"
BORDER = "#4a4035"
ACCENT = "#d2b48c"
FG = "#f2eee8"
TRACK = "#2f2822"
FONT = "JetBrainsMono Nerd Font"
FONTSIZE = 12
OSD_WIDTH = 240
OSD_HEIGHT = 76
OSD_TIMEOUT = 1.5

CMD_TIMEOUT = 2.0
BACKLIGHT_ROOT = "/sys/class/backlight"
_PREFERRED_BACKLIGHT = ("intel_backlight", "amdgpu_bl0", "amdgpu_bl1", "acpi_video0")

_PACTL_VOLUME_RE = re.compile(r"(\d+)%")
_PACTL_MUTE_RE = re.compile(r"Mute:\s*(yes|no)", re.IGNORECASE)
_WPCTL_VOLUME_RE = re.compile(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)")

_active_popup = None
_fallback_proc = None


# ---------------------------------------------------------------------------
# Pure parsing / arithmetic helpers (offline-testable, no floats required)


def clamp_percent(value):
    """Clamp an integer percentage to 0..100 (None stays None)."""
    if value is None:
        return None
    return max(0, min(100, int(value)))


def parse_pactl_volume(text):
    """Return the first percentage in ``pactl get-sink-volume`` output."""
    if not text:
        return None
    match = _PACTL_VOLUME_RE.search(text)
    if not match:
        return None
    try:
        return clamp_percent(int(match.group(1)))
    except ValueError:
        return None


def parse_pactl_mute(text):
    """Return True for ``Mute: yes``; malformed/empty output means False."""
    if not text:
        return False
    match = _PACTL_MUTE_RE.search(text)
    return bool(match and match.group(1).lower() == "yes")


def parse_wpctl_volume(text):
    """Parse ``wpctl get-volume`` output into ``(percent, muted)``.

    Example inputs: ``Volume: 0.50`` and ``Volume: 0.42 [MUTED]``.
    """
    if not text:
        return None, False
    muted = "[MUTED]" in text.upper() or bool(
        re.search(r"\bMUTED\b", text.upper())
    )
    match = _WPCTL_VOLUME_RE.search(text)
    if not match:
        return None, muted
    try:
        value = Decimal(match.group(1)) * 100
        percent = int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None, muted
    return clamp_percent(percent), muted


def parse_brightness_percent(raw, maximum):
    """Convert sysfs raw/max brightness to a rounded 0..100 percentage."""
    try:
        raw_i = int(raw)
        max_i = int(maximum)
    except (TypeError, ValueError):
        return None
    if max_i <= 0:
        return None
    raw_i = max(0, min(max_i, raw_i))
    # Integer half-up rounding avoids float edge cases near .5%.
    return max(0, min(100, (raw_i * 100 + max_i // 2) // max_i))


def _coerce_delta(value):
    """Normalise a user delta to int (or Decimal for fractional input)."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else value
    if isinstance(value, float):
        return int(value) if value.is_integer() else Decimal(str(value))
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            if re.fullmatch(r"[+-]?\d+", text):
                return int(text)
            dec = Decimal(text)
            return int(dec) if dec == dec.to_integral_value() else dec
        except InvalidOperation:
            return 0
    return 0


def _as_decimal(value):
    delta = _coerce_delta(value)
    if isinstance(delta, Decimal):
        return delta
    return Decimal(int(delta))


def _fmt_delta(delta):
    delta = _coerce_delta(delta)
    if isinstance(delta, int):
        return f"{delta:+d}%"
    return f"{delta:+f}%"


def _wpctl_delta_arg(delta):
    delta = _coerce_delta(delta)
    if isinstance(delta, Decimal):
        amount = format(abs(delta).normalize(), "f")
    else:
        amount = str(abs(int(delta)))
    suffix = "+" if delta >= 0 else "-"
    return f"{amount}%{suffix}"


def compute_brightness_target(raw, maximum, delta):
    """Apply a percentage-point delta to raw brightness, clamped to [0, max]."""
    try:
        raw_i = int(raw)
        max_i = int(maximum)
    except (TypeError, ValueError):
        return None
    if max_i <= 0:
        return None
    step = (_as_decimal(delta) * Decimal(max_i) / Decimal(100)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    target = raw_i + int(step)
    return max(0, min(max_i, target))


# ---------------------------------------------------------------------------
# Command helpers


def _run_cmd(cmd):
    """Run a short command without blocking on stdin or raising."""
    try:
        return subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=CMD_TIMEOUT,
            check=False,
        )
    except Exception as exc:  # pragma: no cover - environment dependent
        logger.debug("osd: command failed (%s): %s", cmd[0] if cmd else "?", exc)
        return None


def _which(name):
    try:
        return shutil.which(name)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Volume via pactl, then wpctl fallback


def apply_volume_delta(delta):
    """Adjust default sink volume by percentage points; True on success."""
    delta = _coerce_delta(delta)
    if delta == 0:
        return True

    pactl = _which("pactl")
    if pactl:
        res = _run_cmd(
            [pactl, "set-sink-volume", "@DEFAULT_SINK@", _fmt_delta(delta)]
        )
        if res is not None and res.returncode == 0:
            return True

    wpctl = _which("wpctl")
    if wpctl:
        res = _run_cmd(
            [
                wpctl,
                "set-volume",
                "-l",
                "1.0",
                "@DEFAULT_AUDIO_SINK@",
                _wpctl_delta_arg(delta),
            ]
        )
        if res is not None and res.returncode == 0:
            return True
    return False


def _pactl_volume_state():
    pactl = _which("pactl")
    if not pactl:
        return None
    vol = _run_cmd([pactl, "get-sink-volume", "@DEFAULT_SINK@"])
    if vol is None or vol.returncode != 0:
        return None
    percent = parse_pactl_volume(vol.stdout)
    if percent is None:
        return None
    muted = False
    mute = _run_cmd([pactl, "get-sink-mute", "@DEFAULT_SINK@"])
    if mute is not None and mute.returncode == 0:
        muted = parse_pactl_mute(mute.stdout)
    return VolumeState(percent, muted)


def _wpctl_volume_state():
    wpctl = _which("wpctl")
    if not wpctl:
        return None
    res = _run_cmd([wpctl, "get-volume", "@DEFAULT_AUDIO_SINK@"])
    if res is None or res.returncode != 0:
        return None
    percent, muted = parse_wpctl_volume(res.stdout)
    if percent is None:
        return None
    return VolumeState(percent, muted)


def get_volume_state():
    """Return current default-sink ``VolumeState(percent, muted)``."""
    for probe in (_pactl_volume_state, _wpctl_volume_state):
        try:
            state = probe()
        except Exception:  # pragma: no cover - defensive
            logger.debug("osd: volume probe failed", exc_info=True)
            state = None
        if state is not None:
            return state
    return VolumeState(None, False)


def get_volume():
    """Alias for :func:`get_volume_state`."""
    return get_volume_state()


# ---------------------------------------------------------------------------
# Brightness via /sys/class/backlight, brightnessctl permission fallback


def _read_int_file(path):
    try:
        with open(path, "r", encoding="ascii") as handle:
            return int(handle.read().strip())
    except (OSError, ValueError):
        return None


def pick_backlight_device(root=None):
    """Return a usable backlight device name under root, or None."""
    root = BACKLIGHT_ROOT if root is None else root
    try:
        names = sorted(
            name
            for name in os.listdir(root)
            if os.path.isdir(os.path.join(root, name))
        )
    except OSError:
        return None
    ordered = [name for name in _PREFERRED_BACKLIGHT if name in names]
    ordered += [name for name in names if name not in ordered]
    for name in ordered:
        maximum = _read_int_file(os.path.join(root, name, "max_brightness"))
        if maximum is not None and maximum > 0:
            return name
    return None


def get_brightness_state(root=None, device=None):
    """Return current ``BrightnessState(percent, device)`` from sysfs."""
    root = BACKLIGHT_ROOT if root is None else root
    name = device or pick_backlight_device(root)
    if not name:
        return BrightnessState(None, None)
    dev_dir = os.path.join(root, name)
    if not os.path.isdir(dev_dir):
        return BrightnessState(None, None)
    raw = _read_int_file(os.path.join(dev_dir, "brightness"))
    if raw is None:
        raw = _read_int_file(os.path.join(dev_dir, "actual_brightness"))
    maximum = _read_int_file(os.path.join(dev_dir, "max_brightness"))
    percent = (
        parse_brightness_percent(raw, maximum)
        if raw is not None and maximum is not None
        else None
    )
    return BrightnessState(percent, name)


def get_brightness():
    """Alias for :func:`get_brightness_state`."""
    return get_brightness_state()


def _brightnessctl_set(device, target, maximum):
    brightnessctl = _which("brightnessctl")
    if not brightnessctl:
        return False
    percent = parse_brightness_percent(target, maximum)
    if percent is None:
        return False
    commands = [
        [brightnessctl, "-q", "-d", device, "set", f"{percent}%"],
        [brightnessctl, "-q", "set", f"{percent}%"],
    ]
    for cmd in commands:
        res = _run_cmd(cmd)
        if res is not None and res.returncode == 0:
            return True
    return False


def apply_brightness_delta(delta, root=None, device=None):
    """Adjust brightness by percentage points and return the new state."""
    delta = _coerce_delta(delta)
    root = BACKLIGHT_ROOT if root is None else root
    name = device or pick_backlight_device(root)
    if not name:
        return BrightnessState(None, None)
    dev_dir = os.path.join(root, name)
    if not os.path.isdir(dev_dir):
        return BrightnessState(None, None)
    raw = _read_int_file(os.path.join(dev_dir, "brightness"))
    if raw is None:
        raw = _read_int_file(os.path.join(dev_dir, "actual_brightness"))
    maximum = _read_int_file(os.path.join(dev_dir, "max_brightness"))
    if raw is None or maximum is None or maximum <= 0:
        return BrightnessState(None, name)

    if delta != 0:
        target = compute_brightness_target(raw, maximum, delta)
        if target is None:
            return get_brightness_state(root=root, device=name)
        wrote = False
        try:
            with open(
                os.path.join(dev_dir, "brightness"), "w", encoding="ascii"
            ) as handle:
                handle.write(str(target))
            wrote = True
        except OSError as exc:
            logger.debug(
                "osd: sysfs brightness write failed (%s); trying brightnessctl",
                exc,
            )
        if not wrote:
            wrote = _brightnessctl_set(name, target, maximum)
        if not wrote:
            logger.debug("osd: brightness fallback unavailable for %s", name)
    return get_brightness_state(root=root, device=name)


# ---------------------------------------------------------------------------
# Popup rendering: qtile-extras popup, then a transient X11 window fallback


def _kill_active_popup():
    global _active_popup
    popup = _active_popup
    _active_popup = None
    if popup is None:
        return
    if getattr(popup, "finalized", False) or getattr(popup, "_killed", False):
        return
    with contextlib.suppress(Exception):
        timer = getattr(popup, "_autohide_timer", None)
        if timer is not None:
            timer.cancel()
    with contextlib.suppress(Exception):
        popup.kill()


def _build_popup_controls(label, percent):
    controls = []
    pct = clamp_percent(percent)
    text_y, text_h = (0.15, 0.42) if pct is not None else (0.2, 0.6)
    controls.append(
        PopupText(
            text=label,
            font=FONT,
            fontsize=FONTSIZE,
            foreground=FG,
            h_align="left",
            v_align="middle",
            pos_x=0.08,
            pos_y=text_y,
            width=0.84,
            height=text_h,
            can_focus=False,
        )
    )
    if pct is not None:
        controls.append(
            PopupText(
                text="",
                background=TRACK,
                pos_x=0.08,
                pos_y=0.62,
                width=0.84,
                height=0.15,
                can_focus=False,
            )
        )
        if pct > 0:
            controls.append(
                PopupText(
                    text="",
                    background=ACCENT,
                    pos_x=0.08,
                    pos_y=0.62,
                    width=max(0.012, 0.84 * pct / 100.0),
                    height=0.15,
                    can_focus=False,
                )
            )
    return controls


def _show_qtile_popup(qtile, label, percent):
    global _active_popup
    _kill_active_popup()
    controls = _build_popup_controls(label, percent)
    popup = PopupRelativeLayout(
        qtile,
        width=OSD_WIDTH,
        height=OSD_HEIGHT,
        controls=controls,
        background=BG,
        border=BORDER,
        border_width=1,
        opacity=0.96,
        close_on_click=True,
        keyboard_navigation=False,
        initial_focus=None,
        hide_on_mouse_leave=False,
        hide_on_timeout=OSD_TIMEOUT,
    )
    _active_popup = popup
    try:
        popup.show(
            relative_to=8,
            x=0,
            y=-28,
            relative_to_bar=True,
            hide_on_timeout=OSD_TIMEOUT,
        )
    except Exception:
        _kill_active_popup()
        raise


# Minimal XSetWindowAttributes/XColor layouts for libX11 (64-bit Linux ABI).
class _XColor(ctypes.Structure):
    _fields_ = [
        ("pixel", ctypes.c_ulong),
        ("red", ctypes.c_ushort),
        ("green", ctypes.c_ushort),
        ("blue", ctypes.c_ushort),
        ("flags", ctypes.c_ubyte),
        ("pad", ctypes.c_ubyte),
    ]


class _XSetWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("background_pixmap", ctypes.c_ulong),
        ("background_pixel", ctypes.c_ulong),
        ("border_pixmap", ctypes.c_ulong),
        ("border_pixel", ctypes.c_ulong),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("cursor", ctypes.c_ulong),
    ]


def _x11_load():
    try:
        libname = ctypes.util.find_library("X11") or "libX11.so.6"
        x11 = ctypes.CDLL(libname)
    except OSError:
        return None
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
    x11.XDefaultScreen.restype = ctypes.c_int
    x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XRootWindow.restype = ctypes.c_ulong
    x11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XDisplayWidth.restype = ctypes.c_int
    x11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XDisplayHeight.restype = ctypes.c_int
    x11.XDefaultColormap.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XDefaultColormap.restype = ctypes.c_ulong
    x11.XAllocColor.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(_XColor),
    ]
    x11.XAllocColor.restype = ctypes.c_int
    x11.XCreateWindow.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(_XSetWindowAttributes),
    ]
    x11.XCreateWindow.restype = ctypes.c_ulong
    x11.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XFlush.argtypes = [ctypes.c_void_p]
    x11.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XDefaultGC.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XDefaultGC.restype = ctypes.c_void_p
    x11.XSetForeground.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    x11.XFillRectangle.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
    ]
    x11.XDrawString.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    return x11


def _x11_pixel(x11, dpy, cmap, color):
    hex_color = color.lstrip("#")
    if len(hex_color) != 6:
        return 0
    try:
        red = int(hex_color[0:2], 16) * 257
        green = int(hex_color[2:4], 16) * 257
        blue = int(hex_color[4:6], 16) * 257
    except ValueError:
        return 0
    col = _XColor()
    col.red, col.green, col.blue = red, green, blue
    if x11.XAllocColor(dpy, cmap, ctypes.byref(col)):
        return int(col.pixel)
    return 0


def _x11_draw_osd(label, percent, timeout):
    """Create a short-lived override-redirect X11 OSD window; True on success."""
    if not os.environ.get("DISPLAY"):
        return False
    x11 = _x11_load()
    if x11 is None:
        return False
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        return False
    win = 0
    try:
        screen = x11.XDefaultScreen(dpy)
        root = x11.XRootWindow(dpy, screen)
        cmap = x11.XDefaultColormap(dpy, screen)
        screen_w = x11.XDisplayWidth(dpy, screen)
        screen_h = x11.XDisplayHeight(dpy, screen)
        width, height = OSD_WIDTH, OSD_HEIGHT
        x = max(0, (screen_w - width) // 2)
        y = max(0, screen_h - height - 64)

        bg_pixel = _x11_pixel(x11, dpy, cmap, BG)
        border_pixel = _x11_pixel(x11, dpy, cmap, BORDER)
        fg_pixel = _x11_pixel(x11, dpy, cmap, FG)
        track_pixel = _x11_pixel(x11, dpy, cmap, TRACK)
        accent_pixel = _x11_pixel(x11, dpy, cmap, ACCENT)

        attrs = _XSetWindowAttributes()
        attrs.background_pixel = bg_pixel
        attrs.border_pixel = border_pixel
        attrs.override_redirect = 1
        # CWBackPixel (2) | CWBorderPixel (8) | CWOverrideRedirect (512)
        mask = 2 | 8 | 512
        win = x11.XCreateWindow(
            dpy,
            root,
            x,
            y,
            width,
            height,
            1,
            0,
            1,  # InputOutput
            None,
            mask,
            ctypes.byref(attrs),
        )
        if not win:
            return False
        gc = x11.XDefaultGC(dpy, screen)
        x11.XSetForeground(dpy, gc, bg_pixel)
        x11.XFillRectangle(dpy, win, gc, 0, 0, width, height)

        pct = clamp_percent(percent)
        if pct is not None:
            bar_x, bar_y = 20, int(height * 0.62)
            bar_w, bar_h = width - 40, 12
            x11.XSetForeground(dpy, gc, track_pixel)
            x11.XFillRectangle(dpy, win, gc, bar_x, bar_y, bar_w, bar_h)
            if pct > 0:
                fill_w = max(1, int(bar_w * pct / 100))
                x11.XSetForeground(dpy, gc, accent_pixel)
                x11.XFillRectangle(dpy, win, gc, bar_x, bar_y, fill_w, bar_h)

        text = label[:32].encode("utf-8", "replace")
        x11.XSetForeground(dpy, gc, fg_pixel)
        x11.XDrawString(dpy, win, gc, 20, int(height * 0.38), text, len(text))
        x11.XMapWindow(dpy, win)
        x11.XFlush(dpy)
        time.sleep(max(0.05, float(timeout)))
        return True
    except Exception:  # pragma: no cover - X11 environment dependent
        logger.debug("osd: X11 popup failed", exc_info=True)
        return False
    finally:
        if win:
            with contextlib.suppress(Exception):
                x11.XDestroyWindow(dpy, win)
        with contextlib.suppress(Exception):
            x11.XCloseDisplay(dpy)


def _stop_fallback_process():
    global _fallback_proc
    proc = _fallback_proc
    _fallback_proc = None
    if proc is None:
        return
    with contextlib.suppress(Exception):
        if proc.poll() is None:
            proc.terminate()


def _spawn_x11_osd(label, percent):
    """Launch the X11 fallback in a detached child so Qtile never blocks."""
    global _fallback_proc
    if not os.environ.get("DISPLAY"):
        return False
    script = globals().get("__file__")
    if not script or not os.path.isfile(script):
        return False
    _stop_fallback_process()
    pct = "" if percent is None else str(clamp_percent(percent))
    argv = [
        sys.executable,
        os.path.abspath(script),
        "--x11-osd",
        str(label),
        pct,
        str(OSD_TIMEOUT),
    ]
    try:
        _fallback_proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:  # pragma: no cover - defensive
        logger.debug("osd: could not spawn X11 fallback", exc_info=True)
        _fallback_proc = None
        return False


def _show_osd(label, percent, qtile=None):
    if qtile is not None and PopupRelativeLayout is not None and PopupText is not None:
        try:
            _show_qtile_popup(qtile, label, percent)
            return True
        except Exception:
            logger.debug(
                "osd: qtile_extras popup failed; using X11 fallback",
                exc_info=True,
            )
    try:
        return _spawn_x11_osd(label, percent)
    except Exception:  # pragma: no cover - defensive
        logger.debug("osd: popup unavailable", exc_info=True)
        return False


# ---------------------------------------------------------------------------
# Public show_* entry points (accept direct delta or lazy.function's qtile first)


def _looks_like_delta(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float, Decimal)):
        return True
    if isinstance(value, str):
        return bool(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value.strip()))
    return False


def _resolve_call_args(delta, qtile):
    """Support both show_volume(5) and lazy.function(show_volume, 5) -> (qtile, 5)."""
    if _looks_like_delta(delta):
        return _coerce_delta(delta), qtile
    if _looks_like_delta(qtile):
        return _coerce_delta(qtile), delta
    return _coerce_delta(delta), qtile


def show_volume(delta, qtile=None):
    """Adjust volume by ``delta`` percent points and show the OSD.

    Returns the resulting :class:`VolumeState`.  Never raises when audio
    tooling or the popup backend is unavailable.
    """
    delta, qtile = _resolve_call_args(delta, qtile)
    if delta != 0:
        try:
            apply_volume_delta(delta)
        except Exception:  # pragma: no cover - defensive
            logger.debug("osd: volume adjustment failed", exc_info=True)
    try:
        state = get_volume_state()
    except Exception:  # pragma: no cover - defensive
        logger.debug("osd: volume state query failed", exc_info=True)
        state = VolumeState(None, False)
    if state.percent is not None:
        label = f"Volume {state.percent}%"
        if state.muted:
            label += " (muted)"
    elif delta != 0:
        label = f"Volume {_fmt_delta(delta)}"
    else:
        label = "Volume"
    _show_osd(label, state.percent, qtile)
    return state


def show_brightness(delta, qtile=None, root=None):
    """Adjust brightness by ``delta`` percent points and show the OSD.

    ``root`` overrides ``BACKLIGHT_ROOT`` for tests.  Returns the resulting
    :class:`BrightnessState`; never raises when backlight control is
    unavailable.
    """
    delta, qtile = _resolve_call_args(delta, qtile)
    try:
        if delta != 0:
            state = apply_brightness_delta(delta, root=root)
        else:
            state = get_brightness_state(root=root)
    except Exception:  # pragma: no cover - defensive
        logger.debug("osd: brightness update failed", exc_info=True)
        state = BrightnessState(None, None)
    if state.percent is not None:
        label = f"Brightness {state.percent}%"
    elif delta != 0:
        label = f"Brightness {_fmt_delta(delta)}"
    else:
        label = "Brightness"
    _show_osd(label, state.percent, qtile)
    return state


# ---------------------------------------------------------------------------
# Self-test and CLI


def _self_test():
    checks = []

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    pactl_volume = (
        "Volume: front-left: 32768 /  50% / -18.06 dB,   "
        "front-right: 32768 /  50% / -18.06 dB\n        balance 0.00"
    )
    check("pactl volume 50%", parse_pactl_volume(pactl_volume) == 50)
    check("pactl volume 100%", parse_pactl_volume("Volume: mono: 65536 / 100% / 0.00 dB") == 100)
    check("pactl volume malformed", parse_pactl_volume("garbage") is None)
    check("pactl mute yes", parse_pactl_mute("Mute: yes") is True)
    check("pactl mute no", parse_pactl_mute("Mute: no") is False)
    check("pactl mute malformed", parse_pactl_mute("garbage") is False)

    check("wpctl volume", parse_wpctl_volume("Volume: 0.50") == (50, False))
    check("wpctl muted", parse_wpctl_volume("Volume: 0.42 [MUTED]") == (42, True))
    check("wpctl full", parse_wpctl_volume("Volume: 1.00") == (100, False))
    check("wpctl malformed", parse_wpctl_volume("garbage") == (None, False))

    check("brightness 0", parse_brightness_percent(0, 100) == 0)
    check("brightness 100", parse_brightness_percent(100, 100) == 100)
    check("brightness third", parse_brightness_percent(1, 3) == 33)
    check("brightness two thirds", parse_brightness_percent(2, 3) == 67)
    check("brightness clamp high", parse_brightness_percent(999, 100) == 100)
    check("brightness invalid max", parse_brightness_percent(10, 0) is None)

    check("target +10", compute_brightness_target(50, 100, 10) == 60)
    check("target clamp high", compute_brightness_target(95, 100, 10) == 100)
    check("target clamp low", compute_brightness_target(5, 100, -10) == 0)
    check("target fractional", compute_brightness_target(50, 100, 2.5) == 53)

    marker = object()
    check("call args direct", _resolve_call_args(5, None) == (5, None))
    check("call args lazy", _resolve_call_args(marker, -5) == (-5, marker))
    check("delta formatting", _fmt_delta(5) == "+5%" and _fmt_delta(-5) == "-5%")
    check("wpctl arg", _wpctl_delta_arg(5) == "5%+" and _wpctl_delta_arg(-5) == "5%-")

    with tempfile.TemporaryDirectory() as tmp:
        dev_dir = os.path.join(tmp, "intel_backlight")
        os.makedirs(dev_dir)
        with open(os.path.join(dev_dir, "max_brightness"), "w", encoding="ascii") as fh:
            fh.write("1000\n")
        with open(os.path.join(dev_dir, "brightness"), "w", encoding="ascii") as fh:
            fh.write("250\n")
        check("sysfs pick", pick_backlight_device(tmp) == "intel_backlight")
        state = get_brightness_state(root=tmp)
        check("sysfs state", state == BrightnessState(25, "intel_backlight"))
        state = apply_brightness_delta(10, root=tmp)
        check("sysfs apply +10", state.percent == 35)
        with open(os.path.join(dev_dir, "brightness"), "r", encoding="ascii") as fh:
            check("sysfs wrote 350", fh.read().strip() == "350")
        check("sysfs clamp high", apply_brightness_delta(200, root=tmp).percent == 100)
        check("sysfs clamp low", apply_brightness_delta(-200, root=tmp).percent == 0)
        check(
            "sysfs missing root",
            apply_brightness_delta(5, root=os.path.join(tmp, "nope")).percent is None,
        )

    print(f"osd self-test: {len(checks)} passed")
    return 0


def _usage():
    print(
        "Usage: osd.py --self-test | volume DELTA | brightness DELTA",
        file=sys.stderr,
    )


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(
            "Usage: osd.py --self-test | volume DELTA | brightness DELTA"
        )
        return 0
    cmd = args[0]
    if cmd == "--self-test":
        try:
            return _self_test()
        except AssertionError as exc:
            print(f"osd self-test failed: {exc}", file=sys.stderr)
            return 1
    if cmd == "--x11-osd":
        if len(args) < 3:
            _usage()
            return 2
        label = args[1]
        try:
            percent = None if args[2] == "" else int(args[2])
            timeout = float(args[3]) if len(args) > 3 else OSD_TIMEOUT
        except ValueError:
            return 2
        return 0 if _x11_draw_osd(label, percent, timeout) else 1
    if cmd in ("volume", "brightness"):
        if len(args) < 2:
            _usage()
            return 2
        delta = _coerce_delta(args[1])
        if cmd == "volume":
            show_volume(delta)
        else:
            show_brightness(delta)
        return 0
    _usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())

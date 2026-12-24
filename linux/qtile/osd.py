"""Volume/brightness OSD popup for Qtile (X11, no new packages).

Public API::

    import osd

    # config.py key bindings (lazy.function passes qtile first; both call styles work)
    Key(..., lazy.function(osd.show_volume, -5))
    Key(..., lazy.function(osd.show_volume, 5))
    Key(..., lazy.function(osd.show_brightness, -5))
    Key(..., lazy.function(osd.show_brightness, 5))

    osd.get_volume_state()       # VolumeState(percent, muted)
    osd.get_brightness_state()   # BrightnessState(percent, device)

The OSD draws through ``qtile_extras.popup.toolkit.PopupRelativeLayout`` inside
the running Qtile instance.  Without a Qtile instance (or qtile-extras) nothing
is drawn; failures are logged without raising.  Every popup auto-closes after
``OSD_TIMEOUT`` seconds.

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
import os
import re
import shutil
import subprocess
import sys
import tempfile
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

from ui import tween as ui_tween
from ui.volume import (
    clamp_percent,
    parse_pactl_mute as _parse_pactl_mute,
    parse_pactl_volume,
    parse_wpctl_volume,
)


__all__ = [
    "VolumeState",
    "BrightnessState",
    "show_volume",
    "show_brightness",
    "get_volume_state",
    "get_brightness_state",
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
PALETTE = {
    "BG": BG, "BORDER": BORDER, "ACCENT": ACCENT, "FG": FG, "HOVER": TRACK,
}


def configure(palette=None, loaded=None):
    global BG, BORDER, ACCENT, FG, TRACK
    if not palette:
        return
    BG = palette.get("BG", BG)
    BORDER = palette.get("BORDER", BORDER)
    ACCENT = palette.get("ACCENT", ACCENT)
    FG = palette.get("FG", FG)
    TRACK = palette.get("HOVER", TRACK)
    PALETTE.update(palette)
    PALETTE.update(BG=BG, BORDER=BORDER, ACCENT=ACCENT, FG=FG, HOVER=TRACK)
FONTSIZE = 12
OSD_WIDTH = 240
OSD_HEIGHT = 76
OSD_TIMEOUT = 1.5
OSD_OPACITY = 0.96

# Pop/hold/fade motion (ANIMATION.md §4.2): 140 ms decelerating pop-in of
# opacity + a 0.98->1 scale around the popup centre, the existing hold, then a
# 200 ms accelerating fade-out before the window is destroyed.
OSD_ENTER_MS = 140
OSD_EXIT_MS = 200
OSD_ENTER_SCALE = 0.98
OSD_FRAME_INTERVAL = 0.016

CMD_TIMEOUT = 2.0
BACKLIGHT_ROOT = "/sys/class/backlight"
_PREFERRED_BACKLIGHT = ("intel_backlight", "amdgpu_bl0", "amdgpu_bl1", "acpi_video0")

_active_popup = None
_active_anim = None


# ---------------------------------------------------------------------------
# Pure parsing / arithmetic helpers (offline-testable, no floats required)


def parse_pactl_mute(text):
    """Return True for ``Mute: yes``; malformed/empty output means False.

    Wraps the shared parser in ui/volume.py, which reports unreadable output
    as None; the OSD public API has always read that as not muted.
    """
    return bool(_parse_pactl_mute(text))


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


def _run_ok(cmd):
    """Run a command and return its CompletedProcess only when it succeeded."""
    res = _run_cmd(cmd)
    if res is None or res.returncode != 0:
        return None
    return res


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
    if pactl and _run_ok(
        [pactl, "set-sink-volume", "@DEFAULT_SINK@", _fmt_delta(delta)]
    ) is not None:
        return True

    wpctl = _which("wpctl")
    if wpctl and _run_ok(
        [
            wpctl,
            "set-volume",
            "-l",
            "1.0",
            "@DEFAULT_AUDIO_SINK@",
            _wpctl_delta_arg(delta),
        ]
    ) is not None:
        return True
    return False


def _pactl_volume_state():
    pactl = _which("pactl")
    if not pactl:
        return None
    vol = _run_ok([pactl, "get-sink-volume", "@DEFAULT_SINK@"])
    if vol is None:
        return None
    percent = parse_pactl_volume(vol.stdout)
    if percent is None:
        return None
    mute = _run_ok([pactl, "get-sink-mute", "@DEFAULT_SINK@"])
    muted = parse_pactl_mute(mute.stdout) if mute is not None else False
    return VolumeState(percent, muted)


def _wpctl_volume_state():
    wpctl = _which("wpctl")
    if not wpctl:
        return None
    res = _run_ok([wpctl, "get-volume", "@DEFAULT_AUDIO_SINK@"])
    if res is None:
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


# ---------------------------------------------------------------------------
# Brightness via /sys/class/backlight, brightnessctl permission fallback


def _read_int_file(path):
    try:
        with open(path, "r", encoding="ascii") as handle:
            return int(handle.read().strip())
    except (OSError, ValueError):
        return None


def _backlight_names(root):
    """Candidate device names in preferred order; None if root is unreadable."""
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
    return ordered


def _pick_backlight(root):
    """(name, max_brightness) for the first usable device, or (None, None)."""
    for name in _backlight_names(root) or ():
        maximum = _read_int_file(os.path.join(root, name, "max_brightness"))
        if maximum is not None and maximum > 0:
            return name, maximum
    return None, None


def pick_backlight_device(root=None):
    """Return a usable backlight device name under root, or None."""
    root = BACKLIGHT_ROOT if root is None else root
    return _pick_backlight(root)[0]


def _brightness_snapshot(root, device=None):
    """(name, dev_dir, raw, maximum) for one device, or all None if unusable."""
    if device:
        name, maximum = device, None
    else:
        name, maximum = _pick_backlight(root)
        if not name:
            return None, None, None, None
    dev_dir = os.path.join(root, name)
    if not os.path.isdir(dev_dir):
        return None, None, None, None
    raw = _read_int_file(os.path.join(dev_dir, "brightness"))
    if raw is None:
        raw = _read_int_file(os.path.join(dev_dir, "actual_brightness"))
    if maximum is None:
        maximum = _read_int_file(os.path.join(dev_dir, "max_brightness"))
    return name, dev_dir, raw, maximum


def _brightness_state(name, raw, maximum):
    percent = (
        parse_brightness_percent(raw, maximum)
        if raw is not None and maximum is not None
        else None
    )
    return BrightnessState(percent, name)


def get_brightness_state(root=None, device=None):
    """Return current ``BrightnessState(percent, device)`` from sysfs."""
    root = BACKLIGHT_ROOT if root is None else root
    name, _dev_dir, raw, maximum = _brightness_snapshot(root, device)
    if not name:
        return BrightnessState(None, None)
    return _brightness_state(name, raw, maximum)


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
        if _run_ok(cmd) is not None:
            return True
    return False


def apply_brightness_delta(delta, root=None, device=None):
    """Adjust brightness by percentage points and return the new state."""
    delta = _coerce_delta(delta)
    root = BACKLIGHT_ROOT if root is None else root
    name, dev_dir, raw, maximum = _brightness_snapshot(root, device)
    if not name:
        return BrightnessState(None, None)
    if raw is None or maximum is None or maximum <= 0:
        return BrightnessState(None, name)

    if delta == 0:
        return _brightness_state(name, raw, maximum)
    target = compute_brightness_target(raw, maximum, delta)
    if target is None:
        return get_brightness_state(root=root, device=name)
    try:
        with open(
            os.path.join(dev_dir, "brightness"), "w", encoding="ascii"
        ) as handle:
            handle.write(str(target))
    except OSError as exc:
        logger.debug(
            "osd: sysfs brightness write failed (%s); trying brightnessctl",
            exc,
        )
    else:
        return _brightness_state(name, target, maximum)
    if _brightnessctl_set(name, target, maximum):
        return get_brightness_state(root=root, device=name)
    logger.debug("osd: brightness fallback unavailable for %s", name)
    return get_brightness_state(root=root, device=name)


# ---------------------------------------------------------------------------
# Popup rendering: qtile-extras popup with pop/hold/fade motion


def _popup_dead(popup):
    return popup is None or bool(
        getattr(popup, "finalized", False) or getattr(popup, "_killed", False)
    )


class _OsdAnim:
    """Pop-in, hold and fade-out for one OSD popup (ANIMATION.md §4.2).

    The target only ever receives ``set_frame(opacity, scale)`` and ``kill()``;
    timers come from injected schedule/cancel callables and time from
    ``ui_tween.monotonic_ms``, so checks.py can drive it headless.
    """

    def __init__(self, target, hold_s=OSD_TIMEOUT, schedule=None, cancel=None):
        self.target = target
        self.hold_s = hold_s
        self._schedule = schedule
        self._cancel = cancel
        self.phase = "idle"
        self.opacity = 0.0
        self.scale = OSD_ENTER_SCALE
        self._tween = None
        self._frame_timer = None
        self._hold_timer = None

    def _drop(self, handle):
        if handle is not None and self._cancel is not None:
            try:
                self._cancel(handle)
            except Exception:
                logger.debug("osd: timer cancel failed", exc_info=True)
        return None

    def _arm_hold(self):
        self._hold_timer = self._drop(self._hold_timer)
        if self._schedule is not None:
            self._hold_timer = self._schedule(self.hold_s, self._hold_fired)

    def enter(self):
        """Pop in from the current opacity/scale (a reversal starts here)."""
        self._hold_timer = self._drop(self._hold_timer)
        self.phase = "enter"
        self._run(
            OSD_ENTER_MS, ui_tween.ease_out_cubic,
            self.opacity, 1.0, self.scale, 1.0, self._enter_done,
        )

    def retrigger(self):
        """A new OSD while this one lives: extend the hold or reverse the fade."""
        if self.phase == "hold":
            self._arm_hold()
        elif self.phase == "exit":
            self.enter()
        elif self.phase == "enter":
            self._hold_timer = self._drop(self._hold_timer)
        return self.phase

    def exit(self):
        """Fade out, then destroy the popup."""
        self._hold_timer = self._drop(self._hold_timer)
        self.phase = "exit"
        self._run(
            OSD_EXIT_MS, ui_tween.ease_in_quad,
            self.opacity, 0.0, self.scale, 1.0, self._exit_done,
        )

    def cancel(self):
        """Stop every timer and tween without destroying the popup."""
        self._hold_timer = self._drop(self._hold_timer)
        self._frame_timer = self._drop(self._frame_timer)
        if self._tween is not None:
            self._tween.cancel()
            self._tween = None
        self.phase = "done"

    def _run(self, duration, easing, op0, op1, sc0, sc1, done):
        if self._tween is not None:
            self._tween.cancel()
            self._tween = None
        self._frame_timer = self._drop(self._frame_timer)
        if ui_tween.ANIMATION_SCALE <= 0 or self._schedule is None:
            self._apply(op1, sc1)
            done()
            return

        def frame(eased):
            self._apply(op0 + (op1 - op0) * eased, sc0 + (sc1 - sc0) * eased)

        self._tween = ui_tween.Tween(duration, frame, done, easing=easing)
        self._tween.start(ui_tween.monotonic_ms())
        self._apply(op0, sc0)  # deliver the start state before the first tick
        self._frame_timer = self._schedule(OSD_FRAME_INTERVAL, self._tick)

    def _tick(self):
        self._frame_timer = None
        tween = self._tween
        if tween is None:
            return
        if tween.step(ui_tween.monotonic_ms()):
            self._frame_timer = self._schedule(OSD_FRAME_INTERVAL, self._tick)
        else:
            self._tween = None

    def _apply(self, opacity, scale):
        self.opacity = max(0.0, min(1.0, opacity))
        self.scale = max(0.0, scale)
        self.target.set_frame(self.opacity, self.scale)

    def _enter_done(self):
        self.phase = "hold"
        self._arm_hold()

    def _hold_fired(self):
        self._hold_timer = None
        self.exit()

    def _exit_done(self):
        self.phase = "done"
        self.target.kill()


if PopupRelativeLayout is not None:

    class _OsdPopup(PopupRelativeLayout):
        """OSD popup whose whole frame scales around the centre when drawn.

        The scale is a cairo transform on the existing draw path: a frame only
        changes the window opacity and the drawn rect, never the geometry.
        """

        _osd_scale = 1.0

        def set_frame(self, opacity, scale):
            self._osd_scale = max(0.0, float(scale))
            win = getattr(getattr(self, "popup", None), "win", None)
            if win is not None:
                win.opacity = OSD_OPACITY * max(0.0, min(1.0, float(opacity)))
            self.draw()

        def draw(self):
            if not self.configured or self.finalized:
                return
            scale = max(0.0, float(getattr(self, "_osd_scale", 1.0)))
            ctx = self.popup.drawer.ctx
            width = float(self.width)
            height = float(self.height)
            ctx.save()
            if scale != 1.0:
                ctx.translate(width / 2.0, height / 2.0)
                ctx.scale(scale, scale)
                ctx.translate(-width / 2.0, -height / 2.0)
            try:
                self.popup.clear()
                for control in self.controls:
                    control.draw()
                self.popup.drawer.set_source_rgb(BORDER)
                ctx.new_path()
                ctx.set_line_width(1.0)
                ctx.rectangle(0.5, 0.5, width - 1.0, height - 1.0)
                ctx.stroke()
            finally:
                ctx.restore()
            self.popup.draw()

        def kill(self):
            global _active_popup, _active_anim
            if _active_popup is self:
                _active_popup = None
            if _active_anim is not None and _active_anim.target is self:
                _active_anim = None
            super().kill()

else:  # pragma: no cover - qtile-extras is optional
    _OsdPopup = None


def _kill_active_popup():
    global _active_popup, _active_anim
    anim = _active_anim
    _active_anim = None
    if anim is not None:
        anim.cancel()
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


def _refresh_popup(popup, label, percent):
    """Replace the controls of a live OSD so a retrigger shows the new value."""
    controls = _build_popup_controls(label, percent)
    for control in popup.controls:
        with contextlib.suppress(Exception):
            control.finalize()
    popup.controls = controls
    popup.place_controls()
    popup.draw()


def _show_qtile_popup(qtile, label, percent):
    global _active_popup, _active_anim
    popup = _active_popup
    if _active_anim is not None and not _popup_dead(popup):
        _refresh_popup(popup, label, percent)
        _active_anim.retrigger()
        return
    _kill_active_popup()
    call_later = getattr(qtile, "call_later", None)
    animated = callable(call_later) and _OsdPopup is not None
    popup = (_OsdPopup if animated else PopupRelativeLayout)(
        qtile,
        width=OSD_WIDTH,
        height=OSD_HEIGHT,
        controls=_build_popup_controls(label, percent),
        background=BG,
        border=BORDER,
        border_width=0 if animated else 1,
        opacity=0.0 if animated else OSD_OPACITY,
        close_on_click=True,
        keyboard_navigation=False,
        initial_focus=None,
        hide_on_mouse_leave=False,
        hide_on_timeout=0 if animated else OSD_TIMEOUT,
    )
    _active_popup = popup
    if animated:
        popup._osd_scale = OSD_ENTER_SCALE
        _active_anim = _OsdAnim(
            popup, schedule=call_later, cancel=lambda handle: handle.cancel()
        )
    try:
        popup.show(
            relative_to=8,
            x=0,
            y=-28,
            relative_to_bar=True,
            hide_on_timeout=0 if animated else OSD_TIMEOUT,
        )
    except Exception:
        _kill_active_popup()
        raise
    if animated:
        _active_anim.enter()


def _show_osd(label, percent, qtile=None):
    """Draw the OSD through the Qtile popup; False when it cannot be shown."""
    if qtile is None or PopupRelativeLayout is None or PopupText is None:
        logger.debug("osd: popup unavailable (no Qtile instance or qtile-extras)")
        return False
    try:
        _show_qtile_popup(qtile, label, percent)
        return True
    except Exception:
        logger.debug("osd: qtile_extras popup failed", exc_info=True)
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

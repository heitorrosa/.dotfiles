"""Alt+Tab thumbnail switcher for Qtile (Windows-style hold-Alt switcher).

T1 wiring contract (config.py):

    import switcher
    # Alt+Tab: first press opens on the MRU window, presses while open advance.
    Key([mod], "Tab", lazy.function(switcher.next))
    # Optional reverse direction:
    Key([mod, "shift"], "Tab", lazy.function(switcher.previous))

``switcher.show(qtile)`` behaves the same as ``next`` on the first press and
advances while open. ``previous`` opens on the last item. ``commit(qtile)`` and
``cancel(qtile)`` are exported for programmatic use/tests.

While the popup is open, a Qtile timer polls XQueryKeymap every 50 ms:
releasing Alt commits the selected window; pressing Esc cancels. If X11/keymap
polling is unavailable, a 0.6 s fallback timer (reset on every Tab press)
commits. The popup never takes keyboard focus (keyboard_navigation=False), so
Alt+Tab continues to be delivered to Qtile's key bindings.

To reuse an existing MRU list from config.py, either let this module track focus
via hook.subscribe.client_focus (default) or instantiate
``switcher.Switcher(mru=_mru)`` and bind ``sw.next``/``sw.previous``.

Alt+Tab candidates are limited to the current group of the monitor under the
cursor (XQueryPointer root coordinates matched against qtile.screens geometry,
falling back to qtile.current_screen when the query is unavailable), including
its focused window. Win+Alt+Tab unions the current groups of every monitor.

Win+Tab task view (``switcher.task_view(qtile)``) opens a separate static grid
of all eligible windows, including the current one, in group/window order. It
reuses the same cached XComposite thumbnails and icon fallback, is navigable by
index with ``task_view_select(index)``, and commits with
``task_view_commit(qtile, index)`` or a click. Escape or ``task_view_cancel()``
closes it. Alt+Tab's MRU ``next``/``previous`` state machine is unchanged.

Layout: this core keeps the popup, MRU and candidate ordering; thumbnail
capture/cache lives in ``thumbnails.py`` and the workspace/monitor helpers in
``workspaces.py``.

Dependencies: libqtile, qtile_extras (PopupGridLayout/PopupImage/PopupText),
xdg (icon theme), cairocffi (bundled with Qtile), ctypes + libX11/libXcomposite
(system). No python-xlib, Pillow, PyQt, xdotool or ImageMagick are required.
"""

from __future__ import annotations

import contextlib
import math
import os
import shutil
import tempfile
import time

from libqtile import hook
from libqtile.log_utils import logger

try:
    from qtile_extras.popup.toolkit import PopupGridLayout, PopupImage, PopupText
except Exception:  # pragma: no cover - offline environments without qtile_extras
    PopupGridLayout = PopupImage = PopupText = None

try:
    from xdg.IconTheme import getIconPath
except Exception:  # pragma: no cover
    getIconPath = None

import thumbnails as _thumbnails
from thumbnails import (
    TMP_BASE,
    _THUMB_CACHE,
    _THUMB_CAPTURE_BUDGET,
    _resolve_thumbnail,
    _thumb_cache_cleanup_disk,
    _x_keysym_to_keycode,
    _x_query_keymap,
    _xclose,
    _xopen,
)

import workspaces as _workspaces
from workspaces import (
    _active_group,
    _all_monitor_groups,
    _pair_group_members,
    _pointer_screen,
    _popup_anchor,
    _screen_at_xy,
)

from ui import tween as ui_tween

# ---------------------------------------------------------------------------
# Configurable look and geometry (edit here or override on Switcher config)

COLS = 4
MAX_ROWS = 3
MAX_ITEMS = COLS * MAX_ROWS
CARD_WIDTH = 320
CARD_HEIGHT = 220
CARD_GAP = 16
CARD_PAD = 8
CARD_RADIUS = 14
MARGIN = 16
LABEL_HEIGHT = 40
THUMB_WIDTH = CARD_WIDTH - 2 * CARD_PAD
THUMB_HEIGHT = CARD_HEIGHT - LABEL_HEIGHT - 2 * CARD_PAD
ICON_SIZE = 20

BG = "#1a1714"
BORDER = "#4a4035"
THUMB_BG = "#241f1b"
CARD_BG_SELECTED = "#2e2822"
ACCENT = "#d2b48c"
FG = "#f2eee8"
FG_DIM = "#b3aba0"
FONT = "JetBrainsMono Nerd Font"
PALETTE = {
    "BG": BG, "BORDER": BORDER, "HOVER": THUMB_BG,
    "SEL": CARD_BG_SELECTED, "ACCENT": ACCENT, "FG": FG, "FG_DIM": FG_DIM,
}


def configure(palette=None, loaded=None):
    """Apply the config palette while preserving warm defaults without a theme."""
    global BG, BORDER, THUMB_BG, CARD_BG_SELECTED, ACCENT, FG, FG_DIM
    if not palette:
        return
    if loaded is None:
        loaded = True
    BG = palette.get("BG", BG)
    BORDER = palette.get("BORDER", BORDER)
    ACCENT = palette.get("ACCENT", ACCENT)
    FG = palette.get("FG", FG)
    FG_DIM = palette.get("FG_DIM", FG_DIM)
    if loaded:
        THUMB_BG = palette.get("HOVER", THUMB_BG)
        CARD_BG_SELECTED = palette.get("SEL", CARD_BG_SELECTED)
    PALETTE.update(palette)
    PALETTE.update(
        BG=BG, BORDER=BORDER, ACCENT=ACCENT, FG=FG, FG_DIM=FG_DIM,
        THUMB_BG=THUMB_BG, CARD_BG_SELECTED=CARD_BG_SELECTED,
    )
TITLE_FONTSIZE = 11
TITLE_MAX_CHARS = 34
ICON_FONTSIZE = 16
ICON_GLYPH = "\uf2d0"  # Nerd Font window-maximize fallback

POLL_INTERVAL = 0.05
FALLBACK_COMMIT_SECONDS = 0.6

# Enter/exit/highlight animation (ANIMATION.md section 4, task S4). The card
# group fades and scales around the popup centre; ANIMATION_SCALE=0 snaps.
SWITCHER_ENTER_MS = 150
SWITCHER_EXIT_MS = 90
SWITCHER_HIGHLIGHT_MS = 80
SWITCHER_ENTER_SCALE = 0.96
SWITCHER_FRAME_INTERVAL = 0.016
_EXCLUDED_WM_TYPES = {
    "desktop",
    "dock",
    "panel",
    "toolbar",
    "notification",
    "menu",
    "popup_menu",
    "dropdown_menu",
    "tooltip",
    "splash",
    "dnd",
}


# ---------------------------------------------------------------------------
# Pure card-grid layout and hit testing (no X, no qtile; exercised by checks.py)


def layout_geometry(
    n,
    max_width=None,
    card_width=CARD_WIDTH,
    card_height=CARD_HEIGHT,
    gap=CARD_GAP,
    margin=MARGIN,
    max_cols=COLS,
):
    """Return the popup geometry for n cards.

    Columns shrink below max_cols when max_width cannot fit them; rows follow
    from n. The result is the single source of truth for the popup size, the
    card rects and the checks.py geometry assertions.
    """
    try:
        count = int(n)
    except (TypeError, ValueError):
        count = 0
    count = max(1, count)
    cols = min(max(1, int(max_cols)), count)
    if max_width is not None:
        try:
            limit = int(max_width)
        except (TypeError, ValueError):
            limit = None
        while (
            limit is not None
            and cols > 1
            and margin * 2 + cols * card_width + (cols - 1) * gap > limit
        ):
            cols -= 1
    rows = math.ceil(count / cols)
    return {
        "n": count,
        "cols": cols,
        "rows": rows,
        "width": margin * 2 + cols * card_width + (cols - 1) * gap,
        "height": margin * 2 + rows * card_height + (rows - 1) * gap,
        "card_width": card_width,
        "card_height": card_height,
        "gap": gap,
        "margin": margin,
    }


def card_rects(n, geometry=None):
    """Return [(x, y, width, height), ...] card rectangles inside the popup."""
    geo = dict(geometry) if geometry else layout_geometry(n)
    rects = []
    for index in range(geo["n"]):
        row, col = divmod(index, geo["cols"])
        rects.append(
            (
                geo["margin"] + col * (geo["card_width"] + geo["gap"]),
                geo["margin"] + row * (geo["card_height"] + geo["gap"]),
                geo["card_width"],
                geo["card_height"],
            )
        )
    return rects


def hit_test(rects, x, y):
    """Map a popup-local point to a card index, or None (gap/outside)."""
    try:
        px, py = float(x), float(y)
    except (TypeError, ValueError):
        return None
    for index, (rx, ry, rw, rh) in enumerate(rects or []):
        if rx <= px < rx + rw and ry <= py < ry + rh:
            return index
    return None


def scaled_rect(rect, scale, width, height):
    """Scale one popup-local rect about the popup centre.

    ``layout_geometry`` stays pure and unscaled: the scale is applied only on
    the draw path, and ``Switcher.card_rects`` hands the same scaled rects to
    ``hit_test``, so the click map always matches the frame on screen.
    """
    try:
        factor = max(0.0, float(scale))
    except (TypeError, ValueError):
        factor = 1.0
    cx, cy = float(width) / 2.0, float(height) / 2.0
    x, y, w, h = rect
    return (cx + (x - cx) * factor, cy + (y - cy) * factor, w * factor, h * factor)


def lerp_rect(start, end, t):
    """Interpolate between two rects; t is clamped to 0..1."""
    if t <= 0.0:
        return tuple(start)
    if t >= 1.0:
        return tuple(end)
    return tuple(a + (b - a) * t for a, b in zip(start, end))


def place_control(control, rect):
    """Place a popup control on a rect, bypassing its one-shot placed flag."""
    if control is None:
        return
    control.offsetx = int(round(rect[0]))
    control.offsety = int(round(rect[1]))
    control.width = max(1, int(round(rect[2])))
    control.height = max(1, int(round(rect[3])))
    control.placed = True


def _stroke_round_rect(drawer, rect, radius, border, colour):
    """Stroke a rounded rectangle on a popup drawer (the accent highlight)."""
    x, y, w, h = rect
    r = max(0.0, min(float(radius), w / 2.0, h / 2.0))
    delta = r + border / 2.0 - 1
    ctx = drawer.ctx
    ctx.save()
    drawer.set_source_rgb(colour)
    ctx.new_sub_path()
    ctx.arc(x + w - delta, y + delta, r, -math.pi / 2, 0)
    ctx.arc(x + w - delta, y + h - delta, r, 0, math.pi / 2)
    ctx.arc(x + delta, y + h - delta, r, math.pi / 2, math.pi)
    ctx.arc(x + delta, y + delta, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()
    ctx.set_line_width(border)
    ctx.stroke()
    ctx.restore()


def card_parts(rect):
    """Split one card rect into thumbnail, label, icon and title rects."""
    x, y, w, h = rect
    pad = CARD_PAD
    thumb = (x + pad, y + pad, w - 2 * pad, h - 2 * pad - LABEL_HEIGHT)
    label = (x + pad, y + h - pad - LABEL_HEIGHT, w - 2 * pad, LABEL_HEIGHT)
    icon_w = min(ICON_SIZE, label[3])
    icon = (label[0] + 2, label[1] + (label[3] - icon_w) // 2, icon_w, icon_w)
    title_x = icon[0] + icon_w + 8
    title = (title_x, label[1], max(1, label[0] + label[2] - title_x), label[3])
    return {"thumb": thumb, "label": label, "icon": icon, "title": title}


# ---------------------------------------------------------------------------
# Window metadata / MRU helpers


def _wm_type(win):
    try:
        backend = getattr(win, "window", None)
        getter = getattr(backend, "get_wm_type", None)
        if callable(getter):
            return getter()
        getter = getattr(win, "get_wm_type", None)
        if callable(getter):
            return getter()
    except Exception:
        pass
    return getattr(win, "wm_type", None)


def _is_ignored(win):
    wt = _wm_type(win)
    if not wt:
        return False
    wt = str(wt).lower()
    if wt.startswith("_net_wm_window_type_"):
        wt = wt[len("_net_wm_window_type_") :]
    return wt in _EXCLUDED_WM_TYPES


def _valid_window(win, current=None):
    if win is None:
        return False
    try:
        if getattr(win, "group", None) is None:
            return False
        group = win.group
        windows = getattr(group, "windows", None)
        if windows is not None and win not in windows:
            return False
        if _is_ignored(win):
            return False
        return True
    except Exception:
        return False


def _remember(mru_list, win):
    if win is None or mru_list is None:
        return
    try:
        if win in mru_list:
            mru_list.remove(win)
        mru_list.insert(0, win)
        del mru_list[64:]
    except Exception:
        pass


_MRU = []


def _on_client_focus(win):
    _remember(_MRU, win)


def _register_hook():
    try:
        # Idempotent: hook.Subscribe._subscribe avoids adding the same func twice.
        hook.subscribe.client_focus(_on_client_focus)
    except Exception:
        pass


_register_hook()

def ordered_candidates(
    qtile, current=None, mru=None, include_pair=False, all_monitors=False
):
    """Return eligible windows for the cursor monitor (or union) in MRU order."""
    candidates = []
    seen = []
    active_group = _active_group(qtile, current)
    if all_monitors:
        allowed_groups = _all_monitor_groups(qtile, active_group)
    elif include_pair:
        allowed_groups = _pair_group_members(qtile, active_group)
    else:
        allowed_groups = []

    def add(win):
        if not _valid_window(win):
            return
        if all_monitors or include_pair:
            if (
                active_group is not None
                and getattr(win, "group", None) not in allowed_groups
            ):
                return
        elif (
            active_group is not None
            and getattr(win, "group", None) is not active_group
        ):
            return
        for other in seen:
            if other is win:
                return
        seen.append(win)
        candidates.append(win)

    for source in (mru, _MRU):
        if source:
            for win in list(source):
                add(win)

    groups = []
    try:
        if active_group is not None:
            groups.append(active_group)
            if all_monitors or include_pair:
                for partner in allowed_groups:
                    if partner is not active_group:
                        groups.append(partner)
        else:
            if all_monitors:
                for partner in allowed_groups:
                    if partner not in groups:
                        groups.append(partner)
            else:
                for group in getattr(qtile, "groups", None) or []:
                    groups.append(group)
    except Exception:
        pass
    for group in groups:
        try:
            for win in reversed(getattr(group, "focus_history", None) or []):
                add(win)
            for win in getattr(group, "windows", None) or []:
                add(win)
        except Exception:
            continue

    # Catch any managed windows not in groups' lists (e.g. scratchpad edge cases).
    try:
        for win in (getattr(qtile, "windows_map", None) or {}).values():
            add(win)
    except Exception:
        pass
    return candidates


def _preferred_index(candidates, current=None):
    """Start on the most recent non-current window, else index 0."""
    for i, win in enumerate(candidates):
        if win is not current:
            return i
    return 0


def all_candidates(qtile):
    """Return all eligible windows in static group/window order, including current."""
    candidates = []
    seen = []

    def add(win):
        if not _valid_window(win, None):
            return
        for other in seen:
            if other is win:
                return
        seen.append(win)
        candidates.append(win)

    groups = []
    try:
        for group in getattr(qtile, "groups", None) or []:
            groups.append(group)
    except Exception:
        pass
    for group in groups:
        try:
            for win in getattr(group, "windows", None) or []:
                add(win)
        except Exception:
            continue
    try:
        for win in (getattr(qtile, "windows_map", None) or {}).values():
            add(win)
    except Exception:
        pass
    return candidates


def _window_label(win):
    title = (getattr(win, "name", None) or "").strip()
    app = ""
    try:
        wm_class = win.get_wm_class()
        if isinstance(wm_class, str):
            parts = [wm_class]
        else:
            parts = [str(p) for p in (wm_class or []) if p]
        if parts:
            app = parts[-1]
    except Exception:
        pass
    if app and title:
        label = f"{app} - {title}"
    else:
        label = app or title or "window"
    if len(label) > TITLE_MAX_CHARS:
        label = label[: TITLE_MAX_CHARS - 1].rstrip() + "\u2026"
    return label


def _window_icon(win):
    if getIconPath is None:
        return None
    names = []
    try:
        wm_class = win.get_wm_class()
        parts = [wm_class] if isinstance(wm_class, str) else list(wm_class or [])
        for part in parts:
            if part:
                names.append(str(part))
                names.append(str(part).lower())
    except Exception:
        pass
    try:
        icon_name = win.get_wm_icon_name()
        if icon_name:
            names.append(str(icon_name))
            names.append(str(icon_name).lower())
    except Exception:
        pass
    seen = set()
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        for size in (32, 48, 24, 16):
            try:
                path = getIconPath(name, size=size, extensions=["png"])
            except Exception:
                continue
            if path and os.path.isfile(path):
                return path
    return None


def focus_window(qtile, win):
    """Raise/focus win, restoring hidden groups/minimized windows if needed."""
    try:
        if win is None or getattr(win, "group", None) is None:
            return False
        group = win.group
        screen = getattr(qtile, "current_screen", None)
        group_screen = getattr(group, "screen", None)
        if screen is not None and group_screen is None:
            screen.set_group(group, save_prev=True, warp=False)
        elif screen is not None and group_screen is not screen:
            screens = list(getattr(qtile, "screens", []) or [])
            qtile.focus_screen(screens.index(group_screen), warp=False)
        if getattr(win, "minimized", False):
            win.minimized = False
        if getattr(win, "hidden", False):
            win.unhide()
        # Cross-monitor group/screen restore is bookkeeping; the final
        # window focus is the user-visible change, so it warps.
        # force: a click may arrive while Qtile's drag state is set (the
        # mod1-drag binding sees the ButtonPress first), and the click is an
        # explicit request to focus this window.
        try:
            group.focus(win, warp=True, force=True)
        except TypeError:
            try:
                group.focus(win, warp=True)
            except TypeError:
                try:
                    group.focus(win, True)
                except TypeError:
                    group.focus(win)
        raise_window = getattr(win, "bring_to_front", None)
        if callable(raise_window):
            raise_window()
        return True
    except Exception:
        logger.exception("Alt+Tab focus failed")
        return False


# ---------------------------------------------------------------------------
# Popup: card-rect placement plus mouse routing


if PopupGridLayout is not None:

    class SwitcherPopup(PopupGridLayout):
        """Grid popup that places controls on card rects and routes the mouse.

        The Switcher owns selection state; this class only translates popup
        window events (button press/release, pointer motion) into calls on it.
        """

        def __init__(self, qtile, switcher=None, **config):
            self._switcher = switcher
            width = config.get("width")
            height = config.get("height")
            super().__init__(qtile, **config)
            # PopupGridLayout rounds width/height to its uniform grid; the card
            # layout positions every control itself, so keep exact pixels.
            if width is not None:
                self.width = width
            if height is not None:
                self.height = height

        def _place_control(self, control):
            rect = getattr(control, "_card_rect", None)
            if rect is None or control.placed:
                return
            control.offsetx = int(rect[0])
            control.offsety = int(rect[1])
            control.width = int(rect[2])
            control.height = int(rect[3])
            control.placed = True

        def process_button_click(self, x, y, button):
            if self._switcher is not None and self._switcher.mouse_press(x, y, button):
                return
            super().process_button_click(x, y, button)

        def process_button_release(self, x, y, button):
            if self._switcher is not None and self._switcher.mouse_release(x, y, button):
                return
            super().process_button_release(x, y, button)

        def process_pointer_motion(self, x, y):
            if self._switcher is not None:
                self._switcher.hover_at(x, y)
            super().process_pointer_motion(x, y)

        def draw(self):
            """Draw controls at the current frame, then the moving highlight."""
            if not self.configured or self.finalized:
                return
            switcher = self._switcher
            if switcher is not None:
                switcher._place_cards()
            self.popup.clear()
            for control in self.controls:
                control.draw()
            if switcher is not None:
                switcher._draw_highlight(self.popup.drawer)
            self.popup.draw()

        process_window_expose = draw

else:  # pragma: no cover - offline environments without qtile_extras
    SwitcherPopup = None


# ---------------------------------------------------------------------------
# Switcher controller


class Switcher:
    _auto_commit_on_alt_release = True
    # Animation state defaults: checks build bare instances via object.__new__.
    _closing = False
    _anim_scale = 1.0
    _anim_opacity = 1.0
    _anim_timer = None
    _anim_tweens = ()
    _enter_tween = None
    _highlight_tween = None
    _highlight_index = None
    _highlight_rect = None
    _highlight_from = None
    _highlight_to = None
    _highlight_active = False

    def __init__(self, mru=None):
        self._external_mru = mru
        self.qtile = None
        self.popup = None
        self.candidates = []
        self.index = 0
        self._items = []
        self._geometry = None
        self._pressed_index = None
        self._display = None
        self._tmpdir = None
        self._poll_timer = None
        self._fallback_timer = None
        self._fallback_active = False
        self._keymap_alt = []
        self._keymap_esc = []
        self._generation = 0
        self._closing = False
        self._anim_scale = 1.0
        self._anim_opacity = 1.0
        self._anim_timer = None
        self._anim_tweens = []
        self._enter_tween = None
        self._highlight_tween = None
        self._highlight_index = None
        self._highlight_rect = None
        self._highlight_from = None
        self._highlight_to = None
        self._highlight_active = False

    @property
    def is_open(self):
        popup = self.popup
        if popup is None or self._closing:
            return False
        return not (
            getattr(popup, "finalized", False)
            or getattr(popup, "_killed", False)
        )

    def show(self, qtile, mru=None, include_pair=False, all_monitors=False):
        if qtile is None:
            return False
        if self.is_open:
            return self._advance(1)
        current = getattr(qtile, "current_window", None)
        if PopupGridLayout is None:
            cands = ordered_candidates(
                qtile, mru=mru or self._external_mru,
                include_pair=include_pair, all_monitors=all_monitors,
            )
            if cands:
                win = cands[_preferred_index(cands, current)]
                _remember(_MRU, win)
                return focus_window(qtile, win)
            return False
        _register_hook()
        candidates = ordered_candidates(
            qtile, current=current, mru=mru or self._external_mru,
            include_pair=include_pair, all_monitors=all_monitors,
        )
        if not candidates:
            return False
        self._cleanup()
        self.qtile = qtile
        self.candidates = candidates[:MAX_ITEMS]
        self.index = _preferred_index(self.candidates, current)
        self._generation += 1
        try:
            self._open_popup(qtile)
        except Exception:
            logger.exception("Alt+Tab popup failed; focusing MRU window")
            win = self.candidates[self.index] if self.candidates else None
            self._cleanup()
            if win is not None:
                _remember(_MRU, win)
                focus_window(qtile, win)
            return False
        return True

    def next(self, qtile=None, include_pair=False, all_monitors=False):
        if not self.is_open:
            if qtile is None:
                return False
            return self.show(
                qtile, include_pair=include_pair, all_monitors=all_monitors
            )
        return self._advance(1)

    def previous(self, qtile=None, include_pair=False, all_monitors=False):
        if not self.is_open:
            if qtile is None:
                return False
            if not self.show(
                qtile, include_pair=include_pair, all_monitors=all_monitors
            ):
                return False
            self.index = len(self.candidates) - 1
            self._apply_selection()
            if self._fallback_active:
                self._schedule_fallback()
            return True
        return self._advance(-1)

    def commit(self, qtile=None):
        if not self.is_open:
            return False
        win = (
            self.candidates[self.index % len(self.candidates)]
            if self.candidates
            else None
        )
        q = qtile or self.qtile
        self._begin_exit()
        if win is not None:
            _remember(_MRU, win)
            if self._external_mru is not None and self._external_mru is not _MRU:
                _remember(self._external_mru, win)
            if q is not None:
                focus_window(q, win)
        return True

    def cancel(self, qtile=None):
        if not self.is_open:
            return False
        self._begin_exit()
        return True

    def reset(self):
        self._cleanup()

    # -- internal -----------------------------------------------------------

    def _advance(self, delta):
        if not self.candidates:
            return False
        self.index = (self.index + delta) % len(self.candidates)
        self._apply_selection()
        if self._fallback_active:
            self._schedule_fallback()
        return True

    # -- animation ----------------------------------------------------------

    def _can_animate(self):
        return (
            ui_tween.ANIMATION_SCALE > 0
            and self.popup is not None
            and callable(getattr(getattr(self, "qtile", None), "call_later", None))
        )

    def _start_tween(self, duration, easing, frame, done=None):
        tween = ui_tween.Tween(duration, frame, done, easing=easing)
        self._anim_tweens = list(self._anim_tweens) + [tween]
        tween.start(ui_tween.monotonic_ms())
        self._schedule_anim_tick()
        return tween

    def _schedule_anim_tick(self):
        if self._anim_timer is not None or not self._anim_tweens:
            return
        try:
            self._anim_timer = self.qtile.call_later(
                SWITCHER_FRAME_INTERVAL, self._anim_tick
            )
        except Exception:
            logger.debug("switcher frame timer failed", exc_info=True)
            self._anim_timer = None
            self._finish_anim()

    def _anim_tick(self):
        self._anim_timer = None
        now = ui_tween.monotonic_ms()
        for tween in list(self._anim_tweens):
            tween.step(now)
        self._anim_tweens = [t for t in self._anim_tweens if t.running]
        if self._anim_tweens:
            self._schedule_anim_tick()

    def _finish_anim(self):
        """Jump every running tween to its end state now."""
        now = ui_tween.monotonic_ms()
        for tween in list(self._anim_tweens):
            if tween.running:
                tween.step(now + 1e9)
        self._anim_tweens = []

    def _cancel_anim(self):
        """Stop the frame timer and every tween without running end states."""
        timer = self._anim_timer
        self._anim_timer = None
        if timer is not None:
            with contextlib.suppress(Exception):
                timer.cancel()
        for tween in list(self._anim_tweens):
            tween.cancel()
        self._anim_tweens = []
        self._enter_tween = None
        self._highlight_tween = None

    def _start_enter(self):
        """Fade and scale the card group in (150 ms ease-out cubic)."""
        if not self._can_animate():
            self._anim_scale = 1.0
            self._anim_opacity = 1.0
            return None
        self._anim_scale = SWITCHER_ENTER_SCALE
        self._anim_opacity = 0.0

        def frame(eased):
            self._anim_scale = SWITCHER_ENTER_SCALE + (
                1.0 - SWITCHER_ENTER_SCALE
            ) * eased
            self._anim_opacity = eased
            self._draw_cards()

        def done():
            self._enter_tween = None
            self._anim_scale = 1.0
            self._anim_opacity = 1.0
            self._draw_cards()

        self._enter_tween = self._start_tween(
            SWITCHER_ENTER_MS, ui_tween.ease_out_cubic, frame, done
        )
        return self._enter_tween

    def _begin_exit(self):
        """Fade the popup out (90 ms ease-in) and unmap it only at the end."""
        if not self.is_open:
            return False
        if not self._can_animate():
            self._cleanup()
            return True
        self._closing = True
        self._cancel_poll_timer()
        self._cancel_fallback_timer()
        if self._enter_tween is not None:
            self._enter_tween.cancel()
            self._enter_tween = None
        if self._highlight_tween is not None:
            self._highlight_tween.cancel()
            self._highlight_tween = None
        start_scale = self._anim_scale
        start_opacity = self._anim_opacity

        def frame(eased):
            self._anim_scale = start_scale + (
                SWITCHER_ENTER_SCALE - start_scale
            ) * eased
            self._anim_opacity = start_opacity * (1.0 - eased)
            self._draw_cards()

        self._start_tween(
            SWITCHER_EXIT_MS, ui_tween.ease_in_quad, frame, self._cleanup
        )
        return True

    def _draw_highlight(self, drawer):
        """Stroke the selection highlight at its current (tweened) rect."""
        if not self._highlight_active or self._highlight_rect is None:
            return
        geometry = self._geometry
        if not geometry:
            return
        rect = scaled_rect(
            self._highlight_rect,
            self._anim_scale,
            geometry["width"],
            geometry["height"],
        )
        try:
            _stroke_round_rect(drawer, rect, CARD_RADIUS, 2, ACCENT)
        except Exception:
            logger.debug("switcher highlight draw failed", exc_info=True)

    def _draw_cards(self):
        """Place the current frame and flush it to the popup."""
        popup = self.popup
        if popup is None:
            return
        self._place_cards()
        win = getattr(getattr(popup, "popup", None), "win", None)
        if win is not None:
            try:
                win.opacity = max(0.0, min(1.0, self._anim_opacity))
            except Exception:
                logger.debug("switcher opacity failed", exc_info=True)
        try:
            popup.draw()
        except Exception:
            logger.exception("Alt+Tab redraw failed")

    def _place_cards(self):
        """Place every control on the current frame's (possibly scaled) rects."""
        items = self._items
        if not items or not self._geometry:
            return
        for item, rect in zip(items, self.card_rects()):
            parts = card_parts(rect)
            place_control(item.get("surface"), rect)
            place_control(item.get("thumb"), parts["thumb"])
            place_control(item.get("icon"), parts["icon"])
            place_control(item.get("title"), parts["label"])

    def _begin_highlight(self):
        """Tween the highlight rect from the old card to the new one (80 ms)."""
        if not self._can_animate():
            return None
        previous = self._highlight_from
        target = self._highlight_to
        if previous is None or target is None or previous == target:
            return None

        def frame(eased):
            self._highlight_rect = lerp_rect(previous, target, eased)
            self._draw_cards()

        def done():
            self._highlight_tween = None
            self._highlight_rect = target
            self._apply_selection()

        self._highlight_tween = self._start_tween(
            SWITCHER_HIGHLIGHT_MS, ui_tween.ease_out_cubic, frame, done
        )
        return self._highlight_tween

    # -- mouse ---------------------------------------------------------------

    def card_rects(self):
        """Current card rectangles in popup-local coordinates.

        These are the rects as drawn: while the enter/exit tween scales the
        card group they are scaled about the popup centre, so ``hit_test``
        always agrees with the frame on screen. At rest the scale is 1.0 and
        this is exactly ``layout_geometry``'s pure output.
        """
        n = len(self.candidates)
        if not n:
            return []
        rects = card_rects(n, self._geometry)
        scale = self._anim_scale
        if scale == 1.0:
            return rects
        geometry = self._geometry
        return [
            scaled_rect(rect, scale, geometry["width"], geometry["height"])
            for rect in rects
        ]

    def hover_at(self, x, y):
        """Move the selection to the card under the pointer; True if moved."""
        if not self.is_open or not self.candidates:
            return False
        index = hit_test(self.card_rects(), x, y)
        if index is None or index == self.index:
            return False
        self.index = index
        self._apply_selection()
        if self._fallback_active:
            self._schedule_fallback()
        return True

    def mouse_press(self, x, y, button):
        """Handle a popup button press; True when the switcher consumed it."""
        if not self.is_open or not self.candidates:
            return False
        if button in (4, 5):
            self._pressed_index = None
            self._advance(-1 if button == 4 else 1)
            return True
        if button != 1:
            return False
        index = hit_test(self.card_rects(), x, y)
        if index is None:
            # A click on the panel padding or between cards is "outside".
            self._pressed_index = None
            self.cancel()
            return True
        self._pressed_index = index
        self.index = index
        self._apply_selection()
        return True

    def mouse_release(self, x, y, button):
        """Commit a card only when press and release land on the same card."""
        if not self.is_open:
            return False
        qtile = getattr(self, "qtile", None)
        if qtile is not None and getattr(qtile, "_drag", None) is not None:
            # A mod1-drag owns the pointer grab: never swallow its release or
            # the grab (and workspace switching) stays stuck. Let the core
            # process_button_release end the drag.
            self._pressed_index = None
            return False
        pressed = self._pressed_index
        self._pressed_index = None
        if button != 1:
            return False
        index = hit_test(self.card_rects(), x, y)
        if pressed is None:
            # Qtile's root mouse grabs can swallow the ButtonPress (for
            # example the mod1-drag binding), leaving only the release; a
            # release on a card is still the click the user made.
            if index is None:
                return False
            self.index = index
            self.commit()
            # Let the core see the release so a drag started by the press
            # ends instead of leaking its pointer grab.
            return False
        if index != pressed:
            return True
        # Commit the pressed card: hover motion may have moved the selection.
        self.index = pressed
        self.commit()
        return True

    def _open_popup(self, qtile):
        dpy = _xopen()
        self._display = dpy
        _thumb_cache_cleanup_disk()
        tmp_base = TMP_BASE if os.path.isdir(TMP_BASE) else None
        self._tmpdir = tempfile.mkdtemp(prefix="qtile-switcher-", dir=tmp_base)
        n = len(self.candidates)
        screen = _pointer_screen(qtile)
        geometry = layout_geometry(n, max_width=getattr(screen, "width", None))
        self._geometry = geometry
        rects = card_rects(n, geometry)
        controls = []
        items = []
        # Resolve every thumbnail before showing: selected item first, all
        # under one deadline, so the popup never appears with an empty box.
        deadline = time.monotonic() + _THUMB_CAPTURE_BUDGET
        selected = self.index if 0 <= self.index < n else 0
        thumb_paths = {}
        for i in [selected] + [j for j in range(n) if j != selected]:
            out_path = os.path.join(self._tmpdir, f"thumb_{i}.png")
            thumb_paths[i] = _resolve_thumbnail(
                dpy,
                self.candidates[i],
                THUMB_WIDTH,
                THUMB_HEIGHT,
                out_path,
                deadline=deadline,
            )

        for i, win in enumerate(self.candidates):
            parts = card_parts(rects[i])
            surface = PopupText(
                text="",
                font=FONT,
                fontsize=TITLE_FONTSIZE,
                foreground=FG,
                background=THUMB_BG,
                highlight=ACCENT,
                highlight_method="border",
                highlight_border=2,
                highlight_radius=CARD_RADIUS,
                can_focus=False,
            )
            surface._card_rect = rects[i]
            thumb_path = thumb_paths.get(i)
            icon_path = _window_icon(win)
            thumb_kwargs = dict(
                background=THUMB_BG,
                highlight=ACCENT,
                highlight_method="block",
                highlight_radius=max(0, CARD_RADIUS - 4),
                can_focus=False,
            )
            if thumb_path:
                try:
                    thumb = PopupImage(filename=thumb_path, **thumb_kwargs)
                except Exception:
                    logger.exception("Alt+Tab image control failed")
                    thumb_path = None
            if not thumb_path:
                thumb = PopupText(
                    text=ICON_GLYPH,
                    font=FONT,
                    fontsize=ICON_FONTSIZE,
                    foreground=FG_DIM,
                    h_align="center",
                    v_align="middle",
                    **thumb_kwargs,
                )
            thumb._card_rect = parts["thumb"]
            if icon_path:
                try:
                    icon = PopupImage(
                        filename=icon_path,
                        background=THUMB_BG,
                        highlight_radius=max(0, CARD_RADIUS - 6),
                        can_focus=False,
                    )
                except Exception:
                    icon_path = None
            if not icon_path:
                icon = PopupText(
                    text=ICON_GLYPH,
                    font=FONT,
                    fontsize=ICON_FONTSIZE,
                    foreground=FG_DIM,
                    h_align="left",
                    v_align="middle",
                    background=THUMB_BG,
                    can_focus=False,
                )
            icon._card_rect = parts["icon"]
            title = PopupText(
                text=_window_label(win),
                font=FONT,
                fontsize=TITLE_FONTSIZE,
                foreground=FG,
                h_align="left",
                v_align="middle",
                wrap=False,
                background=THUMB_BG,
                can_focus=False,
            )
            title._card_rect = parts["title"]
            controls.extend([surface, thumb, icon, title])
            items.append(
                {
                    "win": win,
                    "surface": surface,
                    "thumb": thumb,
                    "icon": icon,
                    "title": title,
                    "controls": [surface, thumb, icon, title],
                }
            )

        self._items = items
        popup_kwargs = dict(
            rows=geometry["rows"],
            cols=geometry["cols"],
            controls=controls,
            width=geometry["width"],
            height=geometry["height"],
            background=BG,
            border=BORDER,
            border_width=1,
            opacity=1,
            close_on_click=False,
            keyboard_navigation=False,
            initial_focus=None,
            hide_on_mouse_leave=False,
            hide_on_timeout=0,
        )
        if SwitcherPopup is not None:
            popup = SwitcherPopup(qtile, switcher=self, **popup_kwargs)
        else:  # pragma: no cover - qtile_extras unavailable
            popup = PopupGridLayout(qtile, **popup_kwargs)
        self.popup = popup
        anchor = _popup_anchor(
            qtile, screen, geometry["width"], geometry["height"]
        )
        if anchor is not None:
            popup.show(x=anchor[0], y=anchor[1], relative_to=1)
        else:
            popup.show(centered=True)
        self._start_enter()
        self._apply_selection()
        self._start_keymap_poll()

    def _apply_selection(self):
        if not self.is_open:
            return
        for i, item in enumerate(self._items):
            selected = i == self.index
            background = CARD_BG_SELECTED if selected else THUMB_BG
            surface = item.get("surface")
            if surface is not None:
                surface._highlight = selected
            for control in item["controls"]:
                control.background = background
                if control is not surface:
                    control._highlight = False
            title = item.get("title")
            if title is not None:
                title.foreground = FG if selected else FG_DIM
        rects = card_rects(len(self._items), self._geometry)
        target = rects[self.index] if 0 <= self.index < len(rects) else None
        previous_rect = self._highlight_rect
        previous_index = self._highlight_index
        self._highlight_index = self.index
        self._highlight_active = target is not None
        self._highlight_from = previous_rect
        self._highlight_to = target
        if (
            previous_index is not None
            and previous_index != self.index
            and previous_rect is not None
            and target is not None
        ):
            if self._highlight_tween is not None:
                self._highlight_tween.cancel()
                self._highlight_tween = None
            self._highlight_tween = self._begin_highlight()
        if self._highlight_tween is not None and self._highlight_tween.running:
            # The moving border stands in for the target's static border until
            # it lands, so the selection change never jumps.
            surface = self._items[self.index].get("surface")
            if surface is not None:
                surface._highlight = False
        if self._highlight_tween is None or not self._highlight_tween.running:
            self._highlight_rect = target
        self._draw_cards()

    def _start_keymap_poll(self):
        if self._display is not None:
            try:
                alt_codes = []
                for sym in (0xFFE9, 0xFFEA):  # XK_Alt_L, XK_Alt_R
                    code = _x_keysym_to_keycode(self._display, sym)
                    if code:
                        alt_codes.append(int(code))
                esc_code = _x_keysym_to_keycode(self._display, 0xFF1B)  # XK_Escape
                self._keymap_alt = alt_codes
                self._keymap_esc = [int(esc_code)] if esc_code else []
            except Exception:
                self._keymap_alt = []
                self._keymap_esc = []
        else:
            self._keymap_alt = []
            self._keymap_esc = []
        self._fallback_active = False
        if self._auto_commit_on_alt_release and not self._keymap_alt:
            self._fallback_active = True
            self._schedule_fallback()
            return
        if not self._auto_commit_on_alt_release and not self._keymap_esc:
            return
        self._poll_timer = self.qtile.call_later(
            POLL_INTERVAL, self._poll_tick, self._generation
        )

    def _query_keymap(self):
        bits = _x_query_keymap(self._display)
        if bits is None:
            return None

        def down(code):
            return 0 < code < 256 and bool(bits[code >> 3] & (1 << (code & 7)))

        alt_down = any(down(code) for code in self._keymap_alt)
        esc_down = any(down(code) for code in self._keymap_esc)
        return alt_down, esc_down

    def _poll_tick(self, generation):
        self._poll_timer = None
        if not self.is_open or generation != self._generation:
            return
        state = self._query_keymap()
        if state is None:
            if self._auto_commit_on_alt_release:
                self._fallback_active = True
                self._schedule_fallback()
            return
        alt_down, esc_down = state
        if esc_down:
            self.cancel()
            return
        if self._auto_commit_on_alt_release and not alt_down:
            self.commit()
            return
        self._poll_timer = self.qtile.call_later(
            POLL_INTERVAL, self._poll_tick, generation
        )

    def _schedule_fallback(self):
        self._cancel_fallback_timer()
        if not self.is_open or self.qtile is None:
            return

        def fire(generation):
            self._fallback_timer = None
            if self.is_open and generation == self._generation:
                self.commit()

        self._fallback_timer = self.qtile.call_later(
            FALLBACK_COMMIT_SECONDS, fire, self._generation
        )

    def _cancel_poll_timer(self):
        handle = self._poll_timer
        self._poll_timer = None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()

    def _cancel_fallback_timer(self):
        handle = self._fallback_timer
        self._fallback_timer = None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()

    def _cleanup(self):
        self._generation += 1
        self._cancel_poll_timer()
        self._cancel_fallback_timer()
        self._cancel_anim()
        self._fallback_active = False
        self._closing = False
        self._anim_scale = 1.0
        self._anim_opacity = 1.0
        self._highlight_index = None
        self._highlight_rect = None
        self._highlight_from = None
        self._highlight_to = None
        self._highlight_active = False
        popup = self.popup
        self.popup = None
        if popup is not None and not (
            getattr(popup, "finalized", False)
            or getattr(popup, "_killed", False)
        ):
            try:
                popup.kill()
            except Exception:
                with contextlib.suppress(Exception):
                    popup.hide()
        tmpdir = self._tmpdir
        self._tmpdir = None
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
        dpy = self._display
        self._display = None
        _xclose(dpy)
        self.candidates = []
        self._items = []
        self._geometry = None
        self._pressed_index = None
        self.index = 0
        self.qtile = None
        self._keymap_alt = []
        self._keymap_esc = []


class TaskView(Switcher):
    """Static all-windows thumbnail grid for Win+Tab."""

    _auto_commit_on_alt_release = False

    def show(self, qtile, mru=None):
        if qtile is None:
            return False
        if self.is_open:
            return True
        if PopupGridLayout is None:
            cands = all_candidates(qtile)[:MAX_ITEMS]
            if cands:
                _remember(_MRU, cands[0])
                return focus_window(qtile, cands[0])
            return False
        _register_hook()
        candidates = all_candidates(qtile)[:MAX_ITEMS]
        if not candidates:
            return False
        self._cleanup()
        self.qtile = qtile
        self.candidates = candidates
        self.index = 0
        self._generation += 1
        try:
            self._open_popup(qtile)
        except Exception:
            logger.exception("Task view popup failed; focusing first window")
            win = self.candidates[0] if self.candidates else None
            self._cleanup()
            if win is not None:
                _remember(_MRU, win)
                focus_window(qtile, win)
            return False
        return True

    def select(self, index):
        if not self.is_open:
            return False
        if isinstance(index, bool) or not isinstance(index, int):
            return False
        if index < 0 or index >= len(self.candidates):
            return False
        self.index = index
        self._apply_selection()
        return True

    def commit_at(self, index, qtile=None):
        if not self.is_open:
            return False
        if isinstance(index, bool) or not isinstance(index, int):
            return False
        if index < 0 or index >= len(self.candidates):
            return False
        self.index = index
        self._apply_selection()
        return self.commit(qtile)


_DEFAULT = Switcher()
_TASK_VIEW = TaskView()


def show(qtile, mru=None, include_pair=False, all_monitors=False):
    return _DEFAULT.show(
        qtile, mru=mru, include_pair=include_pair, all_monitors=all_monitors
    )


def next(qtile=None, mru=None, include_pair=False, all_monitors=False):
    if not _DEFAULT.is_open and mru is not None:
        _DEFAULT._external_mru = mru
    return _DEFAULT.next(
        qtile, include_pair=include_pair, all_monitors=all_monitors
    )


def previous(qtile=None, mru=None, include_pair=False, all_monitors=False):
    if not _DEFAULT.is_open and mru is not None:
        _DEFAULT._external_mru = mru
    return _DEFAULT.previous(
        qtile, include_pair=include_pair, all_monitors=all_monitors
    )


def commit(qtile=None):
    return _DEFAULT.commit(qtile)


def cancel(qtile=None):
    return _DEFAULT.cancel(qtile)


def reset():
    _DEFAULT.reset()


def task_view(qtile):
    return _TASK_VIEW.show(qtile)


def task_view_select(index):
    return _TASK_VIEW.select(index)


def task_view_commit(qtile=None, index=None):
    if index is None:
        return _TASK_VIEW.commit(qtile)
    return _TASK_VIEW.commit_at(index, qtile)


def task_view_cancel():
    return _TASK_VIEW.cancel()


def task_view_reset():
    _TASK_VIEW.reset()


# ---------------------------------------------------------------------------
# Offline self-check (no X required)


# ---------------------------------------------------------------------------
# Offscreen preview render (visual check; needs cairocffi, no X)


def render_preview(path, n=7, selected=2, screen=(1920, 1080), labels=None):
    """Draw the switcher card layout to a PNG with fake windows.

    Returns a small report dict (panel bounds, sampled pixels) or None when
    cairocffi is unavailable. It reuses the same constants and pure layout as
    the popup; no qtile or X connection is involved.
    """
    try:
        import cairocffi as cairo
    except Exception:
        logger.warning("preview render needs cairocffi")
        return None
    n = max(1, min(int(n), MAX_ITEMS))
    selected = max(0, min(int(selected), n - 1))
    width, height = int(screen[0]), int(screen[1])
    geometry = layout_geometry(n, max_width=width)
    rects = card_rects(n, geometry)
    panel_x = (width - geometry["width"]) // 2
    panel_y = (height - geometry["height"]) // 2

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    def rgb(value):
        value = value.lstrip("#")
        return tuple(int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def rounded(x, y, w, h, r):
        r = min(r, w / 2, h / 2)
        ctx.new_sub_path()
        ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        ctx.close_path()

    # Fake wallpaper so the panel bounds are measurable.
    ctx.set_source_rgb(0.06, 0.10, 0.13)
    ctx.paint()

    ctx.set_source_rgb(*rgb(BG))
    rounded(panel_x, panel_y, geometry["width"], geometry["height"], CARD_RADIUS)
    ctx.fill_preserve()
    ctx.set_source_rgb(*rgb(BORDER))
    ctx.set_line_width(1)
    ctx.stroke()

    for i, (x, y, w, h) in enumerate(rects):
        ax, ay = panel_x + x, panel_y + y
        is_sel = i == selected
        ctx.set_source_rgb(*rgb(CARD_BG_SELECTED if is_sel else THUMB_BG))
        rounded(ax, ay, w, h, CARD_RADIUS)
        ctx.fill()
        if is_sel:
            ctx.set_source_rgb(*rgb(ACCENT))
            ctx.set_line_width(2)
            rounded(ax + 1, ay + 1, w - 2, h - 2, max(0, CARD_RADIUS - 1))
            ctx.stroke()

        parts = card_parts((x, y, w, h))
        tx, ty, tw, th = parts["thumb"]
        hue = (i * 0.13) % 1.0
        # Fake window capture: title bar with dots, then content lines.
        ctx.set_source_rgb(0.12 + 0.25 * hue, 0.14 + 0.2 * hue, 0.2 + 0.1 * hue)
        ctx.rectangle(panel_x + tx, panel_y + ty, tw, th)
        ctx.fill()
        ctx.set_source_rgb(0.08, 0.09, 0.11)
        ctx.rectangle(panel_x + tx, panel_y + ty, tw, 18)
        ctx.fill()
        for dot in range(3):
            ctx.set_source_rgb(0.8, 0.55 + 0.1 * dot, 0.35)
            ctx.arc(panel_x + tx + 10 + dot * 10, panel_y + ty + 9, 3, 0, 2 * math.pi)
            ctx.fill()
        ctx.set_source_rgb(0.35, 0.37, 0.4)
        for line in range(4):
            ly = panel_y + ty + 34 + line * 14
            ctx.rectangle(panel_x + tx + 10, ly, tw - 20 - (line % 2) * 60, 6)
            ctx.fill()

        ix, iy, iw, ih = parts["icon"]
        ctx.set_source_rgb(0.25 + 0.2 * hue, 0.3, 0.35 + 0.2 * hue)
        rounded(panel_x + ix, panel_y + iy, iw, ih, 4)
        ctx.fill()
        title = (labels or {}).get(i) or f"window-{i + 1}"
        lx, ly, lw, lh = parts["title"]
        ctx.save()
        ctx.rectangle(panel_x + lx, panel_y + ly, lw, lh)
        ctx.clip()
        ctx.set_source_rgb(*rgb(FG if is_sel else FG_DIM))
        ctx.set_font_size(TITLE_FONTSIZE)
        ctx.select_font_face("monospace")
        ctx.move_to(panel_x + lx, panel_y + ly + lh / 2 + TITLE_FONTSIZE / 3)
        ctx.show_text(title[:TITLE_MAX_CHARS])
        ctx.restore()

    surface.flush()
    stride = surface.get_stride()
    data = bytes(surface.get_data())

    def pixel(px, py):
        off = py * stride + px * 4
        b, g, r, _a = data[off : off + 4]
        return (r, g, b)

    paper = pixel(2, 2)
    sx, sy = rects[selected][0], rects[selected][1]
    accent = tuple(int(round(c * 255)) for c in rgb(ACCENT))

    def row_extent(py):
        xs = [px for px in range(width) if pixel(px, py) != paper]
        return (min(xs), max(xs)) if xs else None

    def col_extent(px):
        ys = [py for py in range(height) if pixel(px, py) != paper]
        return (min(ys), max(ys)) if ys else None

    mid_row = row_extent(panel_y + geometry["height"] // 2)
    mid_col = col_extent(panel_x + geometry["width"] // 2)
    measured = None
    if mid_row is not None and mid_col is not None:
        measured = (
            mid_row[0],
            mid_col[0],
            mid_row[1] - mid_row[0] + 1,
            mid_col[1] - mid_col[0] + 1,
        )
    report = {
        "path": str(path),
        "panel": (panel_x, panel_y, geometry["width"], geometry["height"]),
        "measured_panel": measured,
        # The 1px border straddles the panel edge, so the measured span may
        # include one border pixel on each side.
        "panel_matches": measured
        in (
            (panel_x, panel_y, geometry["width"], geometry["height"]),
            (panel_x - 1, panel_y - 1, geometry["width"] + 2, geometry["height"] + 2),
        ),
        "cols": geometry["cols"],
        "rows": geometry["rows"],
        "paper": pixel(2, 2),
        "panel_pixel": pixel(panel_x + geometry["width"] // 2, panel_y + 4),
        "selected_edge": pixel(
            panel_x + sx + 1, panel_y + sy + rects[selected][3] // 2
        ),
        "selected_edge_is_accent": pixel(
            panel_x + sx + 1, panel_y + sy + rects[selected][3] // 2
        )
        == accent,
    }
    surface.write_to_png(str(path))
    return report


def _self_test():
    # Animation frames are exercised in scripts/checks.py; this test asserts
    # end states, so every tween snaps.
    scale = ui_tween.ANIMATION_SCALE
    ui_tween.ANIMATION_SCALE = 0
    try:
        _self_test_body()
    finally:
        ui_tween.ANIMATION_SCALE = scale


def _self_test_body():
    _thumbnails._self_test()
    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.windows = []
            self.focus_history = []
            self.screen = None

    class FakeWindow:
        def __init__(self, name, group, wm_type="normal"):
            self.name = name
            self.group = group
            self.wm_type = wm_type
            self.wid = 0
            self.floating = False
            self.minimized = False
            self.hidden = False
            group.windows.append(self)

        def get_wm_class(self):
            return ("test", self.name)

        def get_wm_icon_name(self):
            return None

        def get_wm_type(self):
            return self.wm_type

    class FakeQtile:
        def __init__(self, groups, current):
            self.groups = groups
            self.current_group = current.group
            self.current_window = current
            self.windows_map = {}
            self.current_screen = None
            self.screens = []

        def call_later(self, delay, func, *args):
            class _Timer:
                def cancel(self):
                    pass

            return _Timer()

    g1 = FakeGroup("g1")
    scratch = FakeGroup("scratchpad")
    cur = FakeWindow("current", g1)
    a = FakeWindow("a", g1)
    b = FakeWindow("b", g1)
    f = FakeWindow("scratch", scratch)
    dock = FakeWindow("dock", g1, wm_type="dock")
    desk = FakeWindow("desk", g1, wm_type="desktop")
    dead_group = FakeGroup("old")
    dead = FakeWindow("dead", dead_group)
    dead_group.windows.remove(dead)  # window no longer managed
    g1.focus_history = [cur, a, b]
    scratch.focus_history = [f]
    q = FakeQtile([g1, scratch], cur)
    q.windows_map = {
        id(cur): cur,
        id(a): a,
        id(b): b,
        id(f): f,
        id(dock): dock,
        id(desk): desk,
        id(dead): dead,
    }

    mru = [cur, b, dead, a, f, dock, desk]
    got = ordered_candidates(q, current=cur, mru=mru)
    assert got == [cur, b, a], [w.name for w in got]
    assert (
        f not in got
        and dock not in got
        and desk not in got
        and dead not in got
        and cur in got
    )

    # MRU list is preferred over group fallback order, filters other groups,
    # and deduplicates windows.
    got2 = ordered_candidates(q, current=a, mru=[f, b])
    assert got2 == [b, a, cur], [w.name for w in got2]
    assert f not in got2 and a in got2 and cur in got2

    # No current parameter still includes the focused window from qtile.
    got3 = ordered_candidates(q, mru=[cur, b, a, f])
    assert got3 == [cur, b, a], [w.name for w in got3]

    # Switching active workspace excludes other-group windows, including MRU
    # entries, while keeping that workspace's focused window.
    q3 = FakeQtile([g1, scratch], f)
    q3.windows_map = q.windows_map
    alt3 = ordered_candidates(q3, current=f, mru=[cur, b, a, f])
    assert alt3 == [f], [w.name for w in alt3]
    assert f in alt3 and cur not in alt3 and a not in alt3

    # Active screen's group wins when current_screen.group is available.
    class FakeScreen:
        group = scratch

    q3.current_screen = FakeScreen()
    q3.current_group = g1
    alt_screen = ordered_candidates(q3, current=f, mru=[cur, b, a, f])
    assert alt_screen == [f], [w.name for w in alt_screen]
    assert cur not in alt_screen and a not in alt_screen

    # Two-window desktop: Alt+Tab and task view include the focused window.
    g2 = FakeGroup("g2")
    cur2 = FakeWindow("focused", g2)
    other = FakeWindow("other", g2)
    g2.focus_history = [cur2, other]
    q2 = FakeQtile([g2], cur2)
    q2.windows_map = {id(cur2): cur2, id(other): other}
    alt2 = ordered_candidates(q2, current=cur2, mru=[cur2, other])
    assert alt2 == [cur2, other], [w.name for w in alt2]
    assert cur2 in alt2
    view2 = all_candidates(q2)
    assert view2 == [cur2, other], [w.name for w in view2]
    assert _preferred_index(alt2, cur2) == 1
    assert _preferred_index([cur2], cur2) == 0

    # Task view includes the current window in static group/window order.
    all_win = all_candidates(q)
    assert all_win == [cur, a, b, f], [w.name for w in all_win]
    assert dock not in all_win and desk not in all_win and dead not in all_win
    assert _DEFAULT is not _TASK_VIEW
    assert _DEFAULT._auto_commit_on_alt_release is True
    assert _TASK_VIEW._auto_commit_on_alt_release is False

    # Win+Tab task view: static all-window layout, cached preview + icon/glyph
    # fallback, index selection and commit, with Alt+Tab state untouched.
    orig_grid, orig_image, orig_text = PopupGridLayout, PopupImage, PopupText
    orig_popup_cls = SwitcherPopup
    orig_xopen, orig_xclose = _xopen, _xclose
    orig_icon = _window_icon
    orig_focus = focus_window
    mru_before = list(_MRU)
    focused = []

    class _Ctl:
        def __init__(self, **kw):
            self.kwargs = kw
            self._highlight = False

    class _Img(_Ctl):
        pass

    class _Txt(_Ctl):
        pass

    class _Grid:
        def __init__(self, qtile, **kw):
            self.qtile = qtile
            self.kwargs = kw
            self.finalized = False
            self._killed = False
            self.shown = None
            self.draws = 0

        def show(self, **kw):
            self.shown = kw

        def draw(self):
            self.draws += 1

        def kill(self):
            self._killed = True

    try:
        globals()["PopupGridLayout"] = _Grid
        globals()["SwitcherPopup"] = _Grid
        globals()["PopupImage"] = _Img
        globals()["PopupText"] = _Txt
        globals()["_xopen"] = lambda: None
        globals()["_xclose"] = lambda dpy: None
        globals()["focus_window"] = lambda qt, w: focused.append(w) or True
        with tempfile.TemporaryDirectory() as td:
            icon = os.path.join(td, "icon.png")
            with open(icon, "wb") as fh:
                fh.write(b"png")
            _THUMB_CACHE[4242] = {
                "data": b"png",
                "stamp": time.time(),
                "last": time.monotonic(),
                "size": 3,
            }
            globals()["_window_icon"] = (
                lambda win: icon if win.name == "b" else None
            )
            a.wid = 4242
            try:
                assert task_view(q) is True
                tv = _TASK_VIEW
                assert tv.is_open and tv.candidates == [cur, a, b, f]
                popup = tv.popup
                kw = popup.kwargs
                geo = layout_geometry(4)
                assert kw["cols"] == 4 and kw["rows"] == 1, kw
                assert kw["width"] == geo["width"]
                assert kw["height"] == geo["height"]
                assert popup.shown == {"centered": True}
                items = tv._items
                thumb_cur = items[0]["controls"][1]
                thumb_a = items[1]["controls"][1]
                icon_b = items[2]["controls"][2]
                assert isinstance(thumb_a, _Img)
                with open(thumb_a.kwargs["filename"], "rb") as fh:
                    assert fh.read() == b"png"
                assert isinstance(icon_b, _Img)
                assert icon_b.kwargs["filename"] == icon
                assert isinstance(thumb_cur, _Txt)
                assert thumb_cur.kwargs["text"] == ICON_GLYPH

                assert task_view_select(2) is True
                assert tv.index == 2
                for i, item in enumerate(items):
                    assert item["surface"]._highlight is (i == 2)
                    assert all(
                        c._highlight is False for c in item["controls"][1:]
                    )
                assert task_view_select(-1) is False
                assert task_view_select(4) is False
                assert task_view_select(True) is False
                assert task_view_select("1") is False
                assert tv.index == 2

                assert task_view_commit(q, 1) is True
                assert focused == [a], [w.name for w in focused]
                assert popup._killed and not tv.is_open
                assert _MRU and _MRU[0] is a
                assert _DEFAULT.candidates == [] and not _DEFAULT.is_open
                assert task_view_select(1) is False
            finally:
                a.wid = 0
                task_view_reset()
                _THUMB_CACHE.pop(4242, None)

            # Alt+Tab popup on a two-window desktop lists both windows and
            # starts on the other window so Alt release still switches.
            _MRU[:] = [cur2, other]
            try:
                assert _DEFAULT.show(q2) is True
                sw = _DEFAULT
                assert sw.candidates == [cur2, other], [
                    w.name for w in sw.candidates
                ]
                assert sw.index == 1
                popup_alt = sw.popup
                assert popup_alt.kwargs["cols"] == 2
                assert len(sw._items) == 2
                assert sw._items[0]["win"] is cur2
                assert sw._items[1]["win"] is other
                assert sw.next(q2) is True and sw.index == 0
                assert sw.cancel() is True
                assert popup_alt._killed and not sw.is_open
            finally:
                reset()

            # T80: Win+Alt+Tab unions the active workspace pair, default does not.
            gp1 = FakeGroup("1")
            gp1b = FakeGroup("1b")
            gp2 = FakeGroup("2")
            u = FakeWindow("pair-src", gp1)
            v = FakeWindow("pair-other-screen", gp1b)
            w = FakeWindow("other-workspace", gp2)
            qp = FakeQtile([gp1, gp1b, gp2], u)
            qp.groups_map = {"1": gp1, "1b": gp1b, "2": gp2}
            qp.windows_map = {id(u): u, id(v): v, id(w): w}
            default_got = ordered_candidates(qp, current=u, mru=[u, v, w])
            assert default_got == [u], [x.name for x in default_got]
            pair_got = ordered_candidates(
                qp, current=u, mru=[u, v, w], include_pair=True
            )
            assert pair_got == [u, v], [x.name for x in pair_got]

            # T75c: Alt+Tab follows the monitor under the pointer and falls
            # back to current_screen; Win+Alt+Tab unions all monitor groups.
            class FakePointerScreen:
                def __init__(self, x, width, group):
                    self.x = x
                    self.y = 0
                    self.width = width
                    self.height = 1080
                    self.group = group

            gleft = FakeGroup("leftg")
            gright = FakeGroup("rightg")
            gother = FakeGroup("otherg")
            wl = FakeWindow("left-win", gleft)
            wr = FakeWindow("right-win", gright)
            wo = FakeWindow("other-win", gother)
            sleft = FakePointerScreen(0, 1920, gleft)
            sright = FakePointerScreen(1920, 1440, gright)
            gleft.screen, gright.screen = sleft, sright
            qps = FakeQtile([gleft, gright, gother], wl)
            qps.screens = [sleft, sright]
            qps.current_screen = sleft
            qps.groups_map = {
                "leftg": gleft,
                "rightg": gright,
                "otherg": gother,
            }
            qps.windows_map = {id(wl): wl, id(wr): wr, id(wo): wo}
            orig_pointer_root_xy = _workspaces._pointer_root_xy
            try:
                _workspaces._pointer_root_xy = lambda: (2500, 400)
                assert _pointer_screen(qps) is sright
                assert _screen_at_xy(qps, 1919, 10) is sleft
                assert _screen_at_xy(qps, 1920, 10) is sright
                assert _screen_at_xy(qps, 5000, 10) is None
                right_got = ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo]
                )
                assert right_got == [wr], [x.name for x in right_got]
                union_got = ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo], all_monitors=True
                )
                assert union_got == [wl, wr], [x.name for x in union_got]
                assert wo not in union_got

                _workspaces._pointer_root_xy = lambda: None
                assert _pointer_screen(qps) is sleft
                assert ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo]
                ) == [wl]
                qps.current_screen = sright
                fallback_got = ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo]
                )
                assert fallback_got == [wr], [x.name for x in fallback_got]

                # T133: cursor on screen 1 (focus on screen 2) anchors the
                # popup on screen 1; the all-monitor union list is unchanged.
                anchor_left = _popup_anchor(qps, sleft, 400, 200)
                assert anchor_left is not None
                assert anchor_left[0] + sright.x == (1920 - 400) // 2, anchor_left
                assert anchor_left[1] + sright.y == (1080 - 200) // 2, anchor_left
                anchor_right = _popup_anchor(qps, sright, 400, 200)
                assert anchor_right is not None
                assert (
                    anchor_right[0] + sright.x == 1920 + (1440 - 400) // 2
                ), anchor_right
                assert (
                    anchor_right[1] + sright.y == (1080 - 200) // 2
                ), anchor_right
                assert _popup_anchor(qps, None, 400, 200) is None
                _workspaces._pointer_root_xy = lambda: (500, 500)
                sw = Switcher()
                try:
                    assert sw.show(qps, mru=[wl, wr, wo]) is True
                    assert sw.candidates == [wl], [
                        x.name for x in sw.candidates
                    ]
                    shown = sw.popup.shown
                    grid_kw = sw.popup.kwargs
                    assert "centered" not in shown, shown
                    abs_x = shown["x"] + sright.x
                    abs_y = shown["y"] + sright.y
                    assert abs_x == (1920 - grid_kw["width"]) // 2, shown
                    assert abs_y == (1080 - grid_kw["height"]) // 2, shown
                    union_after = ordered_candidates(
                        qps, current=wl, mru=[wl, wr, wo], all_monitors=True
                    )
                    assert union_after == union_got, [
                        x.name for x in union_after
                    ]
                finally:
                    sw.cancel()
            finally:
                _workspaces._pointer_root_xy = orig_pointer_root_xy
    finally:
        globals()["PopupGridLayout"] = orig_grid
        globals()["SwitcherPopup"] = orig_popup_cls
        globals()["PopupImage"] = orig_image
        globals()["PopupText"] = orig_text
        globals()["_xopen"] = orig_xopen
        globals()["_xclose"] = orig_xclose
        globals()["_window_icon"] = orig_icon
        globals()["focus_window"] = orig_focus
        _MRU[:] = mru_before

    # Card layout: geometry, rects, hit test and wrap/hover selection.
    geo = layout_geometry(5)
    assert geo["cols"] == 4 and geo["rows"] == 2, geo
    assert geo["width"] == MARGIN * 2 + 4 * CARD_WIDTH + 3 * CARD_GAP
    assert geo["height"] == MARGIN * 2 + 2 * CARD_HEIGHT + CARD_GAP
    rects = card_rects(5, geo)
    assert len(rects) == 5
    assert rects[0] == (MARGIN, MARGIN, CARD_WIDTH, CARD_HEIGHT), rects[0]
    assert rects[4][0] == MARGIN
    assert rects[4][1] == MARGIN + CARD_HEIGHT + CARD_GAP
    assert layout_geometry(5, max_width=1000)["cols"] == 2
    assert hit_test(rects, MARGIN + 1, MARGIN + 1) == 0
    assert hit_test(rects, MARGIN + CARD_WIDTH + CARD_GAP // 2, MARGIN + 1) is None
    assert hit_test(rects, -5, 0) is None
    parts = card_parts(rects[0])
    assert parts["thumb"][2] == THUMB_WIDTH and parts["thumb"][3] == THUMB_HEIGHT
    assert parts["icon"][2] == ICON_SIZE
    assert parts["title"][0] > parts["icon"][0]

    committed = []

    class _Pop:
        finalized = False
        _killed = False

        def draw(self):
            pass

    class _Ctl2:
        pass

    probe = object.__new__(Switcher)
    probe.candidates = [object(), object(), object()]
    probe.index = 0
    probe._geometry = layout_geometry(3)
    probe._items = [
        {"controls": [_Ctl2()], "surface": _Ctl2()} for _ in range(3)
    ]
    probe.popup = _Pop()
    probe._pressed_index = None
    probe._fallback_active = False
    probe.commit = lambda qtile=None: committed.append(probe.index) or True
    rects3 = card_rects(3)
    assert probe.hover_at(rects3[1][0] + 2, rects3[1][1] + 2) is True
    assert probe.index == 1
    assert probe._items[1]["surface"]._highlight is True
    assert probe._items[0]["surface"]._highlight is False
    assert probe.hover_at(rects3[1][0] + 2, rects3[1][1] + 2) is False
    assert probe.mouse_press(rects3[1][0] + 2, rects3[1][1] + 2, 1) is True
    assert probe.mouse_release(rects3[1][0] + 2, rects3[1][1] + 2, 1) is True
    assert committed == [1], committed
    assert probe.mouse_press(0, 0, 5) is True and probe.index == 2
    assert probe.mouse_press(0, 0, 4) is True and probe.index == 1
    committed[:] = []
    assert probe.mouse_press(rects3[0][0] + 2, rects3[0][1] + 2, 1) is True
    assert probe.mouse_release(rects3[2][0] + 2, rects3[2][1] + 2, 1) is True
    assert committed == [], committed

    print("switcher self-test: ok")


if __name__ == "__main__":
    _self_test()

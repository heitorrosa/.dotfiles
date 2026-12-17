"""Self-contained DockWidget for Qtile bars.

A rounded, translucent dock rendered directly with the Qtile Drawer/cairo.
It embeds pinned application buttons and running windows from ``qtile.groups``,
with hover magnification, launch/focus, middle-click close/mute, wheel volume,
hover minimize/maximize/close controls, a right-click context menu and an
optional auto-hide mode.

Quick start (in a Qtile config)::

    from libqtile import bar
    from dock import DockWidget, PINNED

    dock = bar.Bar(
        [DockWidget(pinned=PINNED, auto_hide=False)],
        size=54,
        background="#00000000",
        margin=[0, 0, 10, 0],
        reserve=False,
    )

The widget assumes a horizontal bar. Pin a transparent bar background (and
reserve=False for auto-hide); the pill itself is drawn by the widget.

Configuration
-------------
``DockWidget(length=bar.CALCULATED, pinned=None, config=None, **kwargs)``
accepts the usual Qtile widget keyword arguments. ``pinned`` (or ``config``)
may be a list or dict of app specs. A spec is either a command string
(launched via shlex split, icon/wm_class/name default to that string) or a
dict with keys: ``id``, ``name``, ``launch`` (list or string), ``wm_class``
(string or list), ``icon``/``icons`` (icon names or absolute paths) and
``glyph`` (Nerd Font fallback glyph). Defaults are exported in ``PINNED``:
Files (pcmanfm-qt), Terminal (kitty), Launcher (rofi) and Browser (firefox).

Main options and defaults::

    pinned = PINNED
    font = "JetBrainsMono Nerd Font"
    foreground = "#f2eee8"      foreground_dim = "#b3aba0"
    accent = "#d2b48c"          danger = "#d25a4e"
    clear_color = "#00000000"   # overrides widget transparent clear
    pill_background = "#1a1714e6"  pill_border = "#3b332c"
    pill_border_width = 1       pill_radius = 14
    pill_margin = 4             pill_padding = 4
    item_width = 42             icon_size = 26        item_gap = 6
    hover_scale = 1.45          hover_radius = 100    animation_ms = 200
    hover_poll_interval = 0.03  poll_interval = 0.08
    auto_hide = False           start_hidden = False
    hide_delay = 0.7            hot_zone = 8
    show_labels = False         label_size = 8
    show_controls = True        control_size = 12
    hover_background = "#2f2822b0"  active_background = "#3a3028"
    preview_enabled = True  preview_delay = 0.5
    preview_width = 200     preview_height = 120
    volume_enabled = True       show_windows = True
    volume_glyph = "\uf028"     mute_glyph = "\uf026"
    menu_width = 240            menu_fontsize = 11
    menu_background = "#1a1714f2"  menu_highlight = "#3a3028"

Public API
----------
``PINNED``
    Default pinned app specs.
``normalize_apps(apps=None) -> list[dict]``
    Normalise string/dict app specs into the internal dict form.
``icon_path(name, size=48, extra_names=()) -> str | None``
    Resolve an icon name or path through xdg/icon theme directories.
``window_icon(win, size=48) -> str | None`` and
``window_wm_class(win) -> list[str]``, ``window_name(win) -> str``:
    Icon/name/class lookups for Qtile window objects.
``app_name(app) -> str``, ``app_icon(app, size=48) -> str | None``,
``lookup_name(obj) -> str``, ``lookup_icon(obj, size=48) -> str | None``:
    Generic lookups accepting specs or window objects.
``DockWidget`` methods: ``button_press(x, y, button)``, ``mouse_enter(x, y)``,
``mouse_leave(x, y)``, ``draw()``, ``refresh()`` (mark items dirty and redraw),
``calculate_length()``, plus Qtile hooks ``_configure``, ``timer_setup``,
``finalize``.

Interactions
------------
* Left click item: focus running window, or launch pinned app if it has no
  window (clicking a multi-window pinned app focuses its current/first window).
* Middle click taskbar item: close all windows in this bar's current
  group/workspace; on the volume item it toggles mute.
* Ctrl+left click taskbar item (Windhawk keysToEndTask): end all windows in
  this bar's current group/workspace (desktop excluded).
* Wheel up/down inside the dock: ``pactl set-sink-volume @DEFAULT_SINK@
  +2%`` / ``-2%`` (updated state read back with ``pactl get-sink-*``).
  Wheel and mute are skipped, with no OSD/redraw feedback, while the
  focused window is fullscreen (the bar stays below it; see T78b).
* Left click volume item toggles mute; right click any item opens the
  context menu (Minimize, Maximize, Keep above/Unkeep above, Close, Close all
  for multi-window apps, Launch for a pinned app without windows, volume
  Mute/Volume actions). Uses qtile_extras PopupMenu when available.
* Hovering an item magnifies neighbours (cosine falloff, 100px radius,
  ``hover_scale`` (default 1.45x, honored as configured), 200ms ease-out); a
  hovered window item shows small minimize, maximize and close controls over
  the top of its slot.
* Hovering a task item for ``preview_delay`` seconds shows a small window
  preview popup above the dock using in-RAM XComposite thumbnails from
  ``switcher._resolve_thumbnail``: thumbnails are prewarmed one capture per
  tick during the delay and the popup is built synchronously with a bounded
  capture budget (icon/glyph fallback; disabled safely if the preview toolkit
  or switcher is unavailable).
* Auto-hide hides only the dock widget itself while keeping the bar and its
  other widgets visible; pointer polling uses ``qtile.core.get_mouse_position``
  and the bar's ``reserve`` flag is never modified. Re-reads window/group
  state through libqtile hooks (when present).

Known limitations / degradation
-------------------------------
* Icons come from the XDG icon theme or listed paths; missing or undecodable
  icons fall back to Nerd Font glyphs, then to the item name's first letter.
  Surfaces are cached per path and lookup size.
* Volume controls require the ``pactl`` binary and a running PulseAudio or
  PipeWire server; failures are logged once and leave the volume item inert.
* Context menu requires ``qtile_extras.popup.menu``; if unavailable the menu
  is disabled with a warning instead of breaking the dock.
* Auto-hide only works when Qtile exposes ``core.get_mouse_position`` (X11 and
  backends implementing it) and the bar is placed near the screen bottom;
  otherwise the dock simply stays visible.
* Running windows are collected from the bar screen's current group (each
  bar/screen filters independently); a focused window in that group is always
  included. Desktop windows (``wm_type == "desktop"``) are skipped. Pinned
  windows are grouped under their pinned button rather than duplicated as
  anonymous windows.
* No titlebar is drawn; labels are off by default (``show_labels=True``
  draws small window/app names under icons when space allows). Window titles
  are available through ``window_name`` and the context menu.
* No external tools are spawned at import time; no PyQt/Pillow/xlib/
  xdotool/ImageMagick dependencies are used.
"""

from __future__ import annotations

import functools
import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time

from libqtile import bar, hook
from libqtile.log_utils import logger
from libqtile.utils import rgb as _libqtile_rgb
from libqtile.widget import base

try:
    import cairocffi
    import cairocffi.pixbuf  # noqa: F401
except Exception:  # pragma: no cover - depends on system libs
    cairocffi = None

try:
    from xdg.IconTheme import getIconPath as _xdg_get_icon_path
except Exception:  # pragma: no cover - optional dependency
    _xdg_get_icon_path = None

try:
    from qtile_extras.popup.menu import PopupMenu, PopupMenuItem
except Exception:  # pragma: no cover - optional dependency
    PopupMenu = None
    PopupMenuItem = None

try:
    from qtile_extras.popup.toolkit import PopupGridLayout, PopupImage, PopupText
except Exception:  # pragma: no cover - optional dependency
    PopupGridLayout = PopupImage = PopupText = None


PINNED = [
    {
        "id": "files",
        "name": "Files",
        "wm_class": ["pcmanfm-qt", "pcmanfm"],
        "launch": ["pcmanfm-qt"],
        "icon": "system-file-manager",
        "icons": ["system-file-manager", "folder", "folder-open", "pcmanfm-qt"],
        "glyph": "\uf07c",
    },
    {
        "id": "terminal",
        "name": "Terminal",
        "wm_class": ["kitty", "org.wezfurlong.kitty"],
        "launch": ["kitty"],
        "icon": "kitty",
        "icons": ["kitty", "org.wezfurlong.kitty", "utilities-terminal", "terminal"],
        "glyph": "\uf120",
    },
    {
        "id": "launcher",
        "name": "Launcher",
        "wm_class": ["rofi", "dmenu", "wofi"],
        "launch": ["rofi", "-show", "drun"],
        "icon": "rofi",
        "icons": ["rofi", "system-search", "system-run", "preferences-system"],
        "glyph": "\uf002",
    },
    {
        "id": "browser",
        "name": "Browser",
        "wm_class": ["firefox", "firefox-esr", "librewolf", "chromium", "google-chrome", "brave-browser"],
        "launch": ["firefox"],
        "icon": "firefox",
        "icons": ["firefox", "firefox-esr", "web-browser", "org.mozilla.firefox"],
        "glyph": "\uf269",
    },
]

_DEFAULT_GLYPH = "\uf15b"
_PREVIEW_SYNC_BUDGET = 0.15
_PREVIEW_PREWARM_SLICE = 0.03
_VOLUME_RE = re.compile(r"(\d+)%")
_X11_CONTROL_MASK = 0x0004
_GLYPH_RULES = (
    (("terminal", "kitty", "alacritty", "wezterm", "foot", "xterm", "konsole"), "\uf120"),
    (("file", "pcmanfm", "thunar", "nautilus", "dolphin"), "\uf07c"),
    (("rofi", "dmenu", "wofi", "launcher", "launch", "search"), "\uf002"),
    (("firefox", "chromium", "chrome", "brave", "browser", "librewolf"), "\uf269"),
    (("code", "codium", "vscode"), "\uf121"),
    (("spotify",), "\uf1bc"),
    (("volume",), "Vol"),
)
_ICON_ALIASES = {
    "pcmanfm-qt": ("pcmanfm-qt", "pcmanfm", "system-file-manager", "folder"),
    "pcmanfm": ("pcmanfm", "pcmanfm-qt", "system-file-manager", "folder"),
    "firefox-esr": ("firefox-esr", "firefox", "web-browser", "org.mozilla.firefox"),
    "firefox": ("firefox", "firefox-esr", "web-browser", "org.mozilla.firefox"),
    "librewolf": ("librewolf", "firefox", "web-browser"),
    "chromium": ("chromium", "chromium-browser", "google-chrome", "web-browser"),
    "google-chrome": ("google-chrome", "chromium", "web-browser"),
    "org.wezfurlong.kitty": (
        "kitty",
        "org.wezfurlong.kitty",
        "terminal",
        "utilities-terminal",
    ),
    "kitty": ("kitty", "org.wezfurlong.kitty", "terminal", "utilities-terminal"),
    "code": ("code", "vscode", "com.visualstudio.code", "text-editor"),
    "codium": ("codium", "vscodium", "com.vscodium.codium", "code", "text-editor"),
    "thunar": ("thunar", "system-file-manager", "folder"),
    "nautilus": ("nautilus", "system-file-manager", "folder"),
    "org.gnome.nautilus": ("nautilus", "system-file-manager", "folder"),
    "spotify": ("spotify", "spotify-client", "multimedia-audio-player"),
    "qterminal": ("qterminal", "utilities-terminal", "terminal"),
}


def _safe_getattr(obj, name, default=None):
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def _taskbar_menu_position(bar, qtile, anchor_x, width, height, gap=6):
    """Return PopupGridLayout.show(relative_to=1) coords above the taskbar."""
    bar_x = float(_safe_getattr(bar, "x", 0) or 0)
    bar_y = float(_safe_getattr(bar, "y", 0) or 0)
    bar_w = float(_safe_getattr(bar, "width", 0) or 0)
    bar_h = float(_safe_getattr(bar, "height", 0) or 0)
    current_screen = _safe_getattr(qtile, "current_screen", None)
    bar_screen = _safe_getattr(bar, "screen", None)
    screen = bar_screen if bar_screen is not None else current_screen
    sx = float(_safe_getattr(screen, "x", 0) or 0)
    sy = float(_safe_getattr(screen, "y", 0) or 0)
    sw = float(_safe_getattr(screen, "width", 0) or 0)
    sh = float(_safe_getattr(screen, "height", 0) or 0)
    if anchor_x is None:
        anchor_x = bar_x + bar_w / 2.0
    abs_x = float(anchor_x) - width / 2.0
    abs_y = bar_y - height - gap
    if sh > 0 and abs_y < sy:
        abs_y = bar_y + bar_h + gap
    if sw > 0:
        abs_x = min(max(abs_x, sx), sx + sw - width)
    if sh > 0:
        abs_y = min(max(abs_y, sy), sy + sh - height)
    origin = current_screen if current_screen is not None else screen
    origin_x = float(_safe_getattr(origin, "x", 0) or 0)
    origin_y = float(_safe_getattr(origin, "y", 0) or 0)
    return int(round(abs_x - origin_x)), int(round(abs_y - origin_y))


def _window_ident(win):
    """Stable identity for a window across item refresh/reorder."""
    ident = _safe_getattr(win, "wid", None)
    if ident is None:
        inner = _safe_getattr(win, "window", None)
        ident = _safe_getattr(inner, "wid", None) or _safe_getattr(inner, "id", None)
    return ident if ident is not None else id(win)


def _preview_strip_index(x, count, cell_width, margin=4):
    """Map popup-local x to a thumbnail column index (clamped)."""
    if count <= 0:
        return None
    try:
        width = float(cell_width) or 1.0
        index = int((float(x) - float(margin)) // width)
    except Exception:
        return None
    return max(0, min(int(count) - 1, index))


def _safe_str(value):
    try:
        return "" if value is None else str(value)
    except Exception:
        return ""


@functools.lru_cache(maxsize=256)
def _desktop_entry_icon(name):
    """Return the Icon= value of the first matching .desktop entry, if any."""
    base = _safe_str(name).strip()
    if not base:
        return None
    if base.lower().endswith(".desktop"):
        base = base[:-8]
    if not base:
        return None
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    roots = [data_home] + [d for d in data_dirs.split(":") if d]
    file_names = []
    for stem in (base, base.lower()):
        file_name = stem + ".desktop"
        if file_name not in file_names:
            file_names.append(file_name)
    for root in roots:
        apps = os.path.join(root, "applications")
        for file_name in file_names:
            path = os.path.join(apps, file_name)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith("Icon="):
                            value = line[5:].strip()
                            if value:
                                return value
            except OSError:
                continue
    return None


def _icon_candidates(name):
    """Ordered icon names to try for a window/app name (aliases last)."""
    base = _safe_str(name).strip()
    if not base:
        return []
    if base.lower().endswith(".desktop"):
        base = base[:-8]

    candidates = []
    seen = set()

    def add(cand):
        cand = _safe_str(cand).strip()
        if cand and cand not in seen:
            seen.add(cand)
            candidates.append(cand)

    add(base)
    add(base.lower())
    add(base.replace("_", "-"))
    add(base.replace(" ", "-"))
    for key in (base.lower(), base.lower().replace("_", "-")):
        for alias in _ICON_ALIASES.get(key, ()):
            add(alias)
    for part in re.split(r"[-_.\s]+", base):
        if len(part) >= 3:
            add(part)
            add(part.lower())
    desktop_icon = _desktop_entry_icon(base)
    if desktop_icon:
        add(desktop_icon)
    for cand in list(candidates):
        add(cand + "-symbolic")
    return candidates


def _lookup_one_icon(name, size):
    name = _safe_str(name).strip()
    if not name:
        return None
    if os.path.isabs(name):
        return name if os.path.isfile(name) else None
    if os.path.sep in name and os.path.isfile(name):
        return name

    candidates = _icon_candidates(name)

    sizes = []
    for s in (int(size) if isinstance(size, (int, float)) else 48, 48, 64, 32, 24, 16):
        if s not in sizes:
            sizes.append(s)

    for cand in candidates:
        if _xdg_get_icon_path is not None:
            for s in sizes:
                try:
                    path = _xdg_get_icon_path(cand, size=s, extensions=["png", "svg", "xpm"])
                except TypeError:
                    try:
                        path = _xdg_get_icon_path(cand, s)
                    except Exception:
                        path = None
                except Exception:
                    path = None
                if path and os.path.isfile(path):
                    return path

    icon_bases = (
        os.path.expanduser("~/.local/share/icons"),
        os.path.expanduser("~/.icons"),
        "/usr/share/icons",
        "/usr/local/share/icons",
    )
    themes = ("hicolor", "Adwaita", "breeze", "Papirus", "Paper")
    subdirs = ("apps", "devices", "places", "mimetypes", "status", "actions")
    for root in icon_bases:
        if not os.path.isdir(root):
            continue
        for theme in themes:
            tdir = os.path.join(root, theme)
            if not os.path.isdir(tdir):
                continue
            for s in sizes:
                for sub in subdirs:
                    for ext in ("png", "svg", "xpm"):
                        for cand in candidates[:4]:
                            for rel in (
                                os.path.join(f"{s}x{s}", sub, f"{cand}.{ext}"),
                                os.path.join(sub, f"{s}x{s}", f"{cand}.{ext}"),
                                os.path.join(sub, f"{cand}.{ext}"),
                            ):
                                p = os.path.join(tdir, rel)
                                if os.path.isfile(p):
                                    return p
    for cand in candidates[:4]:
        for ext in ("png", "svg", "xpm"):
            p = os.path.join("/usr/share/pixmaps", f"{cand}.{ext}")
            if os.path.isfile(p):
                return p
    return None


@functools.lru_cache(maxsize=512)
def _lookup_one_icon_cached(name, size):
    try:
        return _lookup_one_icon(name, size)
    except Exception:
        logger.debug("DockWidget: icon lookup failed for %r", name, exc_info=True)
        return None


def icon_path(name, size=48, extra_names=()):
    """Resolve an icon name/path; accepts a string or iterable of names."""
    names = []
    if isinstance(name, (list, tuple, set)):
        names.extend(_safe_str(n) for n in name if n)
    elif name:
        names.append(_safe_str(name))
    if extra_names:
        if isinstance(extra_names, str):
            names.append(extra_names)
        else:
            names.extend(_safe_str(n) for n in extra_names if n)
    try:
        size = int(size)
    except Exception:
        size = 48
    for candidate in names:
        candidate = candidate.strip()
        if not candidate:
            continue
        if os.path.isabs(candidate):
            if os.path.isfile(candidate):
                return candidate
            continue
        if os.path.sep in candidate and os.path.isfile(candidate):
            return candidate
        found = _lookup_one_icon_cached(candidate, size)
        if found:
            return found
    return None


def _fit_icon_rect(src_w, src_h, size):
    """Largest aspect-preserving centred rect (x, y, w, h) inside a size box."""
    try:
        sw = float(src_w)
        sh = float(src_h)
        box = float(size)
    except (TypeError, ValueError):
        return (0.0, 0.0, 0.0, 0.0)
    if sw <= 0.0 or sh <= 0.0 or box <= 0.0:
        return (0.0, 0.0, 0.0, 0.0)
    scale = min(box / sw, box / sh)
    w = sw * scale
    h = sh * scale
    return ((box - w) / 2.0, (box - h) / 2.0, w, h)


def _fit_icon_px(src_w, src_h, px):
    """Aspect-preserving raster size for an icon decoded into a px box."""
    try:
        box = max(1, int(px))
    except (TypeError, ValueError):
        box = 1
    _x, _y, w, h = _fit_icon_rect(src_w, src_h, box)
    return max(1, int(round(w))), max(1, int(round(h)))


def normalize_apps(apps=None):
    """Normalise PINNED/string/dict app specs into a list of dict specs."""
    raw = PINNED if apps is None else apps
    if raw is None:
        raw = []
    if isinstance(raw, (str, dict)):
        raw = [raw]
    out = []
    seen_ids = set()
    for idx, entry in enumerate(raw or []):
        if isinstance(entry, str):
            text = entry.strip()
            if not text:
                continue
            spec = {
                "id": text,
                "name": text[:1].upper() + text[1:],
                "launch": [text],
                "wm_class": [text],
                "icon": text,
                "icons": [text],
                "glyph": None,
            }
        elif isinstance(entry, dict):
            spec = dict(entry)
            spec_id = _safe_str(spec.get("id") or spec.get("name") or f"app{idx}").strip()
            if not spec_id:
                spec_id = f"app{idx}"
            spec["id"] = spec_id
            spec.setdefault("name", spec_id[:1].upper() + spec_id[1:])
            launch = spec.get("launch") or spec.get("command") or spec.get("exec") or [spec_id]
            spec["launch"] = launch
            wm = spec.get("wm_class") or spec.get("class") or spec_id
            if isinstance(wm, str):
                wm = [wm]
            elif not isinstance(wm, (list, tuple, set)):
                wm = [wm]
            spec["wm_class"] = [_safe_str(x) for x in wm if x is not None]
            icons = spec.get("icons")
            if icons is None:
                icons = []
            elif isinstance(icons, str):
                icons = [icons]
            elif not isinstance(icons, (list, tuple, set)):
                icons = [icons]
            icons = [_safe_str(x) for x in icons if x]
            icon = spec.get("icon")
            if icon:
                icon_s = _safe_str(icon)
                icons = [icon_s] + [x for x in icons if x != icon_s]
            spec["icons"] = icons
            spec.setdefault("icon", icons[0] if icons else None)
            spec.setdefault("glyph", None)
        else:
            logger.warning("DockWidget: ignoring invalid app spec %r", entry)
            continue
        base_id = spec["id"]
        if base_id in seen_ids:
            suffix = idx
            while f"{base_id}-{suffix}" in seen_ids:
                suffix += 1
            spec["id"] = f"{base_id}-{suffix}"
        seen_ids.add(spec["id"])
        out.append(spec)
    return out


def app_icon(app, size=48):
    """Resolve icon path for a normalized app spec, string or dict."""
    if isinstance(app, str):
        return icon_path(app, size)
    if isinstance(app, dict):
        names = []
        icons = app.get("icons")
        if isinstance(icons, (list, tuple, set)):
            names.extend(_safe_str(x) for x in icons if x)
        elif icons:
            names.append(_safe_str(icons))
        icon = app.get("icon")
        if icon:
            names.append(_safe_str(icon))
        wm = app.get("wm_class")
        if isinstance(wm, (list, tuple, set)):
            names.extend(_safe_str(x) for x in wm if x)
        elif wm:
            names.append(_safe_str(wm))
        for key in ("id", "name"):
            val = app.get(key)
            if val:
                names.append(_safe_str(val))
        return icon_path(names, size)
    if _is_window_like(app):
        return window_icon(app, size)
    return icon_path(_safe_str(app), size)


def app_name(app):
    """Display name for an app spec/string or a window-like object."""
    if isinstance(app, dict):
        name = app.get("name") or app.get("id")
        if name:
            return _safe_str(name)
        return "App"
    if isinstance(app, str):
        text = app.strip()
        if not text:
            return "App"
        return text[:1].upper() + text[1:]
    if _is_window_like(app):
        return window_name(app)
    return _safe_str(app) or "App"


def _is_window_like(obj):
    if obj is None or isinstance(obj, (str, dict, bytes, int, float)):
        return False
    return any(
        hasattr(obj, attr)
        for attr in ("get_wm_class", "wm_class", "group", "toggle_maximize", "toggle_minimize")
    )


def _call_getter(obj, names):
    for name in names:
        fn = _safe_getattr(obj, name, None)
        if callable(fn):
            try:
                value = fn()
            except Exception:
                value = None
            if value:
                return value
        else:
            value = _safe_getattr(obj, name, None)
            if value:
                return value
    return None


def window_wm_class(win):
    """Return wm_class values as a list of strings."""
    value = _call_getter(win, ("get_wm_class", "wm_class", "klass", "class"))
    if not value:
        return []
    if isinstance(value, str):
        return [value] if value else []
    try:
        return [_safe_str(x) for x in value if x]
    except Exception:
        return [_safe_str(value)]


def window_icon(win, size=48):
    """Resolve an icon path for a Qtile window object."""
    if win is None:
        return None
    names = []
    wm_icon = _call_getter(win, ("get_wm_icon_name", "wm_icon_name", "icon_name"))
    if wm_icon:
        names.append(_safe_str(wm_icon))
    wm_class = window_wm_class(win)
    names.extend(wm_class)
    for cls in wm_class:
        for part in re.split(r"[-_.\s]+", cls):
            if len(part) >= 3:
                names.append(part)
    return icon_path(names, size)


def window_name(win):
    """Best display label for a Qtile window object."""
    if win is None:
        return "Window"
    title = _call_getter(win, ("name", "get_name"))
    if title:
        return _safe_str(title)
    info = _safe_getattr(win, "info", None)
    if callable(info):
        try:
            data = info()
        except Exception:
            data = None
        if isinstance(data, dict):
            for key in ("name", "title"):
                if data.get(key):
                    return _safe_str(data[key])
    wm = window_wm_class(win)
    if wm:
        for cls in wm:
            if cls and cls.strip():
                return cls
    return "Window"


def lookup_name(obj):
    """Generic name lookup accepting app specs, strings or windows."""
    try:
        return app_name(obj)
    except Exception:
        return "App"


def lookup_icon(obj, size=48):
    """Generic icon lookup accepting app specs, strings or windows."""
    try:
        return app_icon(obj, size)
    except Exception:
        return None


def _glyph_for_text(text):
    lowered = _safe_str(text).lower()
    if not lowered:
        return None
    for keys, glyph in _GLYPH_RULES:
        if any(key in lowered for key in keys):
            return glyph
    return None


def _window_wm_type(win):
    value = _call_getter(win, ("get_wm_type",))
    if value:
        return value
    inner = _safe_getattr(win, "window", None)
    if inner is not None:
        value = _call_getter(inner, ("get_wm_type",))
        if value:
            return value
    return None


def _window_is_desktop(win):
    wm_type = _window_wm_type(win)
    return isinstance(wm_type, str) and wm_type.lower() == "desktop"


def _hover_falloff(distance, radius):
    """Cosine hover falloff: 1.0 at the pointer, 0.0 at the radius edge."""
    try:
        radius = float(radius)
        distance = float(distance)
    except (TypeError, ValueError):
        return 0.0
    if radius <= 0.0 or distance >= radius:
        return 0.0
    if distance <= 0.0:
        return 1.0
    return 0.5 * (1.0 + math.cos(math.pi * distance / radius))


class _DockItem:
    __slots__ = ("kind", "key", "spec", "windows")

    def __init__(self, kind, key, spec=None, windows=None):
        self.kind = kind
        self.key = key
        self.spec = spec
        self.windows = list(windows or [])

    def __repr__(self):  # pragma: no cover - debugging aid
        return f"_DockItem({self.kind!r}, {self.key!r}, windows={len(self.windows)})"


class DockWidget(base._Widget):
    """Rounded hover-magnifying dock for pinned apps and running windows."""

    defaults = [
        ("pinned", PINNED, "Pinned app specs (strings or dicts)."),
        ("font", "JetBrainsMono Nerd Font", "Font used for glyphs, labels and menus."),
        ("foreground", "#f2eee8", "Primary icon/text colour."),
        ("foreground_dim", "#b3aba0", "Secondary indicator/text colour."),
        ("accent", "#d2b48c", "Active-window indicator colour."),
        ("danger", "#d25a4e", "Close control colour."),
        ("clear_color", "#00000000", "Background cleared before drawing; transparent by default."),
        ("pill_background", "#1a1714e6", "Rounded pill fill colour."),
        ("pill_border", "#3b332c", "Rounded pill border colour."),
        ("pill_border_width", 1, "Pill border width in pixels."),
        ("pill_radius", 14, "Pill corner radius in pixels."),
        ("pill_margin", 4, "Outer vertical/horizontal gap around the pill."),
        ("pill_padding", 4, "Inner horizontal padding inside the pill."),
        ("item_width", 42, "Width of one dock item slot."),
        ("icon_size", 26, "Base icon size in pixels."),
        ("item_gap", 6, "Gap between dock item slots."),
        ("hover_scale", 1.45, "Maximum hover magnification factor."),
        ("hover_radius", 100, "Horizontal magnification radius in pixels."),
        ("animation_ms", 200, "Hover magnification animation duration in ms."),
        ("pulse_enabled", True, "Bump item scale briefly on click."),
        ("pulse_scale", 0.12, "Additional scale added at the click pulse peak."),
        ("pulse_ms", 150, "Click pulse animation duration in ms."),
        ("hover_poll_interval", 0.03, "Pointer polling interval while hovering, seconds."),
        ("poll_interval", 0.08, "Auto-hide pointer polling interval, seconds."),
        ("auto_hide", False, "Hide only the dock widget while keeping the bar visible."),
        ("start_hidden", False, "Start dock-hidden when auto_hide is enabled."),
        ("hide_delay", 0.7, "Delay before hiding after the pointer leaves, seconds."),
        ("hot_zone", 8, "Bottom screen-edge hot zone height in pixels."),
        ("show_labels", False, "Draw item names under icons."),
        ("label_size", 8, "Label font size in pixels."),
        ("show_controls", True, "Show hover minimize/maximize/close controls."),
        ("control_size", 12, "Diameter of hover window control buttons."),
        ("hover_background", "#2f2822b0", "Highlight behind the hovered item."),
        ("active_background", "#3a3028", "Fill behind the active/focused item."),
        ("volume_enabled", True, "Show the volume item and handle wheel/mute actions."),
        ("volume_glyph", "\uf028", "Nerd Font volume icon glyph."),
        ("mute_glyph", "\uf026", "Nerd Font muted-volume icon glyph."),
        ("show_windows", True, "Show running-window items not matched to pinned apps."),
        ("menu_width", 240, "Context menu width in pixels."),
        ("menu_fontsize", 11, "Context menu font size."),
        ("menu_background", "#1a1714f2", "Context menu background colour."),
        ("menu_highlight", "#3a3028", "Context menu highlight colour."),
        ("preview_enabled", True, "Show hover window preview popup."),
        ("preview_delay", 0.5, "Hover delay before showing a window preview, seconds."),
        ("preview_width", 200, "Window preview popup width in pixels."),
        ("preview_height", 120, "Window preview popup height in pixels."),
    ]

    def __init__(self, length=bar.CALCULATED, pinned=None, config=None, **kwargs):
        if isinstance(config, (list, tuple)):
            if pinned is None:
                pinned = list(config)
            config = None
        if isinstance(config, dict):
            merged = dict(config)
            merged.update(kwargs)
            kwargs = merged
        if pinned is not None:
            kwargs["pinned"] = pinned
        super().__init__(length, **kwargs)
        self.add_defaults(DockWidget.defaults)
        self._normalize_motion_config()

        self._specs = normalize_apps(self.pinned)
        self._items = []
        self._items_dirty = True
        self._collected_group = None
        self._slots = []
        self._scales = {}
        self._anims = {}
        self._targets = {}
        self._pulses = {}
        self._hovering = False
        self._pointer_local = (0.0, 0.0)
        self._hovered_key = None
        self._animating = False
        self._auto_hidden = False
        self._hide_deadline = None
        self._timer_handle = None
        self._timer_ready = False
        self._hooks_subscribed = False
        self._hook_handler = None
        self._hooked_events = []
        self._surface_cache = {}
        self._icon_path_cache = {}
        self._menu = None
        self._volume = None
        self._muted = False
        self._pactl_warned = False
        self._preview = None
        self._preview_key = None
        self._preview_deadline = None
        self._preview_strip = None
        self._preview_drag = None
        self._preview_rect = None
        self._group_orders = {}

    # ------------------------------------------------------------------ lifecycle
    def _configure(self, qtile, bar):
        reconfiguring = bool(getattr(self, "configured", False))
        super()._configure(qtile, bar)
        self._items = []
        self._items_dirty = True
        self._collected_group = None
        self._slots = []
        self._hovering = False
        self._pointer_local = (0.0, 0.0)
        self._hovered_key = None
        self._auto_hidden = False
        self._hide_deadline = None
        self._cancel_timer()
        self._timer_handle = None
        self._timer_ready = False
        self._hide_preview()
        self._preview_key = None
        self._preview_deadline = None
        if not hasattr(self, "_group_orders"):
            self._group_orders = {}
        self._reset_scales()
        self._specs = normalize_apps(self.pinned)
        self._subscribe_hooks()
        try:
            self._ensure_items()
        except Exception:
            logger.exception("DockWidget: initial item collection failed")
        if reconfiguring:
            # libqtile only queues timer_setup when configured is False; a bar
            # reconfigure of an existing widget would otherwise stall timers.
            self.timer_setup()

    def timer_setup(self):
        self._timer_ready = True
        if self.auto_hide and self.start_hidden and not self._auto_hidden:
            self._hide_bar()
        if self.volume_enabled:
            try:
                self.timeout_add(0.2, self._initial_volume_query)
            except Exception:
                logger.debug("DockWidget: could not schedule volume query", exc_info=True)
        if self.auto_hide or self._hovering or self._anims:
            delay = 0.01 if (self._hovering or self._anims) else max(0.02, float(self.poll_interval))
            self._schedule_next(delay)

    def finalize(self):
        self._cancel_timer()
        self._unsubscribe_hooks()
        self._hide_preview()
        preview_tmpdir = getattr(self, "_preview_tmpdir", None)
        self._preview_tmpdir = None
        if preview_tmpdir:
            shutil.rmtree(preview_tmpdir, ignore_errors=True)
        self._preview_key = None
        self._preview_deadline = None
        self._preview_strip = None
        self._preview_drag = None
        self._preview_rect = None
        menu = self._menu
        self._menu = None
        if menu is not None:
            fn = _safe_getattr(menu, "kill", None) or _safe_getattr(menu, "hide", None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
        for surface in list(self._surface_cache.values()):
            if surface is None:
                continue
            finish = _safe_getattr(surface, "finish", None)
            if callable(finish):
                try:
                    finish()
                except Exception:
                    pass
        self._surface_cache.clear()
        try:
            super().finalize()
        except Exception:
            logger.exception("DockWidget: finalize failed")

    def _subscribe_hooks(self):
        if self._hooks_subscribed:
            return
        self._hook_handler = self._on_hooks_changed
        self._hooked_events = []
        for event in (
            "setgroup",
            "changegroup",
            "current_screen_change",
            "group_window_add",
            "group_window_remove",
            "client_name_updated",
            "focus_change",
        ):
            subscribe = None
            try:
                subscribe = getattr(hook.subscribe, event, None)
            except Exception:
                subscribe = None
            if subscribe is None:
                continue
            try:
                subscribe(self._hook_handler)
                self._hooked_events.append(event)
            except Exception:
                logger.debug("DockWidget: could not subscribe to %s", event, exc_info=True)
        self._hooks_subscribed = True

    def _unsubscribe_hooks(self):
        if not getattr(self, "_hooks_subscribed", False):
            return
        self._hooks_subscribed = False
        handler = getattr(self, "_hook_handler", None)
        if handler is None:
            return
        for event in list(getattr(self, "_hooked_events", [])):
            try:
                unsubscribe = getattr(hook.unsubscribe, event, None)
                if unsubscribe is not None:
                    unsubscribe(handler)
            except Exception:
                logger.debug("DockWidget: could not unsubscribe from %s", event, exc_info=True)
        self._hooked_events = []

    def _on_hooks_changed(self, *args, **kwargs):
        if getattr(self, "finalized", False):
            return
        self._items_dirty = True
        self._schedule_bar_draw()

    def refresh(self):
        """Mark the item list dirty and request a full bar redraw."""
        self._items_dirty = True
        self._schedule_bar_draw()

    # ------------------------------------------------------------------ items
    def _active_group(self):
        """Return the current group for this bar's screen, with fake fallbacks."""
        qtile = getattr(self, "qtile", None)
        if qtile is None:
            return None

        def same_screen(a, b):
            if a is b:
                return True
            if a is None or b is None:
                return False
            try:
                return bool(a == b)
            except Exception:
                return False

        bar = getattr(self, "bar", None)
        screen = _safe_getattr(bar, "screen", None) if bar is not None else None
        if screen is not None:
            group = _safe_getattr(screen, "group", None)
            if group is not None:
                return group
            try:
                groups = list(getattr(qtile, "groups", []) or [])
            except Exception:
                groups = []
            for group in groups:
                if same_screen(_safe_getattr(group, "screen", None), screen):
                    return group
        current_screen = _safe_getattr(qtile, "current_screen", None)
        if current_screen is not None:
            group = _safe_getattr(current_screen, "group", None)
            if group is not None and (
                screen is None or same_screen(current_screen, screen)
            ):
                return group
        if screen is None:
            group = _safe_getattr(qtile, "current_group", None)
            if group is not None:
                return group
        return None

    def _collect_windows(self):
        qtile = getattr(self, "qtile", None)
        if qtile is None:
            return []
        windows = []
        seen = set()

        def add(win):
            if win is None:
                return
            ident = id(win)
            if ident in seen:
                return
            seen.add(ident)
            try:
                if _window_is_desktop(win):
                    return
            except Exception:
                pass
            windows.append(win)

        groups = []
        try:
            groups = list(getattr(qtile, "groups", []) or [])
        except Exception:
            groups = []
        active_group = self._active_group()
        source_groups = [active_group] if active_group is not None else groups
        for group in source_groups:
            if group is None:
                continue
            try:
                group_windows = list(getattr(group, "windows", []) or [])
            except Exception:
                group_windows = []
            for win in group_windows:
                add(win)
            if active_group is not None and group is active_group:
                # Always include the focused window of this group, even if a
                # backend temporarily omits it from group.windows.
                add(_safe_getattr(group, "current_window", None))
        if active_group is not None:
            current = _safe_getattr(qtile, "current_window", None)
            if current is not None:
                current_group = _safe_getattr(current, "group", None)
                if current_group is active_group or (
                    current_group is None
                    and current is _safe_getattr(active_group, "current_window", None)
                ):
                    add(current)
        elif not groups and not windows:
            windows_map = _safe_getattr(qtile, "windows_map", None)
            values = []
            if isinstance(windows_map, dict):
                values = list(windows_map.values())
            elif windows_map:
                try:
                    values = list(windows_map)
                except Exception:
                    values = []
            for win in values:
                add(win)
        return windows

    def _match_spec_for_window(self, win):
        names = []
        for cls in window_wm_class(win):
            lowered = cls.lower()
            if lowered:
                names.append(lowered)
        wm_icon = _call_getter(win, ("get_wm_icon_name", "wm_icon_name", "icon_name"))
        if wm_icon:
            names.append(_safe_str(wm_icon).lower())
        if not names:
            return None

        expanded = []
        for name in names:
            expanded.append(name)
            for part in re.split(r"[-_.\s]+", name):
                if len(part) >= 2:
                    expanded.append(part)

        for spec in self._specs:
            targets = [t.strip().lower() for t in spec.get("wm_class", []) if t and t.strip()]
            for target in targets:
                for name in expanded:
                    if not name:
                        continue
                    if name == target:
                        return spec
                    if len(target) >= 2 and len(name) >= 2:
                        if name.startswith(target) or target.startswith(name):
                            return spec
        return None

    def _ensure_items(self, force=False):
        active_group = self._active_group()
        if active_group is not getattr(self, "_collected_group", None):
            self._items_dirty = True
        if not force and not self._items_dirty and self._items:
            return self._items
        old_count = len(self._items)
        old_keys = {item.key for item in self._items}
        windows = self._collect_windows() if self.show_windows else []
        assigned = {spec["id"]: [] for spec in self._specs}
        unmatched = []
        for win in windows:
            try:
                spec = self._match_spec_for_window(win)
            except Exception:
                spec = None
            if spec is not None:
                assigned.setdefault(spec["id"], []).append(win)
            else:
                unmatched.append(win)

        items = []
        for spec in self._specs:
            items.append(
                _DockItem(
                    "app",
                    ("app", spec["id"]),
                    spec=spec,
                    windows=assigned.get(spec["id"], []),
                )
            )
        for win in unmatched:
            wid = _safe_getattr(win, "wid", None)
            if wid is None:
                inner = _safe_getattr(win, "window", None)
                wid = _safe_getattr(inner, "wid", None) or _safe_getattr(inner, "id", None)
            ident = wid if wid is not None else id(win)
            items.append(_DockItem("window", ("window", ident), spec=None, windows=[win]))
        if self.volume_enabled:
            items.append(_DockItem("volume", ("volume",), spec=None, windows=[]))

        orders = getattr(self, "_group_orders", None)
        if isinstance(orders, dict):
            for item in items:
                if item.windows:
                    item.windows = self._ordered_windows(item.key, item.windows)

        self._items = items
        self._items_dirty = False
        self._collected_group = active_group
        new_keys = {item.key for item in items}
        removed = old_keys - new_keys
        for key in removed:
            self._icon_path_cache.pop(key, None)
            if isinstance(orders, dict):
                orders.pop(key, None)

        if len(self._items) != old_count:
            self._schedule_bar_draw()
        return self._items

    def _slot_width(self):
        """Slot width that always fits a fully magnified icon without overlap."""
        try:
            width = float(self.item_width)
        except Exception:
            width = 42.0
        try:
            icon = float(self.icon_size)
        except Exception:
            icon = 26.0
        span = icon * max(1.0, self._effective_hover_scale())
        return max(width, span + 2.0)

    def calculate_length(self):
        self._ensure_items()
        count = len(self._items)
        if count <= 0:
            return int(2 * self.pill_margin)
        slot = self._slot_width()
        content = count * slot + max(0, count - 1) * float(self.item_gap)
        total = content + 2.0 * (float(self.pill_margin) + float(self.pill_padding))
        return max(1, int(round(total)))

    def _compute_slots(self):
        items = self._items
        count = len(items)
        if count == 0:
            return []
        slot_width = self._slot_width()
        content = count * slot_width + max(0, count - 1) * float(self.item_gap)
        total_width = float(self.width or 0)
        start_x = (total_width - content) / 2.0
        top = float(self.pill_margin)
        height = max(0.0, float(self.height) - 2.0 * float(self.pill_margin))
        cy = top + height / 2.0
        slots = []
        x = start_x
        for item in items:
            slots.append(
                {
                    "item": item,
                    "x": x,
                    "y": top,
                    "w": slot_width,
                    "h": height,
                    "cx": x + slot_width / 2.0,
                    "cy": cy,
                }
            )
            x += slot_width + float(self.item_gap)
        return slots

    # ------------------------------------------------------------------ lookups/actions
    def _ordered_windows(self, key, windows):
        """Return windows in the user's per-item order (unknowns appended)."""
        ordered = list(windows or [])
        orders = getattr(self, "_group_orders", None)
        if not ordered or not isinstance(orders, dict):
            return ordered
        saved = orders.get(key)
        if not saved:
            return ordered
        positions = {}
        for index, ident in enumerate(saved):
            positions.setdefault(ident, index)
        order = {id(win): index for index, win in enumerate(ordered)}
        return sorted(
            ordered,
            key=lambda win: (positions.get(_window_ident(win), len(positions) + order.get(id(win), 0))),
        )

    def _reorder_group_window(self, key, source_index, target_index):
        """Move one window within a grouped item and persist the order."""
        item = None
        for candidate in getattr(self, "_items", []):
            if candidate.key == key:
                item = candidate
                break
        if item is None or len(item.windows) < 2:
            return list(getattr(item, "windows", [])) if item is not None else []
        ordered = self._ordered_windows(key, item.windows)
        try:
            source = int(source_index)
            target = int(target_index)
        except Exception:
            return ordered
        source = max(0, min(len(ordered) - 1, source))
        target = max(0, min(len(ordered) - 1, target))
        if source == target:
            return ordered
        win = ordered.pop(source)
        ordered.insert(target, win)
        orders = getattr(self, "_group_orders", None)
        if not isinstance(orders, dict):
            orders = {}
            self._group_orders = orders
        orders[key] = [_window_ident(entry) for entry in ordered]
        item.windows = ordered
        return ordered

    def _target_window(self, item):
        if item is None or item.kind == "volume":
            return None
        windows = self._ordered_windows(item.key, item.windows)
        if not windows:
            return None
        qtile = getattr(self, "qtile", None)
        current = _safe_getattr(qtile, "current_window", None)
        if current is not None:
            for win in windows:
                if win is current:
                    return win
        for win in windows:
            if not bool(_safe_getattr(win, "minimized", False)):
                return win
        return windows[0]

    def _window_is_active(self, win):
        if win is None:
            return False
        qtile = getattr(self, "qtile", None)
        current = _safe_getattr(qtile, "current_window", None)
        return current is win

    def _item_is_active(self, item):
        if item is None or item.kind == "volume":
            return False
        if item.kind == "window":
            return self._window_is_active(item.windows[0] if item.windows else None)
        if item.kind == "app":
            return any(self._window_is_active(w) for w in item.windows)
        return False

    def _item_icon_path(self, item):
        if item.kind == "volume":
            return None
        key = item.key
        if key in self._icon_path_cache:
            return self._icon_path_cache[key]
        path = None
        try:
            if item.kind == "app" and item.spec is not None:
                path = app_icon(item.spec, 48)
            elif item.kind == "window" and item.windows:
                path = window_icon(item.windows[0], 48)
        except Exception:
            logger.debug("DockWidget: item icon lookup failed", exc_info=True)
            path = None
        self._icon_path_cache[key] = path
        return path

    def _item_glyph(self, item):
        if item.kind == "volume":
            return self.mute_glyph if self._muted else self.volume_glyph
        if item.kind == "app" and item.spec is not None:
            glyph = item.spec.get("glyph")
            if glyph:
                return _safe_str(glyph)
            text = " ".join(
                [
                    _safe_str(item.spec.get("id")),
                    _safe_str(item.spec.get("name")),
                    " ".join(_safe_str(x) for x in item.spec.get("wm_class", [])),
                ]
            )
            glyph = _glyph_for_text(text)
            if glyph:
                return glyph
            name = _safe_str(item.spec.get("name") or item.spec.get("id"))
            return name[:1].upper() if name else _DEFAULT_GLYPH
        if item.kind == "window" and item.windows:
            win = item.windows[0]
            text = " ".join(
                window_wm_class(win)
                + [_safe_str(_call_getter(win, ("get_wm_icon_name", "wm_icon_name", "icon_name")))]
            )
            glyph = _glyph_for_text(text)
            if glyph:
                return glyph
            name = window_name(win)
            return name[:1].upper() if name else _DEFAULT_GLYPH
        return _DEFAULT_GLYPH

    def _item_name(self, item):
        if item.kind == "volume":
            return "Volume"
        if item.kind == "app":
            return app_name(item.spec or {})
        if item.kind == "window" and item.windows:
            return window_name(item.windows[0])
        return "Item"

    def _close_window(self, win):
        if win is None:
            return
        for name in ("kill", "close"):
            fn = _safe_getattr(win, name, None)
            if callable(fn):
                try:
                    fn()
                    return
                except Exception:
                    logger.exception("DockWidget: %s failed", name)
                    return

    def _minimize_window(self, win):
        if win is None:
            return
        fn = _safe_getattr(win, "toggle_minimize", None)
        if callable(fn):
            try:
                fn()
                return
            except Exception:
                logger.exception("DockWidget: toggle_minimize failed")
                return
        try:
            win.minimized = not bool(_safe_getattr(win, "minimized", False))
        except Exception:
            logger.exception("DockWidget: minimize failed")

    def _maximize_window(self, win):
        if win is None:
            return
        fn = _safe_getattr(win, "toggle_maximize", None)
        if callable(fn):
            try:
                fn()
                return
            except Exception:
                logger.exception("DockWidget: toggle_maximize failed")
                return
        try:
            win.maximized = not bool(_safe_getattr(win, "maximized", False))
        except Exception:
            logger.exception("DockWidget: maximize failed")

    def _is_kept_above(self, win):
        return bool(_safe_getattr(win, "kept_above", False))

    def _toggle_keep_above(self, win):
        if win is None:
            return
        fn = _safe_getattr(win, "keep_above", None)
        if callable(fn):
            try:
                fn()
                return
            except Exception:
                logger.exception("DockWidget: keep_above failed")
                return
        try:
            win.kept_above = not self._is_kept_above(win)
        except Exception:
            logger.exception("DockWidget: toggle keep above failed")

    def _focus_window(self, win):
        if win is None:
            return
        try:
            if bool(_safe_getattr(win, "minimized", False)):
                try:
                    win.minimized = False
                except Exception:
                    pass
            if bool(_safe_getattr(win, "hidden", False)):
                unhide = _safe_getattr(win, "unhide", None)
                if callable(unhide):
                    try:
                        unhide()
                    except Exception:
                        pass
            group = _safe_getattr(win, "group", None)
            if group is None:
                return
            qtile = getattr(self, "qtile", None)
            screen = _safe_getattr(qtile, "current_screen", None)
            group_screen = _safe_getattr(group, "screen", None)
            if screen is not None and group_screen is not None and group_screen is not screen:
                try:
                    screens = list(_safe_getattr(qtile, "screens", []) or [])
                    index = screens.index(group_screen)
                    focus_screen = _safe_getattr(qtile, "focus_screen", None)
                    if callable(focus_screen):
                        focus_screen(index, warp=False)
                except Exception:
                    logger.debug("DockWidget: focus screen failed", exc_info=True)
            elif screen is not None and group_screen is None:
                set_group = _safe_getattr(screen, "set_group", None)
                if callable(set_group):
                    try:
                        set_group(group, save_prev=True, warp=False)
                    except TypeError:
                        try:
                            set_group(group)
                        except Exception:
                            logger.debug("DockWidget: set_group failed", exc_info=True)
                    except Exception:
                        logger.debug("DockWidget: set_group failed", exc_info=True)
            focus_func = _safe_getattr(group, "focus", None)
            if callable(focus_func):
                try:
                    focus_func(win, warp=False)
                except TypeError:
                    try:
                        focus_func(win, False)
                    except TypeError:
                        try:
                            focus_func(win)
                        except Exception:
                            logger.exception("DockWidget: group.focus failed")
                except Exception:
                    logger.exception("DockWidget: group.focus failed")
            if bool(_safe_getattr(win, "floating", False)):
                bring = _safe_getattr(win, "bring_to_front", None)
                if callable(bring):
                    try:
                        bring()
                    except Exception:
                        pass
        except Exception:
            logger.exception("DockWidget: focus window failed")

    def _launch(self, spec):
        if not isinstance(spec, dict):
            return
        launch = spec.get("launch") or spec.get("command") or spec.get("id")
        if not launch:
            return
        if isinstance(launch, str):
            try:
                cmd = shlex.split(launch)
            except ValueError:
                cmd = ["sh", "-lc", launch]
        else:
            try:
                cmd = [_safe_str(part) for part in launch]
            except TypeError:
                cmd = [_safe_str(launch)]
        cmd = [part for part in cmd if part != ""]
        if not cmd:
            return
        try:
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            logger.warning("DockWidget: failed to launch %r", cmd, exc_info=True)

    def _do_window_action(self, win, action):
        if action == "minimize":
            self._minimize_window(win)
        elif action == "maximize":
            self._maximize_window(win)
        elif action == "close":
            self._close_window(win)
        elif action == "keep_above":
            self._toggle_keep_above(win)

    def _activate_item(self, item):
        if item is None:
            return
        if item.kind == "app":
            win = self._target_window(item)
            if win is not None:
                self._focus_window(win)
            else:
                self._launch(item.spec)
        elif item.kind == "window":
            win = self._target_window(item)
            if win is not None:
                self._focus_window(win)
        elif item.kind == "volume":
            self._toggle_mute()
        try:
            self._trigger_pulse(item.key)
        except Exception:
            logger.debug("DockWidget: click pulse failed", exc_info=True)

    def _ctrl_pressed(self):
        """Best-effort Ctrl modifier state from X11 QueryPointer (False if unavailable)."""
        qtile = getattr(self, "qtile", None)
        core = _safe_getattr(qtile, "core", None)
        conn = _safe_getattr(core, "conn", None)
        xconn = _safe_getattr(conn, "conn", None)
        proto = _safe_getattr(xconn, "core", None)
        query = _safe_getattr(proto, "QueryPointer", None)
        root = _safe_getattr(core, "_root", None)
        root_wid = _safe_getattr(root, "wid", None)
        if not callable(query) or root_wid is None:
            return False
        try:
            reply = query(root_wid).reply()
            return bool(int(_safe_getattr(reply, "mask", 0)) & _X11_CONTROL_MASK)
        except Exception:
            logger.debug("DockWidget: modifier query failed", exc_info=True)
            return False

    def _close_all_taskbar_windows(self):
        """Close every taskbar window in this bar's current group/workspace."""
        try:
            windows = list(self._collect_windows())
        except Exception:
            logger.exception("DockWidget: collect windows failed")
            return 0
        seen = set()
        closed = 0
        for win in windows:
            if win is None:
                continue
            ident = id(win)
            if ident in seen:
                continue
            seen.add(ident)
            self._close_window(win)
            closed += 1
        return closed

    def _cancel_item_windows(self, item):
        if item is None:
            return
        if item.kind == "volume":
            self._toggle_mute()
        elif item.kind in ("window", "app"):
            self._close_all_taskbar_windows()
        try:
            self._trigger_pulse(item.key)
        except Exception:
            logger.debug("DockWidget: click pulse failed", exc_info=True)

    # ------------------------------------------------------------------ volume
    def _pactl(self, *args):
        cmd = ["pactl", *args]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=1.0, check=False)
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
        volume = None
        muted = None
        res = self._pactl("get-sink-volume", "@DEFAULT_SINK@")
        if res is not None and res.returncode == 0:
            match = _VOLUME_RE.search(res.stdout or "")
            if match:
                try:
                    volume = max(0, min(100, int(match.group(1))))
                except Exception:
                    volume = None
        res = self._pactl("get-sink-mute", "@DEFAULT_SINK@")
        if res is not None and res.returncode == 0:
            out = (res.stdout or "").strip().lower()
            if "yes" in out:
                muted = True
            elif "no" in out:
                muted = False
            elif out.endswith("1") or out.endswith("true"):
                muted = True
            elif out.endswith("0") or out.endswith("false"):
                muted = False
        return volume, muted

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

    def _focused_window_fullscreen(self):
        """True when the focused window is fullscreen (taskbar stays below it, T78b)."""
        qtile = getattr(self, "qtile", None)
        win = _safe_getattr(qtile, "current_window", None)
        return bool(_safe_getattr(win, "fullscreen", False))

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

    # ------------------------------------------------------------------ context menu
    def _menu_item(self, text, callback):
        if PopupMenuItem is None:
            return None
        kwargs = {
            "text": text,
            "font": self.font,
            "fontsize": int(self.menu_fontsize),
            "foreground": self.foreground,
            "foreground_highlighted": self.foreground,
            "highlight": self.menu_highlight,
            "highlight_method": "block",
            "mouse_callbacks": {"Button1": callback},
        }
        try:
            return PopupMenuItem(**kwargs)
        except Exception:
            try:
                return PopupMenuItem(text=text, mouse_callbacks={"Button1": callback})
            except Exception:
                logger.exception("DockWidget: could not create menu item %r", text)
                return None

    def _open_context_menu(self, slot):
        if slot is None:
            return
        if PopupMenu is None or PopupMenuItem is None:
            logger.warning("DockWidget: qtile_extras PopupMenu unavailable; context menu disabled")
            return
        if getattr(self, "finalized", False) or not getattr(self, "configured", False):
            return
        item = slot["item"]
        try:
            old = self._menu
            self._menu = None
            if old is not None:
                fn = _safe_getattr(old, "kill", None) or _safe_getattr(old, "hide", None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
            entries = []
            if item.kind == "volume":
                entries.append(("Mute" if not self._muted else "Unmute", self._toggle_mute))
                entries.append(("Volume +2%", lambda: self._adjust_volume(2)))
                entries.append(("Volume -2%", lambda: self._adjust_volume(-2)))
            else:
                win = self._target_window(item)
                if win is not None:
                    entries.append(("Minimize", lambda w=win: self._minimize_window(w)))
                    entries.append(("Maximize", lambda w=win: self._maximize_window(w)))
                    above_label = "Unkeep above" if self._is_kept_above(win) else "Keep above"
                    entries.append((above_label, lambda w=win: self._toggle_keep_above(w)))
                    entries.append(("Close", lambda w=win: self._close_window(w)))
                    if item.kind == "app" and len(item.windows) > 1:
                        windows = list(item.windows)
                        entries.append(
                            (
                                f"Close all ({len(windows)})",
                                lambda ws=windows: [self._close_window(w) for w in ws],
                            )
                        )
                elif item.kind == "app" and item.spec is not None:
                    spec = item.spec
                    entries.append(("Launch", lambda s=spec: self._launch(s)))
            menu_items = []
            for text, callback in entries:
                widget = self._menu_item(text, callback)
                if widget is not None:
                    menu_items.append(widget)
            if not menu_items:
                return
            menu = PopupMenu.generate(
                self.qtile,
                menuitems=menu_items,
                font=self.font,
                fontsize=int(self.menu_fontsize),
                menu_width=int(self.menu_width),
                background=self.menu_background,
                border=self.pill_border or self.foreground_dim,
                border_width=1,
                margin=6,
                hide_on_mouse_leave=True,
            )
            menu_h = int(round(float(_safe_getattr(menu, "height", 0) or 0)))
            if menu_h <= 0:
                rows = sum(int(_safe_getattr(it, "row_span", 2) or 2) for it in menu_items)
                menu_h = rows * int(self.menu_fontsize)
            menu_w = int(round(float(_safe_getattr(menu, "width", 0) or 0)))
            if menu_w <= 0:
                menu_w = int(self.menu_width)
            bar = getattr(self, "bar", None)
            bar_x = float(_safe_getattr(bar, "x", 0) or 0)
            ox = float(getattr(self, "offsetx", 0) or 0)
            cx = slot["cx"] if "cx" in slot else None
            anchor_x = bar_x + ox + float(cx) if cx is not None else None
            menu_x, menu_y = _taskbar_menu_position(
                bar, self.qtile, anchor_x, menu_w, menu_h
            )
            self._menu = menu
            try:
                menu.show(x=menu_x, y=menu_y, relative_to=1)
            except TypeError:
                try:
                    menu.show()
                except Exception:
                    logger.debug("DockWidget: menu show failed", exc_info=True)
        except Exception:
            logger.exception("DockWidget: context menu failed")
            self._menu = None

    def _menu_open(self):
        menu = self._menu
        if menu is None:
            return False
        for attr in ("_killed", "killed"):
            if bool(_safe_getattr(menu, attr, False)):
                self._menu = None
                return False
        widget = _safe_getattr(menu, "widget", None)
        if widget is not None:
            visible = _safe_getattr(widget, "visible", None)
            if visible is False:
                self._menu = None
                return False
        return True

    # ------------------------------------------------------------------ hover/animation
    def _reset_scales(self):
        self._scales = {}
        self._anims = {}
        self._targets = {}
        self._pulses = {}
        self._hovered_key = None
        self._animating = False

    def _normalize_motion_config(self):
        try:
            scale = float(self.hover_scale)
        except Exception:
            scale = 1.45
        if scale <= 0.0:
            scale = 1.0
        self.hover_scale = scale

    def _effective_hover_scale(self):
        try:
            scale = float(self.hover_scale)
        except Exception:
            scale = 1.45
        if scale <= 0.0:
            scale = 1.0
        return scale

    def _scale_for(self, key):
        base = float(self._scales.get(key, 1.0))
        pulse = getattr(self, "_pulses", {}).get(key)
        if pulse is not None:
            start, duration, boost = pulse
            if duration > 0.0:
                t = (time.monotonic() - start) / duration
                if 0.0 <= t < 1.0:
                    return base + boost * math.sin(math.pi * t)
        return base

    def _trigger_pulse(self, key, boost_scale=1.0):
        if not getattr(self, "pulse_enabled", True):
            return False
        try:
            if float(self.animation_ms) <= 0.0:
                return False
            duration = max(0.0, float(self.pulse_ms)) / 1000.0
            boost = max(0.0, float(self.pulse_scale)) * max(0.0, float(boost_scale))
        except Exception:
            return False
        if duration <= 0.0 or boost <= 0.0:
            return False
        if not hasattr(self, "_pulses"):
            self._pulses = {}
        self._pulses[key] = (time.monotonic(), duration, boost)
        self._animating = True
        if getattr(self, "_timer_ready", False) and not getattr(self, "finalized", False):
            try:
                self._schedule_next(0.016)
            except Exception:
                pass
        return True

    def _refresh_hover_targets(self, now):
        self._ensure_items()
        slots = self._compute_slots()
        self._slots = slots
        duration = max(0.0, float(self.animation_ms)) / 1000.0
        new_targets = {}
        new_hovered = None
        if self._hovering and slots:
            px, py = self._pointer_local
            radius = max(1.0, float(self.hover_radius))
            max_scale = self._effective_hover_scale()
            best_distance = None
            for slot in slots:
                key = slot["item"].key
                dx = px - slot["cx"]
                distance = abs(dx)
                falloff = _hover_falloff(distance, radius)
                target = 1.0 + (max_scale - 1.0) * falloff
                new_targets[key] = target
                if distance <= slot["w"] / 2.0 + float(self.item_gap):
                    if best_distance is None or distance < best_distance:
                        best_distance = distance
                        new_hovered = key
        else:
            for slot in slots:
                new_targets[slot["item"].key] = 1.0

        present = {slot["item"].key for slot in slots}
        for key in list(self._scales):
            if key not in present:
                del self._scales[key]
        for key in list(self._targets):
            if key not in present:
                del self._targets[key]
        for key in list(self._anims):
            if key not in present:
                del self._anims[key]

        for slot in slots:
            key = slot["item"].key
            target = new_targets.get(key, 1.0)
            old_target = self._targets.get(key)
            current = self._scales.get(key, 1.0)
            if old_target is None or abs(old_target - target) > 1e-4:
                self._targets[key] = target
                if duration <= 0.0001 or abs(current - target) < 1e-4:
                    self._scales[key] = target
                    self._anims.pop(key, None)
                else:
                    self._anims[key] = (current, target, now)
            self._scales.setdefault(key, 1.0)

        self._animating = bool(self._anims)
        hovered_changed = new_hovered != self._hovered_key
        self._hovered_key = new_hovered
        if hovered_changed:
            self._on_hover_key_changed(now, new_hovered)
        return hovered_changed

    def _advance_animation(self, now):
        changed = False
        pulses = getattr(self, "_pulses", {})
        for key in list(pulses):
            try:
                start_time, duration, _boost = pulses[key]
            except Exception:
                pulses.pop(key, None)
                changed = True
                continue
            if duration <= 0.0 or now - start_time >= duration:
                pulses.pop(key, None)
                changed = True
            else:
                changed = True
        if not self._anims:
            self._animating = bool(pulses)
            return changed
        duration = max(0.001, float(self.animation_ms) / 1000.0)
        for key in list(self._anims):
            try:
                start_scale, target_scale, start_time = self._anims[key]
            except Exception:
                self._anims.pop(key, None)
                continue
            t = (now - start_time) / duration if duration > 0 else 1.0
            t = max(0.0, min(1.0, t))
            eased = 1.0 - (1.0 - t) ** 3
            new_scale = start_scale + (target_scale - start_scale) * eased
            old_scale = float(self._scales.get(key, 1.0))
            if abs(new_scale - old_scale) > 1e-4:
                changed = True
            self._scales[key] = new_scale
            if t >= 1.0:
                self._scales[key] = target_scale
                del self._anims[key]
        self._animating = bool(self._anims) or bool(pulses)
        return changed

    def _get_pointer_root(self):
        qtile = getattr(self, "qtile", None)
        core = _safe_getattr(qtile, "core", None) if qtile is not None else None
        fn = _safe_getattr(core, "get_mouse_position", None) if core is not None else None
        if not callable(fn):
            return None
        try:
            pos = fn()
        except Exception:
            return None
        if not pos or len(pos) < 2:
            return None
        try:
            return int(pos[0]), int(pos[1])
        except Exception:
            return None

    def _pointer_in_preview(self, pointer_root=None):
        rect = getattr(self, "_preview_rect", None)
        if not rect:
            return False
        if pointer_root is None:
            pointer_root = self._get_pointer_root()
        if pointer_root is None:
            return False
        try:
            x = float(pointer_root[0])
            y = float(pointer_root[1])
            rx, ry, rw, rh = [float(v) for v in rect]
            return rx <= x <= rx + rw and ry <= y <= ry + rh
        except Exception:
            return False

    def _update_pointer(self, now, pointer_root):
        if self._auto_hidden or self.bar is None:
            return False
        if pointer_root is not None:
            try:
                wx = float(_safe_getattr(self.bar, "x", 0) or 0) + float(getattr(self, "offsetx", 0) or 0)
                wy = float(_safe_getattr(self.bar, "y", 0) or 0) + float(getattr(self, "offsety", 0) or 0)
                px = float(pointer_root[0]) - wx
                py = float(pointer_root[1]) - wy
                width = float(self.width or 0)
                height = float(self.height or 0)
                if 0.0 <= px < width and 0.0 <= py < height:
                    self._pointer_local = (px, py)
                    self._hovering = True
                elif self._hovering and not self._pointer_in_preview(pointer_root):
                    self._hovering = False
            except Exception:
                logger.debug("DockWidget: pointer localisation failed", exc_info=True)
        return self._refresh_hover_targets(now)

    def _schedule_next(self, delay):
        if getattr(self, "finalized", False) or not self._timer_ready:
            return
        self._cancel_timer()
        try:
            self._timer_handle = self.timeout_add(max(0.001, float(delay)), self._tick)
        except Exception:
            self._timer_handle = None
            logger.debug("DockWidget: timer scheduling failed", exc_info=True)

    def _cancel_timer(self):
        handle = self._timer_handle
        self._timer_handle = None
        if handle is not None:
            cancel = _safe_getattr(handle, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:
                    pass

    def _tick(self):
        self._timer_handle = None
        if getattr(self, "finalized", False):
            return
        now = time.monotonic()
        pointer_root = self._get_pointer_root()
        changed = False
        try:
            if self.auto_hide:
                if self._check_auto_hide(now, pointer_root):
                    changed = True
            if not self._auto_hidden:
                if self._update_pointer(now, pointer_root):
                    changed = True
                if self._advance_animation(now):
                    changed = True
                self._update_preview(now)
            else:
                self._animating = False
        except Exception:
            logger.exception("DockWidget: tick failed")
        if changed and not self._auto_hidden:
            self._redraw()

        delay = None
        if self._auto_hidden:
            delay = max(0.02, float(self.poll_interval))
        elif self._animating:
            delay = 0.016
        elif self._hovering:
            delay = max(0.01, float(self.hover_poll_interval))
        elif self.auto_hide:
            delay = max(0.02, float(self.poll_interval))
        if delay is not None:
            self._schedule_next(delay)

    # ------------------------------------------------------------------ preview popup
    def _on_hover_key_changed(self, now, new_key):
        if new_key is not None:
            # Subtle bounce on hover enter/icon change; reuses the click pulse.
            self._trigger_pulse(new_key, 0.35)
        if self._preview_key is not None and self._preview_key != new_key:
            self._hide_preview()
            self._preview_key = None
        if new_key is None:
            self._preview_deadline = None
            self._prewarm = None
        elif new_key != self._preview_key:
            try:
                delay = max(0.0, float(self.preview_delay))
            except Exception:
                delay = 0.5
            self._preview_deadline = now + delay
            self._prewarm = None

    def _update_preview(self, now):
        if (
            not self.preview_enabled
            or self._auto_hidden
            or not self._hovering
            or self._hovered_key is None
        ):
            if self._preview is not None or self._preview_key is not None or self._preview_deadline is not None:
                self._hide_preview()
                self._preview_key = None
                self._preview_deadline = None
            return
        key = self._hovered_key
        if self._preview_key == key:
            return
        if self._preview_deadline is None:
            try:
                delay = max(0.0, float(self.preview_delay))
            except Exception:
                delay = 0.5
            self._preview_deadline = now + delay
        if now < self._preview_deadline:
            try:
                self._prewarm_preview(now, key)
            except Exception:
                logger.debug("DockWidget: preview prewarm skipped", exc_info=True)
            return
        self._preview_deadline = None
        self._prewarm = None
        try:
            shown = self._show_preview(key)
        except Exception:
            logger.debug("DockWidget: preview show failed", exc_info=True)
            self._hide_preview()
            shown = False
        self._preview_key = key if shown else None

    def _hide_preview(self):
        self._prewarm = None
        self._preview_strip = None
        self._preview_drag = None
        self._preview_rect = None
        popup = getattr(self, "_preview", None)
        self._preview = None
        if popup is None:
            return
        kill = _safe_getattr(popup, "kill", None)
        if callable(kill):
            try:
                kill()
                return
            except Exception:
                pass
        hide = _safe_getattr(popup, "hide", None)
        if callable(hide):
            try:
                hide()
            except Exception:
                pass

    def _preview_file(self, wid):
        """Scratch path used to present one dock preview image."""
        path = getattr(self, "_preview_tmpdir", None)
        if not path or not os.path.isdir(path):
            try:
                path = tempfile.mkdtemp(prefix="qtile-dock-preview-")
            except Exception:
                return None
            self._preview_tmpdir = path
        return os.path.join(path, f"preview_{wid}.png")

    def _preview_targets(self, key):
        """Return (slot, windows) for a hover key, or (None, [])."""
        slots = self._slots or self._compute_slots()
        slot = None
        for candidate in slots:
            if candidate["item"].key == key:
                slot = candidate
                break
        if slot is None:
            return None, []
        item = slot["item"]
        windows = self._ordered_windows(key, item.windows)
        if not windows:
            win = self._target_window(item)
            if win is not None:
                windows = [win]
        return slot, windows

    def _prewarm_preview(self, now, key):
        """Capture at most one thumbnail per tick during the hover delay.

        Fills the in-RAM switcher cache so the synchronous _show_preview at the
        deadline presents images instead of stalling on capture.
        """
        if getattr(self, "qtile", None) is None:
            return
        state = getattr(self, "_prewarm", None)
        if not isinstance(state, dict) or state.get("key") != key:
            slot, windows = self._preview_targets(key)
            state = {"key": key, "windows": list(windows), "index": 0}
            self._prewarm = state
        if state["index"] >= len(state["windows"]):
            return
        win = state["windows"][state["index"]]
        state["index"] += 1
        try:
            import switcher
        except Exception:
            return
        get_cached = _safe_getattr(switcher, "_thumb_cache_get", None)
        resolve = _safe_getattr(switcher, "_resolve_thumbnail", None)
        wid_of = _safe_getattr(switcher, "_wid_of", None)
        if not callable(get_cached) or not callable(resolve) or not callable(wid_of):
            return
        try:
            wid = wid_of(win)
        except Exception:
            wid = 0
        fresh = _safe_getattr(switcher, "_THUMB_CACHE_FRESH_SECONDS", None)
        try:
            if get_cached(wid, max_age=fresh) is not None:
                return
        except Exception:
            pass
        out_path = self._preview_file(wid)
        if not out_path:
            return
        try:
            width = max(24, int(self.preview_width))
            height = max(24, int(self.preview_height))
        except Exception:
            width, height = 200, 120
        dpy = None
        try:
            opener = _safe_getattr(switcher, "_xopen", None)
            if callable(opener):
                dpy = opener()
            resolve(
                dpy,
                win,
                width,
                height,
                out_path,
                deadline=time.monotonic() + _PREVIEW_PREWARM_SLICE,
            )
        except Exception:
            logger.debug("DockWidget: preview prewarm failed", exc_info=True)
        finally:
            closer = _safe_getattr(switcher, "_xclose", None)
            if dpy is not None and callable(closer):
                try:
                    closer(dpy)
                except Exception:
                    pass

    def _preview_image_path(self, win, item, width, height):
        path = None
        try:
            import switcher
        except Exception:
            switcher = None
        if switcher is not None:
            resolve = _safe_getattr(switcher, "_resolve_thumbnail", None)
            wid = 0
            wid_of = _safe_getattr(switcher, "_wid_of", None)
            if callable(wid_of):
                try:
                    wid = wid_of(win)
                except Exception:
                    wid = 0
            out_path = self._preview_file(wid)
            get_cached = _safe_getattr(switcher, "_thumb_cache_get", None)
            materialize = _safe_getattr(switcher, "_thumb_cache_materialize", None)
            if callable(get_cached) and callable(materialize) and out_path:
                try:
                    max_age = _safe_getattr(
                        switcher, "_THUMB_CACHE_FRESH_SECONDS", None
                    )
                    data = get_cached(wid, max_age=max_age)
                except Exception:
                    data = None
                if data:
                    try:
                        if materialize(data, out_path):
                            path = out_path
                    except Exception:
                        path = None
            if path is None and callable(resolve) and out_path:
                dpy = None
                try:
                    opener = _safe_getattr(switcher, "_xopen", None)
                    if callable(opener):
                        dpy = opener()
                    path = resolve(
                        dpy,
                        win,
                        width,
                        height,
                        out_path,
                        deadline=time.monotonic() + _PREVIEW_SYNC_BUDGET,
                    )
                except Exception:
                    logger.debug(
                        "DockWidget: thumbnail resolve failed", exc_info=True
                    )
                    path = None
                finally:
                    closer = _safe_getattr(switcher, "_xclose", None)
                    if dpy is not None and callable(closer):
                        try:
                            closer(dpy)
                        except Exception:
                            pass
        if path:
            try:
                if os.path.isfile(path) and os.path.getsize(path) > 0:
                    return path
            except Exception:
                pass
        try:
            icon = window_icon(win, max(32, min(width, height)))
        except Exception:
            icon = None
        if icon:
            return icon
        try:
            return self._item_icon_path(item)
        except Exception:
            return None

    def _preview_position(self, slot, width, height):
        bar = getattr(self, "bar", None)
        qtile = getattr(self, "qtile", None)
        bar_x = float(_safe_getattr(bar, "x", 0) or 0)
        bar_y = float(_safe_getattr(bar, "y", 0) or 0)
        bar_h = float(_safe_getattr(bar, "height", 0) or 0)
        ox = float(getattr(self, "offsetx", 0) or 0)
        oy = float(getattr(self, "offsety", 0) or 0)
        current_screen = _safe_getattr(qtile, "current_screen", None)
        bar_screen = _safe_getattr(bar, "screen", None)
        screen = bar_screen if bar_screen is not None else current_screen
        sx = float(_safe_getattr(screen, "x", 0) or 0)
        sy = float(_safe_getattr(screen, "y", 0) or 0)
        sw = float(_safe_getattr(screen, "width", 0) or 0)
        sh = float(_safe_getattr(screen, "height", 0) or 0)
        abs_x = bar_x + ox + float(slot["cx"]) - width / 2.0
        abs_y = bar_y + oy - height - 6.0
        if sh > 0 and abs_y < sy:
            abs_y = bar_y + bar_h + 6.0
        if sw > 0:
            abs_x = min(max(abs_x, sx), sx + sw - width)
        if sh > 0:
            abs_y = min(max(abs_y, sy), sy + sh - height)
        # PopupGridLayout.show(relative_to=1) offsets by current_screen, even
        # when bar.screen differs (follow_mouse_focus=False).
        origin = current_screen if current_screen is not None else screen
        origin_x = float(_safe_getattr(origin, "x", 0) or 0)
        origin_y = float(_safe_getattr(origin, "y", 0) or 0)
        return int(round(abs_x - origin_x)), int(round(abs_y - origin_y))

    def _bind_preview_drag(self, popup, strip):
        orig_click = _safe_getattr(popup, "process_button_click", None)
        orig_motion = _safe_getattr(popup, "process_pointer_motion", None)
        orig_release = _safe_getattr(popup, "process_button_release", None)

        def on_click(x, y, button):
            if button == 1 and self._preview_drag_press(x, y, button):
                return
            if callable(orig_click):
                orig_click(x, y, button)

        def on_motion(x, y):
            if self._preview_drag_motion(x, y):
                return
            if callable(orig_motion):
                orig_motion(x, y)

        def on_release(x, y, button):
            if self._preview_drag_release(x, y, button):
                return
            if callable(orig_release):
                orig_release(x, y, button)

        popup.process_button_click = on_click
        popup.process_pointer_motion = on_motion
        popup.process_button_release = on_release

    def _preview_drag_press(self, x, y, button=1):
        if button != 1:
            return False
        strip = getattr(self, "_preview_strip", None)
        if not strip:
            return False
        windows = strip.get("windows") or []
        index = _preview_strip_index(
            x, len(windows), strip.get("cell_width", 1.0), strip.get("margin", 4)
        )
        if index is None:
            return False
        self._preview_drag = {
            "key": strip.get("key"),
            "source": index,
            "start_x": float(x),
            "target": index,
            "active": False,
        }
        return True

    def _preview_drag_motion(self, x, y):
        drag = getattr(self, "_preview_drag", None)
        strip = getattr(self, "_preview_strip", None)
        if not drag or not strip or drag.get("key") != strip.get("key"):
            return False
        try:
            threshold = max(1.0, float(getattr(self, "preview_drag_threshold", 6)))
        except Exception:
            threshold = 6.0
        try:
            dx = abs(float(x) - float(drag.get("start_x", x)))
        except Exception:
            dx = 0.0
        if dx >= threshold:
            drag["active"] = True
        if drag.get("active"):
            windows = strip.get("windows") or []
            index = _preview_strip_index(
                x, len(windows), strip.get("cell_width", 1.0), strip.get("margin", 4)
            )
            if index is not None:
                drag["target"] = index
        return bool(drag.get("active"))

    def _preview_drag_release(self, x, y, button=1):
        drag = getattr(self, "_preview_drag", None)
        self._preview_drag = None
        strip = getattr(self, "_preview_strip", None)
        if button != 1 or not drag or not strip or drag.get("key") != strip.get("key"):
            return False
        windows = strip.get("windows") or []
        index = _preview_strip_index(
            x, len(windows), strip.get("cell_width", 1.0), strip.get("margin", 4)
        )
        if drag.get("active") and index is not None:
            source = drag.get("source", 0)
            if source != index:
                self._reorder_group_window(drag.get("key"), source, index)
                self._hide_preview()
                self._preview_key = None
                self._preview_deadline = 0.0
                schedule = getattr(self, "_schedule_next", None)
                if callable(schedule):
                    try:
                        schedule(0.001)
                    except Exception:
                        pass
            return True
        source = drag.get("source", 0)
        if 0 <= source < len(windows):
            win = windows[source]
            try:
                self._focus_window(win)
                self._trigger_pulse(drag.get("key"))
            except Exception:
                logger.debug("DockWidget: preview thumbnail click failed", exc_info=True)
        return True

    def _show_preview(self, key):
        if PopupGridLayout is None or PopupImage is None or PopupText is None:
            return False
        qtile = getattr(self, "qtile", None)
        if qtile is None or getattr(self, "bar", None) is None:
            return False
        slot, windows = self._preview_targets(key)
        if slot is None or not windows:
            return False
        item = slot["item"]
        try:
            width = max(24, int(self.preview_width))
            height = max(24, int(self.preview_height))
        except Exception:
            width, height = 200, 120
        count = len(windows)
        total_width = width * count
        margin = 4
        controls = []
        for index, win in enumerate(windows):
            path = self._preview_image_path(win, item, width, height)
            control_kwargs = {
                "row": 0,
                "col": index,
                "row_span": 1,
                "col_span": 1,
                "background": "#241f1b",
                "can_focus": False,
            }
            control = None
            if path:
                try:
                    control = PopupImage(filename=path, **control_kwargs)
                except Exception:
                    logger.debug("DockWidget: preview image failed", exc_info=True)
                    control = None
            if control is None:
                try:
                    glyph = self._item_glyph(item) or _DEFAULT_GLYPH
                    control = PopupText(
                        text=glyph,
                        font=self.font,
                        fontsize=max(12, min(width, height) // 3),
                        foreground=self.foreground,
                        h_align="center",
                        v_align="middle",
                        **control_kwargs,
                    )
                except Exception:
                    logger.debug("DockWidget: preview fallback text failed", exc_info=True)
                    return False
            controls.append(control)
        try:
            popup = PopupGridLayout(
                qtile,
                rows=1,
                cols=count,
                controls=controls,
                width=total_width,
                height=height,
                margin=margin,
                background=self.menu_background,
                border=self.pill_border or self.foreground_dim,
                border_width=1,
                opacity=1,
                close_on_click=False,
                keyboard_navigation=False,
                initial_focus=None,
                hide_on_mouse_leave=False,
                hide_on_timeout=0,
            )
        except Exception:
            logger.debug("DockWidget: preview popup creation failed", exc_info=True)
            return False
        strip = {
            "key": key,
            "windows": list(windows),
            "cell_width": float(_safe_getattr(popup, "col_width", None) or width),
            "margin": float(margin),
            "count": count,
        }
        self._preview_strip = strip
        if count > 1:
            self._bind_preview_drag(popup, strip)
        self._preview = popup
        try:
            x, y = self._preview_position(slot, total_width, height)
            current_screen = _safe_getattr(qtile, "current_screen", None)
            origin = current_screen if current_screen is not None else _safe_getattr(
                getattr(self, "bar", None), "screen", None
            )
            origin_x = float(_safe_getattr(origin, "x", 0) or 0)
            origin_y = float(_safe_getattr(origin, "y", 0) or 0)
            self._preview_rect = (
                origin_x + float(x),
                origin_y + float(y),
                float(total_width),
                float(height),
            )
            try:
                popup.show(x=x, y=y, relative_to=1)
            except TypeError:
                popup.show(x=x, y=y)
        except Exception:
            logger.debug("DockWidget: preview popup show failed", exc_info=True)
            self._hide_preview()
            return False
        return True

    # ------------------------------------------------------------------ auto-hide
    def _hide_bar(self):
        bar = getattr(self, "bar", None)
        self._auto_hidden = True
        self._hide_deadline = None
        self._hovering = False
        self._hovered_key = None
        self._pointer_local = (0.0, 0.0)
        self._hide_preview()
        self._preview_key = None
        self._preview_deadline = None
        self._reset_scales()
        try:
            self.drawer.clear(self._clear_colour())
        except Exception:
            pass
        if bar is None:
            return
        draw = _safe_getattr(bar, "draw", None)
        if callable(draw):
            try:
                draw()
            except Exception:
                logger.exception("DockWidget: hide redraw failed")

    def _show_bar(self):
        bar = getattr(self, "bar", None)
        self._auto_hidden = False
        self._hide_deadline = None
        if bar is None:
            return
        draw = _safe_getattr(bar, "draw", None)
        if callable(draw):
            try:
                draw()
            except Exception:
                logger.exception("DockWidget: show redraw failed")

    def _check_auto_hide(self, now, pointer_root):
        if not self.auto_hide or self.qtile is None or self.bar is None:
            return False
        if pointer_root is None:
            return False
        screen = _safe_getattr(self.bar, "screen", None)
        if screen is None:
            return False
        try:
            sx = float(_safe_getattr(screen, "x", 0) or 0)
            sy = float(_safe_getattr(screen, "y", 0) or 0)
            sw = float(_safe_getattr(screen, "width", 0) or 0)
            sh = float(_safe_getattr(screen, "height", 0) or 0)
        except Exception:
            return False
        if sw <= 0 or sh <= 0:
            return False
        px, py = float(pointer_root[0]), float(pointer_root[1])
        screen_bottom = sy + sh
        if self._auto_hidden:
            hot_zone = max(1.0, float(self.hot_zone))
            in_hot = (sx <= px <= sx + sw) and (py >= screen_bottom - hot_zone)
            if in_hot:
                self._show_bar()
                return True
            return False

        if self._menu_open():
            self._hide_deadline = now + max(0.0, float(self.hide_delay))
            return False

        bar_x = float(_safe_getattr(self.bar, "x", 0) or 0)
        bar_y = float(_safe_getattr(self.bar, "y", 0) or 0)
        bar_w = float(_safe_getattr(self.bar, "width", 0) or 0)
        bar_h = float(_safe_getattr(self.bar, "height", 0) or 0)
        bar_bottom = bar_y + bar_h
        bottom_limit = screen_bottom if bar_bottom >= screen_bottom - 80.0 else bar_bottom + 4.0
        in_region = (
            (bar_x - 6.0 <= px <= bar_x + bar_w + 6.0)
            and (bar_y - 8.0 <= py <= bottom_limit)
        )
        if in_region:
            self._hide_deadline = None
            return False
        if self._hide_deadline is None:
            self._hide_deadline = now + max(0.0, float(self.hide_delay))
            return False
        if now >= self._hide_deadline:
            self._hide_bar()
            return True
        return False

    # ------------------------------------------------------------------ events
    def mouse_enter(self, x, y):
        self._hovering = True
        try:
            self._pointer_local = (float(x), float(y))
        except Exception:
            self._pointer_local = (0.0, 0.0)
        try:
            self._refresh_hover_targets(time.monotonic())
        except Exception:
            logger.debug("DockWidget: hover refresh failed", exc_info=True)
        self._schedule_next(0.001)

    def mouse_leave(self, x, y):
        if self._pointer_in_preview():
            return
        self._hovering = False
        self._hovered_key = None
        self._hide_preview()
        self._preview_key = None
        self._preview_deadline = None
        now = time.monotonic()
        self._ensure_items()
        for slot in self._compute_slots():
            key = slot["item"].key
            target = 1.0
            current = self._scales.get(key, 1.0)
            if abs(current - target) > 1e-4 and float(self.animation_ms) > 0:
                self._targets[key] = target
                self._anims[key] = (current, target, now)
            else:
                self._scales[key] = target
                self._targets[key] = target
                self._anims.pop(key, None)
        self._animating = bool(self._anims)
        self._schedule_next(0.001)

    def _slot_at(self, x, y):
        if not self._slots:
            self._slots = self._compute_slots()
        slots = self._slots
        if not slots:
            return None
        if y < 0.0 or y > float(self.height):
            return None
        for slot in slots:
            if slot["x"] <= x <= slot["x"] + slot["w"]:
                return slot
        best = None
        best_distance = None
        for slot in slots:
            distance = abs(x - slot["cx"])
            if distance <= slot["w"] / 2.0 + float(self.item_gap):
                if best_distance is None or distance < best_distance:
                    best = slot
                    best_distance = distance
        return best

    def button_press(self, x, y, button):
        self._ensure_items()
        self._slots = self._compute_slots()
        if button == 4:
            self._adjust_volume(2)
            return
        if button == 5:
            self._adjust_volume(-2)
            return
        slot = self._slot_at(x, y)
        if slot is None:
            return
        item = slot["item"]
        if button == 2:
            self._cancel_item_windows(item)
            return
        if button == 3:
            self._open_context_menu(slot)
            return
        if button != 1:
            return
        if item.kind != "volume" and self._ctrl_pressed():
            self._cancel_item_windows(item)
            return
        if item.kind != "volume" and self._hovered_key == item.key:
            for action, bx, by, bw, bh, _glyph, _colour in self._control_buttons(slot):
                if bx <= x <= bx + bw and by <= y <= by + bh:
                    win = self._target_window(item)
                    if win is not None:
                        self._do_window_action(win, action)
                        try:
                            self._trigger_pulse(item.key)
                        except Exception:
                            logger.debug("DockWidget: click pulse failed", exc_info=True)
                    return
        self._activate_item(item)

    # ------------------------------------------------------------------ drawing helpers
    def _clear_colour(self):
        user_config = getattr(self, "_user_config", None) or {}
        if user_config.get("clear_color"):
            return self.clear_color
        if user_config.get("background"):
            return self.background
        bar_obj = getattr(self, "bar", None)
        if bar_obj is None:
            return self.clear_color
        bar_bg = _safe_getattr(bar_obj, "background", None)
        opacity = _safe_getattr(bar_obj, "opacity", 1.0)
        try:
            opacity_value = float(opacity)
        except Exception:
            opacity_value = 1.0
        if bar_bg and opacity_value >= 0.999 and self._colour_opaque(bar_bg):
            return bar_bg
        return self.clear_color

    @staticmethod
    def _colour_opaque(colour):
        try:
            return _libqtile_rgb(colour)[3] >= 0.999
        except Exception:
            return True

    def _rounded_rect(self, ctx, x, y, width, height, radius):
        radius = max(0.0, min(float(radius), width / 2.0, height / 2.0))
        ctx.new_sub_path()
        if radius <= 0:
            ctx.rectangle(x, y, width, height)
            return
        ctx.arc(x + width - radius, y + radius, radius, -math.pi / 2.0, 0.0)
        ctx.arc(x + width - radius, y + height - radius, radius, 0.0, math.pi / 2.0)
        ctx.arc(x + radius, y + height - radius, radius, math.pi / 2.0, math.pi)
        ctx.arc(x + radius, y + radius, radius, math.pi, 3.0 * math.pi / 2.0)
        ctx.close_path()

    def _icon_size(self):
        height = float(self.height or 0)
        available = height - 2.0 * float(self.pill_margin) - 6.0
        size = float(self.icon_size)
        if available > 4.0:
            size = min(size, available)
        return max(6.0, size)

    def _load_icon(self, path, px):
        key = (path, int(px))
        if key in self._surface_cache:
            return self._surface_cache[key]
        surface = None
        if cairocffi is not None:
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
                width = height = int(px)
                pixbuf_decode = getattr(cairocffi.pixbuf, "decode_to_pixbuf", None)
                if pixbuf_decode is not None:
                    try:
                        pixbuf, _fmt = pixbuf_decode(data)
                        width, height = _fit_icon_px(
                            pixbuf.get_width(), pixbuf.get_height(), int(px)
                        )
                    except Exception:
                        width = height = int(px)
                result = cairocffi.pixbuf.decode_to_image_surface(data, width, height)
                surface = result[0] if isinstance(result, tuple) else result
            except Exception:
                logger.debug("DockWidget: could not load icon %r", path, exc_info=True)
                surface = None
        self._surface_cache[key] = surface
        return surface

    def _draw_surface(self, surface, cx, cy, size):
        if cairocffi is None or surface is None or size <= 0:
            return False
        try:
            sw = float(surface.get_width())
            sh = float(surface.get_height())
        except Exception:
            return False
        if sw <= 0 or sh <= 0:
            return False
        ctx = self.drawer.ctx
        try:
            x, y, w, h = _fit_icon_rect(sw, sh, size)
            if w <= 0.0 or h <= 0.0:
                return False
            pattern = cairocffi.SurfacePattern(surface)
            pattern.set_filter(cairocffi.FILTER_BEST)
            matrix = cairocffi.Matrix()
            matrix.scale(sw / w, sh / h)
            pattern.set_matrix(matrix)
            ctx.save()
            ctx.translate(cx - size / 2.0 + x, cy - size / 2.0 + y)
            ctx.set_source(pattern)
            ctx.rectangle(0.0, 0.0, w, h)
            ctx.fill()
            ctx.restore()
            return True
        except Exception:
            logger.debug("DockWidget: icon surface draw failed", exc_info=True)
            try:
                ctx.restore()
            except Exception:
                pass
            return False

    def _draw_text_centered(self, text, cx, cy, size, colour, font=None):
        if not text:
            return
        layout = None
        try:
            layout = self.drawer.textlayout(
                text,
                colour,
                font or self.font,
                max(1, int(round(size))),
                None,
                wrap=False,
            )
            width = layout.width
            height = layout.height
            layout.draw(cx - width / 2.0, cy - height / 2.0)
        except Exception:
            logger.debug("DockWidget: text draw failed for %r", text, exc_info=True)
        finally:
            if layout is not None:
                try:
                    layout.finalize()
                except Exception:
                    pass

    def _draw_pill(self):
        margin = float(self.pill_margin)
        x = margin
        y = margin
        width = float(self.width) - 2.0 * margin
        height = float(self.height) - 2.0 * margin
        if width <= 0 or height <= 0:
            return
        ctx = self.drawer.ctx
        if self.pill_background:
            try:
                ctx.new_path()
                self._rounded_rect(ctx, x, y, width, height, float(self.pill_radius))
                self.drawer.set_source_rgb(self.pill_background)
                ctx.fill()
            except Exception:
                logger.debug("DockWidget: pill fill failed", exc_info=True)
        border_width = float(self.pill_border_width or 0)
        if border_width > 0 and self.pill_border:
            try:
                ctx.new_path()
                self._rounded_rect(ctx, x + border_width / 2.0, y + border_width / 2.0, width - border_width, height - border_width, max(0.0, float(self.pill_radius) - border_width / 2.0))
                self.drawer.set_source_rgb(self.pill_border)
                ctx.set_line_width(border_width)
                ctx.stroke()
            except Exception:
                logger.debug("DockWidget: pill border failed", exc_info=True)

    def _draw_item_background(self, slot, colour):
        if not colour:
            return
        width = float(slot["w"]) + 2.0
        x = float(slot["cx"]) - width / 2.0
        y = float(slot["y"]) + 2.0
        height = max(1.0, float(slot["h"]) - 4.0)
        ctx = self.drawer.ctx
        try:
            ctx.new_path()
            self._rounded_rect(ctx, x, y, width, height, height / 2.0)
            self.drawer.set_source_rgb(colour)
            ctx.fill()
        except Exception:
            logger.debug("DockWidget: item background failed", exc_info=True)

    def _draw_hover_background(self, slot):
        self._draw_item_background(slot, self.hover_background)

    def _draw_indicator(self, slot, active, running):
        if not running and not active:
            return
        ctx = self.drawer.ctx
        cx = float(slot["cx"])
        # V5: a 2 px accent underline for the active/focused item and a short
        # dim underline for running but unfocused windows (no dot markers).
        height = 2.0
        y = float(slot["y"]) + float(slot["h"]) - 2.6
        if active:
            width = min(21.0, max(14.0, float(slot["w"]) * 0.5))
            width = min(width, max(4.0, float(slot["w"]) - 12.0))
            colour = self.accent
        else:
            width = 6.0
            colour = self.foreground_dim
        x = cx - width / 2.0
        try:
            ctx.new_path()
            self._rounded_rect(ctx, x, y, width, height, height / 2.0)
            self.drawer.set_source_rgb(colour)
            ctx.fill()
        except Exception:
            logger.debug("DockWidget: indicator draw failed", exc_info=True)

    def _draw_volume(self, slot):
        scale = self._scale_for(slot["item"].key)
        cx = float(slot["cx"])
        cy = float(slot["cy"])
        base_size = self._icon_size()
        colour = self.foreground if not self._muted else self.foreground_dim
        glyph = self.mute_glyph if self._muted else self.volume_glyph
        glyph_factor = 0.82 if len(glyph) <= 1 else 0.34
        glyph_size = base_size * scale * glyph_factor
        self._draw_text_centered(glyph, cx, cy, glyph_size, colour, self.font)

    def _draw_label(self, slot, item, scale):
        if not self.show_labels:
            return
        name = self._item_name(item)
        if not name:
            return
        size = max(6.0, float(self.label_size))
        y = float(self.height) - float(self.pill_margin) - size * 0.55
        self._draw_text_centered(name, slot["cx"], y, size, self.foreground_dim, self.font)

    def _draw_item(self, slot):
        item = slot["item"]
        key = item.key
        scale = self._scale_for(key)
        cx = float(slot["cx"])
        cy = float(slot["cy"])
        base_size = self._icon_size()
        if item.kind == "volume":
            self._draw_volume(slot)
            return
        icon_size = base_size * scale
        surface = None
        path = self._item_icon_path(item)
        if path:
            px = max(32, int(round(base_size * max(1.0, float(self._effective_hover_scale())) * 2.0)))
            surface = self._load_icon(path, px)
        drew = False
        if surface is not None:
            drew = self._draw_surface(surface, cx, cy, icon_size)
        if not drew:
            glyph = self._item_glyph(item)
            colour = self.foreground
            if item.kind == "volume" and self._muted:
                colour = self.foreground_dim
            self._draw_text_centered(glyph, cx, cy, icon_size * 0.80, colour, self.font)
        self._draw_indicator(slot, self._item_is_active(item), bool(item.windows))
        self._draw_label(slot, item, scale)

    def _control_buttons(self, slot):
        if not self.show_controls:
            return []
        item = slot["item"]
        if item.kind == "volume":
            return []
        win = self._target_window(item)
        if win is None:
            return []
        size = max(9.0, float(self.control_size))
        gap = 2.0
        total = size * 3.0 + gap * 2.0
        scale = self._scale_for(item.key)
        cx = float(slot["cx"])
        x0 = cx - total / 2.0
        y = float(slot["cy"]) - self._icon_size() * max(1.0, scale) / 2.0 - size - 2.0
        y = max(1.0, y)
        y = min(y, max(1.0, float(self.height) - size - 1.0))
        buttons = []
        for idx, (action, glyph, colour) in enumerate(
            (
                ("minimize", "\u2212", self.foreground),
                ("maximize", "\u25a1", self.foreground),
                ("close", "\u00d7", self.danger),
            )
        ):
            bx = x0 + idx * (size + gap)
            buttons.append((action, bx, y, size, size, glyph, colour))
        return buttons

    def _draw_controls(self, buttons):
        ctx = self.drawer.ctx
        for _action, bx, by, bw, bh, glyph, colour in buttons:
            cx = bx + bw / 2.0
            cy = by + bh / 2.0
            radius = min(bw, bh) / 2.0
            try:
                ctx.new_path()
                ctx.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
                ctx.close_path()
                self.drawer.set_source_rgb("#1a1714ee")
                ctx.fill_preserve()
                self.drawer.set_source_rgb(self.pill_border or self.foreground_dim)
                ctx.set_line_width(1.0)
                ctx.stroke()
            except Exception:
                logger.debug("DockWidget: control circle failed", exc_info=True)
            self._draw_text_centered(glyph, cx, cy - 0.5, max(7.0, radius * 1.15), colour, self.font)

    def draw(self):
        try:
            self.drawer.clear(self._clear_colour())
        except Exception:
            try:
                self.drawer.clear("#000000")
            except Exception:
                pass
        if self._auto_hidden:
            try:
                self.draw_at_default_position()
            except Exception:
                pass
            return
        try:
            self._ensure_items()
            self._slots = self._compute_slots()
            self._draw_pill()
            if self._hovered_key is not None:
                for slot in self._slots:
                    if slot["item"].key == self._hovered_key:
                        self._draw_hover_background(slot)
                        break
            for slot in self._slots:
                if self._item_is_active(slot["item"]):
                    self._draw_item_background(slot, self.active_background)
            ordered = sorted(self._slots, key=lambda s: (self._scale_for(s["item"].key), s["cx"]))
            for slot in ordered:
                self._draw_item(slot)
            if self._hovered_key is not None:
                for slot in self._slots:
                    if slot["item"].key == self._hovered_key:
                        buttons = self._control_buttons(slot)
                        if buttons:
                            self._draw_controls(buttons)
                        break
        except Exception:
            logger.exception("DockWidget: draw failed")
        try:
            self.draw_at_default_position()
        except Exception:
            logger.exception("DockWidget: draw_at_default_position failed")

    # ------------------------------------------------------------------ redraw helpers
    def _redraw(self):
        if getattr(self, "finalized", False) or not getattr(self, "configured", False):
            return
        if self._auto_hidden:
            return
        try:
            self.draw()
        except Exception:
            logger.exception("DockWidget: redraw failed")

    def _schedule_bar_draw(self):
        if getattr(self, "finalized", False) or not getattr(self, "configured", False):
            return
        if self._auto_hidden:
            return
        draw = _safe_getattr(getattr(self, "bar", None), "draw", None)
        if callable(draw):
            try:
                draw()
            except Exception:
                logger.exception("DockWidget: bar.draw failed")


def _preview_gating_self_test():
    """Offline assertions for hover preview delay/show/hide gating."""
    dock = DockWidget.__new__(DockWidget)
    dock.preview_enabled = True
    dock.preview_delay = 0.5
    dock._auto_hidden = False
    dock._hovering = True
    dock._hovered_key = "a"
    dock._preview = None
    dock._preview_key = None
    dock._preview_deadline = None
    shown = []
    hidden = [0]

    def fake_show(key):
        shown.append(key)
        return True

    def fake_hide():
        hidden[0] += 1
        dock._preview = None

    dock._show_preview = fake_show
    dock._hide_preview = fake_hide

    dock._on_hover_key_changed(10.0, "a")
    assert dock._preview_deadline == 10.5, dock._preview_deadline
    DockWidget._update_preview(dock, 10.2)
    assert shown == [], shown
    DockWidget._update_preview(dock, 10.5)
    assert shown == ["a"], shown
    DockWidget._update_preview(dock, 10.9)
    assert shown == ["a"], shown

    # Moving to another item hides the old preview and restarts the delay.
    dock._hovered_key = "b"
    dock._on_hover_key_changed(11.0, "b")
    assert hidden[0] == 1 and dock._preview_key is None
    assert dock._preview_deadline == 11.5
    DockWidget._update_preview(dock, 11.4)
    assert shown == ["a"], shown
    DockWidget._update_preview(dock, 11.5)
    assert shown == ["a", "b"], shown

    # Leaving clears the pending/shown preview immediately.
    dock._hovering = False
    dock._hovered_key = None
    DockWidget._update_preview(dock, 12.0)
    assert dock._preview_key is None and dock._preview_deadline is None

    # A failed show must not latch _preview_key; it retries after the delay.
    dock.preview_enabled = True
    dock._hovering = True
    attempts = [0]

    def fail_then_ok(key):
        attempts[0] += 1
        return attempts[0] >= 2

    dock._show_preview = fail_then_ok
    dock._hovered_key = "retry"
    dock._on_hover_key_changed(20.0, "retry")
    assert dock._preview_deadline == 20.5, dock._preview_deadline
    DockWidget._update_preview(dock, 20.5)
    assert attempts == [1] and dock._preview_key is None, (attempts, dock._preview_key)
    DockWidget._update_preview(dock, 20.6)
    assert dock._preview_deadline == 21.1, dock._preview_deadline
    DockWidget._update_preview(dock, 21.1)
    assert attempts == [2] and dock._preview_key == "retry"
    shown_after_retry = list(shown)

    # Disabled or unavailable toolkit is inert and never raises.
    dock.preview_enabled = False
    dock._hovering = True
    dock._hovered_key = "c"
    dock._on_hover_key_changed(12.0, "c")
    DockWidget._update_preview(dock, 13.0)
    assert shown == shown_after_retry == ["a", "b"], shown

    dock.preview_enabled = True
    dock.qtile = None
    dock.bar = None
    dock._slots = []
    dock._compute_slots = lambda: []
    global PopupGridLayout
    saved = PopupGridLayout
    PopupGridLayout = None
    try:
        assert DockWidget._show_preview(dock, "c") is False
    finally:
        PopupGridLayout = saved
    return True


def _preview_geometry_self_test():
    """Offline assertions for preview clamping across monitors."""
    from types import SimpleNamespace

    s0 = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    s1 = SimpleNamespace(x=1920, y=0, width=1920, height=1080)
    slot = {"cx": 1900.0}
    dock = DockWidget.__new__(DockWidget)
    dock.offsetx = 0
    dock.offsety = 0
    dock.bar = SimpleNamespace(x=1920, y=1042, height=38, screen=s1)
    dock.qtile = SimpleNamespace(current_screen=s1)
    # Focused screen1: clamp at its right edge, return screen1-relative coords.
    assert DockWidget._preview_position(dock, slot, 200, 120) == (1720, 916)
    # Screen0 focused while bar lives on screen1: clamp against bar.screen and
    # convert to current_screen-relative coordinates for relative_to=1.
    dock.qtile.current_screen = s0
    assert DockWidget._preview_position(dock, slot, 200, 120) == (3640, 916)
    # Bar on screen0 while screen1 is focused: screen-relative x is negative.
    dock.bar = SimpleNamespace(x=0, y=1042, height=38, screen=s0)
    dock.qtile.current_screen = s1
    assert DockWidget._preview_position(dock, slot, 200, 120) == (-200, 916)
    # Top-positioned bar flips popup below the bar within its own screen.
    dock.bar = SimpleNamespace(x=1920, y=0, height=38, screen=s1)
    dock.qtile.current_screen = s0
    assert DockWidget._preview_position(dock, slot, 200, 120) == (3640, 44)
    return True


def _menu_geometry_self_test():
    """Offline assertions for context menus opening upward across monitors."""
    from types import SimpleNamespace

    s0 = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    s1 = SimpleNamespace(x=1920, y=0, width=1920, height=1080)
    bar = SimpleNamespace(x=1920, y=1042, width=1920, height=38, screen=s1)
    qtile = SimpleNamespace(current_screen=s1)
    # Bottom taskbar: bottom edge sits above the bar, clamped to screen1.
    assert _taskbar_menu_position(bar, qtile, 3820, 240, 110) == (1680, 926)
    # Current screen differs from bar screen: coords stay current-relative.
    qtile.current_screen = s0
    assert _taskbar_menu_position(bar, qtile, 3820, 240, 110) == (3600, 926)
    bar = SimpleNamespace(x=0, y=1042, width=1920, height=38, screen=s0)
    qtile.current_screen = s1
    assert _taskbar_menu_position(bar, qtile, 1900, 240, 110) == (-240, 926)
    # Top taskbar flips the menu below the bar.
    bar = SimpleNamespace(x=1920, y=0, width=1920, height=38, screen=s1)
    qtile.current_screen = s0
    assert _taskbar_menu_position(bar, qtile, 3820, 240, 110) == (3600, 44)
    return True


def _hover_pulse_self_test():
    """Offline assertions for VISUAL_PARITY hover scale and click pulse."""
    defaults = {name: value for name, value, _desc in DockWidget.defaults}
    assert defaults["hover_scale"] == 1.45, defaults.get("hover_scale")
    assert defaults["hover_radius"] == 100, defaults.get("hover_radius")
    assert defaults["animation_ms"] == 200, defaults.get("animation_ms")

    dock = DockWidget.__new__(DockWidget)
    dock.hover_scale = 1.30
    dock.hover_radius = 100
    dock.animation_ms = 200
    dock.pulse_enabled = True
    dock.pulse_scale = 0.12
    dock.pulse_ms = 150
    dock._scales = {"a": 1.0}
    dock._anims = {}
    dock._targets = {}
    dock._pulses = {}
    dock._animating = False
    dock._timer_ready = False

    # Configured hover scale is honored (T153b: no silent 1.45 override).
    DockWidget._normalize_motion_config(dock)
    assert dock.hover_scale == 1.30, dock.hover_scale
    assert DockWidget._effective_hover_scale(dock) == 1.30
    dock.animation_ms = 0
    dock.hover_scale = 1.0
    DockWidget._normalize_motion_config(dock)
    assert dock.hover_scale == 1.0, dock.hover_scale
    assert DockWidget._effective_hover_scale(dock) == 1.0
    dock.hover_scale = 0
    DockWidget._normalize_motion_config(dock)
    assert dock.hover_scale == 1.0, dock.hover_scale
    dock.hover_scale = "bogus"
    DockWidget._normalize_motion_config(dock)
    assert dock.hover_scale == 1.45, dock.hover_scale
    dock.animation_ms = 200

    # Click pulse is optional and returns to the base scale.
    dock.pulse_enabled = False
    assert DockWidget._trigger_pulse(dock, "a") is False
    assert dock._pulses == {}
    dock.pulse_enabled = True
    dock.hover_scale = 1.30  # bare __new__ object bypassed __init__ normalization
    assert DockWidget._trigger_pulse(dock, "a") is True
    assert "a" in dock._pulses and dock._animating
    _start, duration, boost = dock._pulses["a"]
    now = time.monotonic()
    dock._pulses["a"] = (now - duration / 2.0, duration, boost)
    assert abs(DockWidget._scale_for(dock, "a") - (1.0 + boost)) < 1e-6
    dock._pulses["a"] = (now - duration - 1.0, duration, boost)
    assert DockWidget._advance_animation(dock, now) is True
    assert dock._pulses == {} and dock._animating is False
    assert abs(DockWidget._scale_for(dock, "a") - 1.0) < 1e-6

    # Clicking an item triggers the pulse unless animation is disabled.
    class _Item:
        kind = "window"
        key = "a"
        windows = []
        spec = None

    dock._target_window = lambda item: object()
    dock._focus_window = lambda win: None
    dock._pulses = {}
    DockWidget._activate_item(dock, _Item())
    assert "a" in dock._pulses
    # Hover bounce reuses the same pulse with a smaller boost than a click.
    dock._pulses = {}
    assert DockWidget._trigger_pulse(dock, "b", 0.35) is True
    _start, _duration, hover_boost = dock._pulses["b"]
    assert 0.0 < hover_boost < 0.12, hover_boost
    dock.animation_ms = 0
    dock._pulses = {}
    DockWidget._activate_item(dock, _Item())
    assert dock._pulses == {}
    return True


def _hover_falloff_self_test():
    """Offline assertions for the cosine neighbor falloff and slot spacing."""
    radius = 100.0
    values = [_hover_falloff(d, radius) for d in (0.0, 10.0, 24.0, 48.0, 72.0, 96.0, 100.0, 140.0)]
    assert values[0] == 1.0, values
    assert values[6] == 0.0 and values[7] == 0.0, values
    assert _hover_falloff(0.0, 0.0) == 0.0
    assert all(a > b for a, b in zip(values[:7], values[1:7])), values

    items = [_DockItem("app", f"i{i}") for i in range(5)]
    dock = DockWidget.__new__(DockWidget)
    for name, value, _desc in DockWidget.defaults:
        setattr(dock, name, value)
    from types import SimpleNamespace

    dock.bar = SimpleNamespace(horizontal=True, height=38.0)
    dock.length_type = bar.STATIC
    dock._length = 400
    dock.finalized = False
    dock._items = items
    dock._ensure_items = lambda: items
    dock._hovering = True
    dock._hovered_key = None
    dock._targets = {}
    dock._scales = {}
    dock._anims = {}
    dock._pulses = {}
    dock._animating = False
    dock._on_hover_key_changed = lambda now, key: None
    slots = dock._compute_slots()
    base_geometry = [(s["x"], s["w"]) for s in slots]
    dock._pointer_local = (slots[0]["cx"], slots[0]["cy"])
    dock._refresh_hover_targets(10.0)
    assert dock._hovered_key == "i0", dock._hovered_key
    scales = [dock._targets[item.key] for item in items]
    hovered = scales[0]
    assert abs(hovered - 1.45) < 1e-9, hovered
    assert 1.0 < scales[1] < hovered, scales
    assert 1.0 < scales[2] < scales[1], scales
    assert scales[3] == 1.0 and scales[4] == 1.0, scales
    # Magnification never moves slots: geometry is hover-independent.
    assert [(s["x"], s["w"]) for s in dock._compute_slots()] == base_geometry
    # A tight slot is widened so a fully magnified icon cannot overlap its neighbour.
    dock.item_width = 10.0
    dock.icon_size = 26.0
    tight = dock._compute_slots()
    assert all(s["w"] >= 26.0 * 1.45 + 2.0 for s in tight), tight[0]["w"]
    assert tight[1]["x"] - tight[0]["x"] >= 26.0 * 1.45 + 2.0, tight[1]["x"] - tight[0]["x"]
    return True


def _group_filter_self_test():
    """Offline assertions for per-screen current-group taskbar filtering."""
    from types import SimpleNamespace

    class FakeWindow:
        def __init__(self, wid, name, group, wm_type=None):
            self.wid = wid
            self.name = name
            self.wm_class = [name]
            self.group = group
            self.wm_type = wm_type
            self.minimized = False

        def get_wm_class(self):
            return list(self.wm_class)

        def get_wm_type(self):
            return self.wm_type

    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.windows = []
            self.current_window = None
            self.screen = None

    class FakeScreen:
        def __init__(self, index):
            self.index = index
            self.group = None

    class FakeQtile:
        def __init__(self, groups, current_screen):
            self.groups = groups
            self.screens = []
            self.current_screen = current_screen
            self.current_window = None
            self.windows_map = {}

    global hook
    saved_hook = hook
    s1, s2 = FakeScreen(0), FakeScreen(1)
    g1, g2, g3 = FakeGroup("1"), FakeGroup("2"), FakeGroup("scratch")
    g1.screen, g2.screen, g3.screen = s1, s2, s1
    s1.group, s2.group = g1, g2
    w1 = FakeWindow(101, "term", g1)
    w2 = FakeWindow(102, "browser", g2)
    w3 = FakeWindow(103, "editor", g3)
    w_focus = FakeWindow(104, "focus", g3)
    w_desk = FakeWindow(105, "desktop", g3, wm_type="desktop")
    g1.windows, g1.current_window = [w1], w1
    g2.windows, g2.current_window = [w2], w2
    g3.windows, g3.current_window = [w3, w_focus, w_desk], w_focus
    qtile = FakeQtile([g1, g2, g3], s1)
    qtile.screens = [s1, s2]
    qtile.current_window = w1

    def make_dock(screen):
        dock = DockWidget.__new__(DockWidget)
        dock.qtile = qtile
        dock.bar = SimpleNamespace(screen=screen)
        dock.show_windows = True
        dock.volume_enabled = False
        dock._specs = []
        dock._items = []
        dock._items_dirty = True
        dock._collected_group = None
        dock._icon_path_cache = {}
        return dock

    def window_keys(dock):
        return {
            item.key
            for item in dock._ensure_items()
            if item.kind == "window"
        }

    dock1, dock2 = make_dock(s1), make_dock(s2)
    assert [w.wid for w in dock1._collect_windows()] == [101]
    assert [w.wid for w in dock2._collect_windows()] == [102]
    assert window_keys(dock1) == {("window", 101)}
    assert window_keys(dock2) == {("window", 102)}

    # Switching screen 1's group updates its bar independently of screen 2,
    # includes the group's focused window, and skips desktop windows.
    s1.group = g3
    qtile.current_window = w_focus
    dock1._on_hooks_changed()
    assert dock1._items_dirty
    items1 = dock1._ensure_items()
    assert {item.key for item in items1 if item.kind == "window"} == {
        ("window", 103),
        ("window", 104),
    }
    focus_item = next(item for item in items1 if item.key == ("window", 104))
    assert DockWidget._item_is_active(dock1, focus_item) is True
    assert window_keys(dock2) == {("window", 102)}

    # Focused group current_window is included even if omitted from windows.
    g3.windows = []
    g3.current_window = w_focus
    assert [w.wid for w in dock1._collect_windows()] == [104]

    # Group change is also detected if a hook was missed.
    s1.group = g1
    qtile.current_window = w1
    assert window_keys(dock1) == {("window", 101)}

    # show_windows=False keeps pinned apps only (no running windows).
    dock3 = make_dock(s1)
    dock3.show_windows = False
    dock3._specs = normalize_apps([{"id": "term", "wm_class": ["term"]}])
    items3 = dock3._ensure_items(force=True)
    assert [item.kind for item in items3] == ["app"], items3
    assert items3[0].windows == []

    # Group-switch hooks are subscribed when the backend exposes them.
    class FakeSubscribe:
        def __init__(self):
            self.events = []

        def __getattr__(self, name):
            def subscribe(_fn):
                self.events.append(name)

            return subscribe

    fake_subscribe = FakeSubscribe()
    hook = SimpleNamespace(subscribe=fake_subscribe)
    try:
        dock4 = DockWidget.__new__(DockWidget)
        dock4._hooks_subscribed = False
        dock4._hook_handler = None
        dock4._hooked_events = []
        DockWidget._subscribe_hooks(dock4)
        for event in (
            "setgroup",
            "changegroup",
            "current_screen_change",
            "group_window_add",
            "group_window_remove",
            "focus_change",
        ):
            assert event in dock4._hooked_events, event
    finally:
        hook = saved_hook

    defaults = {name: value for name, value, _desc in DockWidget.defaults}
    assert defaults["accent"] == "#d2b48c"
    assert defaults["preview_enabled"] is True
    assert defaults["pulse_enabled"] is True
    assert defaults["show_windows"] is True
    assert defaults["auto_hide"] is False
    return True


def _click_semantics_self_test():
    """Offline assertions for taskbar click semantics (T61 closeAll/Ctrl-click)."""
    from types import SimpleNamespace

    class FakeWindow:
        def __init__(self, wid, name, group, wm_type=None):
            self.wid = wid
            self.name = name
            self.wm_class = [name]
            self.group = group
            self.wm_type = wm_type
            self.minimized = False
            self.killed = 0
            self.toggles = 0

        def get_wm_class(self):
            return list(self.wm_class)

        def get_wm_type(self):
            return self.wm_type

        def kill(self):
            self.killed += 1

        def close(self):
            self.killed += 1

        def toggle_minimize(self):
            self.toggles += 1

    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.windows = []
            self.current_window = None
            self.screen = None
            self.focus_calls = []

        def focus(self, win, *args):
            self.focus_calls.append(win)
            self.current_window = win

    class FakeScreen:
        def __init__(self, index):
            self.index = index
            self.group = None

    class FakeReply:
        def __init__(self, mask):
            self.mask = mask

    class FakeQtile:
        def __init__(self, groups, screen, mask=0):
            self.groups = groups
            self.screens = [screen]
            self.current_screen = screen
            self.current_window = None
            self.windows_map = {}
            self.mask = mask

            def query_pointer(_wid):
                return SimpleNamespace(reply=lambda: FakeReply(self.mask))

            self.core = SimpleNamespace(
                _root=SimpleNamespace(wid=1),
                conn=SimpleNamespace(
                    conn=SimpleNamespace(core=SimpleNamespace(QueryPointer=query_pointer))
                ),
            )

    s1, s2 = FakeScreen(0), FakeScreen(1)
    g1, g2 = FakeGroup("1"), FakeGroup("2")
    g1.screen, g2.screen = s1, s2
    s1.group, s2.group = g1, g2
    w1 = FakeWindow(101, "term", g1)
    w2 = FakeWindow(102, "editor", g1)
    w_desk = FakeWindow(103, "desktop", g1, wm_type="desktop")
    w_other = FakeWindow(104, "browser", g2)
    g1.windows, g1.current_window = [w1, w2, w_desk], w1
    g2.windows, g2.current_window = [w_other], w_other
    qtile = FakeQtile([g1, g2], s1)
    qtile.current_window = w2

    def make_dock(mask=0):
        qtile.mask = mask
        dock = DockWidget.__new__(DockWidget)
        dock.qtile = qtile
        dock.bar = SimpleNamespace(screen=s1, draw=lambda: None, horizontal=True, height=38)
        dock.finalized = False
        dock.length_type = bar.CALCULATED
        dock.show_windows = True
        dock.volume_enabled = True
        dock.pulse_enabled = True
        dock.animation_ms = 200
        dock.pulse_ms = 150
        dock.pulse_scale = 0.12
        dock._pulses = {}
        dock._animating = False
        dock._timer_ready = False
        dock._specs = []
        dock._items = []
        dock._items_dirty = True
        dock._collected_group = None
        dock._icon_path_cache = {}
        dock._hovered_key = None
        dock._scales = {}
        dock._slots = []
        dock.item_width = 42
        dock.item_gap = 6
        dock.pill_margin = 4
        dock.pill_padding = 4
        dock.show_controls = True
        dock.control_size = 12
        dock.icon_size = 26
        dock.foreground = "#f2eee8"
        dock.foreground_dim = "#b3aba0"
        dock.danger = "#d25a4e"
        dock.font = "mono"
        dock.background = "#00000000"
        dock.drawer = None
        dock._muted = False
        dock._ensure_items()
        dock._slots = dock._compute_slots()
        return dock

    def slot_map(dock):
        return {slot["item"].key: slot for slot in dock._slots}

    def reset_windows():
        for win in (w1, w2, w_desk, w_other):
            win.killed = 0
            win.toggles = 0
        g1.focus_calls = []

    # Normal left click restores/focuses one window and closes nothing.
    reset_windows()
    w1.minimized = True
    dock = make_dock(0)
    slot = slot_map(dock)[("window", 101)]
    dock.button_press(slot["cx"], slot["cy"], 1)
    assert w1.minimized is False
    assert g1.focus_calls == [w1], g1.focus_calls
    assert (w1.killed, w2.killed, w_desk.killed, w_other.killed) == (0, 0, 0, 0)
    assert ("window", 101) in dock._pulses

    # Hover minimize control still works on normal left click.
    reset_windows()
    dock._pulses = {}
    slot = slot_map(dock)[("window", 102)]
    dock._hovered_key = ("window", 102)
    buttons = dock._control_buttons(slot)
    assert buttons and buttons[0][0] == "minimize"
    _action, bx, by, bw, bh, _glyph, _colour = buttons[0]
    dock.button_press(bx + bw / 2.0, by + bh / 2.0, 1)
    assert w2.toggles == 1 and w2.killed == 0
    dock._hovered_key = None

    # Ctrl+left click ends all taskbar windows in this bar's group only.
    reset_windows()
    dock = make_dock(0x4)
    slot = slot_map(dock)[("window", 101)]
    dock.button_press(slot["cx"], slot["cy"], 1)
    assert (w1.killed, w2.killed, w_desk.killed, w_other.killed) == (1, 1, 0, 0)
    assert g1.focus_calls == []
    assert ("window", 101) in dock._pulses

    # Middle click on a taskbar item closes all current-group windows.
    reset_windows()
    dock = make_dock(0)
    slot = slot_map(dock)[("window", 102)]
    dock.button_press(slot["cx"], slot["cy"], 2)
    assert (w1.killed, w2.killed, w_desk.killed, w_other.killed) == (1, 1, 0, 0)
    assert g1.focus_calls == []
    assert ("window", 102) in dock._pulses

    # Button3 still opens the context menu and closes nothing.
    reset_windows()
    dock = make_dock(0)
    opened = []
    dock._open_context_menu = lambda menu_slot: opened.append(menu_slot["item"].key)
    slot = slot_map(dock)[("window", 101)]
    dock.button_press(slot["cx"], slot["cy"], 3)
    assert opened == [("window", 101)]
    assert (w1.killed, w2.killed, w_desk.killed, w_other.killed) == (0, 0, 0, 0)

    # Volume middle click still toggles mute (not closeAll).
    reset_windows()
    dock = make_dock(0)
    muted = []
    dock._toggle_mute = lambda: muted.append(True)
    slot = slot_map(dock)[("volume",)]
    dock.button_press(slot["cx"], slot["cy"], 2)
    assert muted == [True]
    assert (w1.killed, w2.killed, w_desk.killed, w_other.killed) == (0, 0, 0, 0)

    # Missing X11 modifier backend degrades to normal click (Ctrl=False).
    dock = make_dock(0)
    dock.qtile.core = None
    assert DockWidget._ctrl_pressed(dock) is False
    return True


def _fullscreen_volume_self_test():
    """T134: wheel/mute skip volume and OSD feedback while fullscreen is focused."""
    from types import SimpleNamespace

    def make_dock(fullscreen):
        dock = DockWidget.__new__(DockWidget)
        dock.qtile = SimpleNamespace(
            current_window=SimpleNamespace(fullscreen=fullscreen),
        )
        dock.volume_enabled = True
        dock._volume = 50
        dock._muted = False
        dock._ensure_items = lambda: None
        dock._compute_slots = lambda: []
        feedback = []
        dock._pactl = lambda *args: (
            feedback.append(args)
            or SimpleNamespace(returncode=0, stdout="", stderr="")
        )
        dock._query_volume_state = lambda: (50, False)
        dock._redraw = lambda: feedback.append(("redraw",))
        return dock, feedback

    # Fullscreen focused window: wheel and mute are silent no-ops (no OSD/redraw).
    dock, feedback = make_dock(True)
    dock.button_press(0, 0, 4)
    dock.button_press(0, 0, 5)
    dock._toggle_mute()
    assert feedback == [], feedback

    # Normal focused window: the same gestures reach pactl and the OSD/redraw path.
    dock, feedback = make_dock(False)
    dock.button_press(0, 0, 4)
    assert ("set-sink-volume", "@DEFAULT_SINK@", "+2%") in feedback, feedback
    assert ("redraw",) in feedback, feedback
    dock.button_press(0, 0, 5)
    assert ("set-sink-volume", "@DEFAULT_SINK@", "-2%") in feedback, feedback
    dock._toggle_mute()
    assert ("set-sink-mute", "@DEFAULT_SINK@", "toggle") in feedback, feedback
    return True


def _hover_timer_self_test():
    """Offline fake-clock assertions for the hover timer and reconfigure reset."""
    from types import SimpleNamespace

    global time, hook
    real_time = time
    saved_hook = hook
    clock = [100.0]
    time = SimpleNamespace(monotonic=lambda: clock[0])

    class FakeTimer:
        def __init__(self, due, callback):
            self.due = due
            self.callback = callback
            self.done = False

        def cancel(self):
            self.done = True

    class FakeScheduler:
        def __init__(self):
            self.timers = []

        def timeout_add(self, delay, callback):
            handle = FakeTimer(clock[0] + max(0.0, float(delay)), callback)
            self.timers.append(handle)
            return handle

        def pending(self):
            return [t for t in self.timers if not t.done]

        def advance_to(self, target):
            target = float(target)
            for _ in range(100000):
                live = self.pending()
                if not live:
                    break
                timer = min(live, key=lambda t: t.due)
                if timer.due > target + 1e-9:
                    break
                timer.done = True
                if timer.due > clock[0]:
                    clock[0] = timer.due
                timer.callback()
            if target > clock[0]:
                clock[0] = target

    pointer = [100.0, 1060.0]
    scheduler = FakeScheduler()
    item = _DockItem("app", "term")
    slot = {"item": item, "cx": 100.0, "w": 42.0}
    dock = DockWidget.__new__(DockWidget)
    for name, value, _desc in DockWidget.defaults:
        setattr(dock, name, value)
    dock.auto_hide = False
    dock.volume_enabled = False
    dock.show_controls = False
    dock.show_labels = False
    dock.preview_enabled = True
    dock.preview_delay = 0.5
    dock.configured = True
    dock.finalized = False
    dock.length_type = bar.STATIC
    dock._length = 400
    dock.offsetx = 0
    dock.offsety = 0
    dock.qtile = SimpleNamespace(
        core=SimpleNamespace(get_mouse_position=lambda: tuple(pointer)),
        current_screen=None,
    )
    dock.bar = SimpleNamespace(
        x=0, y=1042, width=400, height=38, horizontal=True,
        screen=None, draw=lambda: None,
    )
    dock._specs = []
    dock._items = [item]
    dock._items_dirty = False
    dock._collected_group = None
    dock._slots = [slot]
    dock._scales = {}
    dock._anims = {}
    dock._targets = {}
    dock._pulses = {}
    dock._hovering = False
    dock._pointer_local = (0.0, 0.0)
    dock._hovered_key = None
    dock._animating = False
    dock._auto_hidden = False
    dock._hide_deadline = None
    dock._timer_handle = None
    dock._timer_ready = False
    dock._preview = None
    dock._preview_key = None
    dock._preview_deadline = None
    dock._surface_cache = {}
    dock._icon_path_cache = {}
    dock._ensure_items = lambda: [item]
    dock._compute_slots = lambda: [slot]
    dock._redraw = lambda: None
    dock._schedule_bar_draw = lambda: None
    dock.timeout_add = scheduler.timeout_add
    shown = []
    hidden = []

    def fake_show(key):
        shown.append((clock[0], key))
        dock._preview = object()
        return True

    def fake_hide():
        hidden.append(clock[0])
        dock._preview = None

    dock._show_preview = fake_show
    dock._hide_preview = fake_hide
    DockWidget.timer_setup(dock)
    assert dock._timer_ready is True

    try:
        # Hover start arms the deadline and the timer loop.
        DockWidget.mouse_enter(dock, 100.0, 18.0)
        assert dock._hovering is True
        assert dock._hovered_key == "term"
        assert dock._preview_deadline == 100.5
        assert shown == [] and dock._preview_key is None
        assert len(scheduler.pending()) == 1
        scheduler.advance_to(100.05)
        assert dock._scales["term"] > 1.0
        assert shown == []
        scheduler.advance_to(100.49)
        assert shown == [] and dock._preview_deadline == 100.5

        # Deadline expiry shows once and keeps polling without re-showing.
        scheduler.advance_to(100.62)
        assert len(shown) == 1, shown
        assert shown[0][1] == "term" and shown[0][0] >= 100.5, shown
        assert dock._preview_key == "term" and dock._preview is not None
        assert abs(dock._scales["term"] - 1.45) < 1e-6
        scheduler.advance_to(100.75)
        assert len(shown) == 1, shown

        # Leaving hides the preview and stops the timer once idle.
        pointer[:] = [100.0, 500.0]
        DockWidget.mouse_leave(dock, 0.0, 0.0)
        assert hidden and dock._preview is None
        assert dock._hovering is False and dock._hovered_key is None
        assert dock._preview_key is None and dock._preview_deadline is None
        scheduler.advance_to(101.2)
        assert len(shown) == 1, shown
        assert abs(dock._scales["term"] - 1.0) < 1e-6
        assert scheduler.pending() == []

        # Leaving before the deadline cancels the pending preview.
        pointer[:] = [100.0, 1060.0]
        scheduler.advance_to(102.0)
        DockWidget.mouse_enter(dock, 100.0, 18.0)
        assert dock._preview_deadline == 102.5
        scheduler.advance_to(102.1)
        assert len(shown) == 1, shown
        pointer[:] = [100.0, 500.0]
        DockWidget.mouse_leave(dock, 0.0, 0.0)
        scheduler.advance_to(103.0)
        assert len(shown) == 1, shown
        assert dock._preview_deadline is None

        # A failed preview show is retried after a fresh delay.
        attempts = []
        outcomes = [False, True]

        def flaky_show(key):
            attempts.append((clock[0], key))
            ok = outcomes.pop(0) if outcomes else True
            if ok:
                dock._preview = object()
            return ok

        dock._show_preview = flaky_show
        pointer[:] = [100.0, 1060.0]
        scheduler.advance_to(104.0)
        DockWidget.mouse_enter(dock, 100.0, 18.0)
        assert dock._preview_deadline == 104.5
        scheduler.advance_to(104.6)
        assert len(attempts) == 1, attempts
        assert dock._preview_key is None and dock._preview is None
        retry_deadline = dock._preview_deadline
        assert retry_deadline is not None and retry_deadline > 104.6
        scheduler.advance_to(retry_deadline + 0.05)
        assert len(attempts) == 2, attempts
        assert attempts[1][0] >= retry_deadline
        assert dock._preview_key == "term" and dock._preview is not None
        pointer[:] = [100.0, 500.0]
        DockWidget.mouse_leave(dock, 0.0, 0.0)

        # Reconfiguring an already-configured widget must restore timer readiness.
        class FakeHandle:
            def cancel(self):
                pass

        class FakeDrawer:
            def clear(self, *args, **kwargs):
                pass

            def finalize(self):
                pass

        class FakeQtile:
            def __init__(self):
                self.soon = []
                self.groups = []
                self.screens = []
                self.current_screen = None
                self.current_window = None
                self.windows_map = {}
                self.core = SimpleNamespace(
                    name="x11", get_mouse_position=lambda: tuple(pointer)
                )

            def call_soon(self, fn, *args):
                handle = FakeHandle()
                if args and hasattr(args[0], "close"):
                    args[0].close()
                else:
                    self.soon.append((fn, args))
                return handle

        class FakeBar:
            horizontal = True
            x = 0
            y = 1042
            width = 400
            height = 38

            def __init__(self):
                self.window = SimpleNamespace(create_drawer=lambda w, h: FakeDrawer())
                self.screen = SimpleNamespace(x=0, y=0, width=1920, height=1080)
                self.draw = lambda: None

        class FakeSubscribe:
            def __getattr__(self, name):
                def subscribe(_fn):
                    return None

                return subscribe

        hook = SimpleNamespace(subscribe=FakeSubscribe())
        qtile = FakeQtile()
        fake_bar = FakeBar()
        clock[0] = 200.0
        pointer[:] = [100.0, 1060.0]
        scheduler2 = FakeScheduler()
        dock2 = DockWidget(
            pinned=[],
            name="dock_timer_test",
            auto_hide=False,
            volume_enabled=False,
            preview_delay=0.5,
        )
        dock2.timeout_add = scheduler2.timeout_add
        dock2._ensure_items = lambda: []
        dock2._configure(qtile, fake_bar)
        assert dock2.configured is False
        for fn, args in qtile.soon:
            fn(*args)
        qtile.soon.clear()
        dock2.configured = True
        assert dock2._timer_ready is True
        dock2._configure(qtile, fake_bar)
        assert dock2._timer_ready is True, dock2._timer_ready
        assert qtile.soon == []

        dock2_item = _DockItem("app", "term2")
        dock2_slot = {"item": dock2_item, "cx": 100.0, "w": 42.0}
        dock2._ensure_items = lambda: [dock2_item]
        dock2._compute_slots = lambda: [dock2_slot]
        dock2._redraw = lambda: None
        dock2._schedule_bar_draw = lambda: None
        dock2.length_type = bar.STATIC
        dock2._length = 400
        dock2.offsetx = 0
        dock2.offsety = 0
        dock2_shown = []

        def fake_show2(key):
            dock2_shown.append((clock[0], key))
            dock2._preview = object()
            return True

        def fake_hide2():
            dock2._preview = None

        dock2._show_preview = fake_show2
        dock2._hide_preview = fake_hide2
        DockWidget.mouse_enter(dock2, 100.0, 18.0)
        assert dock2._preview_deadline == 200.5
        scheduler2.advance_to(200.7)
        assert len(dock2_shown) == 1, dock2_shown
        assert dock2_shown[0][1] == "term2", dock2_shown
        assert dock2._preview_key == "term2"
    finally:
        time = real_time
        hook = saved_hook
    return True


def _preview_strip_self_test():
    """T92: offline assertions for grouped preview strip, drag-reorder and clicks."""
    from types import SimpleNamespace

    class FakeWin:
        def __init__(self, wid):
            self.wid = wid
            self.minimized = False
            self.hidden = False

    class FakeImage:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeText:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakePopup:
        col_width = 196.0

        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            self.col_width = 196.0
            self.shown = []
            self.killed = False
            self.process_button_click = None
            self.process_pointer_motion = None
            self.process_button_release = None
            created.append(self)

        def show(self, **kwargs):
            self.shown.append(kwargs)

        def kill(self):
            self.killed = True

    created = []
    global PopupGridLayout, PopupImage, PopupText
    saved = (PopupGridLayout, PopupImage, PopupText)
    PopupGridLayout, PopupImage, PopupText = FakePopup, FakeImage, FakeText
    try:
        w1, w2, w3, w4 = FakeWin(1), FakeWin(2), FakeWin(3), FakeWin(4)
        key = ("app", "term")
        item = _DockItem("app", key, spec={"id": "term"}, windows=[w1, w2, w3])
        screen = SimpleNamespace(x=0, y=0)
        dock = DockWidget.__new__(DockWidget)
        dock.qtile = SimpleNamespace(current_screen=screen)
        dock.bar = SimpleNamespace(screen=screen)
        dock._slots = [{"item": item, "cx": 100.0, "w": 42.0}]
        dock.preview_width = 200
        dock.preview_height = 120
        dock.menu_background = "#000000"
        dock.pill_border = "#111111"
        dock.foreground_dim = "#222222"
        dock.foreground = "#ffffff"
        dock.font = None
        dock._preview = None
        dock._preview_key = None
        dock._preview_deadline = None
        dock._preview_strip = None
        dock._preview_drag = None
        dock._preview_rect = None
        dock._group_orders = {}
        dock._items = [item]
        dock._preview_image_path = lambda win, it, w, h: f"/tmp/win-{win.wid}.png"
        dock._preview_position = lambda slot, w, h: (10, 20)
        focused, pulses, schedules = [], [], []
        dock._focus_window = lambda win: focused.append(win)
        dock._trigger_pulse = lambda k: pulses.append(k)
        dock._schedule_next = lambda delay: schedules.append(delay)

        assert _preview_strip_index(0, 3, 196.0, 4) == 0
        assert _preview_strip_index(200, 3, 196.0, 4) == 1
        assert _preview_strip_index(999, 3, 196.0, 4) == 2
        assert _preview_strip_index(0, 0, 196.0, 4) is None

        assert DockWidget._show_preview(dock, key) is True
        popup = dock._preview
        assert popup is created[-1]
        assert popup.kwargs["cols"] == 3 and popup.kwargs["rows"] == 1
        assert popup.kwargs["width"] == 600 and popup.kwargs["height"] == 120
        assert popup.kwargs["margin"] == 4
        controls = popup.kwargs["controls"]
        assert len(controls) == 3
        for index, control in enumerate(controls):
            assert control.kwargs["filename"] == f"/tmp/win-{index + 1}.png"
            assert control.kwargs["row"] == 0 and control.kwargs["col"] == index
            assert control.kwargs["can_focus"] is False
        assert dock._preview_strip["windows"] == [w1, w2, w3]
        assert dock._preview_strip["cell_width"] == 196.0
        assert dock._preview_strip["count"] == 3
        assert dock._preview_rect == (10.0, 20.0, 600.0, 120.0)
        assert popup.shown and popup.shown[0].get("relative_to") == 1

        # Pointer over the preview keeps hover alive across dock mouse_leave.
        dock._hovering = True
        dock._get_pointer_root = lambda: (20, 30)
        assert DockWidget._pointer_in_preview(dock) is True
        DockWidget.mouse_leave(dock, 0.0, 0.0)
        assert dock._hovering is True and dock._preview is popup
        dock._get_pointer_root = lambda: (1, 1)
        assert DockWidget._pointer_in_preview(dock) is False

        # Clicking a thumbnail focuses its window and pulses the item.
        popup.process_button_click(50.0, 10.0, 1)
        popup.process_button_release(50.0, 10.0, 1)
        assert focused == [w1], focused
        assert pulses == [key], pulses
        assert dock._preview_drag is None

        # Dragging a thumbnail across the strip reorders the item's windows.
        popup.process_button_click(50.0, 10.0, 1)
        assert dock._preview_drag["source"] == 0
        popup.process_pointer_motion(250.0, 10.0)
        popup.process_button_release(250.0, 10.0, 1)
        assert item.windows == [w2, w1, w3], item.windows
        assert dock._group_orders[key] == [2, 1, 3]
        assert dock._preview_strip is None and dock._preview_drag is None
        assert dock._preview_rect is None
        assert popup.killed is True
        assert dock._preview_key is None and dock._preview_deadline == 0.0
        assert schedules and schedules[-1] == 0.001

        # A short motion is a click, not a drag: release still focuses.
        focused.clear()
        assert DockWidget._show_preview(dock, key) is True
        popup2 = dock._preview
        popup2.process_button_click(50.0, 10.0, 1)
        popup2.process_pointer_motion(52.0, 10.0)
        assert dock._preview_drag["active"] is False
        popup2.process_button_release(52.0, 10.0, 1)
        assert focused == [w2], focused
        assert item.windows == [w2, w1, w3]

        # Order persists when windows are refreshed/recollected.
        assert DockWidget._ordered_windows(dock, key, [w3, w1, w2, w4]) == [
            w2,
            w1,
            w3,
            w4,
        ]
        reordered = DockWidget._reorder_group_window(dock, key, 0, 2)
        assert reordered == [w1, w3, w2], reordered
        assert item.windows == [w1, w3, w2]
        assert dock._group_orders[key] == [1, 3, 2]
        assert DockWidget._ordered_windows(dock, key, [w2, w1, w3]) == [
            w1,
            w3,
            w2,
        ]

        # Single-window items use one column and do not bind drag wrappers.
        item.windows = [w4]
        assert DockWidget._show_preview(dock, key) is True
        single = dock._preview
        assert single.kwargs["cols"] == 1 and single.kwargs["width"] == 200
        assert single.process_button_click is None
        assert dock._preview_strip["count"] == 1
    finally:
        PopupGridLayout, PopupImage, PopupText = saved
    return True


def _preview_cache_self_test():
    """T120: memory hit opens no X; bounded miss captures; prewarm fills RAM."""
    import sys
    import types
    from types import SimpleNamespace

    dock = DockWidget.__new__(DockWidget)
    win = SimpleNamespace(wid=77)
    with tempfile.TemporaryDirectory() as td:
        dock._preview_tmpdir = td
        calls = {"gets": [], "opens": 0, "closes": 0, "resolve": [], "put": []}
        state = {"hit": True}

        def fake_get(wid, max_age=None):
            calls["gets"].append((wid, max_age))
            return b"png" if state["hit"] else None

        def fake_materialize(data, out_path):
            calls["put"].append((data, out_path))
            with open(out_path, "wb") as fh:
                fh.write(data)
            return True

        def fake_open():
            calls["opens"] += 1
            return "dpy"

        def fake_close(dpy):
            calls["closes"] += 1
            assert dpy == "dpy"

        def fake_resolve(dpy, w, width, height, out_path, deadline=None):
            calls["resolve"].append((dpy, w, width, height, out_path, deadline))
            with open(out_path, "wb") as fh:
                fh.write(b"captured")
            return out_path

        fake = types.SimpleNamespace(
            _THUMB_CACHE_FRESH_SECONDS=2.0,
            _wid_of=lambda w: w.wid,
            _thumb_cache_get=fake_get,
            _thumb_cache_materialize=fake_materialize,
            _resolve_thumbnail=fake_resolve,
            _xopen=fake_open,
            _xclose=fake_close,
        )
        saved = sys.modules.get("switcher")
        sys.modules["switcher"] = fake
        try:
            expected = os.path.join(td, "preview_77.png")
            path = DockWidget._preview_image_path(dock, win, object(), 200, 120)
            assert path == expected, path
            assert calls["gets"] == [(77, 2.0)], calls
            assert calls["opens"] == 0 and calls["resolve"] == [], calls
            assert calls["put"] == [(b"png", expected)], calls

            state["hit"] = False
            path2 = DockWidget._preview_image_path(dock, win, object(), 200, 120)
            assert path2 == expected, path2
            assert calls["opens"] == 1 and calls["closes"] == 1, calls
            assert len(calls["resolve"]) == 1, calls
            dpy, w, width, height, out_path, deadline = calls["resolve"][0]
            assert dpy == "dpy" and w is win and (width, height) == (200, 120)
            assert out_path == expected, out_path
            assert deadline is not None

            # Prewarm captures one window per tick during the hover delay and
            # skips windows already in the in-RAM cache.
            prewarmed = []
            fake._thumb_cache_get = lambda wid, max_age=None: (
                b"png" if wid in prewarmed else None
            )

            def prewarm_resolve(dpy, w, width, height, out_path, deadline=None):
                prewarmed.append(w.wid)
                return out_path

            fake._resolve_thumbnail = prewarm_resolve
            dock.preview_width = 200
            dock.preview_height = 120
            dock.qtile = SimpleNamespace()
            dock._slots = [
                {"item": SimpleNamespace(key="app", windows=[win]), "cx": 0.0}
            ]
            dock._ordered_windows = lambda key, windows: list(windows)
            dock._prewarm = None
            DockWidget._prewarm_preview(dock, 1.0, "app")
            assert prewarmed == [77], prewarmed
            dock._prewarm = None
            DockWidget._prewarm_preview(dock, 1.1, "app")
            assert prewarmed == [77], prewarmed
        finally:
            if saved is None:
                sys.modules.pop("switcher", None)
            else:
                sys.modules["switcher"] = saved
    return True


def _focus_warp_self_test():
    """T80: dock window focus must never warp the pointer."""
    from types import SimpleNamespace
    calls = []

    class Group:
        screen = None

        def focus(self, win, warp=True):
            calls.append(("focus", warp))

    group = Group()
    win = SimpleNamespace(group=group, minimized=False, hidden=False, floating=False)
    screen = SimpleNamespace(group=group)
    qtile = SimpleNamespace(current_screen=screen)
    dock = DockWidget.__new__(DockWidget)
    dock.qtile = qtile
    DockWidget._focus_window(dock, win)
    assert ("focus", False) in calls, calls
    assert all(w is not True for _, w in calls), calls
    return True


def _icon_rendering_self_test():
    """Offline assertions for icon aliases, .desktop fallback and aspect fit."""
    cands = _icon_candidates("pcmanfm-qt")
    assert cands and cands[0] == "pcmanfm-qt", cands
    assert "pcmanfm" in cands, cands
    assert "pcmanfm-qt-symbolic" in cands, cands
    ff = _icon_candidates("Firefox")
    assert ff and ff[0] == "Firefox", ff
    assert "firefox" in ff and "web-browser" in ff, ff
    assert "firefox-symbolic" in ff, ff
    assert _icon_candidates("") == []
    assert _icon_candidates("thing.desktop")[0] == "thing", _icon_candidates("thing.desktop")

    rect = _fit_icon_rect(64, 64, 30)
    assert rect == (0.0, 0.0, 30.0, 30.0), rect
    x, y, w, h = _fit_icon_rect(128, 64, 30)
    assert abs(w - 30.0) < 1e-9 and abs(h - 15.0) < 1e-9, (w, h)
    assert abs(x) < 1e-9 and abs(y - 7.5) < 1e-9, (x, y)
    x, y, w, h = _fit_icon_rect(64, 128, 30)
    assert abs(w - 15.0) < 1e-9 and abs(h - 30.0) < 1e-9, (w, h)
    assert abs(x - 7.5) < 1e-9 and abs(y) < 1e-9, (x, y)
    assert _fit_icon_rect(0, 10, 30) == (0.0, 0.0, 0.0, 0.0)
    assert _fit_icon_rect(10, 10, 0) == (0.0, 0.0, 0.0, 0.0)
    assert _fit_icon_px(128, 64, 30) == (30, 15), _fit_icon_px(128, 64, 30)
    assert _fit_icon_px(64, 128, 30) == (15, 30), _fit_icon_px(64, 128, 30)

    old_home = os.environ.get("XDG_DATA_HOME")
    old_dirs = os.environ.get("XDG_DATA_DIRS")
    try:
        with tempfile.TemporaryDirectory() as td:
            apps = os.path.join(td, "applications")
            os.makedirs(apps)
            with open(
                os.path.join(apps, "t153-probe.desktop"), "w", encoding="utf-8"
            ) as fh:
                fh.write("[Desktop Entry]\nIcon=t153-desktop-icon\n")
            os.environ["XDG_DATA_HOME"] = td
            os.environ["XDG_DATA_DIRS"] = ""
            _desktop_entry_icon.cache_clear()
            assert _desktop_entry_icon("t153-probe") == "t153-desktop-icon"
            assert _desktop_entry_icon("t153-missing") is None
            probe = _icon_candidates("t153-probe")
            assert "t153-desktop-icon" in probe, probe
            assert probe.index("t153-desktop-icon") < probe.index(
                "t153-probe-symbolic"
            ), probe
    finally:
        if old_home is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = old_home
        if old_dirs is None:
            os.environ.pop("XDG_DATA_DIRS", None)
        else:
            os.environ["XDG_DATA_DIRS"] = old_dirs
        _desktop_entry_icon.cache_clear()

    if cairocffi is not None:
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "wide.png")
            surface = cairocffi.ImageSurface(cairocffi.FORMAT_ARGB32, 8, 4)
            surface.write_to_png(path)
            dock = DockWidget.__new__(DockWidget)
            dock._surface_cache = {}
            loaded = DockWidget._load_icon(dock, path, 16)
            assert loaded is not None, "aspect-preserving icon decode failed"
            got = (loaded.get_width(), loaded.get_height())
            assert got == (16, 8), got
    return True


if __name__ == "__main__":
    _preview_strip_self_test()
    _focus_warp_self_test()
    _preview_cache_self_test()
    _preview_gating_self_test()
    _preview_geometry_self_test()
    _menu_geometry_self_test()
    _hover_pulse_self_test()
    _hover_falloff_self_test()
    _group_filter_self_test()
    _click_semantics_self_test()
    _fullscreen_volume_self_test()
    _hover_timer_self_test()
    _icon_rendering_self_test()
    print("dock self-test: OK")

"""Qtile 0.37.1 X11 config: GlazeWM-style Alt keymap, alternating Bsp layout,
thunar file manager handling, MRU Alt+Tab, Win+D and standalone startup.
"""

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

from libqtile import bar, hook, layout
from libqtile.config import Click, Drag, Group, Key, KeyChord, Match, Screen
from libqtile.lazy import lazy
from libqtile.layout.floating import Floating
from libqtile.log_utils import logger

try:
    from qtile_extras.popup.menu import PopupMenu, PopupMenuItem
except Exception:
    PopupMenu = None
    PopupMenuItem = None

try:
    from qtile_extras.popup.toolkit import (
        PopupGridLayout,
        PopupSlider,
        PopupText,
    )
except Exception:
    PopupGridLayout = None
    PopupSlider = None
    PopupText = None

_CONFIG_DIR = (
    os.path.dirname(os.path.abspath(__file__))
    if "__file__" in globals()
    else os.path.expanduser("~/.config/qtile")
)
if _CONFIG_DIR and _CONFIG_DIR not in sys.path:
    sys.path.insert(0, _CONFIG_DIR)

try:
    import dock as ui_dock_widget
    from dock import DockWidget
except Exception:
    ui_dock_widget = None
    DockWidget = None

try:
    import switcher
except Exception:
    switcher = None

try:
    import osd
except Exception:
    osd = None

try:
    import mouse_spotlight
except Exception:
    mouse_spotlight = None

try:
    import screen_ruler
except Exception:
    screen_ruler = None

import ui.bar as ui_bar
import ui.battery as ui_battery
import ui.desktop as ui_desktop
import ui.drag as ui_drag
import ui.flyout as ui_flyout
import ui.dock_draw as ui_dock_draw
import ui.network as ui_network
import ui.previews as ui_previews
import ui.tray as ui_tray
import ui.tween as ui_tween
import ui.volume as ui_volume
from ui.bar import (
    FloatingPillBar,
    SHOW_DESKTOP_STRIP_WIDTH,
    CompactGroupBox,
    TaskList,
    VolumeDockWidget,
    _rounded_rect_shape_rows,
    _show_desktop_strip,
    screens,
)
from ui.flyout import Flyout
from ui.desktop import (
    _desktop_screen,
    _desktop_stack_plan,
    _is_desktop,
    _lower_desktops,
    _schedule_restack,
    _setup_desktop_window,
    _show_desktop_ignored,
    _show_desktop_key,
    _show_desktop_popup,
    _show_desktop_record,
    _show_desktop_title,
)
from ui.drag import (
    _drag_pointer_screen,
    _drag_set_position_floating,
    _drag_set_size_floating,
    _drag_start_size,
)
from ui.geometry import menu_position
from ui.volume import (
    CHECK_ICON,
    MUTE_ICON,
    VOLUME_POLL_INTERVAL,
    VOLUME_ROW_HEIGHT,
    any_volume_slider_dragging,
    apply_sink_volume,
    apply_source_volume,
    apply_stream_volume,
    clamp_percent,
    parse_pactl_default,
    parse_pactl_mute,
    parse_pactl_volume,
    parse_short_devices,
    parse_sink_inputs,
    query_volume_flyout_state,
    set_default_device,
    toggle_volume_icon,
    update_volume_flyout,
    volume_flyout_signature,
    volume_popup_label,
    volume_popup_rows,
    volume_stream_rows,
)

from ui.battery import (
    BATTERY_PROGRESS_CELLS,
    BatteryFlyout,
    SysBattery,
    _battery_glyph,
    _battery_popup_lines,
    _battery_present,
    _battery_progress_bar,
    _battery_progress_cells,
    _battery_status_line,
    _battery_summary,
    _format_battery_duration,
    _parse_platform_profile,
    _parse_powerprofiles_list,
    _power_mode_state,
    _set_power_mode,
)
from ui.network import (
    SysNetwork,
    _device_connected,
    _network_address_line,
    _network_flyout_signature,
    _network_popup_lines,
    _network_primary_device,
    _nmcli_split,
    _open_connection_editor,
    _parse_nmcli_addresses,
    _parse_nmcli_device_status,
    _parse_nmcli_wifi_list,
    _query_network_flyout_state,
    _set_device_connected,
    _set_wifi_radio,
    _wifi_action_label,
)


# Palette (VISUAL_SPEC 3.1); bar alpha is applied through bar opacity.
ACCENT_DEFAULT = "#d2b48c"
BAR_OPACITY = 0.93
TRANSPARENT = "#00000000"
FONT = "JetBrainsMono Nerd Font"
WARM_PALETTE = {
    "BG": "#1a1714",
    "FG": "#f2eee8",
    "FG_DIM": "#b3aba0",
    "FG_MUTED": "#8a8276",
    "ACCENT": ACCENT_DEFAULT,
    "SEL": "#3a3028",
    "HOVER": "#2f2822",
    "HAIR": "#3b332b",
    "BORDER": "#4a4035",
    "CURSOR": ACCENT_DEFAULT,
    "COLOR0": "#1c1916",
    "COLOR1": "#d25a4e",
    "COLOR2": "#9fbf7a",
    "COLOR3": "#d8bd94",
    "COLOR4": "#7fa6c9",
    "COLOR5": "#b987b5",
    "COLOR6": "#8fb8b0",
    "COLOR7": "#d8d6d2",
    "COLOR8": "#5f574f",
    "COLOR9": "#e07a6e",
    "COLOR10": "#b6d69b",
    "COLOR11": "#e8cba6",
    "COLOR12": "#9bbddb",
    "COLOR13": "#d0a8cd",
    "COLOR14": "#abd1c8",
    "COLOR15": "#f2eee8",
}
_WALLPAPER_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_WALLPAPER_LINE_RE = re.compile(
    r"""(?m)^[ \t]*WALLPAPER_(?P<role>[A-Z0-9_]+)[ \t]*=[ \t]*(?:"(?P<dq>[^"\n]*)"|'(?P<sq>[^'\n]*)')[ \t]*(?:#.*)?$"""
)
_ACCENT_LINE_RE = re.compile(
    r"""(?m)^[ \t]*ACCENT_WALLPAPER[ \t]*=[ \t]*(?:"([^"\n]*)"|'([^'\n]*)')[ \t]*(?:#.*)?$"""
)


def _read_wallpaper_palette(path=None):
    """Parse generated qtile_colors.py tokens without executing generated text."""
    palette = dict(WARM_PALETTE)
    colors_path = (
        os.path.expanduser("~/.cache/wallpaper-theme/qtile_colors.py")
        if path is None
        else os.path.expanduser(str(path))
    )
    try:
        with open(colors_path, encoding="utf-8") as fh:
            source = fh.read()
    except OSError:
        return palette, False
    found = False
    accent_found = False
    for match in _WALLPAPER_LINE_RE.finditer(source):
        role = match.group("role")
        if role not in palette:
            continue
        value = (
            match.group("dq")
            if match.group("dq") is not None
            else match.group("sq")
        )
        if not _WALLPAPER_RE.fullmatch(value or ""):
            continue
        palette[role] = value
        found = True
        if role == "ACCENT":
            accent_found = True
    if not accent_found:
        match = _ACCENT_LINE_RE.search(source)
        if match is not None:
            value = match.group(1) if match.group(1) is not None else match.group(2)
            if _WALLPAPER_RE.fullmatch(value or ""):
                palette["ACCENT"] = value
    return palette, found


def _load_wallpaper_palette(path=None):
    """Wallpaper-derived palette; missing/invalid entries fall back warm."""
    return _read_wallpaper_palette(path)[0]


def _load_wallpaper_accent(path=None):
    """ACCENT_WALLPAPER from generated theme colors, else the warm default."""
    return _load_wallpaper_palette(path)["ACCENT"]


WALLPAPER_PALETTE, WALLPAPER_THEME_LOADED = _read_wallpaper_palette()
BAR_BG = WALLPAPER_PALETTE["BG"]
PILL_BG = BAR_BG + "ee"
FG = WALLPAPER_PALETTE["FG"]
FG_DIM = WALLPAPER_PALETTE["FG_DIM"]
FG_MUTED = WALLPAPER_PALETTE["FG_MUTED"]
ACCENT = WALLPAPER_PALETTE["ACCENT"]
SEL = WALLPAPER_PALETTE["SEL"]
HOVER = WALLPAPER_PALETTE["HOVER"]
HAIR = WALLPAPER_PALETTE["HAIR"]
BORDER = WALLPAPER_PALETTE["BORDER"]
CURSOR = WALLPAPER_PALETTE["CURSOR"]
ANSI_COLORS = tuple(WALLPAPER_PALETTE[f"COLOR{i}"] for i in range(16))
# Semantic urgent red (matches rofi urgent); ANSI COLOR1 stays palette-only.
DANGER = "#d25a4e"
ACCENT_WALLPAPER = ACCENT
for _role, _value in WALLPAPER_PALETTE.items():
    globals()["WALLPAPER_" + _role] = _value
del _role, _value

_POPUP_ITEM_STYLE = dict(
    font=FONT,
    fontsize=11,
    foreground=FG,
    foreground_highlighted=BAR_BG,
    highlight=ACCENT,
    highlight_method="block",
)

# Motion: global multiplier for every widget tween duration; 0 jumps to the
# end state (ANIMATION.md §1 "Scalable and skippable").
ANIMATION_SCALE = 1.0
ui_tween.ANIMATION_SCALE = ANIMATION_SCALE

# Flyout popup styling; the shared row builder lives in ui/flyout.py.
Flyout.STYLE = {
    "font": FONT,
    "foreground": FG,
    "background": BAR_BG,
    "border": HAIR,
    "accent": ACCENT,
    "marker": FG,
    "above": SEL,
}

_PALETTE_DEFAULTS = dict(
    FONT=FONT, FG=FG, FG_DIM=FG_DIM, FG_MUTED=FG_MUTED,
    ACCENT=ACCENT, BAR_BG=BAR_BG, PILL_BG=PILL_BG, SEL=SEL,
    HOVER=HOVER, HAIR=HAIR, BORDER=BORDER, DANGER=DANGER,
    CURSOR=CURSOR, TRANSPARENT=TRANSPARENT, ANSI_COLORS=ANSI_COLORS,
)

for _module in (
    switcher, osd, mouse_spotlight, screen_ruler,
    ui_previews, ui_dock_draw, ui_dock_widget,
):
    if _module is not None:
        _module.configure(palette=WALLPAPER_PALETTE, loaded=WALLPAPER_THEME_LOADED)

# Extracted ui modules carry rice-palette defaults; config is the source of truth.
for _palette in (ui_tray.PALETTE, ui_battery.PALETTE, ui_network.PALETTE):
    _palette.update(_PALETTE_DEFAULTS, BG=BAR_BG)
ui_volume.PALETTE.update(
    _PALETTE_DEFAULTS, BG=BAR_BG,
    fg=FG, fg_dim=FG_DIM, fg_muted=FG_MUTED, accent=ACCENT,
)

mod = "mod1"  # Alt
_q = None
_desktops = []
_mru = []
_last_real = None
_show_desktop = {}
_power_menu = None
_task_menu_popup = None


def _get_desktops():
    return _desktops


def _get_show_desktop():
    return _show_desktop


def _set_show_desktop(record):
    global _show_desktop
    _show_desktop = record

# Two persistent groups per logical workspace: "1"/"1b", ... "parsec"/"parsecb".
# Each screen shows its pair member; switching a workspace binds both screens.
WORKSPACE_BASES = tuple(str(i) for i in range(1, 10)) + ("parsec",)
PAIR_SUFFIXES = ("", "b")


def _workspace_base_name(name):
    name = str(name)
    if name.endswith("b") and name[:-1] in WORKSPACE_BASES:
        return name[:-1]
    return name


def _pair_group_name(base, screen_index=0):
    base = _workspace_base_name(base)
    if base not in WORKSPACE_BASES:
        return base
    try:
        slot = 0 if int(screen_index) == 0 else 1
    except Exception:
        slot = 0
    return base + PAIR_SUFFIXES[slot]


def _group_by_name(qtile, name):
    try:
        groups_map = getattr(qtile, "groups_map", None)
        if groups_map is not None:
            return groups_map.get(name)
    except Exception:
        pass
    for group in getattr(qtile, "groups", None) or ():
        if getattr(group, "name", None) == name:
            return group
    return None


def _screen_index(qtile, screen):
    screens = list(getattr(qtile, "screens", None) or ())
    try:
        return screens.index(screen)
    except ValueError:
        return int(getattr(screen, "index", 0) or 0)


def _current_qtile(obj=None):
    """Resolve the live Qtile instance across reloads (module global resets)."""
    global _q
    candidates = []
    if obj is not None:
        candidates.append(getattr(obj, "qtile", None))
    candidates.append(_q)
    try:
        import libqtile
        candidates.append(getattr(libqtile, "qtile", None))
    except Exception:
        pass
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            if (getattr(candidate, "screens", None) is not None
                    and getattr(candidate, "groups_map", None) is not None):
                _q = candidate
                return candidate
        except Exception:
            continue
    return _q


def _focus_screen_by_obj(qtile, screen, warp=False):
    if qtile is None or screen is None:
        return False
    screens = list(getattr(qtile, "screens", None) or ())
    if screen not in screens:
        return False
    if getattr(qtile, "current_screen", None) is screen:
        return True
    index = screens.index(screen)
    focus_screen = getattr(qtile, "focus_screen", None)
    if callable(focus_screen):
        try:
            try:
                focus_screen(index, warp=warp)
            except TypeError:
                focus_screen(index, warp)
        except Exception:
            logger.exception("focusing screen %s failed", index)
            try:
                qtile.current_screen = screen
            except Exception:
                return False
        return getattr(qtile, "current_screen", None) is screen
    try:
        qtile.current_screen = screen
        return True
    except Exception:
        return False


def _normalize_workspace_pairs(qtile):
    """Repair pair membership after startup/reload/display reconfigure.

    Screens switch independently now, so no common workspace is forced: each
    screen keeps its own base and is only moved onto the pair member matching
    its index (screen 0 -> "3", screen 1 -> "3b") when it was stranded on a
    foreign member, so Alt+Shift moves never share a group.
    """
    if qtile is None:
        return
    screens = list(getattr(qtile, "screens", None) or ())
    if not screens:
        return
    for index, screen in enumerate(screens):
        group = getattr(screen, "group", None)
        base = _workspace_base_name(getattr(group, "name", ""))
        if base not in WORKSPACE_BASES:
            continue
        expected_name = _pair_group_name(base, index)
        if getattr(group, "name", None) == expected_name:
            continue
        expected = _group_by_name(qtile, expected_name)
        if expected is None:
            continue
        owner = getattr(expected, "screen", None)
        if owner is not None and owner is not screen:
            # With two monitors the owner is necessarily foreign too (it holds
            # this screen's member), so Screen.set_group's swap repairs both.
            # More monitors share the "b" suffix by design: never swap there.
            if len(screens) != 2:
                continue
        try:
            try:
                screen.set_group(expected, save_prev=False, warp=False)
            except TypeError:
                screen.set_group(expected)
        except Exception:
            logger.exception("normalizing workspace pair %s failed", base)
    target = None
    try:
        target = _cursor_screen(qtile)
    except Exception:
        target = None
    if target not in screens:
        target = None
    if target is None:
        win = getattr(qtile, "current_window", None)
        target = getattr(getattr(win, "group", None), "screen", None)
    if target not in screens:
        for screen in screens:
            group = getattr(screen, "group", None)
            windows = getattr(group, "windows", None) or ()
            if any(not _is_desktop(w) for w in windows):
                target = screen
                break
    if target not in screens:
        target = getattr(qtile, "current_screen", None)
    if target not in screens:
        target = screens[0]
    _focus_screen_by_obj(qtile, target)


def _spawn_target_screen(qtile):
    screens = list(getattr(qtile, "screens", None) or ())
    if not screens:
        return None
    target = None
    try:
        target = _cursor_screen(qtile)
    except Exception:
        target = None
    if target in screens and getattr(target, "group", None) is not None:
        return target
    win = getattr(qtile, "current_window", None)
    target = getattr(getattr(win, "group", None), "screen", None)
    if target in screens and getattr(target, "group", None) is not None:
        return target
    current = getattr(qtile, "current_screen", None)
    if current in screens and getattr(current, "group", None) is not None:
        return current
    for screen in screens:
        if getattr(screen, "group", None) is not None:
            return screen
    return None


def _screen_center(screen):
    try:
        x = float(getattr(screen, "x", 0) or 0)
        y = float(getattr(screen, "y", 0) or 0)
        width = float(getattr(screen, "width", 1) or 1)
        height = float(getattr(screen, "height", 1) or 1)
        return (x + width / 2.0, y + height / 2.0)
    except Exception:
        return (0.0, 0.0)


def _neighbor_screen(qtile, screen, direction):
    screens = list(getattr(qtile, "screens", None) or ())
    if len(screens) < 2 or screen not in screens:
        return None
    sx, sy = _screen_center(screen)
    candidates = []
    for other in screens:
        if other is screen:
            continue
        ox, oy = _screen_center(other)
        if direction == "left" and ox < sx - 0.5:
            candidates.append((ox, other))
        elif direction == "right" and ox > sx + 0.5:
            candidates.append((-ox, other))
        elif direction == "up" and oy < sy - 0.5:
            candidates.append((oy, other))
        elif direction == "down" and oy > sy + 0.5:
            candidates.append((-oy, other))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _focus_direction(qtile, direction):
    """Directional window focus that crosses monitor boundaries and warps."""
    if qtile is None:
        return
    screens = list(getattr(qtile, "screens", None) or ())
    if not screens:
        return
    win = getattr(qtile, "current_window", None)
    if _is_desktop(win):
        win = _last_real if _last_real is not None else None
    group = getattr(win, "group", None) if win is not None else None
    screen = getattr(group, "screen", None) if group is not None else None
    if screen not in screens or getattr(screen, "group", None) is not group:
        screen = getattr(qtile, "current_screen", None)
        if screen not in screens:
            screen = screens[0]
        group = getattr(screen, "group", None)
    finder_name = {
        "left": "find_left",
        "right": "find_right",
        "up": "find_up",
        "down": "find_down",
    }.get(str(direction))
    if group is not None and finder_name:
        layout_obj = getattr(group, "layout", None)
        finder = getattr(layout_obj, finder_name, None)
        if callable(finder):
            try:
                node = finder()
            except Exception:
                node = None
            target = getattr(node, "client", None) if node is not None else None
            if target is not None and not _is_desktop(target):
                _focus_screen_by_obj(qtile, screen, warp=True)
                try:
                    try:
                        group.focus(target, warp=True)
                    except TypeError:
                        group.focus(target, True)
                except Exception:
                    logger.exception("directional focus %s failed", direction)
                return
    neighbor = _neighbor_screen(qtile, screen, str(direction))
    if neighbor is None:
        return
    target_group = getattr(neighbor, "group", None)
    _focus_screen_by_obj(qtile, neighbor, warp=True)
    if target_group is None:
        return
    target_win = getattr(target_group, "current_window", None)
    if target_win is None or _is_desktop(target_win):
        target_win = None
        for candidate in getattr(target_group, "windows", None) or ():
            if _is_desktop(candidate) or getattr(candidate, "minimized", False):
                continue
            target_win = candidate
            break
    if target_win is not None:
        try:
            try:
                target_group.focus(target_win, warp=True)
            except TypeError:
                target_group.focus(target_win, True)
        except Exception:
            logger.exception("neighbor screen focus %s failed", direction)


@hook.subscribe.client_new
def _on_client_new_route(win):
    qtile = _current_qtile(win)
    if qtile is None:
        return
    target = _spawn_target_screen(qtile)
    if target is not None:
        _focus_screen_by_obj(qtile, target)


def _wm_type(win):
    try:
        wm_type = win.window.get_wm_type()
        if wm_type is not None:
            return wm_type
    except Exception:
        pass
    try:
        return win.get_wm_type()
    except Exception:
        return None


def _is_kept_above(win):
    try:
        return bool(getattr(win, "kept_above", False))
    except Exception:
        return False


def _real_window(qtile):
    win = qtile.current_window
    return win if win is not None and not _is_desktop(win) else None


@hook.subscribe.group_window_add
def _on_group_window_add(group, win):
    global _q
    try:
        _q = group.qtile
    except Exception:
        pass
    _schedule_restack(_q or _current_qtile(group))
    if not _is_desktop(win) or win in _desktops:
        return
    _setup_desktop_window(_q or _current_qtile(win), win)


@hook.subscribe.focus_change
def _on_focus_change():
    global _last_real
    qtile = _current_qtile()
    _schedule_restack(qtile)
    # The bar follows the focused window's fullscreen state (T76).
    _sync_bars(qtile)
    if qtile is None:
        return
    try:
        win = qtile.current_window
    except Exception:
        return
    if win is None or getattr(win, "group", None) is None:
        return
    if _is_desktop(win):
        target = _last_real
        try:
            if (target is not None and getattr(target, "group", None) is not None
                    and target.group is qtile.current_group
                    and target in target.group.windows and not target.minimized):
                # Internal desktop-focus restore, not a user focus change:
                # never yank the pointer away from the desktop the user chose.
                target.group.focus(target, warp=False)
                return
        except Exception:
            logger.exception("desktop focus restore failed")
        try:
            qtile.core.clear_focus()
        except Exception:
            logger.exception("desktop focus clear failed")
        return
    _last_real = win
    if win in _mru:
        _mru.remove(win)
    _mru.insert(0, win)


@hook.subscribe.setgroup
def _on_setgroup():
    _alt_tab_reset()
    qtile = _current_qtile()
    if qtile is not None:
        _sync_desktops(qtile)
        _schedule_restack(qtile)


def _pointer_screen(qtile):
    """Return the screen under the pointer, or None when it is unknown."""
    try:
        px, py = qtile.core.get_mouse_position()
    except Exception:
        return None
    for screen in getattr(qtile, "screens", ()) or ():
        if (
            screen.x <= px < screen.x + screen.width
            and screen.y <= py < screen.y + screen.height
        ):
            return screen
    return None


def _sync_bars(qtile):
    """Reconcile bar visibility after startup, reload or screen changes.

    A visible bar hides only on a pointer leave, so a bar the pointer never
    entered (the other monitor) would stay visible forever; hide it when its
    screen does not hold the pointer. Fullscreen state is re-applied here too
    because no float_change fires for windows that were already fullscreen.
    """
    if qtile is None:
        return
    target = _pointer_screen(qtile)
    for screen in getattr(qtile, "screens", ()) or ():
        hovered = target is screen
        for side in ("top", "bottom", "left", "right"):
            bar_obj = getattr(screen, side, None)
            sync = getattr(bar_obj, "_sync_fullscreen", None)
            if callable(sync):
                try:
                    sync()
                except Exception:
                    logger.exception("bar fullscreen sync failed")
            if hovered:
                continue
            schedule = getattr(bar_obj, "_schedule_hide", None)
            if callable(schedule):
                try:
                    schedule()
                except Exception:
                    logger.exception("bar hide scheduling failed")


def _on_config_ready():
    qtile = _current_qtile()
    if qtile is None:
        return
    _normalize_workspace_pairs(qtile)
    for win in list(getattr(qtile, "windows_map", {}).values()):
        if _is_desktop(win):
            _setup_desktop_window(qtile, win)
    _sync_desktops(qtile)
    _restack_taskbars(qtile)
    _sync_bars(qtile)


@hook.subscribe.startup
def _on_startup():
    _on_config_ready()
    _schedule_restack(_current_qtile())


@hook.subscribe.startup_complete
def _on_startup_complete():
    _on_config_ready()
    _schedule_restack(_current_qtile())


@hook.subscribe.screens_reconfigured
def _on_screens_reconfigured():
    qtile = _current_qtile()
    if qtile is None:
        return
    _normalize_workspace_pairs(qtile)
    try:
        qtile.call_later(0.2, _sync_desktops, qtile)
    except Exception:
        _sync_desktops(qtile)
    _sync_bars(qtile)
    _schedule_restack(qtile)


@hook.subscribe.client_managed
def _on_taskbar_client_managed(win):
    _schedule_restack(getattr(win, "qtile", None) or _current_qtile(win))


@hook.subscribe.current_screen_change
def _on_taskbar_current_screen_change():
    _schedule_restack(_current_qtile())


def _spawn(argv):
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        logger.exception("autostart failed: %s", argv)


_TRAY_APPS = ("nm-tray", "flameshot")
_STATUS_NOTIFIER_WATCHERS = (
    "org.kde.StatusNotifierWatcher",
    "org.freedesktop.StatusNotifierWatcher",
)
_TRAY_WATCHER_TIMEOUT = 5.0
_STATUS_NOTIFIER_PROBE_TIMEOUT = 1.0


def _status_notifier_watcher_name():
    """Return a live StatusNotifierWatcher bus name, or None."""
    from dbus_fast import Message, MessageType
    from dbus_fast.aio import MessageBus

    async def probe():
        bus = await MessageBus().connect()
        try:
            for name in _STATUS_NOTIFIER_WATCHERS:
                reply = await bus.call(Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="NameHasOwner",
                    signature="s",
                    body=[name],
                ))
                if (reply.message_type == MessageType.METHOD_RETURN
                        and reply.body and reply.body[0]):
                    return name
            return None
        finally:
            bus.disconnect()

    return asyncio.run(
        asyncio.wait_for(probe(), _STATUS_NOTIFIER_PROBE_TIMEOUT)
    )


def _wait_for_status_notifier_watcher(
    timeout, interval=0.1, probe=None, clock=time.monotonic, sleep=time.sleep
):
    """Poll until a StatusNotifierWatcher name is owned or timeout expires."""
    probe = probe or _status_notifier_watcher_name
    deadline = clock() + timeout
    error = None
    while True:
        try:
            name = probe()
            error = None
        except Exception as exc:
            name, error = None, exc
        if name:
            return name, None
        remaining = deadline - clock()
        if remaining <= 0:
            return None, error
        sleep(min(interval, remaining))


def _spawn_tray_apps_when_ready(
    apps=None, timeout=_TRAY_WATCHER_TIMEOUT, probe=None, spawn=None, warn=None
):
    """Daemon-thread worker: wait for the SNI watcher, then spawn tray apps."""
    apps = list(_TRAY_APPS if apps is None else apps)
    if not apps:
        return
    spawn = spawn or _spawn
    warn = warn or logger.warning
    watcher, error = _wait_for_status_notifier_watcher(timeout, probe=probe)
    if watcher:
        logger.info("StatusNotifier watcher %s is up; starting %s",
                    watcher, ", ".join(apps))
    elif error is not None:
        warn("StatusNotifier watcher probe failed (%s); starting %s anyway",
             error, ", ".join(apps))
    else:
        warn("StatusNotifier watcher did not appear within %.1fs; "
             "starting %s anyway", timeout, ", ".join(apps))
    for app in apps:
        spawn([app])


def _start_tray_apps():
    """Start installed tray apps off the config thread once SNI is ready."""
    apps = [app for app in _TRAY_APPS if shutil.which(app)]
    if not apps:
        return None
    thread = threading.Thread(
        target=_spawn_tray_apps_when_ready,
        args=(apps,),
        name="qtile-tray-autostart",
        daemon=True,
    )
    thread.start()
    return thread


def _apply_interface_scheme():
    """T88: keep the GTK stack dark across reboots.

    xsettingsd covers GTK3 theming; GTK4/libadwaita follow the gsettings
    color-scheme ("default" means light). The theme, icon and cursor keys are
    also what non-GTK consumers read. dconf persists the values, and this
    hook re-asserts them in case the profile is reset.
    """
    if not shutil.which("gsettings"):
        return
    _spawn(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", "prefer-dark"])
    _spawn(["gsettings", "set", "org.gnome.desktop.interface", "gtk-theme", "adw-gtk3-dark"])
    _spawn(["gsettings", "set", "org.gnome.desktop.interface", "icon-theme", "Adwaita"])
    _spawn(["gsettings", "set", "org.gnome.desktop.interface", "cursor-theme", "Bibata"])


@hook.subscribe.startup_once
def _autostart():
    # Heavy session daemons (picom, dunst) start from
    # ~/.xprofile; keep only the fast WM-coupled spawns here.
    if os.path.exists("/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1"):
        _spawn(["/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1"])
    _spawn(["xsettingsd"])
    _apply_interface_scheme()
    # Tray apps wait off-thread for Qtile's StatusNotifier host to expose its
    # watcher name; startup_once runs before the widget's deferred host.start.
    _start_tray_apps()
    if shutil.which("lxqt-config-input"):
        _spawn(["lxqt-config-input", "--load-touchpad"])


# Same image and command as ~/.xprofile. feh sizes the root pixmap to the
# layout it finds at paint time, so after a RandR change (monitor hotplug,
# xrandr toggle, an LXQt layout apply) the area added later stays bare root
# (black) until repainted. The theme picker records the chosen image in
# ~/.cache/wallpaper-theme/current; fall back to the fixed default when the
# state file is missing or names an unreadable path.
WALLPAPER = "/home/h/.dotfiles/wallpapers/kaworu.png"


def _resolve_wallpaper(state_path=None):
    """Chosen wallpaper from the theme state file, else the fixed default."""
    path = (
        os.path.expanduser("~/.cache/wallpaper-theme/current")
        if state_path is None
        else os.path.expanduser(str(state_path))
    )
    try:
        with open(path, encoding="utf-8") as fh:
            image = fh.readline().strip()
    except OSError:
        return WALLPAPER
    if image and os.path.isfile(image) and os.access(image, os.R_OK):
        return image
    return WALLPAPER


def _repaint_wallpaper():
    """Repaint the root wallpaper; fire-and-forget like the xprofile paint."""
    if shutil.which("feh") is None:
        return
    _spawn(["feh", "--no-fehbg", "--bg-fill", _resolve_wallpaper()])


@hook.subscribe.screens_reconfigured
def _on_screens_reconfigured_repaint():
    # reconfigure_screens has applied the new geometry when this fires, so
    # feh reads the settled layout; _spawn keeps it off the WM's thread.
    _repaint_wallpaper()


def _bsp_adjust_split(current, delta, horizontal):
    node = getattr(current, "current", None)
    parent = getattr(node, "parent", None)
    while parent is not None and bool(getattr(parent, "split_horizontal", False)) != horizontal:
        node = parent
        parent = getattr(parent, "parent", None)
    if node is None or parent is None:
        return False
    children = getattr(parent, "children", ())
    if len(children) < 2 or node not in children:
        return False
    step = int(delta)
    ratio = float(parent.split_ratio)
    new_ratio = ratio + step if children.index(node) == 0 else ratio - step
    new_ratio = max(5.0, min(95.0, new_ratio))
    if new_ratio == ratio:
        return False
    parent.split_ratio = new_ratio
    return True


def _resize_width(qtile, delta):
    current = qtile.current_layout
    if isinstance(current, layout.Bsp):
        if _bsp_adjust_split(current, delta, True):
            current.group.layout_all()
        return
    if not isinstance(current, layout.Columns):
        return
    columns = current.columns
    if len(columns) < 2:
        return
    index = current.current
    other_index = index + 1 if index + 1 < len(columns) else index - 1
    active = columns[index]
    other = columns[other_index]
    amount = abs(int(delta))
    if delta > 0:
        amount = min(amount, max(0, other.width - 10))
        active.width += amount
        other.width -= amount
    else:
        amount = min(amount, max(0, active.width - 10))
        active.width -= amount
        other.width += amount
    if amount:
        current.group.layout_all()


def _resize_height(qtile, delta):
    current = qtile.current_layout
    if isinstance(current, layout.Bsp):
        if _bsp_adjust_split(current, delta, False):
            current.group.layout_all()
        return
    if not isinstance(current, layout.Columns):
        return
    column = current.cc
    if len(column) < 2:
        return
    index = column.current
    other = column[index + 1] if index + 1 < len(column) else column[index - 1]
    active_win = column.cw
    height_active = column.heights.get(active_win, 100)
    height_other = column.heights.get(other, 100)
    amount = abs(int(delta))
    if delta > 0:
        amount = min(amount, max(0, height_other - 10))
        column.heights[active_win] = height_active + amount
        column.heights[other] = height_other - amount
    else:
        amount = min(amount, max(0, height_active - 10))
        column.heights[active_win] = height_active - amount
        column.heights[other] = height_other + amount
    if amount:
        current.group.layout_all()


def _win_close(qtile):
    win = _real_window(qtile)
    if win is not None:
        win.kill()


# Floating geometry memory (T41): remember the shape a window had while
# floating so re-floating restores it instead of a centered guess.
_FLOAT_RECTS = {}
FLOAT_IDEAL_RATIO = 0.70
FLOAT_MIN_WIDTH = 120
FLOAT_MIN_HEIGHT = 80


def _window_key(win):
    """Stable per-window key for the floating memory: the X window id."""
    for name in ("wid", "window", "id"):
        try:
            return int(getattr(win, name))
        except (AttributeError, TypeError, ValueError):
            continue
    return id(win)


def _float_store(store, key, rect):
    """Remember rect for key; a degenerate rect never overwrites a good one."""
    try:
        x, y, width, height = (int(value) for value in rect)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    store[key] = (x, y, width, height)
    return store[key]


def _float_forget(store, key):
    store.pop(key, None)


def _float_idealize(screen_rect, ratio=FLOAT_IDEAL_RATIO):
    """70% of the screen, centered: the default shape for a first float."""
    sx, sy, screen_w, screen_h = (int(value) for value in screen_rect)
    width = max(1, int(round(screen_w * ratio)))
    height = max(1, int(round(screen_h * ratio)))
    return (sx + (screen_w - width) // 2, sy + (screen_h - height) // 2, width, height)


def _float_clamp(
    rect, screen_rect, min_width=FLOAT_MIN_WIDTH, min_height=FLOAT_MIN_HEIGHT
):
    """Keep rect inside screen_rect and never smaller than a grabbable size."""
    x, y, width, height = (int(value) for value in rect)
    sx, sy, screen_w, screen_h = (int(value) for value in screen_rect)
    width = min(max(width, min_width), max(1, screen_w))
    height = min(max(height, min_height), max(1, screen_h))
    x = max(sx, min(x, sx + screen_w - width))
    y = max(sy, min(y, sy + screen_h - height))
    return (x, y, width, height)


def _float_restore(store, key, screen_rect):
    """The remembered shape clamped to the screen, or the idealized default."""
    rect = store.get(key)
    if rect is None:
        return _float_idealize(screen_rect)
    return _float_clamp(rect, screen_rect)


def _window_screen_rect(qtile, win):
    """The screen rect the window currently lives on (largest overlap)."""
    screens = list(getattr(qtile, "screens", []) or [])
    try:
        x, y, width, height = _geom(win)
    except Exception:
        x = y = 0
        width = height = 1
    best = None
    best_area = -1
    for screen in screens:
        try:
            rect = (
                int(screen.x),
                int(screen.y),
                int(screen.width),
                int(screen.height),
            )
        except Exception:
            continue
        if rect[2] <= 0 or rect[3] <= 0:
            continue
        overlap_x = max(0, min(x + width, rect[0] + rect[2]) - max(x, rect[0]))
        overlap_y = max(0, min(y + height, rect[1] + rect[3]) - max(y, rect[1]))
        area = overlap_x * overlap_y
        if area > best_area:
            best, best_area = rect, area
    if best is None:
        return (0, 0, 1920, 1080)
    return best


def _win_toggle_float(qtile):
    win = _real_window(qtile)
    if win is None:
        return
    key = _window_key(win)
    busy = bool(
        getattr(win, "fullscreen", False) or getattr(win, "maximized", False)
    )
    if getattr(win, "floating", False):
        if not busy:
            _float_store(_FLOAT_RECTS, key, _geom(win))
        win.toggle_floating()
        # Qtile re-adds the window to the tiling tree; re-run the layout so a
        # floating size can never survive in the tiled slot.
        try:
            win.group.layout_all()
        except Exception:
            logger.exception("re-tiling after floating failed")
        return
    win.toggle_floating()
    if busy:
        return
    x, y, width, height = _float_restore(
        _FLOAT_RECTS, key, _window_screen_rect(qtile, win)
    )
    try:
        win.place(
            x,
            y,
            width,
            height,
            int(getattr(win, "borderwidth", 0) or 0),
            getattr(win, "bordercolor", None),
        )
    except Exception:
        logger.exception("restoring floating geometry failed")
        try:
            win.set_position_floating(x, y)
            win.set_size_floating(width, height)
        except Exception:
            logger.exception("fallback floating placement failed")


@hook.subscribe.client_killed
def _forget_floating_rect(win):
    _float_forget(_FLOAT_RECTS, _window_key(win))


def _win_fullscreen(qtile):
    win = _real_window(qtile)
    if win is not None:
        win.toggle_fullscreen()


def _detach_fullscreen_from_layout(win):
    """Free the fullscreen window's tiling slot so the others fill the screen.

    libqtile keeps a fullscreen window in its group's tiled_windows/layouts
    (Group.mark_floating skips the removal while win.fullscreen), so the
    remaining tiled windows stay squeezed into the old slot. Removing it here
    lets them take the whole screen; leaving fullscreen re-adds it through
    Group.mark_floating(False).
    """
    group = getattr(win, "group", None)
    tiled = getattr(group, "tiled_windows", None)
    if group is None or tiled is None or win not in tiled:
        return
    try:
        tiled.remove(win)
        for layout_obj in list(getattr(group, "layouts", ()) or ()):
            layout_obj.remove(win)
        group.layout_all()
    except Exception:
        logger.exception("freeing the fullscreen layout slot failed")


def _window_toggle_minimize(win):
    if win is None:
        return
    fn = getattr(win, "toggle_minimize", None)
    if callable(fn):
        try:
            fn()
            return
        except Exception:
            logger.exception("toggle_minimize failed")
            return
    try:
        win.minimized = not bool(getattr(win, "minimized", False))
    except Exception:
        logger.exception("minimize failed")


def _window_toggle_maximize(win):
    if win is None:
        return
    fn = getattr(win, "toggle_maximize", None)
    if callable(fn):
        try:
            fn()
            return
        except Exception:
            logger.exception("toggle_maximize failed")
            return
    try:
        win.maximized = not bool(getattr(win, "maximized", False))
    except Exception:
        logger.exception("maximize failed")


def _window_toggle_keep_above(win):
    if win is None:
        return
    fn = getattr(win, "keep_above", None)
    if callable(fn):
        try:
            fn(not _is_kept_above(win))
            return
        except TypeError:
            try:
                fn()
                return
            except Exception:
                logger.exception("toggle keep_above failed")
                return
        except Exception:
            logger.exception("toggle keep_above failed")
            return
    try:
        win.kept_above = not _is_kept_above(win)
    except Exception:
        logger.exception("toggle keep_above failed")


def _window_close(win):
    if win is None:
        return
    for name in ("kill", "close"):
        fn = getattr(win, name, None)
        if callable(fn):
            try:
                fn()
                return
            except Exception:
                logger.exception("%s window failed", name)


def _close_group_windows(win):
    if win is None:
        return
    group = getattr(win, "group", None)
    windows = getattr(group, "windows", None)
    if windows is None:
        windows = [win]
    for target in list(windows):
        if target is not None and not _is_desktop(target):
            _window_close(target)


def _task_menu_position(bar, qtile, anchor_x, width, height, gap=6):
    """Return PopupGridLayout.show(relative_to=1) coords above the taskbar."""
    if anchor_x is None:
        anchor_x = (
            float(getattr(bar, "x", 0) or 0)
            + float(getattr(bar, "width", 0) or 0) / 2.0
        )
    return menu_position(bar, qtile, anchor_x, width, height, gap)


def _show_task_context_menu(qtile, win, widget=None):
    global _task_menu_popup
    if PopupMenu is None or PopupMenuItem is None or qtile is None or win is None:
        return
    if _is_desktop(win):
        return
    try:
        old = _task_menu_popup
        _task_menu_popup = None
        if old is not None:
            fn = getattr(old, "kill", None) or getattr(old, "hide", None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
        above_label = "Unkeep above" if _is_kept_above(win) else "Keep above"
        entries = [
            ("Minimize", lambda w=win: _window_toggle_minimize(w)),
            ("Maximize", lambda w=win: _window_toggle_maximize(w)),
            (above_label, lambda w=win: _window_toggle_keep_above(w)),
            ("Close", lambda w=win: _window_close(w)),
            ("Close all", lambda w=win: _close_group_windows(w)),
        ]
        items = []
        for text, callback in entries:
            try:
                items.append(PopupMenuItem(
                    text=text,
                    mouse_callbacks={"Button1": callback},
                    **_POPUP_ITEM_STYLE,
                ))
            except Exception:
                try:
                    items.append(PopupMenuItem(
                        text=text,
                        mouse_callbacks={"Button1": callback},
                    ))
                except Exception:
                    logger.exception("could not create task menu item %r", text)
        if not items:
            return
        menu = PopupMenu.generate(
            qtile,
            menuitems=items,
            font=FONT,
            fontsize=11,
            menu_width=240,
            background=BAR_BG,
            border=BORDER,
            border_width=1,
            margin=6,
            hide_on_mouse_leave=True,
        )
        menu_h = int(round(float(getattr(menu, "height", 0) or 0)))
        if menu_h <= 0:
            rows = sum(int(getattr(it, "row_span", 2) or 2) for it in items)
            menu_h = rows * 11
        menu_w = int(round(float(getattr(menu, "width", 0) or 0))) or 240
        bar = getattr(widget, "bar", None) if widget is not None else None
        px = py = None
        core = getattr(qtile, "core", None)
        getter = getattr(core, "get_mouse_position", None)
        if callable(getter):
            try:
                pos = getter()
                if pos is not None and len(pos) >= 2:
                    px, py = float(pos[0]), float(pos[1])
            except Exception:
                pass
        if bar is None:
            screen = None
            if px is not None and py is not None:
                screen = _drag_pointer_screen(qtile, px, py)
            if screen is None:
                screen = _cursor_screen(qtile)
            sx = float(getattr(screen, "x", 0) or 0)
            sy = float(getattr(screen, "y", 0) or 0)
            sw = float(getattr(screen, "width", 0) or 0)
            sh = float(getattr(screen, "height", 0) or 0)
            bar = SimpleNamespace(x=sx, y=sy + sh, width=sw, height=0, screen=screen)
        menu_x, menu_y = _task_menu_position(bar, qtile, px, menu_w, menu_h)
        _task_menu_popup = menu
        try:
            menu.show(x=menu_x, y=menu_y, relative_to=1)
        except TypeError:
            try:
                menu.show()
            except Exception:
                logger.debug("task menu show failed", exc_info=True)
    except Exception:
        logger.exception("failed to show task menu")
        _task_menu_popup = None


def _win_minimize(qtile):
    win = _real_window(qtile)
    if win is not None:
        _window_toggle_minimize(win)


def _win_toggle_keep_above(qtile):
    win = _real_window(qtile)
    if win is not None:
        _window_toggle_keep_above(win)


def _switch_workspace(qtile, name):
    """Switch the current screen to this workspace's pair member, no swaps.

    Screens are independent: each keeps its own workspace, so switching never
    touches the other monitor's group (screen A can stay on 1 while screen B
    alternates 2/3). The pair member still follows the screen index ("2" on
    screen 0, "2b" on screen 1) so Alt+Shift moves never share a group.
    """
    base = _workspace_base_name(name)
    if base not in WORKSPACE_BASES:
        return
    screens = list(getattr(qtile, "screens", None) or ())
    if not screens:
        return
    screen = getattr(qtile, "current_screen", None)
    if screen not in screens:
        screen = screens[0]
    group = _group_by_name(
        qtile, _pair_group_name(base, _screen_index(qtile, screen))
    )
    if group is None or getattr(group, "screen", None) is screen:
        return
    owner = getattr(group, "screen", None)
    if owner is not None:
        # This screen's pair member is mapped on another screen (a missed
        # normalize, a monitor reconfigure or a window move can strand it).
        # A keypress only ever moves the screen it was requested on: repairing
        # the other screen here would re-sync the two monitors (T76). The pair
        # is normalized at startup and on reconfigure instead.
        logger.warning(
            "workspace %s member %s is mapped on another screen; "
            "leaving both screens untouched",
            base,
            group.name,
        )
        return
    try:
        try:
            screen.set_group(group, save_prev=False, warp=False)
        except TypeError:
            screen.set_group(group)
    except Exception:
        logger.exception("switching workspace %s failed", base)


def _win_togroup(qtile, name):
    """Move the focused window to the current screen's pair member, then switch."""
    win = _real_window(qtile)
    if win is None:
        return
    base = _workspace_base_name(name)
    screens = list(getattr(qtile, "screens", None) or ())
    screen = getattr(qtile, "current_screen", None)
    if screen not in screens:
        screen = getattr(getattr(win, "group", None), "screen", None)
    index = _screen_index(qtile, screen) if screen is not None else 0
    target_name = _pair_group_name(base, index)
    try:
        try:
            win.togroup(target_name, switch_group=False)
        except TypeError:
            win.togroup(target_name)
    except Exception:
        logger.exception("moving window to group %s failed", target_name)
        return
    if base in WORKSPACE_BASES:
        _switch_workspace(qtile, base)


def _move_window_to_other_monitor(qtile, direction):
    """Move the focused window to the directional neighbor screen and follow it."""
    win = _real_window(qtile)
    if win is None:
        return
    screens = list(getattr(qtile, "screens", None) or ())
    if len(screens) < 2:
        return
    group = getattr(win, "group", None)
    current_screen = (
        getattr(group, "screen", None) or getattr(qtile, "current_screen", None)
    )
    if current_screen not in screens:
        current_screen = getattr(qtile, "current_screen", None)
    if current_screen not in screens:
        return
    target_screen = None
    if isinstance(direction, str):
        target_screen = _neighbor_screen(qtile, current_screen, direction.lower())
    else:
        try:
            ordered = sorted(
                screens,
                key=lambda s: (int(getattr(s, "x", 0)), int(getattr(s, "y", 0))),
            )
        except Exception:
            ordered = screens
        try:
            index = ordered.index(current_screen)
            target_index = index + int(direction)
        except (TypeError, ValueError):
            return
        if 0 <= target_index < len(ordered):
            target_screen = ordered[target_index]
    if target_screen is None or target_screen is current_screen:
        return
    target_group = getattr(target_screen, "group", None)
    base = _workspace_base_name(getattr(group, "name", ""))
    if base in WORKSPACE_BASES:
        target_name = _pair_group_name(base, _screen_index(qtile, target_screen))
        if getattr(target_group, "name", None) != target_name:
            candidate = _group_by_name(qtile, target_name)
            if candidate is not None and getattr(candidate, "screen", None) is target_screen:
                target_group = candidate
    if target_group is None:
        return
    try:
        try:
            win.togroup(target_group.name, switch_group=False)
        except TypeError:
            win.togroup(target_group.name)
    except Exception:
        logger.exception("moving window to monitor group %s failed", target_group.name)
        return
    try:
        screen_index = screens.index(target_screen)
    except ValueError:
        screen_index = _screen_index(qtile, target_screen)
    focus_screen = getattr(qtile, "focus_screen", None)
    if callable(focus_screen):
        try:
            focus_screen(screen_index, warp=True)
        except Exception:
            logger.exception("focusing neighbor screen failed")
    try:
        try:
            target_group.focus(win, warp=True)
        except TypeError:
            target_group.focus(win, True)
    except Exception:
        logger.exception("focusing moved window failed")


def _directional_group_neighbor(group, win, direction):
    """Return the window next to win inside its own group layout, or None."""
    if getattr(win, "floating", False):
        # Floating windows live outside the tiling tree; Bsp.find_* would
        # describe the last tiled window instead.
        return None
    layout_obj = getattr(group, "layout", None)
    finder = getattr(layout_obj, "find_" + str(direction), None)
    if not callable(finder):
        return None
    try:
        node = finder()
    except Exception:
        return None
    neighbor = getattr(node, "client", None) if node is not None else None
    if neighbor is None or neighbor is win or _is_desktop(neighbor):
        return None
    return neighbor


def _move_window_direction(qtile, direction):
    """Alt+Shift+direction: swap in-group first, then cross monitors, else shuffle."""
    direction = str(direction)
    if direction not in ("left", "right", "up", "down") or qtile is None:
        return
    win = _real_window(qtile)
    if win is None:
        return
    group = getattr(win, "group", None)
    screens = list(getattr(qtile, "screens", None) or ())
    screen = getattr(group, "screen", None) if group is not None else None
    if screen not in screens:
        screen = getattr(qtile, "current_screen", None)
        group = getattr(screen, "group", None) if screen in screens else None
    if screen not in screens:
        return
    layout_obj = getattr(group, "layout", None) if group is not None else None
    shuffle = getattr(layout_obj, "shuffle_" + direction, None)
    neighbor = _directional_group_neighbor(group, win, direction)
    if neighbor is not None:
        # A window sits that way on this monitor: swap inside the group and
        # never jump monitors (2-window layouts must stay put).
        if callable(shuffle):
            try:
                shuffle()
                return
            except Exception:
                logger.exception("directional layout swap %s failed", direction)
        swap = getattr(layout_obj, "swap", None)
        if callable(swap):
            try:
                swap(win, neighbor)
            except Exception:
                logger.exception("directional layout swap %s failed", direction)
        return
    if _neighbor_screen(qtile, screen, direction) is not None:
        _move_window_to_other_monitor(qtile, direction)
        return
    if callable(shuffle):
        try:
            shuffle()
        except Exception:
            logger.exception("directional layout move %s failed", direction)


def _alt_tab_reset():
    if switcher is None:
        return
    try:
        switcher.reset()
    except Exception:
        logger.exception("Alt+Tab reset failed")


def _alt_tab_rofi_fallback():
    try:
        _spawn(["rofi", "-show", "window"])
    except Exception:
        logger.exception("Alt+Tab rofi fallback failed")


def _alt_tab_dispatch(message, action):
    if switcher is None:
        _alt_tab_rofi_fallback()
        return
    try:
        action()
    except Exception:
        logger.exception(message)
        _alt_tab_rofi_fallback()


def _alt_tab_next(qtile):
    _alt_tab_dispatch(
        "Alt+Tab next failed; falling back to rofi window",
        lambda: switcher.next(qtile, mru=_mru),
    )


def _alt_tab_previous(qtile):
    _alt_tab_dispatch(
        "Alt+Tab previous failed; falling back to rofi window",
        lambda: switcher.previous(qtile, mru=_mru),
    )


def _alt_tab_next_pair(qtile):
    _alt_tab_dispatch(
        "Win+Alt+Tab all-monitor switcher failed; falling back to rofi",
        lambda: switcher.next(qtile, mru=_mru, all_monitors=True),
    )


def _task_view(qtile):
    if switcher is None:
        return
    try:
        switcher.task_view(qtile)
    except Exception:
        logger.exception("Task view failed")


def _osd_volume(qtile, delta):
    if osd is None:
        return
    try:
        osd.show_volume(delta, qtile)
    except Exception:
        logger.exception("Volume OSD failed")


def _osd_brightness(qtile, delta):
    if osd is None:
        return
    try:
        osd.show_brightness(delta, qtile)
    except Exception:
        logger.exception("Brightness OSD failed")


def _osd_mute(qtile):
    if shutil.which("pactl"):
        argv = ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]
    elif shutil.which("wpctl"):
        argv = ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]
    else:
        return
    try:
        subprocess.run(argv, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=2, check=False)
    except Exception:
        logger.exception("Mute toggle failed")
        return
    _osd_volume(qtile, 0)


def _show_power_menu(qtile):
    global _power_menu
    if PopupMenu is None or PopupMenuItem is None:
        return
    try:
        if _power_menu is not None and not (
                getattr(_power_menu, "_killed", False)
                or getattr(_power_menu, "finalized", False)):
            try:
                _power_menu.kill()
            except Exception:
                pass
        _power_menu = None
        items = [
            PopupMenuItem(
                text="Lock",
                mouse_callbacks={
                    "Button1": lazy.spawn("light-locker-command -l")
                },
                **_POPUP_ITEM_STYLE,
            ),
            PopupMenuItem(
                text="Suspend",
                mouse_callbacks={"Button1": lazy.spawn("systemctl suspend")},
                **_POPUP_ITEM_STYLE,
            ),
            PopupMenuItem(
                text="Reboot",
                mouse_callbacks={"Button1": lazy.spawn("systemctl reboot")},
                **_POPUP_ITEM_STYLE,
            ),
            PopupMenuItem(
                text="Power off",
                mouse_callbacks={"Button1": lazy.spawn("systemctl poweroff")},
                **_POPUP_ITEM_STYLE,
            ),
            PopupMenuItem(
                text="Log out",
                mouse_callbacks={"Button1": lazy.shutdown()},
                **_POPUP_ITEM_STYLE,
            ),
        ]
        _power_menu = PopupMenu.generate(
            qtile, menuitems=items, font=FONT, fontsize=11,
            menu_width=240, background=BAR_BG, border=BORDER,
            border_width=1, margin=6)
        _power_menu.show(centered=True)
    except Exception:
        logger.exception("failed to show power menu")


def _window_info(win):
    try:
        return win.info()
    except Exception:
        return {}


def _geom(win):
    info = _window_info(win)
    floating = info.get("float_info", {}) or {}
    if "x" in info or "y" in info:
        x = info.get("x", 0)
        y = info.get("y", 0)
    else:
        x = floating.get("float_x", 0)
        y = floating.get("float_y", 0)
    width = info.get("width", floating.get("width", 640))
    height = info.get("height", floating.get("height", 480))
    return (int(x), int(y), int(width), int(height))


def _virtual_geom(qtile):
    screens = list(getattr(qtile, "screens", []) or [])
    rects = []
    for screen in screens:
        try:
            sx, sy = int(screen.x), int(screen.y)
            sw, sh = int(screen.width), int(screen.height)
        except Exception:
            continue
        if sw > 0 and sh > 0:
            rects.append((sx, sy, sw, sh))
    if not rects:
        return None
    left = min(x for x, _, _, _ in rects)
    top = min(y for _, y, _, _ in rects)
    right = max(x + w for x, _, w, _ in rects)
    bottom = max(y + h for _, y, _, h in rects)
    return (left, top, right - left, bottom - top)


def _sync_desktops(qtile):
    if qtile is None:
        return
    for win in list(_desktops):
        try:
            if getattr(win, "group", None) is None:
                continue
            target_screen = _desktop_screen(qtile, win)
            target_group = getattr(target_screen, "group", None)
            if target_group is None:
                continue
            geom = _virtual_geom(qtile) or _geom(win)
            if win.group is not target_group:
                win.togroup(target_group.name, switch_group=False)
            if getattr(win, "minimized", False):
                win.minimized = False
            if getattr(win, "hidden", False):
                win.unhide()
            if getattr(win, "floating", False):
                win.place(*geom, win.borderwidth, win.bordercolor)
            win.can_steal_focus = False
            win.keep_below(True)
            win.move_to_bottom()
        except Exception:
            logger.exception("desktop persistence across groups failed")
    _lower_desktops(qtile)


_TASKBAR_LAYER = (False, False, False, True, False, False)


def _taskbar_stack_plan(stack, bars, managed_layers, bar_layer=_TASKBAR_LAYER):
    """Return (bar_wid, mode, sibling_wid) X stacking actions for taskbars.

    Taskbars are above every visible normal/floating/kept-above window and the
    desktop, but below windows in a higher EWMH layer (focused fullscreen and
    scratchpad). Hidden/minimized/other-space windows are not passed in.
    """
    stack = [int(wid) for wid in (stack or ())]
    bar_ids = {int(wid) for wid in (bars or ())}
    if not stack or not bar_ids:
        return []
    positions = {wid: idx for idx, wid in enumerate(stack)}
    active_bars = [wid for wid in stack if wid in bar_ids]
    if not active_bars:
        return []
    eligible = set()
    protected = set()
    for wid, layer in (managed_layers or {}).items():
        wid = int(wid)
        if wid in bar_ids or wid not in positions or layer is None:
            continue
        try:
            protected_layer = tuple(layer) < tuple(bar_layer)
        except Exception:
            continue
        if protected_layer:
            protected.add(wid)
        else:
            eligible.add(wid)
    top_eligible = None
    for wid in stack:
        if wid in eligible:
            top_eligible = wid
    lowest_protected = None
    for wid in stack:
        if wid in protected:
            lowest_protected = wid
            break
    top_eligible_idx = positions.get(top_eligible)
    protected_idx = positions.get(lowest_protected)
    actions = []
    for wid in active_bars:
        idx = positions[wid]
        if protected_idx is not None:
            if top_eligible_idx is not None and top_eligible_idx < protected_idx:
                if idx <= top_eligible_idx or idx > protected_idx:
                    actions.append((wid, "above", top_eligible))
            elif idx > protected_idx:
                actions.append((wid, "below", lowest_protected))
        elif top_eligible_idx is not None and idx <= top_eligible_idx:
            actions.append((wid, "above", top_eligible))
    return actions


def _taskbar_windows(qtile):
    """Mapped bar/internal windows on every screen, skipping auto-hidden bars."""
    result = []
    seen = set()
    for screen in getattr(qtile, "screens", None) or ():
        try:
            gaps = list(getattr(screen, "gaps", None) or ())
        except Exception:
            continue
        for gap in gaps:
            if not isinstance(gap, bar.Bar):
                continue
            internal = getattr(gap, "window", None)
            if internal is None:
                continue
            wid = getattr(internal, "wid", None)
            if wid is None or wid in seen:
                continue
            if getattr(gap, "_hidden", False) or getattr(internal, "hidden", False):
                continue
            seen.add(wid)
            result.append((int(wid), gap, internal))
    return result


_restack_pending = False


def _get_restack_pending():
    return _restack_pending


def _set_restack_pending(pending):
    global _restack_pending
    _restack_pending = pending


def _restack_taskbars(qtile):
    """Keep desktops at the bottom and mapped taskbars above eligible windows."""
    if qtile is None:
        return
    try:
        root = getattr(getattr(qtile, "core", None), "_root", None)
        query_tree = getattr(root, "query_tree", None)
        if not callable(query_tree):
            return
        stack = [int(wid) for wid in (query_tree() or ())]
        if not stack:
            return
        _lower_desktops(qtile, stack)
        bars = _taskbar_windows(qtile)
        if not bars:
            return
        bar_ids = {wid for wid, _, _ in bars}
        stack_set = set(stack)
        managed = {}
        windows_map = getattr(qtile, "windows_map", None) or {}
        for wid, win in list(windows_map.items()):
            wid = int(wid)
            if wid in bar_ids or wid not in stack_set:
                continue
            if getattr(win, "hidden", False) or getattr(win, "minimized", False):
                continue
            getter = getattr(win, "get_layering_information", None)
            if not callable(getter):
                continue
            try:
                managed[wid] = tuple(getter())
            except Exception:
                continue
        actions = _taskbar_stack_plan(stack, bar_ids, managed)
        if not actions:
            return
        import xcffib.xproto as xproto
        internals = {wid: internal for wid, _, internal in bars}
        for wid, mode, sibling in actions:
            internal = internals.get(wid)
            if internal is None:
                continue
            stackmode = (
                xproto.StackMode.Below if mode == "below" else xproto.StackMode.Above
            )
            internal.window.configure(stackmode=stackmode, sibling=sibling)
    except Exception:
        logger.debug("taskbar restack failed", exc_info=True)


def _install_taskbar_restack_hooks():
    """Restack bars after Qtile layer changes and raw bring-to-front raises."""
    try:
        from libqtile.backend.x11.window import Window as _X11Window
    except Exception:
        logger.debug("taskbar restack: X11 Window unavailable", exc_info=True)
        return
    _X11Window._taskbar_restack_hook = _schedule_restack

    def _wrap_restack_method(name):
        method = getattr(_X11Window, name, None)
        if not callable(method):
            logger.warning("taskbar restack: X11 Window.%s missing; hook skipped", name)
            return
        if getattr(method, "_taskbar_restack_wrapped", False):
            return

        def _wrapped(self, *args, **kwargs):
            result = method(self, *args, **kwargs)
            hook_fn = getattr(type(self), "_taskbar_restack_hook", None)
            if callable(hook_fn):
                hook_fn(getattr(self, "qtile", None))
            return result

        _wrapped._taskbar_restack_wrapped = True
        setattr(_X11Window, name, _wrapped)

    for _name in ("change_layer", "bring_to_front", "unhide"):
        _wrap_restack_method(_name)


_install_taskbar_restack_hooks()


# T135 Win+D ignore rules, mirroring the Windows win-d-per-monitor mod: skip
# topmost windows without a titlebar (popups/OSDs) and a small class/title
# ignore list. Only managed client windows reach _skip_show_desktop: the dock
# (Qtile bar) and the screen ruler are Qtile Internal windows (no WM_CLASS, no
# WM_NAME) and the pointer spotlight is
# override-redirect, so Win+D never sees them. The entries below are the real
# identifiers this tree sets on windows that can be managed.
SHOW_DESKTOP_IGNORE_CLASSES = (
)
SHOW_DESKTOP_IGNORE_TITLES = (
    "qtile-mouse-spotlight",  # mouse_spotlight.WINDOW_NAME
    # Picture-in-picture players stay visible over the desktop.
    "picture-in-picture",
    "picture in picture",
)
SHOW_DESKTOP_POPUP_TYPES = frozenset({
    "dock", "toolbar", "utility", "splash", "menu", "dropdown", "tooltip",
    "notification", "combo", "dnd", "dialog",
})


def _skip_show_desktop(win):
    if _is_desktop(win) or win.minimized:
        return True
    if _is_kept_above(win):
        return True
    if _show_desktop_ignored(win) or _show_desktop_popup(win):
        return True
    if win.floating:
        name = _show_desktop_title(win)
        if not name:
            return True
        info = _window_info(win)
        width = info.get("width", 640)
        height = info.get("height", 480)
        if width < 100 or height < 100:
            return True
    return False


def _cursor_screen(qtile):
    """Resolve the screen under the pointer so per-monitor actions follow the cursor."""
    if qtile is None:
        return None
    if switcher is not None:
        pointer_screen = getattr(switcher, "_pointer_screen", None)
        if callable(pointer_screen):
            try:
                screen = pointer_screen(qtile)
                if screen is not None:
                    return screen
            except Exception:
                pass
    core = getattr(qtile, "core", None)
    getter = getattr(core, "get_mouse_position", None)
    if callable(getter):
        try:
            pos = getter()
            if pos is not None:
                screen = _drag_pointer_screen(qtile, pos[0], pos[1])
                if screen is not None:
                    return screen
        except Exception:
            pass
    screen = getattr(qtile, "current_screen", None)
    if screen is not None:
        return screen
    group = getattr(qtile, "current_group", None)
    return getattr(group, "screen", None) if group is not None else None


def _toggle_show_desktop(qtile, screen=None):
    if qtile is None:
        return
    if screen is None:
        screen = _cursor_screen(qtile)
    group = getattr(screen, "group", None) if screen is not None else None
    if group is None:
        group = getattr(qtile, "current_group", None)
        if screen is None and group is not None:
            screen = getattr(group, "screen", None)
    if group is None:
        return
    records = _show_desktop_record(qtile)
    key = _show_desktop_key(qtile, screen) if screen is not None else group.name
    record = records.pop(key, None)
    if record is not None:
        prev_group, saved = record
        if prev_group is not None:
            # A reload rebuilt the groups; re-resolve the recorded one by name.
            prev_group = (
                _group_by_name(qtile, getattr(prev_group, "name", "")) or prev_group
            )
        if (
            screen is not None
            and prev_group is not None
            and getattr(screen, "group", None) is not prev_group
        ):
            setter = getattr(screen, "set_group", None)
            if callable(setter):
                try:
                    try:
                        setter(prev_group, save_prev=False, warp=False)
                    except TypeError:
                        setter(prev_group)
                except Exception:
                    logger.exception("Win+D previous group restore failed")
        for win, was_floating, was_fullscreen, geom in saved:
            try:
                prev_windows = getattr(prev_group, "windows", None)
                if prev_windows is not None and win not in prev_windows:
                    continue
                win.minimized = False
                if getattr(win, "hidden", False):
                    win.unhide()
                if was_fullscreen:
                    # Minimizing a fullscreen window dropped it to a tiled
                    # state; restore fullscreen after the window is back.
                    win.fullscreen = True
                elif was_floating:
                    win.floating = True
                    if geom is not None:
                        win.place(*geom, win.borderwidth, win.bordercolor)
            except Exception:
                logger.exception("Win+D restore failed")
        return
    saved = []
    for win in list(group.windows):
        if _skip_show_desktop(win):
            continue
        was_fullscreen = bool(getattr(win, "fullscreen", False))
        was_floating = bool(win.floating) and not was_fullscreen
        geom = _geom(win) if was_floating else None
        saved.append((win, was_floating, was_fullscreen, geom))
        try:
            win.minimized = True
        except Exception:
            logger.exception("Win+D minimize failed")
    records[key] = (group, saved)


# The desktop-layer, Win+D and restack helpers live in ui/desktop.py; hand
# them this config's state accessors, constants and the helpers they call, so
# they never import config back.
ui_desktop.configure(
    _wm_type=_wm_type,
    _window_info=_window_info,
    _is_kept_above=_is_kept_above,
    _virtual_geom=_virtual_geom,
    _geom=_geom,
    _get_desktops=_get_desktops,
    _sync_desktops=_sync_desktops,
    _restack_taskbars=_restack_taskbars,
    _get_show_desktop=_get_show_desktop,
    _set_show_desktop=_set_show_desktop,
    _get_restack_pending=_get_restack_pending,
    _set_restack_pending=_set_restack_pending,
    SHOW_DESKTOP_IGNORE_CLASSES=SHOW_DESKTOP_IGNORE_CLASSES,
    SHOW_DESKTOP_IGNORE_TITLES=SHOW_DESKTOP_IGNORE_TITLES,
    SHOW_DESKTOP_POPUP_TYPES=SHOW_DESKTOP_POPUP_TYPES,
)


# The mouse drag, floating move/resize and edge-snap helpers live in
# ui/drag.py; hand them the desktop predicate and the BSP split helper they
# call, so they never import config back.
ui_drag.configure(
    _is_desktop=_is_desktop,
    _bsp_adjust_split=_bsp_adjust_split,
)


# The bar widgets live in ui/bar.py; hand them this config's palette and the
# workspace/focus helpers they call, so they never import config back.
ui_bar.configure(
    palette=dict(_PALETTE_DEFAULTS),
    _workspace_base_name=_workspace_base_name,
    _focus_screen_by_obj=_focus_screen_by_obj,
    _switch_workspace=_switch_workspace,
    _toggle_show_desktop=_toggle_show_desktop,
    _show_task_context_menu=_show_task_context_menu,
    _is_desktop=_is_desktop,
    _current_qtile=_current_qtile,
    _pointer_screen=_pointer_screen,
    _restack_taskbars=_restack_taskbars,
)
ui_bar.build_screens()


@hook.subscribe.float_change
def _on_fullscreen_float_change():
    """Fullscreen changes are float changes: free the layout, reconcile bars."""
    qtile = _current_qtile()
    if qtile is not None:
        for win in list((getattr(qtile, "windows_map", None) or {}).values()):
            if getattr(win, "fullscreen", False):
                _detach_fullscreen_from_layout(win)
    _sync_bars(qtile)


def _close_active_flyout():
    """Close the one open flyout (the registry lives in ui/flyout.py)."""
    return ui_flyout.close_active_flyout()


def _rebuild_volume_popup():
    """Reopen the flyout with the same anchor and expansion state."""
    flyout = ui_flyout.active_flyout()
    if not isinstance(flyout, VolumeFlyout):
        return False
    return flyout.rebuild()


def _select_default_device(kind, name):
    if not set_default_device(kind, name):
        return False
    _rebuild_volume_popup()
    return True


_VOLUME_PALETTE = {
    "fg": FG,
    "fg_dim": FG_DIM,
    "fg_muted": FG_MUTED,
    "accent": ACCENT,
}


class VolumeFlyout(Flyout):
    """Volume flyout: main slider, device pickers, mic and per-app mixer."""

    KIND = "volume"
    COLS = 3
    WIDTH = 280
    ROW_HEIGHT = VOLUME_ROW_HEIGHT
    POLL_INTERVAL = VOLUME_POLL_INTERVAL

    def ready(self):
        return (
            PopupGridLayout is not None
            and PopupSlider is not None
            and PopupText is not None
        )

    def query_state(self):
        return query_volume_flyout_state(self.widget)

    def signature(self, state):
        return volume_flyout_signature(state)

    def lines(self, state):
        """Rendered rows as dicts (name/text/row/col/span/colour/size/action)."""
        if not self.ready():
            return []
        return volume_popup_rows(
            state,
            bool(self.holder.get("expanded")),
            palette=_VOLUME_PALETTE,
        )

    def dragging(self):
        return any_volume_slider_dragging(self.holder)

    def apply_update(self, state):
        return update_volume_flyout(self.holder, state)

    def on_action(self, action, value=None):
        kind = action[0] if isinstance(action, tuple) else action
        if kind == "mute":
            toggle_volume_icon(self.holder, self.widget)
            update_volume_flyout(self.holder, query_volume_flyout_state(self.widget))
            return True
        if kind == "sink_volume":
            return apply_sink_volume(self.holder, self.widget, value) is not None
        if kind == "source_volume":
            return apply_source_volume(self.holder, self.widget, value) is not None
        if kind == "stream":
            return apply_stream_volume(self.holder, action[1], value) is not None
        if kind == "device":
            return _select_default_device(action[1], action[2])
        if kind == "apps":
            self.holder["expanded"] = not bool(self.holder.get("expanded"))
            return self.rebuild()
        if kind == "rebuild":
            return self.rebuild()
        return False


def _show_volume_popup(widget, slot, expanded=None):
    """Open or close the volume flyout (thin wrapper over VolumeFlyout).

    Cross-close goes through the single ``ui_flyout`` registry (T158): the
    legacy ``_battery_popup`` and ``_network_popup`` holders are gone.
    """
    active = ui_flyout.active_flyout()
    if isinstance(active, VolumeFlyout) and active.is_open():
        active.close()
        return True
    if active is not None:
        _close_active_flyout()
    flyout = VolumeFlyout(widget, slot)
    flyout.holder["expanded"] = bool(expanded) if expanded is not None else False
    return flyout.open()



groups = [Group(name) for base in WORKSPACE_BASES for name in (base, base + "b")]

layouts = [
    layout.Bsp(
        fair=False,
        ratio=1.0,
        lower_right=True,
        grow_amount=2,
        margin=6,
        border_width=0,
        border_focus=ACCENT,
        border_normal=BORDER,
    )
]

# GlazeWM window_rules ignore list (windows/.glzr/glazewm/config.yaml:134-201).
_WINDOW_RULE_IGNORE_TITLES = (
    "Minecraft",
    "Roblox",
    "Task Manager",
    "Calculator",
    "LocalSend",
    "WhatsApp",
)
_WINDOW_RULE_IGNORE_PROCESSES = (
    "zebar",
    "cs2",
    "VALORANT-Win64-Shipping",
    "javaw",
    "java",
    "prismlauncher",
    "Marvel-Win64-Shipping",
    "Marvel",
    "Cyberpunk2077",
    "RuntimeClient-Win64-Shipping",
    "Trackmania",
    "FragPunk",
    "RocketLeague",
    "GenshinImpact",
    "hollow_knight",
    "deadlock",
    "REPO",
    "Among Us",
    "FortniteClient-Win64-Shipping",
    "BetGame.exe",
    "BETGameSteam-Win64-Shipping",
    "TheFarmerWasReplaced",
    "PEAK",
    "aces",
    "SoundSpacePlus",
    "RhythiaOnlineTesting2",
    "rhythia",
    "pcsx2-qt",
    "ch5_pro-Win64-Shipping",
    "Deduction",
    "hoi4",
    "KSP_x64",
    "StarRail",
    "DeadByDaylight-Win64-Shipping",
    "WatchDogs2",
    "dotnet",
    "busybox64",
    "WhatsApp",
    "VirtualBox",
    "VirtualBoxVM",
    "Spotify",
    "Soundpad",
    "sober",
    "org.vinegarhq.Sober",
    # Linux-only extra: the GlazeWM parity list has no Linux apps.
    "flameshot",
)
# Picture-in-picture players: Firefox reports WM_CLASS firefox with title
# "Picture-in-Picture", Chromium-based browsers "... Picture in picture".
# Title-only on purpose: Firefox's PiP class is not MozillaDialogClass.
# mpv's tiny windows carry no stable PiP title/class marker, so they are
# not matched here.
_WINDOW_RULE_PIP_TITLE = re.compile(r"(?i)picture[- ]in[- ]picture")
_POWERTOYS_ACCENT_CLASS = re.compile(
    r"HwndWrapper\[PowerToys\.PowerAccent.*?\]"
)
_POWERTOYS_PEEK_TITLE = re.compile(r".*? - Peek")
_LIVELY_CLASS = re.compile(r"HwndWrapper")


def _process_key(name):
    text = str(name).strip().strip('"').replace("\\", "/")
    base = text.rsplit("/", 1)[-1]
    if base.lower().endswith(".exe"):
        base = base[:-4]
    return base.casefold()


def _window_process_names(win):
    names = set()
    try:
        wm_class = win.get_wm_class() or ()
    except Exception:
        wm_class = ()
    for value in wm_class:
        if isinstance(value, str):
            names.add(_process_key(value))
    try:
        pid = win.get_pid()
    except Exception:
        pid = None
    try:
        pid = int(pid) if pid else 0
    except (TypeError, ValueError):
        pid = 0
    if pid > 0:
        try:
            with open(f"/proc/{pid}/comm", "r", encoding="utf-8",
                      errors="replace") as handle:
                names.add(_process_key(handle.read()))
        except OSError:
            pass
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as handle:
                raw = handle.read().split(b"\0", 1)[0]
            names.add(_process_key(raw.decode("utf-8", "replace")))
        except OSError:
            pass
        try:
            names.add(_process_key(os.readlink(f"/proc/{pid}/exe")))
        except OSError:
            pass
    names.discard("")
    return names


def _window_process_predicate(names):
    wanted = frozenset(_process_key(name) for name in names)

    def predicate(win):
        return not wanted.isdisjoint(_window_process_names(win))

    return predicate


def _wm_class_matches(win, pattern):
    try:
        wm_class = win.get_wm_class() or ()
    except Exception:
        return False
    return any(isinstance(value, str) and pattern.match(value)
               for value in wm_class)


def _title_matches(win, pattern):
    title = getattr(win, "name", None)
    return isinstance(title, str) and bool(pattern.match(title))


def _window_rule_pip(win):
    title = getattr(win, "name", None)
    return isinstance(title, str) and bool(_WINDOW_RULE_PIP_TITLE.search(title))


_WINDOW_RULE_PROCESS_MATCH = _window_process_predicate(_WINDOW_RULE_IGNORE_PROCESSES)
_POWERTOYS_MATCH = _window_process_predicate(("PowerToys",))
_LIVELY_MATCH = _window_process_predicate(("Lively",))


def _powertoys_accent(win):
    return (_POWERTOYS_MATCH(win)
            and _wm_class_matches(win, _POWERTOYS_ACCENT_CLASS))


def _powertoys_peek(win):
    return (_POWERTOYS_MATCH(win)
            and _title_matches(win, _POWERTOYS_PEEK_TITLE))


def _lively(win):
    return (_LIVELY_MATCH(win)
            and _wm_class_matches(win, _LIVELY_CLASS))


def _window_rule_ignore_float_rules():
    rules = [Match(title=title) for title in _WINDOW_RULE_IGNORE_TITLES]
    rules.extend([
        Match(func=_WINDOW_RULE_PROCESS_MATCH),
        Match(func=_window_rule_pip),
        Match(func=_powertoys_accent),
        Match(func=_powertoys_peek),
        Match(func=_lively),
    ])
    return rules


@hook.subscribe.client_managed
def _on_window_rule_client_managed(win):
    """Keep PiP players above tiled windows (Qtile has no keep-above rule)."""
    if not _window_rule_pip(win):
        return
    try:
        win.keep_above()
    except Exception:
        logger.exception("PiP keep-above failed")


floating_layout = Floating(
    float_rules=[
        *Floating.default_float_rules,
        Match(wm_type="desktop"),
        # Not in Qtile's default_float_rules on this host (which covers
        # utility/notification/toolbar/splash/dialog): managed popups.
        Match(wm_type="tooltip"),
        Match(wm_type="menu"),
        Match(wm_type="dropdown"),
        *_window_rule_ignore_float_rules(),
    ],
    no_reposition_rules=[Match(wm_type="desktop")],
    border_width=0,
    border_focus=ACCENT,
    border_normal=BORDER,
)

auto_fullscreen = True
auto_minimize = True
bring_front_click = "floating_only"
cursor_warp = True
dgroups_app_rules = []
floats_kept_above = False
# T37: keep "smart" (a global "focus" lets any app steal focus); tray clicks
# follow the clicked app's window in ui/tray.py instead.
focus_on_window_activation = "smart"
follow_mouse_focus = False
main = None

_WM_PAUSED = False


def _wm_toggle_pause(qtile):
    """Pause Qtile keybindings except Alt+Shift+p (GlazeWM parity)."""
    global _WM_PAUSED
    qtile.ungrab_keys()
    if _WM_PAUSED:
        for key in keys:
            qtile.grab_key(key)
        _WM_PAUSED = False
    else:
        qtile.grab_key(_WM_PAUSE_KEY)
        _WM_PAUSED = True
    return _WM_PAUSED


_WM_PAUSE_KEY = Key(
    [mod, "shift"], "p", lazy.function(_wm_toggle_pause),
    desc="Pause window-manager keybindings",
)


def _mouse_spotlight(qtile):
    """Double-press Alt+Ctrl+Space: dim the desktop around the pointer."""
    if mouse_spotlight is None:
        logger.warning("mouse_spotlight.py unavailable; spotlight disabled")
        return
    try:
        mouse_spotlight.toggle(qtile)
    except Exception:
        logger.exception("Mouse spotlight failed")


# A dedicated chord, not a bare Control_L grab: with swallow=False Qtile
# replays the modifier through XTEST (release/press/release), which leaves
# the held Ctrl logically released and breaks Ctrl+C/V/A on this host.
_MOUSE_SPOTLIGHT_KEY = Key(
    ["mod1", "control"], "space", lazy.function(_mouse_spotlight),
)


def _screen_ruler(qtile):
    """Win+Ctrl+Shift+M: click-to-measure ruler over all screens."""
    if screen_ruler is None:
        logger.warning("screen_ruler.py unavailable; ruler disabled")
        return
    try:
        screen_ruler.start(qtile)
    except Exception:
        logger.exception("Screen ruler failed")


_SCREEN_RULER_KEY = Key(
    ["mod4", "control", "shift"], "m", lazy.function(_screen_ruler),
)


keys = [
    # Focus: Alt + hjkl / wasd aliases, arrows (crosses monitor boundaries).
    # GlazeWM alt+h/a/left, alt+l/d/right, alt+k/w/up, alt+j/s/down.
    Key([mod], "h", lazy.function(_focus_direction, "left")),
    Key([mod], "a", lazy.function(_focus_direction, "left")),
    Key([mod], "Left", lazy.function(_focus_direction, "left")),
    Key([mod], "l", lazy.function(_focus_direction, "right")),
    Key([mod], "d", lazy.function(_focus_direction, "right")),
    Key([mod], "Right", lazy.function(_focus_direction, "right")),
    Key([mod], "k", lazy.function(_focus_direction, "up")),
    Key([mod], "w", lazy.function(_focus_direction, "up")),
    Key([mod], "Up", lazy.function(_focus_direction, "up")),
    Key([mod], "j", lazy.function(_focus_direction, "down")),
    Key([mod], "s", lazy.function(_focus_direction, "down")),
    Key([mod], "Down", lazy.function(_focus_direction, "down")),

    # Move window: Alt+Shift + hjkl / wasd / arrows, plus Win+Shift+Arrow to
    # move the focused window to the spatial neighbor monitor.
    Key([mod, "shift"], "h", lazy.function(_move_window_direction, "left")),
    Key([mod, "shift"], "a", lazy.function(_move_window_direction, "left")),
    Key([mod, "shift"], "Left", lazy.function(_move_window_direction, "left")),
    Key([mod, "shift"], "l", lazy.function(_move_window_direction, "right")),
    Key([mod, "shift"], "d", lazy.function(_move_window_direction, "right")),
    Key([mod, "shift"], "Right", lazy.function(_move_window_direction, "right")),
    Key(["mod4", "shift"], "Left", lazy.function(_move_window_to_other_monitor, -1)),
    Key(["mod4", "shift"], "Right", lazy.function(_move_window_to_other_monitor, 1)),
    Key([mod, "shift"], "k", lazy.function(_move_window_direction, "up")),
    Key([mod, "shift"], "w", lazy.function(_move_window_direction, "up")),
    Key([mod, "shift"], "Up", lazy.function(_move_window_direction, "up")),
    Key([mod, "shift"], "j", lazy.function(_move_window_direction, "down")),
    Key([mod, "shift"], "s", lazy.function(_move_window_direction, "down")),
    Key([mod, "shift"], "Down", lazy.function(_move_window_direction, "down")),

    # Resize: 2 percentage points per press.
    Key([mod], "u", lazy.function(_resize_width, -2)),
    Key([mod], "p", lazy.function(_resize_width, 2)),
    Key([mod], "o", lazy.function(_resize_height, 2)),
    Key([mod], "i", lazy.function(_resize_height, -2)),
    KeyChord([mod], "r", mode=True, name="resize", submappings=[
        Key([], "h", lazy.function(_resize_width, -2)),
        Key([], "a", lazy.function(_resize_width, -2)),
        Key([], "Left", lazy.function(_resize_width, -2)),
        Key([], "l", lazy.function(_resize_width, 2)),
        Key([], "d", lazy.function(_resize_width, 2)),
        Key([], "Right", lazy.function(_resize_width, 2)),
        Key([], "k", lazy.function(_resize_height, 2)),
        Key([], "s", lazy.function(_resize_height, 2)),
        Key([], "Up", lazy.function(_resize_height, 2)),
        Key([], "j", lazy.function(_resize_height, -2)),
        Key([], "w", lazy.function(_resize_height, -2)),
        Key([], "Down", lazy.function(_resize_height, -2)),
        Key([], "Escape", lazy.ungrab_chord()),
        Key([], "Return", lazy.ungrab_chord()),
        Key([mod], "r", lazy.ungrab_chord()),
    ]),

    # Window actions. Close is Alt+q (GlazeWM) and Super+q; Super+w is the
    # GlazeWM alt+w focus-up alias, so it no longer closes.
    Key([mod], "v", lazy.layout.toggle_split()),
    Key([mod], "t", lazy.function(_win_toggle_float)),
    Key([mod], "f", lazy.function(_win_fullscreen)),
    Key([mod], "m", lazy.function(_win_minimize)),
    Key([mod], "q", lazy.function(_win_close)),
    Key(["mod4"], "q", lazy.function(_win_close)),
    Key(["mod4"], "w", lazy.function(_focus_direction, "up")),
    _WM_PAUSE_KEY,

    # Applications and launcher.
    Key([mod], "Return", lazy.spawn("kitty")),
    Key([mod], "e", lazy.spawn("thunar")),
    Key([mod], "c", lazy.spawn("code")),
    Key([mod], "b", lazy.spawn("thorium-browser-avx2")),

    # Groups 1-9, plus the extra parsec group.
    *[Key([mod], str(i),
          lazy.function(_switch_workspace, str(i))) for i in range(1, 10)],
    *[Key([mod, "shift"], str(i),
          lazy.function(_win_togroup, str(i))) for i in range(1, 10)],
    Key([mod], "0", lazy.function(_switch_workspace, "parsec")),
    Key([mod, "shift"], "0", lazy.function(_win_togroup, "parsec")),

    # Alt+Tab cursor-monitor thumbnail switcher, Win+Alt+Tab all-monitor union,
    # Win+Tab task view, Win+D toggle, keep-above, power menu.
    Key([mod], "Tab", lazy.function(_alt_tab_next)),
    Key([mod, "shift"], "Tab", lazy.function(_alt_tab_previous)),
    Key(["mod4", mod], "Tab", lazy.function(_alt_tab_next_pair)),
    _MOUSE_SPOTLIGHT_KEY,  # double-press Alt+Ctrl+Space: pointer spotlight
    _SCREEN_RULER_KEY,  # Win+Ctrl+Shift+M: click-to-measure screen ruler
    Key(["mod4"], "Tab", lazy.function(_task_view)),
    Key(["mod4"], "d", lazy.function(_toggle_show_desktop)),
    Key(["mod4", "control"], "d", lazy.function(_toggle_show_desktop)),
    Key(["mod4"], "r", lazy.spawn("rofi -show combi")),
    Key(["mod4", "control"], "t", lazy.function(_win_toggle_keep_above)),
    Key(["mod4"], "x", lazy.function(_show_power_menu)),
    Key(["mod4"], "l", lazy.spawn("light-locker-command -l")),

    # Media and brightness keys (OSD).
    Key([], "XF86AudioRaiseVolume", lazy.function(_osd_volume, 5)),
    Key([], "XF86AudioLowerVolume", lazy.function(_osd_volume, -5)),
    Key([], "XF86AudioMute", lazy.function(_osd_mute)),
    Key([], "XF86MonBrightnessUp", lazy.function(_osd_brightness, 5)),
    Key([], "XF86MonBrightnessDown", lazy.function(_osd_brightness, -5)),
    # Screenshot: Print opens the flameshot capture GUI; the tray daemon
    # starts from startup_once after the StatusNotifier watcher appears.
    Key([], "Print", lazy.spawn("flameshot gui")),

    # Config lifecycle.
    Key([mod, "control"], "r", lazy.reload_config()),
    Key([mod, "control"], "q", lazy.shutdown()),
]

mouse = [
    Drag([mod], "Button1", lazy.function(_drag_set_position_floating),
         start=lazy.window.get_position()),
    Drag([mod], "Button3", lazy.function(_drag_set_size_floating),
         start=lazy.function(_drag_start_size)),
    Click([mod], "Button2", lazy.window.bring_to_front()),
]


def _autostart_selftest():
    """Offline checks: tray apps wait (bounded) for the SNI watcher."""
    state = {"calls": 0}

    def probe():
        state["calls"] += 1
        if state["calls"] == 3:
            return "org.kde.StatusNotifierWatcher"
        return None

    now = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    watcher, error = _wait_for_status_notifier_watcher(
        1.0, interval=0.1, probe=probe, clock=lambda: now[0], sleep=sleep)
    assert watcher == "org.kde.StatusNotifierWatcher" and error is None
    assert state["calls"] == 3 and sleeps == [0.1, 0.1], (state, sleeps)

    now[0] = 0.0
    sleeps.clear()
    calls = []
    watcher, error = _wait_for_status_notifier_watcher(
        0.15, interval=0.1, probe=lambda: calls.append(1) or None,
        clock=lambda: now[0], sleep=sleep)
    assert watcher is None and error is None
    assert len(calls) == 3 and len(sleeps) == 2, (calls, sleeps)
    assert abs(sleeps[0] - 0.1) < 1e-9 and abs(sleeps[1] - 0.05) < 1e-9, sleeps

    events = []
    warnings = []
    _spawn_tray_apps_when_ready(
        apps=["nm-tray", "flameshot"],
        probe=lambda: events.append("probe") or "org.kde.StatusNotifierWatcher",
        spawn=lambda argv: events.append(("spawn", tuple(argv))),
        warn=lambda msg, *args: warnings.append(msg % args))
    assert events == [
        "probe", ("spawn", ("nm-tray",)), ("spawn", ("flameshot",)),
    ], events
    assert not warnings

    events.clear()
    _spawn_tray_apps_when_ready(
        apps=["nm-tray"], timeout=0.0,
        probe=lambda: events.append("probe") or None,
        spawn=lambda argv: events.append(("spawn", tuple(argv))),
        warn=lambda msg, *args: warnings.append(msg % args))
    assert events == ["probe", ("spawn", ("nm-tray",))], events
    assert len(warnings) == 1 and "anyway" in warnings[0], warnings

    events.clear()
    warnings.clear()

    def broken_probe():
        events.append("probe")
        raise RuntimeError("no bus")

    _spawn_tray_apps_when_ready(
        apps=["nm-tray"], timeout=0.0, probe=broken_probe,
        spawn=lambda argv: events.append(("spawn", tuple(argv))),
        warn=lambda msg, *args: warnings.append(msg % args))
    assert events == ["probe", ("spawn", ("nm-tray",))], events
    assert len(warnings) == 1 and "no bus" in warnings[0], warnings

    import inspect

    autostart_src = inspect.getsource(_autostart)
    assert "_start_tray_apps()" in autostart_src
    assert 'for app in ("nm-tray", "flameshot")' not in autostart_src
    starter_src = inspect.getsource(_start_tray_apps)
    assert "daemon=True" in starter_src
    assert "_spawn_tray_apps_when_ready" in starter_src
    xprofile = os.path.join(_CONFIG_DIR, "configs", "xprofile")
    if os.path.exists(xprofile):
        with open(xprofile, encoding="utf-8") as fh:
            xprofile_src = fh.read()
        assert "nm-tray" not in xprofile_src, "xprofile still owns nm-tray"
        assert "flameshot" not in xprofile_src, "xprofile still owns flameshot"
    return True


if __name__ == "__main__":
    from tests.config_selftest import main
    main(globals())
    _autostart_selftest()

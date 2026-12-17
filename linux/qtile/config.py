"""Qtile 0.37.1 X11 config: GlazeWM-style Alt keymap, alternating Bsp layout,
pcmanfm-qt desktop handling, MRU Alt+Tab, Win+D and standalone startup.
"""

import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

import cairocffi

from libqtile import bar, hook, layout, widget
from libqtile.config import Click, Drag, Group, Key, KeyChord, Match, Screen
from libqtile.lazy import lazy
from libqtile.layout.floating import Floating
from libqtile.log_utils import logger
from libqtile.widget import base as widget_base
from libqtile.widget.tasklist import TaskList as _TaskList

try:
    from qtile_extras import widget as extra
except Exception:  # qtile-extras is optional; core widgets still work
    extra = None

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

try:
    from xdg.IconTheme import getIconPath
except Exception:
    getIconPath = None

_CONFIG_DIR = (
    os.path.dirname(os.path.abspath(__file__))
    if "__file__" in globals()
    else os.path.expanduser("~/.config/qtile")
)
if _CONFIG_DIR and _CONFIG_DIR not in sys.path:
    sys.path.insert(0, _CONFIG_DIR)

try:
    from dock import DockWidget
except Exception:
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


# Palette (VISUAL_SPEC 3.1); bar alpha is applied through bar opacity.
BAR_BG = "#1a1714"
BAR_OPACITY = 0.93
TRANSPARENT = "#00000000"
PILL_BG = "#1a1714ee"
FG = "#f2eee8"
FG_DIM = "#b3aba0"
FG_MUTED = "#8a8276"
ACCENT = "#d2b48c"
SEL = "#3a3028"
HOVER = "#2f2822"
HAIR = "#3b332b"
BORDER = "#4a4035"
FONT = "JetBrainsMono Nerd Font"

HOME = os.path.expanduser("~")
BROWSER_HOME = "https://duckduckgo.com"

def _resolve_launch_icon():
    candidates = (
        "/usr/share/icons/AdwaitaLegacy/16x16/legacy/system-search.png",
        "/usr/share/icons/Adwaita/16x16/legacy/system-search.png",
        "/usr/share/icons/hicolor/16x16/apps/system-search.png",
    )
    for path in candidates:
        if os.path.isfile(path):
            return path
    if getIconPath is not None:
        try:
            path = getIconPath("system-search", size=16, extensions=["png"])
            if path and os.path.isfile(path):
                return path
        except Exception:
            pass
    return "system-search"


LAUNCH_ICON = _resolve_launch_icon()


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

mod = "mod1"  # Alt
_q = None
_desktops = []
_mru = []
_last_real = None
_show_desktop = {}
_power_menu = None
_task_menu_popup = None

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


def _is_desktop(win):
    return win is not None and _wm_type(win) == "desktop"


def _is_kept_above(win):
    try:
        return bool(getattr(win, "kept_above", False))
    except Exception:
        return False


def _real_window(qtile):
    win = qtile.current_window
    return win if win is not None and not _is_desktop(win) else None


def _keep_wallpaper_mapped():
    """Stand-in for the desktop window's hide(): never unmap the wallpaper."""


def _setup_desktop_window(qtile, win):
    """Track the desktop window and keep it mapped below every client.

    Hiding a group hides its member windows, and an unmapped wallpaper shows
    the black root window for a frame or two on every workspace switch (the
    blink). The desktop window therefore stays mapped: Qtile still moves it to
    the visible screen's group so stacking stays below all clients, but its
    hide() is a no-op.
    """
    if win is None or _wm_type(win) != "desktop":
        return
    if win not in _desktops:
        _desktops.append(win)
    try:
        win.can_steal_focus = False
        win.keep_below(True)
        win.move_to_bottom()
        if getattr(win, "minimized", False):
            win.minimized = False
        if getattr(win, "hidden", False):
            win.unhide()
    except Exception:
        logger.exception("desktop window setup failed")
    if getattr(win, "_wallpaper_pinned", False):
        return
    try:
        win.hide = _keep_wallpaper_mapped
        win._wallpaper_pinned = True
    except Exception:
        logger.exception("desktop window pin failed")
    if qtile is not None:
        try:
            qtile.call_later(0, _sync_desktops, qtile)
        except Exception:
            pass


@hook.subscribe.group_window_add
def _on_group_window_add(group, win):
    global _q
    try:
        _q = group.qtile
    except Exception:
        pass
    if not _is_desktop(win) or win in _desktops:
        return
    _setup_desktop_window(_q or _current_qtile(win), win)


@hook.subscribe.focus_change
def _on_focus_change():
    global _last_real
    qtile = _current_qtile()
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


@hook.subscribe.startup
def _on_startup():
    _on_config_ready()


@hook.subscribe.startup_complete
def _on_startup_complete():
    _on_config_ready()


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


@hook.subscribe.group_window_add
def _on_taskbar_group_window_add(group, win):
    qtile = getattr(group, "qtile", None) or _current_qtile(group)
    _restack_taskbars(qtile)
    if qtile is not None:
        try:
            qtile.call_later(0.05, _restack_taskbars, qtile)
        except Exception:
            pass


@hook.subscribe.client_managed
def _on_taskbar_client_managed(win):
    qtile = getattr(win, "qtile", None) or _current_qtile(win)
    _restack_taskbars(qtile)
    if qtile is not None:
        try:
            qtile.call_later(0.05, _restack_taskbars, qtile)
        except Exception:
            pass


@hook.subscribe.focus_change
def _on_taskbar_focus_change():
    _restack_taskbars(_current_qtile())


@hook.subscribe.current_screen_change
def _on_taskbar_current_screen_change():
    _restack_taskbars(_current_qtile())


@hook.subscribe.setgroup
def _on_taskbar_setgroup():
    _restack_taskbars(_current_qtile())


@hook.subscribe.startup
def _on_taskbar_startup():
    _restack_taskbars(_current_qtile())


@hook.subscribe.startup_complete
def _on_taskbar_startup_complete():
    _restack_taskbars(_current_qtile())


@hook.subscribe.screens_reconfigured
def _on_taskbar_screens_reconfigured():
    qtile = _current_qtile()
    if qtile is None:
        return
    _restack_taskbars(qtile)
    try:
        qtile.call_later(0.05, _restack_taskbars, qtile)
    except Exception:
        pass


def _spawn(argv):
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        logger.exception("autostart failed: %s", argv)


@hook.subscribe.startup_once
def _autostart():
    _spawn(["pcmanfm-qt", "--desktop"])
    _spawn(["picom", "--config", os.path.join(HOME, ".config/picom/picom.conf")])
    _spawn(["dunst"])
    if os.path.exists("/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1"):
        _spawn(["/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1"])
    _spawn(["xsettingsd"])
    if shutil.which("lxqt-config-input"):
        _spawn(["lxqt-config-input", "--load-touchpad"])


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


def _win_kill(qtile):
    win = _real_window(qtile)
    if win is not None:
        win.kill()


def _win_close(qtile):
    win = _real_window(qtile)
    if win is not None:
        win.kill()


def _win_toggle_float(qtile):
    win = _real_window(qtile)
    if win is None:
        return
    was_floating = bool(win.floating)
    win.toggle_floating()
    if not was_floating:
        try:
            win.center()
        except Exception:
            logger.exception("centering floating window failed")


def _win_fullscreen(qtile):
    win = _real_window(qtile)
    if win is not None:
        win.toggle_fullscreen()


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
                return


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
    bar_x = float(getattr(bar, "x", 0) or 0)
    bar_y = float(getattr(bar, "y", 0) or 0)
    bar_w = float(getattr(bar, "width", 0) or 0)
    bar_h = float(getattr(bar, "height", 0) or 0)
    current_screen = getattr(qtile, "current_screen", None)
    bar_screen = getattr(bar, "screen", None)
    screen = bar_screen if bar_screen is not None else current_screen
    sx = float(getattr(screen, "x", 0) or 0)
    sy = float(getattr(screen, "y", 0) or 0)
    sw = float(getattr(screen, "width", 0) or 0)
    sh = float(getattr(screen, "height", 0) or 0)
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
    origin_x = float(getattr(origin, "x", 0) or 0)
    origin_y = float(getattr(origin, "y", 0) or 0)
    return int(round(abs_x - origin_x)), int(round(abs_y - origin_y))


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
        item_style = dict(
            font=FONT,
            fontsize=11,
            foreground=FG,
            foreground_highlighted=BAR_BG,
            highlight=ACCENT,
            highlight_method="block",
        )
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
                    **item_style,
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
        anchor_x = px
        if anchor_x is None:
            bar_x = float(getattr(bar, "x", 0) or 0)
            bar_w = float(getattr(bar, "width", 0) or 0)
            anchor_x = bar_x + bar_w / 2.0
        menu_x, menu_y = _task_menu_position(bar, qtile, anchor_x, menu_w, menu_h)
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
    if getattr(group, "screen", None) is not None:
        # Another screen owns this member: never swap groups silently.
        logger.warning(
            "workspace %s member %s is mapped on another screen", base, group.name
        )
        return
    try:
        try:
            screen.set_group(group, save_prev=False, warp=False)
        except TypeError:
            screen.set_group(group)
    except Exception:
        logger.exception("switching workspace %s failed", base)


def _switch_group(qtile, name):
    """Compatibility alias for the paired workspace switcher."""
    _switch_workspace(qtile, name)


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
    if target_name not in WORKSPACE_BASES and not target_name.endswith("b"):
        target_name = base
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


def _alt_tab_next(qtile):
    if switcher is None:
        _alt_tab_rofi_fallback()
        return
    try:
        switcher.next(qtile, mru=_mru)
    except Exception:
        logger.exception("Alt+Tab next failed; falling back to rofi window")
        _alt_tab_rofi_fallback()


def _alt_tab_previous(qtile):
    if switcher is None:
        _alt_tab_rofi_fallback()
        return
    try:
        switcher.previous(qtile, mru=_mru)
    except Exception:
        logger.exception("Alt+Tab previous failed; falling back to rofi window")
        _alt_tab_rofi_fallback()


def _alt_tab_next_pair(qtile):
    if switcher is None:
        _alt_tab_rofi_fallback()
        return
    try:
        switcher.next(qtile, mru=_mru, all_monitors=True)
    except Exception:
        logger.exception("Win+Alt+Tab all-monitor switcher failed; falling back to rofi")
        _alt_tab_rofi_fallback()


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
        item_style = dict(
            font=FONT,
            fontsize=11,
            foreground=FG,
            foreground_highlighted=BAR_BG,
            highlight=ACCENT,
            highlight_method="block",
        )
        items = [
            PopupMenuItem(
                text="Lock",
                mouse_callbacks={"Button1": lazy.spawn("loginctl lock-session")},
                **item_style,
            ),
            PopupMenuItem(
                text="Suspend",
                mouse_callbacks={"Button1": lazy.spawn("systemctl suspend")},
                **item_style,
            ),
            PopupMenuItem(
                text="Reboot",
                mouse_callbacks={"Button1": lazy.spawn("systemctl reboot")},
                **item_style,
            ),
            PopupMenuItem(
                text="Power off",
                mouse_callbacks={"Button1": lazy.spawn("systemctl poweroff")},
                **item_style,
            ),
            PopupMenuItem(
                text="Log out",
                mouse_callbacks={"Button1": lazy.shutdown()},
                **item_style,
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


def _desktop_screen(qtile, win):
    screens = list(getattr(qtile, "screens", []) or [])
    if not screens:
        return getattr(qtile, "current_screen", None)
    try:
        x, y, width, height = _virtual_geom(qtile) or _geom(win)
    except Exception:
        return getattr(qtile, "current_screen", None)
    best = None
    best_area = -1
    for screen in screens:
        try:
            sx, sy = screen.x, screen.y
            sw, sh = screen.width, screen.height
        except Exception:
            continue
        overlap_x = max(0, min(x + width, sx + sw) - max(x, sx))
        overlap_y = max(0, min(y + height, sy + sh) - max(y, sy))
        area = overlap_x * overlap_y
        if area > best_area:
            best_area = area
            best = screen
    return best or getattr(qtile, "current_screen", None)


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


def _desktop_stack_plan(stack, desktop_ids):
    """Return (desktop_wid, sibling_wid) restacks that put desktops at the bottom.

    ``stack`` is the root QueryTree order (bottom to top). Qtile's layer API only
    reorders windows inside their own group, so a union desktop pinned on one
    screen can stay above clients of the other screen's group; every desktop
    with a non-desktop window below it is restacked below the lowest one.
    """
    desktops = {int(wid) for wid in desktop_ids}
    stack = [int(wid) for wid in stack]
    rest = [wid for wid in stack if wid not in desktops]
    if not rest:
        return []
    bottom = rest[0]
    actions = []
    seen_window = False
    for wid in stack:
        if wid in desktops:
            if seen_window:
                actions.append((wid, bottom))
        else:
            seen_window = True
    return actions


def _lower_desktops(qtile, stack=None):
    """Force every managed desktop below all other windows in the X stack."""
    if qtile is None or not _desktops:
        return
    try:
        if stack is None:
            root = getattr(getattr(qtile, "core", None), "_root", None)
            query_tree = getattr(root, "query_tree", None)
            if not callable(query_tree):
                return
            stack = [int(wid) for wid in (query_tree() or ())]
        if not stack:
            return
        windows_map = getattr(qtile, "windows_map", None) or {}
        desktop_wids = []
        for win in list(_desktops):
            wid = getattr(getattr(win, "window", None), "wid", None)
            if wid is None or int(wid) not in windows_map:
                continue
            desktop_wids.append(int(wid))
        actions = _desktop_stack_plan(stack, desktop_wids)
        if not actions:
            return
        import xcffib.xproto as xproto
        for wid, sibling in actions:
            xwindow = getattr(windows_map.get(wid), "window", None)
            if xwindow is None:
                continue
            xwindow.configure(stackmode=xproto.StackMode.Below, sibling=sibling)
    except Exception:
        logger.debug("desktop lowering failed", exc_info=True)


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
    _X11Window._taskbar_restack_hook = _restack_taskbars
    if not getattr(_X11Window.change_layer, "_taskbar_restack_wrapped", False):
        _orig_change_layer = _X11Window.change_layer

        def _change_layer(self, *args, **kwargs):
            result = _orig_change_layer(self, *args, **kwargs)
            hook_fn = getattr(type(self), "_taskbar_restack_hook", None)
            if callable(hook_fn):
                hook_fn(getattr(self, "qtile", None))
            return result

        _change_layer._taskbar_restack_wrapped = True
        _X11Window.change_layer = _change_layer
    if not getattr(_X11Window.bring_to_front, "_taskbar_restack_wrapped", False):
        _orig_bring_to_front = _X11Window.bring_to_front

        def _bring_to_front(self, *args, **kwargs):
            result = _orig_bring_to_front(self, *args, **kwargs)
            hook_fn = getattr(type(self), "_taskbar_restack_hook", None)
            if callable(hook_fn):
                hook_fn(getattr(self, "qtile", None))
            return result

        _bring_to_front._taskbar_restack_wrapped = True
        _X11Window.bring_to_front = _bring_to_front
    if not getattr(_X11Window.unhide, "_taskbar_restack_wrapped", False):
        _orig_unhide = _X11Window.unhide

        def _unhide(self, *args, **kwargs):
            result = _orig_unhide(self, *args, **kwargs)
            hook_fn = getattr(type(self), "_taskbar_restack_hook", None)
            if callable(hook_fn):
                hook_fn(getattr(self, "qtile", None))
            return result

        _unhide._taskbar_restack_wrapped = True
        _X11Window.unhide = _unhide


_install_taskbar_restack_hooks()


# T135 Win+D ignore rules, mirroring the Windows win-d-per-monitor mod: skip
# topmost windows without a titlebar (popups/OSDs) and a small class/title
# ignore list. Only managed client windows reach _skip_show_desktop: the dock
# (Qtile bar) and the screen ruler are Qtile Internal windows (no WM_CLASS, no
# WM_NAME) and the pointer spotlight is
# override-redirect, so Win+D never sees them. The entries below are the real
# identifiers this tree sets on windows that can be managed.
SHOW_DESKTOP_IGNORE_CLASSES = (
    "gsimplecal",  # Clock calendar popup, see _is_gsimplecal_window
)
SHOW_DESKTOP_IGNORE_TITLES = (
    "qtile-mouse-spotlight",  # mouse_spotlight.WINDOW_NAME
)
SHOW_DESKTOP_POPUP_TYPES = frozenset({
    "dock", "toolbar", "utility", "splash", "menu", "dropdown", "tooltip",
    "notification", "combo", "dnd",
})


def _show_desktop_title(win):
    name = getattr(win, "name", None)
    if not name:
        name = _window_info(win).get("name")
    return str(name or "").strip()


def _show_desktop_classes(win):
    value = None
    getter = getattr(win, "get_wm_class", None)
    if callable(getter):
        try:
            value = getter()
        except Exception:
            value = None
    if value is None:
        value = getattr(win, "wm_class", None)
    if isinstance(value, str):
        value = (value,)
    return tuple(
        str(item).strip().lower() for item in (value or ()) if str(item).strip()
    )


def _show_desktop_ignored(win):
    classes = _show_desktop_classes(win)
    if any(cls in SHOW_DESKTOP_IGNORE_CLASSES for cls in classes):
        return True
    title = _show_desktop_title(win).lower()
    return any(entry in title for entry in SHOW_DESKTOP_IGNORE_TITLES)


def _show_desktop_popup(win):
    """Topmost or override-redirect window with no titlebar (popup/OSD)."""
    if getattr(win, "override_redirect", False):
        return True
    if _wm_type(win) in SHOW_DESKTOP_POPUP_TYPES:
        return True
    return _is_kept_above(win) and not _show_desktop_title(win)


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


def _show_desktop_key(qtile, screen):
    screens = list(getattr(qtile, "screens", None) or ())
    try:
        return ("screen", screens.index(screen))
    except (ValueError, AttributeError):
        pass
    index = getattr(screen, "index", None)
    if index is not None:
        return ("screen", int(index))
    return ("screen", id(screen))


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
    key = _show_desktop_key(qtile, screen) if screen is not None else group.name
    record = _show_desktop.pop(key, None)
    if record is not None:
        prev_group, saved = record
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
        for win, was_floating, geom in saved:
            try:
                prev_windows = getattr(prev_group, "windows", None)
                if prev_windows is not None and win not in prev_windows:
                    continue
                win.minimized = False
                if getattr(win, "hidden", False):
                    win.unhide()
                if was_floating:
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
        was_floating = bool(win.floating)
        geom = _geom(win) if was_floating else None
        saved.append((win, was_floating, geom))
        try:
            win.minimized = True
        except Exception:
            logger.exception("Win+D minimize failed")
    _show_desktop[key] = (group, saved)


class PillSpacer(widget.Spacer):
    """Transparent stretch spacer that still repaints its slice of the pill."""

    def draw(self):
        try:
            self.drawer.clear(TRANSPARENT)
        except Exception:
            pass
        try:
            self.draw_at_default_position()
        except Exception:
            pass


SHOW_DESKTOP_STRIP_WIDTH = 12


class ShowDesktopStrip(widget_base._Widget):
    """12px screen-edge click strip that toggles show desktop on its screen."""

    def __init__(self, **config):
        config.setdefault("name", "show_desktop_strip")
        super().__init__(SHOW_DESKTOP_STRIP_WIDTH, **config)
        self._hovering = False

    def mouse_enter(self, x, y):
        self._hovering = True
        self._request_draw()

    def mouse_leave(self, x, y):
        self._hovering = False
        self._request_draw()

    def _request_draw(self):
        bar_like = getattr(self, "bar", None)
        draw = getattr(bar_like, "draw", None)
        if callable(draw):
            try:
                draw()
            except Exception:
                pass

    def button_press(self, x, y, button):
        if button != 1:
            return
        qtile = getattr(self, "qtile", None)
        bar_like = getattr(self, "bar", None)
        screen = getattr(bar_like, "screen", None)
        _toggle_show_desktop(qtile, screen=screen)

    def draw(self):
        try:
            self.drawer.clear(TRANSPARENT)
        except Exception:
            pass
        try:
            ctx = self.drawer.ctx
        except Exception:
            return
        try:
            width = max(1, int(self.width))
            height = max(1, int(self.height))
            if self._hovering:
                self.drawer.set_source_rgb(HOVER)
                ctx.rectangle(0, 0, width, height)
                ctx.fill()
            self.drawer.set_source_rgb(ACCENT if self._hovering else HAIR)
            ctx.rectangle(0, 4, 1, max(1, height - 8))
            ctx.fill()
        except Exception:
            pass


class FloatingPillBar(bar.Bar):
    """Full-width transparent bar window painting one centered floating pill.

    Widgets tile the full bar width so the bar keeps correct full-screen
    geometry for layout/tests, but only pixels inside the content-sized pill
    are visible. Auto-hide hides the bar window when the pointer leaves and
    reveals it from the bottom-edge hot zone; bar.fullsize/reserve stay intact.
    """

    EXTRA_DEFAULTS = [
        ("pill_background", PILL_BG, "Floating pill fill colour."),
        ("pill_border", HAIR, "Floating pill border colour."),
        ("pill_border_width", 1, "Floating pill border width in pixels."),
        ("pill_inset_x", 12, "Minimum transparent gap at the screen sides."),
        ("pill_inset_y", 1, "Transparent gap above/below the floating pill."),
        ("pill_radius", 18, "Floating pill corner radius."),
        ("pill_padding_x", 14, "Horizontal padding inside the pill ends."),
        ("pill_gap", 22, "Minimum gap between left, centre and right clusters."),
        ("pill_min_ratio", 0.72, "Minimum pill width as a fraction of the bar length."),
        ("auto_hide", True, "Hide the bar window when the pointer leaves."),
        ("hide_delay", 0.55, "Seconds after pointer leaves before hiding."),
        ("hot_zone", 8, "Bottom edge reveal zone in pixels."),
        ("poll_interval", 0.08, "Pointer polling interval while auto-hiding."),
        ("idle_poll_interval", 0.25, "Pointer polling interval while hidden away from the hot zone."),
        ("approach_zone", 120, "Pixels above the hot zone that restore fast pointer polling."),
    ]

    def __init__(self, widgets, size, **config):
        super().__init__(widgets, size, **config)
        self.add_defaults(self.EXTRA_DEFAULTS)
        self._pill_rect = (0, 0, 0, 0)
        self._poll_handle = None
        self._poll_started = False
        self._hidden = False
        self._hide_deadline = None
        self._poll_fast = True
        self._finalized = False

    def _configure(self, qtile, screen, reconfigure=False):
        super()._configure(qtile, screen, reconfigure)
        _restack_taskbars(qtile)
        if self.auto_hide and not self._poll_started:
            self._poll_started = True
            self._schedule_poll(0.12)

    def set_layer(self):
        super().set_layer()
        _restack_taskbars(getattr(self, "qtile", None))

    def finalize(self):
        self._finalized = True
        if self._poll_handle is not None:
            try:
                self._poll_handle.cancel()
            except Exception:
                pass
            self._poll_handle = None
        super().finalize()

    # -------------------------------------------------------------- pill drawing
    @staticmethod
    def _rounded_rect(ctx, x, y, width, height, radius):
        radius = max(0.0, min(float(radius), width / 2.0, height / 2.0))
        ctx.new_path()
        ctx.new_sub_path()
        if radius <= 0:
            ctx.rectangle(x, y, width, height)
            return
        ctx.arc(x + width - radius, y + radius, radius, -math.pi / 2.0, 0.0)
        ctx.arc(x + width - radius, y + height - radius, radius, 0.0, math.pi / 2.0)
        ctx.arc(x + radius, y + height - radius, radius, math.pi / 2.0, math.pi)
        ctx.arc(x + radius, y + radius, radius, math.pi, 3.0 * math.pi / 2.0)
        ctx.close_path()

    def _configure_widget(self, widget):
        ok = super()._configure_widget(widget)
        if ok:
            self._wrap_widget_drawer(widget)
        return ok

    def _wrap_widget_drawer(self, widget):
        drawer = getattr(widget, "drawer", None)
        if drawer is None or getattr(drawer, "_pill_wrapped", False):
            return
        orig_draw = drawer.draw

        def wrapped(*args, **kwargs):
            try:
                self._paint_pill_underlay(widget, drawer, args, kwargs)
            except Exception:
                logger.debug("FloatingPillBar: pill underlay failed", exc_info=True)
            return orig_draw(*args, **kwargs)

        try:
            drawer.draw = wrapped
            drawer._pill_wrapped = True
        except Exception:
            logger.debug("FloatingPillBar: could not wrap widget drawer", exc_info=True)

    def _paint_pill_underlay(self, widget, drawer, args, kwargs):
        px, py, pw, ph = self._pill_rect
        if pw <= 0 or ph <= 0:
            return
        ctx = getattr(drawer, "ctx", None)
        if ctx is None:
            return
        offx = kwargs.get("offsetx", args[0] if len(args) > 0 else getattr(widget, "offsetx", 0))
        width = kwargs.get("width", args[2] if len(args) > 2 else None)
        if width is None:
            width = getattr(widget, "width", 0)
        height = kwargs.get("height", args[3] if len(args) > 3 else None)
        if height is None:
            height = getattr(widget, "height", self.height)
        if width <= 0 or height <= 0:
            return
        local_x = float(px) - float(offx)
        ctx.save()
        try:
            ctx.new_path()
            ctx.rectangle(0.0, 0.0, float(width), float(height))
            ctx.clip()
            ctx.set_operator(cairocffi.OPERATOR_DEST_OVER)
            self._rounded_rect(ctx, local_x, float(py), float(pw), float(ph),
                               float(self.pill_radius))
            drawer.set_source_rgb(self.pill_background)
            ctx.fill()
            bw = float(self.pill_border_width or 0)
            if bw > 0 and self.pill_border:
                inset = bw / 2.0
                self._rounded_rect(ctx, local_x + inset, float(py) + inset,
                                   max(0.0, float(pw) - bw), max(0.0, float(ph) - bw),
                                   max(0.0, float(self.pill_radius) - inset))
                drawer.set_source_rgb(self.pill_border)
                ctx.set_line_width(bw)
                ctx.stroke()
        finally:
            ctx.restore()

    # -------------------------------------------------------------- pill layout
    @staticmethod
    def _widget_width(w):
        try:
            return max(0, int(w.length))
        except Exception:
            return 0

    def _resize(self, length, widgets):
        if not self.horizontal or not widgets:
            return super()._resize(length, widgets)
        by_role = {}
        for w in widgets:
            role = getattr(w, "_pill_role", None)
            if role:
                by_role.setdefault(role, []).append(w)
        if not all(r in by_role for r in ("lead", "gap1", "gap2", "trail")):
            return super()._resize(length, widgets)
        try:
            lead = by_role["lead"][0]
            gap1 = by_role["gap1"][0]
            gap2 = by_role["gap2"][0]
            trail = by_role["trail"][0]
            i_lead = widgets.index(lead)
            i_gap1 = widgets.index(gap1)
            i_gap2 = widgets.index(gap2)
            i_trail = widgets.index(trail)
            left_group = widgets[i_lead + 1:i_gap1]
            center_group = widgets[i_gap1 + 1:i_gap2]
            right_group = widgets[i_gap2 + 1:i_trail]
        except Exception:
            return super()._resize(length, widgets)

        left_w = sum(self._widget_width(w) for w in left_group)
        center_w = sum(self._widget_width(w) for w in center_group)
        right_w = sum(self._widget_width(w) for w in right_group)
        content_w = left_w + center_w + right_w
        length = int(length)
        pad = max(0, int(round(float(self.pill_padding_x))))
        gap_min = max(0, int(round(float(self.pill_gap))))
        inset_x = max(0, int(round(float(self.pill_inset_x))))
        inset_y = max(0, int(round(float(self.pill_inset_y))))
        max_w = max(1, length - 2 * inset_x)
        imbalance = abs(right_w - left_w)
        desired = max(1, content_w + 2 * pad + 2 * gap_min + imbalance)
        try:
            min_ratio = float(self.pill_min_ratio)
        except Exception:
            min_ratio = 0.0
        min_ratio = max(0.0, min(1.0, min_ratio))
        min_width = int(round(float(length) * min_ratio))
        if min_width > desired:
            desired = min_width
        pill_w = min(max_w, desired)
        if content_w + 2 * pad > pill_w:
            pad = max(0, (pill_w - content_w) // 2)
        gap = max(0, (pill_w - 2 * pad - content_w) // 2)
        x0 = int(round((float(length) - float(pill_w)) / 2.0))
        x0 = max(inset_x, min(x0, max(0, length - inset_x - pill_w)))
        pill_y = inset_y
        pill_h = max(1, int(self.height) - 2 * inset_y)
        self._pill_rect = (x0, pill_y, pill_w, pill_h)

        def place(group, start):
            cur = int(start)
            for w in group:
                w.offsetx = cur
                w.offsety = int(self.border_width[0])
                cur += self._widget_width(w)
            return cur

        left_x = x0 + pad
        left_end = left_x + left_w
        center_x = (length - center_w) // 2
        right_x = x0 + pill_w - pad - right_w
        if center_x < left_end + 2 or right_x < center_x + center_w + 2:
            center_x = left_end + gap
            right_x = max(center_x + center_w + gap, x0 + pill_w - pad - right_w)
        center_end = center_x + center_w
        right_end = right_x + right_w
        if right_end > length:
            right_x = max(center_end, length - right_w)
            right_end = right_x + right_w

        left_end = place(left_group, left_x)
        center_end = place(center_group, center_x)
        right_end = place(right_group, right_x)

        lead.offsetx = 0
        lead.offsety = int(self.border_width[0])
        lead.length = max(0, left_x)
        gap1.offsetx = left_end
        gap1.offsety = int(self.border_width[0])
        gap1.length = max(0, center_x - left_end)
        gap2.offsetx = center_end
        gap2.offsety = int(self.border_width[0])
        gap2.length = max(0, right_x - center_end)
        trail.offsetx = right_end
        trail.offsety = int(self.border_width[0])
        trail.length = max(0, length - right_end)
        edge_widgets = widgets[i_trail + 1:]
        edge_w = sum(self._widget_width(w) for w in edge_widgets)
        edge_x = max(right_end, int(length) - edge_w)
        trail.length = max(0, edge_x - right_end)
        cur = edge_x
        for w in edge_widgets:
            w.offsetx = cur
            w.offsety = int(self.border_width[0])
            cur += self._widget_width(w)

    # -------------------------------------------------------------- auto-hide
    def _schedule_poll(self, delay):
        if self._finalized or not self.auto_hide:
            return
        qtile = getattr(self, "qtile", None)
        if qtile is None:
            return
        try:
            if self._poll_handle is not None:
                self._poll_handle.cancel()
            self._poll_handle = qtile.call_later(max(0.02, float(delay)), self._poll_tick)
        except Exception:
            logger.debug("FloatingPillBar: poll schedule failed", exc_info=True)

    def _poll_delay(self):
        fast = max(0.02, float(self.poll_interval))
        if self._poll_fast:
            return fast
        return max(fast, float(self.idle_poll_interval))

    def _poll_tick(self):
        self._poll_handle = None
        if self._finalized:
            return
        try:
            self._update_auto_hide()
        except Exception:
            logger.debug("FloatingPillBar: auto-hide tick failed", exc_info=True)
        self._schedule_poll(self._poll_delay())

    def _update_auto_hide(self):
        if not self.auto_hide or self.qtile is None or self.screen is None:
            return
        try:
            x, y = self.qtile.core.get_mouse_position()
        except Exception:
            return
        x = float(x)
        y = float(y)
        screen = self.screen
        try:
            gx, gy, gw, gh = self.geometry()
            bx, by, bw, bh = float(gx), float(gy), float(gw), float(gh)
        except Exception:
            bx = float(screen.x)
            by = float(screen.y + screen.height - self.height)
            bw = float(screen.width)
            bh = float(self.height)
        bottom = float(screen.y + screen.height)
        hot = max(1.0, float(self.hot_zone))
        approach = max(hot, float(self.approach_zone))
        in_bar = bx <= x <= bx + bw and by <= y <= by + bh
        in_hot = float(screen.x) <= x <= float(screen.x + screen.width) and y >= bottom - hot
        in_approach = (
            float(screen.x) <= x <= float(screen.x + screen.width)
            and y >= bottom - approach
        )
        now = time.monotonic()
        if in_bar or in_hot:
            self._poll_fast = True
            self._hide_deadline = None
            if self._hidden:
                self._reveal_bar()
            return
        if self._hidden:
            self._poll_fast = in_approach
            return
        self._poll_fast = True
        if self._hide_deadline is None:
            self._hide_deadline = now + max(0.0, float(self.hide_delay))
            return
        if now >= self._hide_deadline:
            self._hide_bar()
            self._poll_fast = in_approach

    def _hide_bar(self):
        self._hide_deadline = None
        try:
            if not self._hidden and self.window is not None:
                self.window.hide()
            self._hidden = True
        except Exception:
            logger.debug("FloatingPillBar: hide failed", exc_info=True)

    def _refresh_poll_widgets(self):
        for child in getattr(self, "widgets", ()) or ():
            if not isinstance(child, widget_base.InLoopPollText):
                continue
            try:
                child.force_update()
            except Exception:
                logger.debug("FloatingPillBar: widget refresh failed", exc_info=True)

    def _reveal_bar(self):
        self._hidden = False
        self._hide_deadline = None
        self._poll_fast = True
        try:
            if self.window is not None:
                self.window.unhide()
                self.set_layer()
        except Exception:
            logger.debug("FloatingPillBar: reveal failed", exc_info=True)
        self._refresh_poll_widgets()
        try:
            self.draw()
        except Exception:
            logger.debug("FloatingPillBar: redraw after reveal failed", exc_info=True)


def _bar_has_dock(bar):
    """True when this bar actually contains a working dock widget."""
    if DockWidget is None or bar is None:
        return False
    widgets = getattr(bar, "widgets", None) or ()
    try:
        return any(
            isinstance(child, DockWidget)
            and getattr(child, "name", None) == "dock"
            for child in widgets
        )
    except Exception:
        return False


class TaskList(_TaskList):
    """Icon-only task buttons with fixed-width slots, restoring minimized windows."""

    BUTTON_WIDTH = 56

    def __init__(self, **config):
        config.setdefault("stretch", False)
        super().__init__(**config)
        self.length_type = bar.CALCULATED
        self.add_callbacks({"Button3": self._context_menu})

    def get_taskname(self, window):
        return ""

    def _window_icon(self, window):
        if not self.icon_size:
            return None
        try:
            return self.get_window_icon(window)
        except Exception:
            return None

    def calc_box_widths(self):
        # DockWidget renders open-window icons (with hover preview/pulse/accent);
        # TaskList stays as the per-bar fallback when that bar has no dock.
        if _bar_has_dock(getattr(self, "bar", None)):
            return []
        windows = self.windows
        if not windows:
            return []
        count = len(windows)
        try:
            max_width = float(self.max_width)
        except Exception:
            max_width = 0.0
        available = max_width - 2 * self.margin_side - (count - 1) * self.spacing
        box = min(float(self.BUTTON_WIDTH), available / count) if available > 0 else float(self.BUTTON_WIDTH)
        box = max(1.0, box)
        icons = [self._window_icon(window) for window in windows]
        return list(zip(windows, icons, [""] * count, [box] * count))

    def calculate_length(self):
        widths = [box[3] for box in self.calc_box_widths()]
        if not widths:
            return 0
        return sum(widths) + self.spacing * (len(widths) - 1)

    def draw(self):
        try:
            self.drawer.clear(self.background or self.bar.background)
        except Exception:
            pass
        offset = float(self.margin_side)
        ctx = self.drawer.ctx
        ctx.save()
        try:
            self.rotate_drawer()
        except Exception:
            pass
        try:
            height = float(self.height)
        except Exception:
            height = float(self.bar.size)
        height = max(1.0, height - 2 * self.margin_side)
        y = float(self.margin_side)
        self._box_end_positions = []
        for window, icon, _task, box_width in self.calc_box_widths():
            self._box_end_positions.append(offset + box_width)
            if window.urgent:
                border = self.urgent_border
            elif window is window.group.current_window:
                border = self.border
            else:
                border = self.unfocused_border
            if border and self.borderwidth:
                lw = max(1.0, float(self.borderwidth))
                try:
                    self.drawer.set_source_rgb(border)
                    ctx.set_line_width(lw)
                    ctx.rectangle(offset + lw / 2.0, y + lw / 2.0,
                                  max(1.0, box_width - lw), max(1.0, height - lw))
                    ctx.stroke()
                except Exception:
                    pass
            if icon is not None:
                try:
                    size = float(self.icon_size)
                    ix = offset + max(0.0, (box_width - size) / 2.0)
                    iy = (float(self.bar.size) - size) / 2.0
                    self.drawer.draw_image(icon, offsetx=int(round(ix)), offsety=int(round(iy)))
                except Exception:
                    icon = None
            if icon is None:
                try:
                    self.drawer.set_source_rgb(self.foreground)
                    ctx.new_path()
                    ctx.arc(offset + box_width / 2.0, y + height / 2.0, 2.2, 0.0, 2.0 * math.pi)
                    ctx.fill()
                except Exception:
                    pass
            offset += box_width + self.spacing
        ctx.restore()
        try:
            self.draw_at_default_position()
        except Exception:
            pass

    def _context_menu(self):
        if PopupMenu is None or PopupMenuItem is None:
            return
        win = self.clicked
        if win is None or _is_desktop(win):
            return
        qtile = getattr(self, "qtile", None)
        if qtile is None:
            return
        _show_task_context_menu(qtile, win, self)

    def select_window(self):
        win = self.clicked
        if win is None:
            return
        if win.minimized:
            try:
                win.minimized = False
                if getattr(win, "hidden", False):
                    win.unhide()
            except Exception:
                logger.exception("TaskList restore failed")
            if win is self.bar.screen.group.current_window:
                return
        super().select_window()


class CompactGroupBox(widget.GroupBox):
    """Workspace pair dots: one dot per logical workspace, not per screen group."""

    DOT_WIDTH = 10

    @staticmethod
    def _workspace_base(group_or_name):
        name = getattr(group_or_name, "name", group_or_name)
        return _workspace_base_name(name)

    def _workspace_pairs(self):
        order = []
        by_base = {}
        for group in getattr(self, "groups", None) or ():
            base = self._workspace_base(group)
            if base not in by_base:
                order.append(base)
                by_base[base] = [group]
            else:
                by_base[base].append(group)
        return [(base, by_base[base]) for base in order]

    def box_width(self, groups):
        bases = []
        seen = set()
        for group in list(groups):
            base = self._workspace_base(group)
            if base not in seen:
                seen.add(base)
                bases.append(base)
        if not bases:
            return 0
        return (len(bases) * self.DOT_WIDTH
                + max(0, len(bases) - 1) * self.spacing)

    def calculate_length(self):
        count = len(self._workspace_pairs())
        if not count:
            return 0
        return (self.margin_x * 2
                + (count - 1) * self.spacing
                + count * self.DOT_WIDTH)

    def select_group(self):
        self.clicked = None
        x = getattr(self, "click", None)
        pairs = self._workspace_pairs()
        if x is None or not pairs:
            return
        step = max(1.0, float(self.DOT_WIDTH) + float(self.spacing))
        index = int((float(x) - float(self.margin_x)) // step)
        index = max(0, min(len(pairs) - 1, index))
        base = pairs[index][0]
        qtile = getattr(self, "qtile", None)
        if qtile is not None:
            screen = getattr(getattr(self, "bar", None), "screen", None)
            if screen is not None:
                _focus_screen_by_obj(qtile, screen, warp=False)
            _switch_workspace(qtile, base)

    def draw(self):
        try:
            self.drawer.clear(self.background or self.bar.background)
        except Exception:
            pass
        try:
            ctx = self.drawer.ctx
        except Exception:
            return
        ctx.save()
        offset = float(self.margin_x)
        try:
            height = float(self.height)
        except Exception:
            height = float(self.bar.size)
        cy = height / 2.0
        try:
            current_screen = self.qtile.current_screen
        except Exception:
            current_screen = None
        bar_screen = getattr(getattr(self, "bar", None), "screen", None)
        bar_group = getattr(bar_screen, "group", None)
        bar_base = self._workspace_base(bar_group) if bar_group is not None else None
        for base, members in self._workspace_pairs():
            box_width = self.DOT_WIDTH
            urgent = any(self.group_has_urgent(g) for g in members)
            on_bar = base == bar_base
            on_current = any(getattr(g, "screen", None) is current_screen for g in members)
            on_any = any(getattr(g, "screen", None) is not None for g in members)
            has_windows = any(getattr(g, "windows", None) for g in members)
            if urgent:
                colour = self.urgent_border
            elif on_bar:
                colour = self.this_current_screen_border
            elif on_current:
                colour = self.this_screen_border
            elif on_any:
                colour = self.other_current_screen_border
            elif has_windows:
                colour = self.active
            else:
                colour = self.inactive
            radius = 4.0 if on_bar or urgent else (3.2 if has_windows else 2.2)
            try:
                ctx.new_path()
                ctx.arc(offset + box_width / 2.0, cy, radius, 0.0, 2.0 * math.pi)
                ctx.close_path()
                self.drawer.set_source_rgb(colour)
                ctx.fill()
            except Exception:
                pass
            offset += box_width + self.spacing
        ctx.restore()
        try:
            self.draw_at_default_position()
        except Exception:
            pass


GROUPBOX_CORE = dict(
    font=FONT,
    fontsize=11,
    foreground=FG_DIM,
    active=FG,
    inactive=FG_MUTED,
    urgent_text=BAR_BG,
    highlight_method="block",
    block_highlight_text_color=BAR_BG,
    this_current_screen_border=ACCENT,
    this_screen_border=FG_DIM,
    other_current_screen_border=FG_MUTED,
    other_screen_border=FG_MUTED,
    urgent_alert_method="block",
    urgent_border="#d25a4e",
    borderwidth=0,
    padding_x=4,
    padding_y=2,
    margin_x=2,
    margin_y=1,
    spacing=2,
    rounded=True,
    background=TRANSPARENT,
    disable_drag=True,
)

TASKLIST = dict(
    font=FONT,
    fontsize=10,
    padding=4,
    spacing=4,
    background=TRANSPARENT,
    foreground=FG,
    border=SEL,
    borderwidth=2,
    unfocused_border=HAIR,
    urgent_border=ACCENT,
    highlight_method="border",
    rounded=False,
    max_title_width=24,
    txt_minimized="_ ",
    theme_mode="preferred",
    icon_size=22,
)


def _groupbox():
    return CompactGroupBox(**GROUPBOX_CORE)


TRAY_HIDE_PATTERNS = ("mic", "microphone", "audio-input", "audioinput")
TRAY_OVERFLOW_WIDTH = 18


def _tray_item_hidden(item, patterns=TRAY_HIDE_PATTERNS):
    """Per-SNI hide filter: match Windhawk-style microphone tray icons."""
    if not patterns or item is None:
        return False
    needles = [str(pattern).lower() for pattern in patterns if pattern]
    if not needles:
        return False
    for attr in ("title", "id", "last_icon_name", "icon", "service", "path"):
        value = getattr(item, attr, None)
        if isinstance(value, str):
            lowered = value.lower()
            if any(needle in lowered for needle in needles):
                return True
    return False


def _split_tray_items(items, patterns=TRAY_HIDE_PATTERNS):
    visible = []
    hidden = []
    for item in items or ():
        if _tray_item_hidden(item, patterns):
            hidden.append(item)
        else:
            visible.append(item)
    return visible, hidden


def _tray_item_label(item):
    for attr in ("title", "id"):
        value = getattr(item, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    icon_name = getattr(item, "last_icon_name", None)
    if isinstance(icon_name, str) and icon_name.strip():
        return icon_name.strip().replace("-", " ").replace("_", " ").title()
    service = getattr(item, "service", None)
    if isinstance(service, str) and service.strip():
        return service.strip()
    return "Tray item"


TrayStatusNotifierBase = extra.StatusNotifier if extra is not None else object


class TrayStatusNotifier(TrayStatusNotifierBase):
    """SNI tray hiding microphone icons with an overflow menu for hidden items."""

    overflow_width = TRAY_OVERFLOW_WIDTH

    def _tray_items(self):
        try:
            return list(super().available_icons)
        except Exception:
            return []

    @property
    def available_icons(self):
        visible, _hidden = _split_tray_items(self._tray_items())
        return visible

    @property
    def hidden_icons(self):
        _visible, hidden = _split_tray_items(self._tray_items())
        return hidden

    def calculate_length(self):
        items = self._tray_items()
        if not items:
            return 0
        visible, hidden = _split_tray_items(items)
        length = len(visible) * (self.icon_size + self.padding) + self.padding
        if hidden:
            length += self.overflow_width
        return length

    def _overflow_at_pos(self, x, y):
        if not self.hidden_icons:
            return False
        offset = self.padding + len(self.available_icons) * (self.icon_size + self.padding)
        horizontal = getattr(getattr(self, "bar", None), "horizontal", True)
        val = x if horizontal else y
        return offset <= val < offset + self.overflow_width

    def button_press(self, x, y, button):
        if self._overflow_at_pos(x, y):
            self.selected_item = None
            self._show_overflow_menu()
            return
        super().button_press(x, y, button)

    def _draw_overflow(self, xoffset, yoffset):
        try:
            ctx = self.drawer.ctx
            ctx.save()
            try:
                self.drawer.set_source_rgb(ACCENT)
                ctx.set_line_width(1.5)
                cx = xoffset + self.overflow_width / 2.0
                cy = yoffset + self.icon_size / 2.0
                ctx.move_to(cx - 4, cy + 2)
                ctx.line_to(cx, cy - 2)
                ctx.line_to(cx + 4, cy + 2)
                ctx.stroke()
            finally:
                ctx.restore()
        except Exception:
            logger.exception("tray overflow draw failed")

    def draw(self):
        self.drawer.clear(self.background or self.bar.background)
        xoffset = self.padding
        yoffset = (self.bar.size - self.icon_size) // 2
        scaled_icon_size = int(self.icon_size * self.drawer.output_scale)
        visible, hidden = _split_tray_items(self._tray_items())
        for item in visible:
            icon = item.get_icon(scaled_icon_size)
            icon.resize(height=self.icon_size)
            if self.bar.horizontal:
                self._draw_icon(icon, xoffset, yoffset)
            else:
                self._draw_icon(icon, yoffset, xoffset)
            xoffset += self.icon_size + self.padding
        if hidden:
            self._draw_overflow(xoffset, yoffset)
        self.draw_at_default_position()

    def _show_overflow_menu(self):
        if PopupMenu is None or PopupMenuItem is None:
            return
        qtile = getattr(self, "qtile", None)
        bar = getattr(self, "bar", None)
        if qtile is None or bar is None:
            return
        hidden = self.hidden_icons
        if not hidden:
            return
        try:
            old = getattr(self, "_overflow_popup", None)
            self._overflow_popup = None
            if old is not None:
                fn = getattr(old, "kill", None) or getattr(old, "hide", None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
            item_style = dict(
                font=FONT,
                fontsize=11,
                foreground=FG,
                foreground_highlighted=BAR_BG,
                highlight=ACCENT,
                highlight_method="block",
            )
            items = []
            for item in hidden:
                label = _tray_item_label(item)

                def _activate(target=item):
                    try:
                        target.activate()
                    except Exception:
                        logger.exception("tray overflow activate failed")

                try:
                    items.append(PopupMenuItem(
                        text=label,
                        mouse_callbacks={"Button1": _activate},
                        **item_style,
                    ))
                except Exception:
                    try:
                        items.append(PopupMenuItem(
                            text=label,
                            mouse_callbacks={"Button1": _activate},
                        ))
                    except Exception:
                        logger.exception("could not create tray overflow item %r", label)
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
            offsetx = float(getattr(self, "offsetx", 0) or 0)
            anchor_x = (
                float(getattr(bar, "x", 0) or 0)
                + offsetx
                + self.padding
                + len(self.available_icons) * (self.icon_size + self.padding)
                + self.overflow_width / 2.0
            )
            menu_x, menu_y = _task_menu_position(
                bar, qtile, anchor_x, menu_w, menu_h
            )
            self._overflow_popup = menu
            try:
                menu.show(x=menu_x, y=menu_y, relative_to=1)
            except TypeError:
                try:
                    menu.show()
                except Exception:
                    logger.debug("tray overflow menu show failed", exc_info=True)
        except Exception:
            logger.exception("failed to show tray overflow menu")
            self._overflow_popup = None


def _status_notifier():
    if extra is not None:
        try:
            return TrayStatusNotifier(
                background=TRANSPARENT,
                foreground=FG,
                padding=3,
                icon_size=16,
                mask=False,
            )
        except Exception:
            logger.exception("StatusNotifier unavailable; using core Systray")
    return widget.Systray(background=TRANSPARENT, padding=3)


def _dock_widget():
    if DockWidget is None:
        return widget.Spacer(length=0)
    try:
        dock = DockWidget(
            name="dock",
            pinned=[],
            font=FONT,
            foreground=FG,
            foreground_dim=FG_DIM,
            accent=ACCENT,
            danger="#d25a4e",
            background=TRANSPARENT,
            clear_color=TRANSPARENT,
            pill_background=None,
            pill_border=HAIR,
            pill_border_width=0,
            pill_margin=0,
            pill_padding=0,
            item_width=46,
            icon_size=30,
            item_gap=5,
            hover_scale=1.30,
            hover_background=HOVER + "b0",
            active_background=SEL,
            menu_background=BAR_BG + "f2",
            menu_highlight=SEL,
            menu_fontsize=11,
            auto_hide=False,
            start_hidden=False,
            show_windows=True,
            show_controls=False,
            show_labels=False,
            volume_enabled=False,
        )
        return dock
    except Exception:
        logger.exception("DockWidget setup failed; continuing without dock")
        return widget.Spacer(length=0)


_active_flyout = None


def _parse_pactl_volume(text):
    if not text:
        return None
    match = re.search(r"(\d+)%", str(text))
    if not match:
        return None
    return max(0, min(100, int(match.group(1))))


def _parse_pactl_mute(text):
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


def _clamp_percent(value):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, min(100, number))


def _run_pactl(*args):
    try:
        result = subprocess.run(
            ["pactl", *args],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
    except Exception:
        logger.debug("pactl %s failed", " ".join(args), exc_info=True)
        return None
    if result.returncode != 0:
        logger.debug("pactl %s exited %s", " ".join(args), result.returncode)
        return None
    return result.stdout or ""


def _query_volume_state(widget=None):
    volume = _parse_pactl_volume(
        _run_pactl("get-sink-volume", "@DEFAULT_SINK@")
    )
    muted = _parse_pactl_mute(
        _run_pactl("get-sink-mute", "@DEFAULT_SINK@")
    )
    if volume is None and widget is not None:
        volume = _clamp_percent(getattr(widget, "_volume", None))
    if muted is None and widget is not None:
        muted = bool(getattr(widget, "_muted", False))
    return volume if volume is not None else 0, bool(muted)


def _set_default_sink_volume(value):
    percent = _clamp_percent(value)
    if percent is None:
        return None
    if _run_pactl("set-sink-volume", "@DEFAULT_SINK@", f"{percent}%") is None:
        return None
    return percent


def _volume_popup_label(volume, muted):
    percent = _clamp_percent(volume)
    text = f"Volume {percent if percent is not None else 0}%"
    if muted:
        text += " (muted)"
    return text


def _popup_is_active(popup):
    return popup is not None and not (
        getattr(popup, "_killed", False) or getattr(popup, "finalized", False)
    )


def _close_qtile_popup(popup):
    if popup is None:
        return
    try:
        if _popup_is_active(popup):
            popup.kill()
    except Exception:
        logger.debug("popup close failed", exc_info=True)


def _sync_dock_volume(widget, volume=None, muted=None):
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


VOLUME_ICON = "\uf028"
MUTE_ICON = "\uf026"
CHECK_ICON = "\uf00c"
APPS_OPEN_ICON = "\uf0d7"
APPS_CLOSED_ICON = "\uf0da"
VOLUME_ROW_HEIGHT = 26
VOLUME_MAX_DEVICE_ROWS = 5
VOLUME_MAX_STREAM_ROWS = 6
VOLUME_POLL_INTERVAL = 1.0
BATTERY_ROW_HEIGHT = 26
BATTERY_PROGRESS_CELLS = 12
NETWORK_POPUP_WIDTH = 300
NETWORK_ROW_HEIGHT = 26
NETWORK_POLL_INTERVAL = 2.0
NETWORK_MAX_DEVICE_ROWS = 3
NETWORK_PACKAGE = "networkmanager"
NETWORK_EDITOR_PACKAGE = "network-manager-applet"
POWER_SUPPLY_ROOT = "/sys/class/power_supply"


def _close_active_flyout():
    """Close the one open flyout.

    ``_active_flyout`` is the single registry (T156): every flyout that wants
    to open calls this instead of closing its siblings by hand.
    """
    global _active_flyout
    flyout = _active_flyout
    _active_flyout = None
    if flyout is not None:
        flyout.close()
    return flyout is not None


class Flyout:
    """Shared base for bar flyouts (T156 design).

    Exactly one flyout is open at a time: ``_active_flyout`` is the registry and
    ``_close_active_flyout`` the only mutual-close path. Subclasses describe
    their state and rows; the base owns the popup lifecycle, the optional poll
    timer and the anchor.
    """

    KIND = "flyout"
    COLS = 1
    WIDTH = 280
    ROW_HEIGHT = 26
    POLL_INTERVAL = None

    def __init__(self, widget, slot=None):
        self.widget = widget
        self.slot = slot
        self.qtile = getattr(widget, "qtile", None)
        self.bar = getattr(widget, "bar", None)
        self.holder = {
            "widget": widget,
            "slot": slot,
            "popup": None,
            "controls": {},
            "state": {},
            "signature": None,
            "expanded": False,
            "mute_memory": None,
        }
        self._poll_pending = False
        self._poll_generation = 0

    # -- subclass hooks ---------------------------------------------------
    def ready(self):
        """Whether the popup toolkit needed by this flyout is available."""
        return True

    def query_state(self):
        """Current flyout state as a dict."""
        return {}

    def signature(self, state):
        """Structure fingerprint; a change means the rows must be rebuilt."""
        return None

    def lines(self, state):
        """Rows as dicts: name/text/row/col/span/colour/size/action/kind."""
        return []

    def dragging(self):
        """Whether a control is being dragged and updates must not overwrite it."""
        return False

    def apply_update(self, state):
        """Push polled values into the open popup without rebuilding."""
        return False

    def on_action(self, action):
        """Handle a named row action."""
        return False

    # -- control factories ------------------------------------------------
    def text(self, name, text, row, col, span=1, colour=FG, size=10, action=None):
        kwargs = {
            "name": name,
            "text": text,
            "row": row,
            "col": col,
            "row_span": 1,
            "col_span": span,
            "font": FONT,
            "fontsize": size,
            "foreground": colour,
            "h_align": "left",
            "v_align": "middle",
            "can_focus": False,
        }
        if action is not None:
            kwargs["mouse_callbacks"] = {"Button1": action}
        return PopupText(**kwargs)

    def slider(self, name, value, row, col, span, callback):
        return PopupSlider(
            name=name,
            value=_clamp_percent(value) or 0,
            min_value=0,
            max_value=100,
            row=row,
            col=col,
            row_span=1,
            col_span=span,
            horizontal=True,
            colour_below=ACCENT,
            colour_above=SEL,
            bar_size=4,
            marker_size=10,
            marker_colour=FG,
            end_margin=6,
            drag_callback=callback,
            can_focus=False,
        )

    # -- lifecycle --------------------------------------------------------
    def is_open(self):
        return _popup_is_active(self.holder.get("popup"))

    def anchor_x(self, bar):
        """Popup anchor: the dock slot when known, else the widget centre."""
        slot_cx = self.slot.get("cx") if isinstance(self.slot, dict) else None
        offset = float(getattr(self.widget, "offsetx", 0) or 0)
        bar_x = float(getattr(bar, "x", 0) or 0)
        if slot_cx is not None:
            return bar_x + offset + float(slot_cx)
        return bar_x + offset + float(getattr(self.widget, "width", 0) or 0) / 2.0

    def build(self, qtile):
        return None

    def open(self):
        global _active_flyout
        if not self.ready() or self.qtile is None or self.bar is None:
            return False
        _close_active_flyout()
        self.holder["state"] = self.query_state()
        self.holder["signature"] = self.signature(self.holder["state"])
        try:
            popup = self.build(self.qtile)
            if popup is None:
                return False
            width = float(getattr(popup, "width", self.WIDTH) or self.WIDTH)
            height = float(getattr(popup, "height", 100) or 100)
            popup_x, popup_y = _task_menu_position(
                self.bar, self.qtile, self.anchor_x(self.bar), width, height
            )
            try:
                popup.show(x=popup_x, y=popup_y, relative_to=1)
            except TypeError:
                popup.show()
            _active_flyout = self
            self.schedule_poll(self.qtile)
            return True
        except Exception:
            logger.debug("%s flyout failed", self.KIND, exc_info=True)
            _close_qtile_popup(self.holder.get("popup"))
            self.holder["popup"] = None
            return False

    def close(self):
        global _active_flyout
        was_open = self.is_open()
        self._cancel_poll()
        popup = self.holder.get("popup")
        self.holder["popup"] = None
        if _active_flyout is self:
            _active_flyout = None
        _close_qtile_popup(popup)
        return was_open

    def rebuild(self):
        expanded = bool(self.holder.get("expanded"))
        mute_memory = self.holder.get("mute_memory")
        self.close()
        self.holder["expanded"] = expanded
        self.holder["mute_memory"] = mute_memory
        return self.open()

    def update(self, state):
        if not self.is_open() or not isinstance(state, dict):
            return False
        return self.apply_update(state)

    def poll_tick(self):
        if not self.is_open():
            return False
        state = self.query_state()
        if (
            self.signature(state) != self.holder.get("signature")
            and not self.dragging()
        ):
            return self.rebuild()
        self.update(state)
        return True

    def _cancel_poll(self):
        self._poll_generation += 1
        self._poll_pending = False

    def schedule_poll(self, qtile):
        """Schedule the next poll; a pending timer is never doubled."""
        if self.POLL_INTERVAL is None or self._poll_pending:
            return False
        call_later = getattr(qtile, "call_later", None)
        if not callable(call_later):
            return False
        self._poll_pending = True
        generation = self._poll_generation
        try:
            call_later(self.POLL_INTERVAL, lambda: self._poll_fired(generation))
            return True
        except Exception:
            self._poll_pending = False
            logger.debug("%s poll scheduling failed", self.KIND, exc_info=True)
            return False

    def _poll_fired(self, generation):
        if generation != self._poll_generation:
            return False
        self._poll_pending = False
        if not self.is_open():
            return False
        self.poll_tick()
        self.schedule_poll(self.qtile)
        return True


def _parse_short_devices(text):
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


def _parse_pactl_default(text):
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


def _parse_sink_inputs(text):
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
            current["volume"] = _parse_pactl_volume(stripped)
        elif stripped.startswith("Mute:"):
            current["muted"] = _parse_pactl_mute(stripped)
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


def _query_volume_flyout_state(widget=None):
    """Collect sinks, sources, streams and volumes for the volume flyout."""
    defaults = _parse_pactl_default(_run_pactl("info"))
    sinks = _parse_short_devices(_run_pactl("list", "short", "sinks"))
    sources = _parse_short_devices(_run_pactl("list", "short", "sources"))
    streams = _parse_sink_inputs(_run_pactl("list", "sink-inputs"))
    volume, muted = _query_volume_state(widget)
    source_volume = _parse_pactl_volume(
        _run_pactl("get-source-volume", "@DEFAULT_SOURCE@")
    )
    default_source = defaults.get("source")
    if (not default_source or default_source.startswith("@")) and len(sources) == 1:
        default_source = sources[0]["name"]
    return {
        "sink_volume": volume,
        "sink_muted": muted,
        "source_volume": source_volume if source_volume is not None else 0,
        "default_sink": defaults.get("sink"),
        "default_source": default_source,
        "sinks": sinks,
        "sources": sources,
        "streams": streams,
    }


def _volume_flyout_signature(state):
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


def _volume_stream_rows(streams):
    """Map parsed streams to app-mixer rows (label + slider value)."""
    rows = []
    for stream in streams or ():
        rows.append(
            {
                "index": stream.get("index"),
                "label": str(stream.get("app") or "Application"),
                "value": _clamp_percent(stream.get("volume")) or 0,
                "muted": bool(stream.get("muted")),
            }
        )
    return rows


def _short_device_name(name):
    text = str(name or "")
    for prefix in ("alsa_output.", "alsa_input."):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    if len(text) > 30:
        text = text[:29] + "..."
    return text or "Device"


def _short_app_name(name):
    text = str(name or "").strip() or "Application"
    if len(text) > 16:
        text = text[:15] + "..."
    return text


def _set_sink_mute(muted):
    if _run_pactl("set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0") is None:
        return None
    return bool(muted)


def _set_source_volume(value):
    percent = _clamp_percent(value)
    if percent is None:
        return None
    if _run_pactl("set-source-volume", "@DEFAULT_SOURCE@", f"{percent}%") is None:
        return None
    return percent


def _set_sink_input_volume(index, value):
    percent = _clamp_percent(value)
    if index is None or percent is None:
        return None
    if _run_pactl("set-sink-input-volume", str(index), f"{percent}%") is None:
        return None
    return percent


def _set_default_device(kind, name):
    if not name:
        return False
    if kind == "sink":
        command = "set-default-sink"
    elif kind == "source":
        command = "set-default-source"
    else:
        return False
    return _run_pactl(command, str(name)) is not None


def _toggle_volume_icon(holder, widget=None):
    """Windows-style mute: mute zeroes the slider and remembers the level."""
    holder = holder if isinstance(holder, dict) else {}
    volume, muted = _query_volume_state(widget)
    if muted:
        restore = holder.get("mute_memory")
        _set_sink_mute(False)
        if restore:
            _set_default_sink_volume(restore)
        holder["mute_memory"] = None
    else:
        holder["mute_memory"] = volume
        _set_sink_mute(True)
        _set_default_sink_volume(0)
    new_volume, new_muted = _query_volume_state(widget)
    _sync_dock_volume(widget, new_volume, new_muted)
    return new_volume, new_muted


def _volume_control_dragging(holder, name):
    control = (holder.get("controls") or {}).get(name) if isinstance(holder, dict) else None
    return bool(getattr(control, "_drag", False))


def _any_volume_slider_dragging(holder):
    if PopupSlider is None or not isinstance(holder, dict):
        return False
    for control in (holder.get("controls") or {}).values():
        if isinstance(control, PopupSlider) and getattr(control, "_drag", False):
            return True
    return False


def _update_volume_flyout(holder, state):
    """Push polled values into an open flyout without rebuilding its rows."""
    popup = holder.get("popup") if isinstance(holder, dict) else None
    if not _popup_is_active(popup) or not isinstance(state, dict):
        return False
    previous = holder.get("state") or {}
    volume = _clamp_percent(state.get("sink_volume")) or 0
    muted = bool(state.get("sink_muted"))
    updates = {
        "volume_label": _volume_popup_label(volume, muted),
        "volume_icon": MUTE_ICON if muted else VOLUME_ICON,
    }
    if not _volume_control_dragging(holder, "volume_slider"):
        updates["volume_slider"] = volume
    source_volume = _clamp_percent(state.get("source_volume"))
    if source_volume is not None and not _volume_control_dragging(holder, "source_slider"):
        updates["source_slider"] = source_volume
    streams = (state.get("streams") or ())[:VOLUME_MAX_STREAM_ROWS]
    for index, stream in enumerate(streams):
        slider_name = f"app_slider_{index}"
        if not _volume_control_dragging(holder, slider_name):
            updates[slider_name] = _clamp_percent(stream.get("volume")) or 0
        updates[f"app_name_{index}"] = _short_app_name(stream.get("app"))
    try:
        popup.update_controls(**updates)
    except Exception:
        logger.debug("volume flyout update failed", exc_info=True)
        return False
    if (
        volume != (_clamp_percent(previous.get("sink_volume")) or 0)
        or muted != bool(previous.get("sink_muted"))
    ):
        _sync_dock_volume(holder.get("widget"), volume, muted)
    holder["state"] = state
    return True


def _schedule_volume_poll(qtile):
    """Schedule the next 1 s refresh; only runs while the flyout is open."""
    flyout = _active_flyout
    if not isinstance(flyout, VolumeFlyout) or not flyout.is_open():
        return False
    return flyout.schedule_poll(qtile)


def _volume_poll_tick():
    """One 1 s refresh: rebuild on structural change, update otherwise."""
    flyout = _active_flyout
    if not isinstance(flyout, VolumeFlyout) or not flyout.is_open():
        return False
    flyout.poll_tick()
    return _schedule_volume_poll(flyout.qtile)


def _rebuild_volume_popup():
    """Reopen the flyout with the same anchor and expansion state."""
    flyout = _active_flyout
    if not isinstance(flyout, VolumeFlyout):
        return False
    return flyout.rebuild()


def _select_default_device(kind, name):
    if not _set_default_device(kind, name):
        return False
    _rebuild_volume_popup()
    return True


def _apply_sink_volume(holder, widget, value):
    percent = _set_default_sink_volume(value)
    if percent is None:
        return None
    holder["mute_memory"] = None
    _unused, muted = _query_volume_state(widget)
    if muted:
        _set_sink_mute(False)
        muted = False
    _sync_dock_volume(widget, percent, muted)
    _update_volume_flyout(holder, _query_volume_flyout_state(widget))
    return percent


def _apply_source_volume(holder, widget, value):
    percent = _set_source_volume(value)
    if percent is None:
        return None
    _update_volume_flyout(holder, _query_volume_flyout_state(widget))
    return percent


def _apply_stream_volume(holder, index, value):
    percent = _set_sink_input_volume(index, value)
    if percent is None:
        return None
    _update_volume_flyout(holder, _query_volume_flyout_state(holder.get("widget")))
    return percent


def _build_volume_popup(qtile, widget, state, holder=None):
    """Volume flyout: mute icon, main slider, device selectors, app mixer."""
    state = state if isinstance(state, dict) else {}
    holder = holder if holder is not None else {}
    holder.setdefault("expanded", False)
    holder.setdefault("mute_memory", None)
    flyout = VolumeFlyout(widget)
    controls = []

    def _text(name, text, row, col, span=1, color=FG, size=10, callback=None):
        return flyout.text(name, text, row, col, span, color, size, callback)

    def _slider(name, value, row, col, span, callback):
        return flyout.slider(name, value, row, col, span, callback)

    volume = _clamp_percent(state.get("sink_volume")) or 0
    muted = bool(state.get("sink_muted"))
    row = 0

    def _on_icon():
        _toggle_volume_icon(holder, widget)
        _update_volume_flyout(holder, _query_volume_flyout_state(widget))

    controls.append(
        _text(
            "volume_icon",
            MUTE_ICON if muted else VOLUME_ICON,
            row,
            0,
            color=ACCENT,
            size=13,
            callback=_on_icon,
        )
    )
    controls.append(
        _text("volume_label", _volume_popup_label(volume, muted), row, 1, span=2)
    )
    row += 1
    controls.append(
        _slider(
            "volume_slider",
            volume,
            row,
            0,
            3,
            lambda value: _apply_sink_volume(holder, widget, value),
        )
    )
    row += 1

    def _device_section(title, kind, devices, default):
        nonlocal row
        controls.append(
            _text(f"{kind}_header", title, row, 0, span=3, color=FG_DIM, size=9)
        )
        row += 1
        shown = list(devices or ())[:VOLUME_MAX_DEVICE_ROWS]
        if not shown:
            controls.append(
                _text(
                    f"{kind}_empty",
                    f"No {kind} devices",
                    row,
                    0,
                    span=3,
                    color=FG_MUTED,
                    size=9,
                )
            )
            row += 1
        for index, device in enumerate(shown):
            name = device.get("name") or ""

            def _on_device(name=name, kind=kind):
                _select_default_device(kind, name)

            controls.append(
                _text(
                    f"{kind}_mark_{index}",
                    CHECK_ICON if name == default else "",
                    row,
                    0,
                    color=ACCENT,
                    callback=_on_device,
                )
            )
            controls.append(
                _text(
                    f"{kind}_name_{index}",
                    _short_device_name(name),
                    row,
                    1,
                    span=2,
                    callback=_on_device,
                )
            )
            row += 1
        overflow = len(devices or ()) - len(shown)
        if overflow > 0:
            controls.append(
                _text(
                    f"{kind}_overflow",
                    f"+{overflow} more",
                    row,
                    1,
                    span=2,
                    color=FG_MUTED,
                    size=9,
                )
            )
            row += 1

    _device_section("Output", "sink", state.get("sinks"), state.get("default_sink"))
    _device_section("Input", "source", state.get("sources"), state.get("default_source"))
    if state.get("sources"):
        controls.append(_text("source_volume_label", "Mic", row, 0))
        controls.append(
            _slider(
                "source_slider",
                state.get("source_volume"),
                row,
                1,
                2,
                lambda value: _apply_source_volume(holder, widget, value),
            )
        )
        row += 1

    expanded = bool(holder.get("expanded"))

    def _on_apps_toggle():
        holder["expanded"] = not bool(holder.get("expanded"))
        _rebuild_volume_popup()

    controls.append(
        _text(
            "apps_toggle",
            f"{APPS_OPEN_ICON if expanded else APPS_CLOSED_ICON} Applications",
            row,
            0,
            span=3,
            color=FG if expanded else FG_DIM,
            callback=_on_apps_toggle,
        )
    )
    row += 1
    if expanded:
        streams = _volume_stream_rows(state.get("streams"))
        shown = streams[:VOLUME_MAX_STREAM_ROWS]
        if not shown:
            controls.append(
                _text(
                    "apps_empty",
                    "No applications playing",
                    row,
                    0,
                    span=3,
                    color=FG_MUTED,
                    size=9,
                )
            )
            row += 1
        for index, stream in enumerate(shown):
            stream_index = stream.get("index")
            controls.append(
                _text(
                    f"app_name_{index}",
                    _short_app_name(stream.get("label")),
                    row,
                    0,
                )
            )
            controls.append(
                _slider(
                    f"app_slider_{index}",
                    stream.get("value"),
                    row,
                    1,
                    2,
                    lambda value, stream_index=stream_index: _apply_stream_volume(
                        holder, stream_index, value
                    ),
                )
            )
            row += 1
        overflow = len(streams) - len(shown)
        if overflow > 0:
            controls.append(
                _text(
                    "apps_overflow",
                    f"+{overflow} more",
                    row,
                    0,
                    span=3,
                    color=FG_MUTED,
                    size=9,
                )
            )
            row += 1

    rows = max(1, row)
    popup = PopupGridLayout(
        qtile,
        rows=rows,
        cols=3,
        controls=controls,
        width=280,
        height=12 + rows * VOLUME_ROW_HEIGHT,
        margin=6,
        background=BAR_BG,
        border=HAIR,
        border_width=1,
        opacity=1,
        close_on_click=False,
        keyboard_navigation=False,
        initial_focus=None,
        hide_on_mouse_leave=True,
        hide_interval=0.35,
        hide_on_timeout=0,
    )
    holder["popup"] = popup
    holder["controls"] = {
        getattr(control, "name", None): control
        for control in controls
        if getattr(control, "name", None) is not None
    }
    return popup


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
        return _query_volume_flyout_state(self.widget)

    def signature(self, state):
        return _volume_flyout_signature(state)

    def lines(self, state):
        """Rendered rows as dicts (name/text/row/col/span/colour/size)."""
        if not self.ready():
            return []
        scratch = {"expanded": bool(self.holder.get("expanded"))}
        popup = _build_volume_popup(self.qtile, self.widget, state, scratch)
        return [
            {
                "name": getattr(control, "name", None),
                "text": getattr(control, "text", ""),
                "row": getattr(control, "row", 0),
                "col": getattr(control, "col", 0),
                "span": getattr(control, "col_span", 1),
                "colour": getattr(control, "foreground", FG),
                "size": getattr(control, "fontsize", 10),
            }
            for control in popup.controls
        ]

    def dragging(self):
        return _any_volume_slider_dragging(self.holder)

    def apply_update(self, state):
        return _update_volume_flyout(self.holder, state)

    def build(self, qtile):
        return _build_volume_popup(
            qtile, self.widget, self.holder.get("state") or {}, self.holder
        )

    def on_action(self, action):
        if action == "mute":
            _toggle_volume_icon(self.holder, self.widget)
            return True
        if action == "apps":
            self.holder["expanded"] = not bool(self.holder.get("expanded"))
            return self.rebuild()
        if action == "rebuild":
            return self.rebuild()
        return False


def _show_volume_popup(widget, slot, expanded=None):
    """Open or close the volume flyout (thin wrapper over VolumeFlyout).

    Cross-close goes through ``_active_flyout`` only: the legacy
    ``_battery_popup`` and ``_network_popup`` holders are gone (T158).
    """
    if isinstance(_active_flyout, VolumeFlyout) and _active_flyout.is_open():
        _active_flyout.close()
        return True
    if _active_flyout is not None:
        _close_active_flyout()
    flyout = VolumeFlyout(widget, slot)
    flyout.holder["expanded"] = bool(expanded) if expanded is not None else False
    return flyout.open()


DockWidgetBase = DockWidget if DockWidget is not None else object


class VolumeDockWidget(DockWidgetBase):
    """DockWidget whose left click on the volume item opens a slider popup."""

    def button_press(self, x, y, button):
        if (
            button == 1
            and PopupGridLayout is not None
            and PopupSlider is not None
            and PopupText is not None
            and getattr(self, "volume_enabled", False)
        ):
            try:
                self._ensure_items()
                self._slots = self._compute_slots()
                slot = self._slot_at(x, y)
                item = slot.get("item") if slot is not None else None
                if getattr(item, "kind", None) == "volume":
                    if _show_volume_popup(self, slot):
                        return
            except Exception:
                logger.debug("Volume popup click failed", exc_info=True)
        parent = getattr(super(), "button_press", None)
        if callable(parent):
            return parent(x, y, button)


def _volume_widget():
    if DockWidget is None:
        return widget.Spacer(length=0)
    try:
        return VolumeDockWidget(
            name="volume",
            pinned=[],
            font=FONT,
            foreground=FG,
            foreground_dim=FG_DIM,
            accent=ACCENT,
            danger="#d25a4e",
            background=TRANSPARENT,
            clear_color=TRANSPARENT,
            pill_background=None,
            pill_border=HAIR,
            pill_border_width=0,
            pill_margin=0,
            pill_padding=0,
            item_width=36,
            icon_size=22,
            item_gap=0,
            hover_scale=1.0,
            animation_ms=0,
            hover_background=HOVER + "b0",
            active_background=SEL,
            menu_background=BAR_BG + "f2",
            menu_highlight=SEL,
            menu_fontsize=11,
            auto_hide=False,
            start_hidden=False,
            show_windows=False,
            show_controls=False,
            show_labels=False,
            volume_enabled=True,
        )
    except Exception:
        logger.exception("Volume widget setup failed; continuing without volume")
        return widget.Spacer(length=0)

class SysBattery(widget_base.InLoopPollText):
    """Single sysfs battery readout; avoids UPower DBus errors and duplicate devices."""

    SYSFS = "/sys/class/power_supply"

    def __init__(self, battery_name=None, sysfs_root=None, **config):
        config.setdefault("font", FONT)
        config.setdefault("fontsize", 10)
        config.setdefault("background", TRANSPARENT)
        config.setdefault("foreground", FG)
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
            self.drawer.clear(self.background or TRANSPARENT)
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
        colour = ACCENT if charging else self.foreground
        layout = None
        try:
            size = 16
            layout = self.drawer.textlayout(glyph, colour, self.font, size, None, wrap=False)
            cx = float(self.width) / 2.0
            cy = float(self.height) / 2.0
            layout.draw(cx - layout.width / 2.0, cy - layout.height / 2.0)
            if charging:
                bolt = self.drawer.textlayout("\uf0e7", ACCENT, self.font, 9, None, wrap=False)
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

    def button_press(self, x, y, button):
        if button == 1:
            try:
                if _show_battery_popup(self):
                    return
            except Exception:
                logger.debug("SysBattery popup failed", exc_info=True)
        parent = getattr(super(), "button_press", None)
        if callable(parent):
            return parent(x, y, button)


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
        "capacity": _clamp_percent(_sysfs_text(root, name, "capacity")),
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
    capacity = _clamp_percent(percent)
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
    capacity = _clamp_percent(percent)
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
    if status == "full" or (summary.get("ac_online") and status == "not charging"):
        return f"{_format_battery_status(status)} \u00b7 plugged in"
    return _format_battery_status(status)


def _battery_device_line(device):
    name = device.get("name") or "BAT"
    capacity = _clamp_percent(device.get("capacity"))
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
    percent = _clamp_percent(summary.get("percent"))
    percent_text = f"{percent}%" if percent is not None else "--"
    status = str(summary.get("status") or "").lower()
    accent = ACCENT if status == "charging" or summary.get("ac_online") else FG
    rows = []

    def add(name, text, row, col=0, span=4, colour=FG, size=10, row_span=1, mode=None):
        rows.append({
            "name": name,
            "text": text,
            "row": row,
            "col": col,
            "span": span,
            "row_span": row_span,
            "colour": colour,
            "size": size,
            "mode": mode,
        })

    add("battery_big_icon", _battery_glyph(percent), 0, 0, 1, accent, 30, 2)
    add("battery_big_percent", percent_text, 0, 1, 3, FG, 22, 2)
    add("battery_progress", _battery_progress_bar(percent), 2, 0, 4, accent, 12)
    add("battery_status", _battery_status_line(summary), 3)
    add(
        "battery_ac",
        "AC online" if summary.get("ac_online") else "On battery",
        4, 0, 4, FG_DIM, 9,
    )
    row = 5
    devices = [d for d in (summary.get("devices") or ()) if isinstance(d, dict)]
    if len(devices) > 1:
        for index, device in enumerate(devices):
            add(
                f"battery_device_{index}",
                _battery_device_line(device),
                row, 0, 4, FG_DIM, 9,
            )
            row += 1
    add("power_mode_header", "Power mode", row, 0, 4, FG_DIM, 9)
    row += 1
    if power_mode.get("available"):
        current = power_mode.get("current")
        for index, mode in enumerate(power_mode.get("modes") or ()):
            is_current = mode == current
            add(
                f"power_mode_mark_{index}",
                CHECK_ICON if is_current else "",
                row, 0, 1, ACCENT, 10,
            )
            add(
                f"power_mode_label_{index}",
                _power_mode_label(mode),
                row, 1, 3, ACCENT if is_current else FG, 10,
                mode=mode,
            )
            row += 1
        add(
            "power_mode_note",
            f"via {power_mode.get('source')}",
            row, 0, 4, FG_MUTED, 8,
        )
        row += 1
    else:
        add(
            "power_mode_hint",
            power_mode.get("reason") or "Power modes unavailable",
            row, 0, 4, FG_MUTED, 9,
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


def _build_battery_popup(qtile, summary, power_mode=None, holder=None):
    holder = holder if isinstance(holder, dict) else {}
    power_mode = (
        power_mode if isinstance(power_mode, dict) else _power_mode_state()
    )
    rows = _battery_popup_lines(summary, power_mode)
    controls = []
    for row in rows:
        kwargs = {
            "name": row["name"],
            "text": row["text"],
            "row": row["row"],
            "col": row["col"],
            "row_span": row["row_span"],
            "col_span": row["span"],
            "font": FONT,
            "fontsize": row["size"],
            "foreground": row["colour"],
            "h_align": "left",
            "v_align": "middle",
            "can_focus": False,
        }
        if row.get("mode") is not None:
            kwargs["mouse_callbacks"] = {
                "Button1": (
                    lambda mode=row["mode"]: _apply_power_mode(power_mode, holder, mode)
                )
            }
        controls.append(PopupText(**kwargs))
    row_count = max((row["row"] + row["row_span"] for row in rows), default=1)
    popup = PopupGridLayout(
        qtile,
        rows=row_count,
        cols=4,
        controls=controls,
        width=300,
        height=12 + row_count * BATTERY_ROW_HEIGHT,
        margin=6,
        background=BAR_BG,
        border=HAIR,
        border_width=1,
        opacity=1,
        close_on_click=False,
        keyboard_navigation=False,
        initial_focus=None,
        hide_on_mouse_leave=True,
        hide_interval=0.35,
        hide_on_timeout=0,
    )
    holder["popup"] = popup
    holder["controls"] = {
        getattr(control, "name", None): control
        for control in controls
        if getattr(control, "name", None) is not None
    }
    return popup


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

    def build(self, qtile):
        state = self.holder.get("state") or {}
        return _build_battery_popup(
            qtile, state.get("summary"), state.get("power_mode"), self.holder
        )


def _show_battery_popup(widget):
    """Open or close the battery flyout (thin wrapper over BatteryFlyout).

    Cross-close goes through ``_active_flyout`` only: the legacy
    ``_network_popup`` holder is gone (T158).
    """
    if isinstance(_active_flyout, BatteryFlyout) and _active_flyout.is_open():
        _active_flyout.close()
        return True
    if _active_flyout is not None:
        _close_active_flyout()
    if not widget._present():
        return False
    return BatteryFlyout(widget).open()


def _battery():
    return SysBattery(
        battery_name=BATTERY_NAME,
        font=FONT,
        fontsize=10,
        background=TRANSPARENT,
        foreground=FG,
        accent=ACCENT,
        padding=4,
        update_interval=60,
    )


def _run_nmcli(*args):
    """Run one nmcli query or action with a short timeout; None on failure."""
    try:
        result = subprocess.run(
            ["nmcli", *args],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except Exception:
        logger.debug("nmcli %s failed", " ".join(args), exc_info=True)
        return None
    if result.returncode != 0:
        logger.debug("nmcli %s exited %s", " ".join(args), result.returncode)
        return None
    return result.stdout or ""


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

    def add(name, text, row, col=0, span=4, colour=FG, size=10, action=None):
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
        add("network_header", "NetworkManager not found", 0, 0, 4, FG, 12)
        add(
            "network_hint",
            f"Install {NETWORK_PACKAGE} (nmcli) to manage networking",
            1,
            0,
            4,
            FG_MUTED,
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
        ACCENT if _device_connected(primary) else FG_MUTED,
        12,
    )
    row = 1
    for index, device in enumerate(devices[:NETWORK_MAX_DEVICE_ROWS]):
        add(f"network_device_{index}", _network_device_line(device), row, 0, 4, FG_DIM, 9)
        row += 1
    if not devices:
        add("network_empty", "No network devices", row, 0, 4, FG_MUTED, 9)
        row += 1
    add("network_ipv4", _network_address_line("IPv4", state.get("ipv4")), row, 0, 4, FG, 9)
    row += 1
    add("network_ipv6", _network_address_line("IPv6", state.get("ipv6")), row, 0, 4, FG, 9)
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
        ACCENT if state.get("wifi_ssid") else FG_DIM,
        9,
    )
    row += 1
    add("network_action_wifi", _wifi_action_label(radio), row, 0, 4, FG, 10, action="wifi")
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
            FG,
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
            FG,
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
            FG_MUTED,
            9,
        )
        row += 1
    return rows


def _set_wifi_radio(enabled, run=None):
    run = run or _run_nmcli
    return run("radio", "wifi", "on" if enabled else "off") is not None


def _set_device_connected(device, connect, run=None):
    if not device:
        return False
    run = run or _run_nmcli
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
        applied = _set_wifi_radio(not bool(state.get("wifi_radio")))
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


def _build_network_popup(qtile, state, holder=None):
    """Network flyout: device states, addresses, wifi info and action rows."""
    holder = holder if isinstance(holder, dict) else {}
    rows = _network_popup_lines(state)
    controls = []
    for row in rows:
        kwargs = {
            "name": row["name"],
            "text": row["text"],
            "row": row["row"],
            "col": row["col"],
            "row_span": 1,
            "col_span": row["span"],
            "font": FONT,
            "fontsize": row["size"],
            "foreground": row["colour"],
            "h_align": "left",
            "v_align": "middle",
            "can_focus": False,
        }
        if row.get("action"):
            kwargs["mouse_callbacks"] = {
                "Button1": (
                    lambda action=row["action"]: _apply_network_action(holder, action)
                )
            }
        controls.append(PopupText(**kwargs))
    row_count = max((row["row"] + 1 for row in rows), default=1)
    popup = PopupGridLayout(
        qtile,
        rows=row_count,
        cols=4,
        controls=controls,
        width=NETWORK_POPUP_WIDTH,
        height=12 + row_count * NETWORK_ROW_HEIGHT,
        margin=6,
        background=BAR_BG,
        border=HAIR,
        border_width=1,
        opacity=1,
        close_on_click=False,
        keyboard_navigation=False,
        initial_focus=None,
        hide_on_mouse_leave=True,
        hide_interval=0.35,
        hide_on_timeout=0,
    )
    holder["popup"] = popup
    holder["controls"] = {
        getattr(control, "name", None): control
        for control in controls
        if getattr(control, "name", None) is not None
    }
    return popup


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

    def build(self, qtile):
        return _build_network_popup(
            qtile, self.holder.get("state") or {}, self.holder
        )

    def on_action(self, action):
        return _apply_network_action(self.holder, action)


def _schedule_network_poll(qtile):
    """Schedule the next 2 s refresh; only runs while the flyout is open."""
    flyout = _active_flyout
    if not isinstance(flyout, NetworkFlyout) or not flyout.is_open():
        return False
    return flyout.schedule_poll(qtile)


def _network_poll_tick():
    """One 2 s refresh: rebuild on structural change, update otherwise."""
    flyout = _active_flyout
    if not isinstance(flyout, NetworkFlyout) or not flyout.is_open():
        return False
    flyout.poll_tick()
    return _schedule_network_poll(flyout.qtile)


def _rebuild_network_popup():
    """Reopen the flyout with the same anchor after a structural change."""
    flyout = _active_flyout
    if not isinstance(flyout, NetworkFlyout):
        return False
    return flyout.rebuild()


def _show_network_popup(widget):
    """Open or close the network flyout (thin wrapper over NetworkFlyout).

    Cross-close goes through the single ``_active_flyout`` registry (T158).
    """
    if isinstance(_active_flyout, NetworkFlyout) and _active_flyout.is_open():
        _active_flyout.close()
        return True
    if _active_flyout is not None:
        _close_active_flyout()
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
        config.setdefault("font", FONT)
        config.setdefault("fontsize", 10)
        config.setdefault("background", TRANSPARENT)
        config.setdefault("foreground", FG)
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
            self.drawer.clear(self.background or TRANSPARENT)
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
        colour = self.foreground if up else FG_MUTED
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

    def button_press(self, x, y, button):
        if button == 1:
            try:
                if _show_network_popup(self):
                    return
            except Exception:
                logger.debug("SysNetwork popup failed", exc_info=True)
        parent = getattr(super(), "button_press", None)
        if callable(parent):
            return parent(x, y, button)


def _network():
    return SysNetwork(
        font=FONT,
        fontsize=10,
        background=TRANSPARENT,
        foreground=FG,
        accent=ACCENT,
        padding=4,
        update_interval=30,
    )


widget_defaults = dict(
    font=FONT,
    fontsize=11,
    padding=3,
    background=TRANSPARENT,
    foreground=FG,
)
extension_defaults = widget_defaults.copy()

def _detect_monitor_count():
    try:
        import xcffib
        import xcffib.randr
        conn = xcffib.Connection()
    except Exception:
        logger.exception("xcffib RandR unavailable; assuming 2 screens")
        return 2
    try:
        root = conn.setup.roots[0].root
        randr = conn(xcffib.randr.key)
        resources = randr.GetScreenResources(root).reply()
        timestamp = resources.config_timestamp
        count = 0
        for output in resources.outputs:
            try:
                info = randr.GetOutputInfo(output, timestamp).reply()
            except Exception:
                continue
            if getattr(info, "crtc", 0):
                count += 1
        return count if count > 0 else 2
    except Exception:
        logger.exception("RandR monitor detection failed; assuming 2 screens")
        return 2
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass


MONITOR_COUNT = _detect_monitor_count()


def _show_desktop_strip():
    return ShowDesktopStrip()


_GSIMPLE_CAL_NAME = "gsimplecal"
_GSIMPLE_CAL_CLASS_RE = re.compile(r"^gsimplecal$", re.IGNORECASE)
_gsimplecal_anchor = None


def _is_gsimplecal_window(win):
    if win is None:
        return False
    try:
        wm_class = win.get_wm_class() or ()
    except Exception:
        wm_class = ()
    if isinstance(wm_class, str):
        wm_class = (wm_class,)
    try:
        if any(isinstance(value, str)
               and _GSIMPLE_CAL_CLASS_RE.match(value.strip())
               for value in wm_class):
            return True
    except TypeError:
        pass
    name = getattr(win, "name", None)
    return isinstance(name, str) and name.strip().lower() == _GSIMPLE_CAL_NAME


def _find_gsimplecal_window(qtile):
    if qtile is None:
        return None
    windows = getattr(qtile, "windows_map", None)
    if windows is None:
        return None
    values = windows.values() if hasattr(windows, "values") else windows
    for win in values:
        if _is_gsimplecal_window(win):
            return win
    return None


def _clock_anchor(widget):
    bar = getattr(widget, "bar", None) if widget is not None else None
    if bar is None:
        return None
    screen = (getattr(bar, "screen", None)
              or getattr(widget, "screen", None)
              or getattr(getattr(widget, "qtile", None),
                         "current_screen", None))
    if screen is None:
        return None
    try:
        anchor_x = (float(getattr(bar, "x", 0) or 0)
                    + float(getattr(widget, "offsetx", 0) or 0)
                    + float(getattr(widget, "width", 0) or 0) / 2.0)
    except (TypeError, ValueError):
        return None
    return {"bar": bar, "screen": screen, "anchor_x": anchor_x}


def _find_clock_anchor(screen):
    if screen is None:
        return None
    for side in ("bottom", "top", "left", "right"):
        bar = getattr(screen, side, None)
        if bar is None:
            continue
        for item in getattr(bar, "widgets", None) or ():
            if (isinstance(item, widget.Clock)
                    or getattr(item, "name", None) == "clock"):
                anchor = _clock_anchor(item)
                if anchor is not None:
                    return anchor
    return None


def _toggle_gsimplecal(widget=None):
    global _gsimplecal_anchor
    qtile = getattr(widget, "qtile", None) if widget is not None else None
    if qtile is None:
        qtile = _current_qtile(widget)
    if _find_gsimplecal_window(qtile) is not None:
        _gsimplecal_anchor = None
    else:
        _gsimplecal_anchor = _clock_anchor(widget)
    binary = shutil.which(_GSIMPLE_CAL_NAME)
    if not binary:
        _gsimplecal_anchor = None
        logger.debug("gsimplecal is not installed; Clock click is a no-op")
        return False
    _spawn([binary])
    return True


def _center_position(screen, width, height):
    sx = float(getattr(screen, "x", 0) or 0)
    sy = float(getattr(screen, "y", 0) or 0)
    sw = float(getattr(screen, "width", 0) or 0)
    sh = float(getattr(screen, "height", 0) or 0)
    x = sx + max(0.0, (sw - width) / 2.0) if sw > 0 else sx
    y = sy + max(0.0, (sh - height) / 2.0) if sh > 0 else sy
    if sw > 0:
        x = min(max(x, sx), sx + sw - width)
    if sh > 0:
        y = min(max(y, sy), sy + sh - height)
    return int(round(x)), int(round(y))


def _place_gsimplecal_window(win, qtile, group=None):
    """Float gsimplecal above the clicked Clock (or center it)."""
    global _gsimplecal_anchor
    if not _is_gsimplecal_window(win):
        return False
    try:
        win.can_steal_focus = False
        screen = getattr(group, "screen", None) if group is not None else None
        if screen is None:
            screen = _cursor_screen(qtile) or getattr(qtile, "current_screen", None)
        width = int(getattr(win, "width", 0) or 0)
        height = int(getattr(win, "height", 0) or 0)
        if width <= 0:
            width = 280
        if height <= 0:
            height = 220
        anchor = None
        pending = _gsimplecal_anchor
        _gsimplecal_anchor = None
        pending_screen = pending.get("screen") if isinstance(pending, dict) else None
        if isinstance(pending, dict) and (screen is None
                                          or pending_screen is None
                                          or pending_screen is screen):
            anchor = pending
        if anchor is None:
            anchor = _find_clock_anchor(screen)
        bar = anchor.get("bar") if anchor else None
        anchor_x = anchor.get("anchor_x") if anchor else None
        if (bar is not None and anchor_x is not None and qtile is not None
                and screen is not None):
            rel_x, rel_y = _task_menu_position(bar, qtile, anchor_x, width, height)
            origin = (getattr(qtile, "current_screen", None)
                      or getattr(bar, "screen", None) or screen)
            x = rel_x + float(getattr(origin, "x", 0) or 0)
            y = rel_y + float(getattr(origin, "y", 0) or 0)
        elif screen is not None:
            x, y = _center_position(screen, width, height)
        else:
            return False
        win.x = int(round(x))
        win.y = int(round(y))
        if screen is not None:
            win.float_x = win.x - int(round(float(getattr(screen, "x", 0) or 0)))
            win.float_y = win.y - int(round(float(getattr(screen, "y", 0) or 0)))
        return True
    except Exception:
        logger.debug("gsimplecal placement failed", exc_info=True)
        return False


@hook.subscribe.group_window_add
def _on_gsimplecal_group_window_add(group, win):
    if not _is_gsimplecal_window(win):
        return
    qtile = getattr(group, "qtile", None) if group is not None else None
    if qtile is None:
        qtile = _current_qtile(win)
    _schedule_gsimplecal_popup(win, group, qtile)


def _apply_gsimplecal_popup(win, group, qtile):
    """Place, raise above normal windows and focus gsimplecal (T119).

    Only gsimplecal takes focus; every other popup keeps no-focus-steal.
    """
    if not _is_gsimplecal_window(win):
        return False
    _place_gsimplecal_window(win, qtile, group)
    try:
        win.keep_above(True)
        win.bring_to_front()
    except Exception:
        logger.debug("gsimplecal raise failed", exc_info=True)
    try:
        group.focus(win, warp=False)
        screen = getattr(group, "screen", None)
        current = getattr(qtile, "current_screen", None) if qtile is not None else None
        if screen is not None and current is not None and screen is not current:
            # Group.focus() skips input focus when the group lives on a
            # non-current screen; the popup is still visible, so focus it.
            win.focus(warp=False)
        return True
    except Exception:
        logger.debug("gsimplecal focus failed", exc_info=True)
        return False


def _schedule_gsimplecal_popup(win, group, qtile):
    # group.add() fires group_window_add before the window joins
    # group.windows and gets its float state: placing it inside the hook
    # makes win.floating=True hit qtile's mark_floating KeyError and focus
    # is dropped, so both run once the add completes.
    if qtile is not None and hasattr(qtile, "call_later"):
        try:
            qtile.call_later(0, _apply_gsimplecal_popup, win, group, qtile)
            return True
        except Exception:
            logger.debug("gsimplecal popup scheduling failed", exc_info=True)
    return _apply_gsimplecal_popup(win, group, qtile)


def _make_bar():
    lead = PillSpacer(length=bar.STRETCH)
    lead._pill_role = "lead"
    gap1 = PillSpacer(length=bar.STRETCH)
    gap1._pill_role = "gap1"
    gap2 = PillSpacer(length=bar.STRETCH)
    gap2._pill_role = "gap2"
    trail = PillSpacer(length=bar.STRETCH)
    trail._pill_role = "trail"
    clock = widget.Clock(
        format="%I:%M %p\n%m/%d/%Y",
        font=FONT,
        fontsize=9,
        background=TRANSPARENT,
        foreground=FG,
        padding=6,
        update_interval=60,
        mouse_callbacks={"Button1": lambda: _toggle_gsimplecal(clock)},
    )
    widgets = [
        lead,
        _groupbox(),
        gap1,
        _dock_widget(),
        TaskList(**TASKLIST),
        gap2,
        _status_notifier(),
        _network(),
        _volume_widget(),
        _battery(),
        clock,
        trail,
        _show_desktop_strip(),
    ]
    return FloatingPillBar(
        widgets,
        38,
        background=TRANSPARENT,
        opacity=1,
        border_width=0,
        border_color=TRANSPARENT,
        margin=0,
        reserve=False,
    )

screens = [Screen(bottom=_make_bar()) for _ in range(MONITOR_COUNT)]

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
_GLAZEWM_IGNORE_TITLES = (
    "Minecraft",
    "Roblox",
    "Task Manager",
    "Calculator",
    "LocalSend",
    "WhatsApp",
)
_GLAZEWM_IGNORE_PROCESSES = (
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
)
_GLAZEWM_PIP_TITLE = re.compile(r"[Pp]icture.in.[Pp]icture")
_GLAZEWM_PIP_CLASS = re.compile(r"Chrome_WidgetWin_1|MozillaDialogClass")
_GLAZEWM_POWERTOYS_ACCENT_CLASS = re.compile(
    r"HwndWrapper\[PowerToys\.PowerAccent.*?\]"
)
_GLAZEWM_POWERTOYS_PEEK_TITLE = re.compile(r".*? - Peek")
_GLAZEWM_LIVELY_CLASS = re.compile(r"HwndWrapper")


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


def _glazewm_process_predicate(names):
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


_GLAZEWM_PROCESS_MATCH = _glazewm_process_predicate(_GLAZEWM_IGNORE_PROCESSES)
_GLAZEWM_POWERTOYS_MATCH = _glazewm_process_predicate(("PowerToys",))
_GLAZEWM_LIVELY_MATCH = _glazewm_process_predicate(("Lively",))


def _glazewm_powertoys_accent(win):
    return (_GLAZEWM_POWERTOYS_MATCH(win)
            and _wm_class_matches(win, _GLAZEWM_POWERTOYS_ACCENT_CLASS))


def _glazewm_powertoys_peek(win):
    return (_GLAZEWM_POWERTOYS_MATCH(win)
            and _title_matches(win, _GLAZEWM_POWERTOYS_PEEK_TITLE))


def _glazewm_lively(win):
    return (_GLAZEWM_LIVELY_MATCH(win)
            and _wm_class_matches(win, _GLAZEWM_LIVELY_CLASS))


def _glazewm_ignore_float_rules():
    rules = [Match(title=title) for title in _GLAZEWM_IGNORE_TITLES]
    rules.extend([
        Match(func=_GLAZEWM_PROCESS_MATCH),
        Match(title=_GLAZEWM_PIP_TITLE, wm_class=_GLAZEWM_PIP_CLASS),
        Match(func=_glazewm_powertoys_accent),
        Match(func=_glazewm_powertoys_peek),
        Match(func=_glazewm_lively),
    ])
    return rules


floating_layout = Floating(
    float_rules=[
        *Floating.default_float_rules,
        Match(wm_type="desktop"),
        Match(func=_is_gsimplecal_window),
        *_glazewm_ignore_float_rules(),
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


def _mouse_spotlight_self_test():
    """Offline assertions for the pointer spotlight trigger."""
    if mouse_spotlight is None:
        return True
    assert mouse_spotlight.self_test()
    matches = [
        key for key in keys
        if key.key == "space" and sorted(key.modifiers) == ["control", "mod1"]
    ]
    assert matches == [_MOUSE_SPOTLIGHT_KEY], matches
    return True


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


def _screen_ruler_self_test():
    """Offline assertions for the screen ruler trigger."""
    if screen_ruler is None:
        return True
    assert screen_ruler._self_test()
    matches = [
        key for key in keys
        if key.key == "m" and sorted(key.modifiers) == ["control", "mod4", "shift"]
    ]
    assert matches == [_SCREEN_RULER_KEY], matches
    return True


keys = [
    # Focus: Alt + hjkl, wasd, arrows (crosses monitor boundaries).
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

    # Move window: GlazeWM parity (wasd + arrows only), plus Win+Shift+Arrow
    # to move the focused window to the spatial neighbor monitor.
    Key([mod, "shift"], "a", lazy.function(_move_window_direction, "left")),
    Key([mod, "shift"], "Left", lazy.function(_move_window_direction, "left")),
    Key([mod, "shift"], "d", lazy.function(_move_window_direction, "right")),
    Key([mod, "shift"], "Right", lazy.function(_move_window_direction, "right")),
    Key(["mod4", "shift"], "Left", lazy.function(_move_window_to_other_monitor, -1)),
    Key(["mod4", "shift"], "Right", lazy.function(_move_window_to_other_monitor, 1)),
    Key([mod, "shift"], "w", lazy.function(_move_window_direction, "up")),
    Key([mod, "shift"], "Up", lazy.function(_move_window_direction, "up")),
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
        Key([], "s", lazy.function(_resize_height, -2)),
        Key([], "Up", lazy.function(_resize_height, 2)),
        Key([], "j", lazy.function(_resize_height, -2)),
        Key([], "w", lazy.function(_resize_height, 2)),
        Key([], "Down", lazy.function(_resize_height, -2)),
        Key([], "Escape", lazy.ungrab_chord()),
        Key([], "Return", lazy.ungrab_chord()),
        Key([mod], "r", lazy.ungrab_chord()),
    ]),

    # Window actions.
    Key([mod], "v", lazy.layout.toggle_split()),
    Key([mod], "t", lazy.function(_win_toggle_float)),
    Key([mod], "f", lazy.function(_win_fullscreen)),
    Key([mod], "m", lazy.function(_win_minimize)),
    Key([mod], "q", lazy.function(_win_kill)),
    Key([mod, "shift"], "q", lazy.function(_win_close)),
    _WM_PAUSE_KEY,

    # Applications and launcher.
    Key([mod], "Return", lazy.spawn("kitty")),
    Key([mod], "e", lazy.spawn("pcmanfm-qt")),
    Key([mod], "c", lazy.spawn("code")),
    Key([mod], "b", lazy.spawn("xdg-open " + BROWSER_HOME)),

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
    Key(["mod4"], "r", lazy.spawn("rofi -show combi")),
    Key(["mod4", "control"], "t", lazy.function(_win_toggle_keep_above)),
    Key(["mod4"], "x", lazy.function(_show_power_menu)),

    # Media and brightness keys (OSD).
    Key([], "XF86AudioRaiseVolume", lazy.function(_osd_volume, 5)),
    Key([], "XF86AudioLowerVolume", lazy.function(_osd_volume, -5)),
    Key([], "XF86AudioMute", lazy.function(_osd_mute)),
    Key([], "XF86MonBrightnessUp", lazy.function(_osd_brightness, 5)),
    Key([], "XF86MonBrightnessDown", lazy.function(_osd_brightness, -5)),

    # Config lifecycle.
    Key([mod, "control"], "r", lazy.reload_config()),
    Key([mod, "control"], "q", lazy.shutdown()),
]

_DRAG_SIZE_ORIGIN = (None, 0, 0)


def _drag_screen_of(win):
    screen = getattr(win, "screen", None)
    if screen is not None:
        return screen
    return getattr(getattr(win, "group", None), "screen", None)


def _drag_same_screen(first, second):
    if first is None or second is None or first is second:
        return True
    try:
        if first == second:
            return True
    except Exception:
        pass
    a = getattr(first, "index", None)
    b = getattr(second, "index", None)
    return a is not None and b is not None and a == b


def _drag_contains(win, px, py):
    try:
        left, top, right, bottom = win.edges
        return left <= px <= right and top <= py <= bottom
    except Exception:
        pass
    try:
        x = int(win.x)
        y = int(win.y)
        return x <= px < x + int(win.width) and y <= py < y + int(win.height)
    except Exception:
        return False


def _drag_pointer_screen(qtile, px, py):
    finder = getattr(qtile, "find_screen", None)
    if callable(finder):
        try:
            screen = finder(px, py)
            if screen is not None:
                return screen
        except Exception:
            pass
    sources = (
        getattr(qtile, "screens", None),
        getattr(getattr(qtile, "core", None), "screens", None),
    )
    for screens in sources:
        for screen in screens or ():
            try:
                x = int(screen.x)
                y = int(screen.y)
                width = int(screen.width)
                height = int(screen.height)
            except Exception:
                continue
            if x <= px < x + width and y <= py < y + height:
                return screen
    return None


def _drag_tiled_swap_allowed(qtile, win):
    win_screen = _drag_screen_of(win)
    getter = getattr(getattr(qtile, "core", None), "get_mouse_position", None)
    if not callable(getter):
        return True
    try:
        position = getter()
        if position is None or len(position) < 2:
            return True
        px, py = int(position[0]), int(position[1])
    except Exception:
        return True
    if win_screen is not None:
        pointer_screen = _drag_pointer_screen(qtile, px, py)
        if pointer_screen is not None and not _drag_same_screen(win_screen, pointer_screen):
            return False
    group = getattr(win, "group", None)
    for other in getattr(group, "windows", ()) or ():
        if other is win or bool(getattr(other, "floating", False)):
            continue
        if not _drag_contains(other, px, py):
            continue
        other_screen = _drag_screen_of(other)
        if (win_screen is not None and other_screen is not None
                and not _drag_same_screen(win_screen, other_screen)):
            return False
    return True


def _drag_size_of(win):
    try:
        width, height = win.get_size()
        return int(width), int(height)
    except Exception:
        try:
            return int(win.width), int(win.height)
        except Exception:
            return 0, 0


def _drag_start_size(qtile):
    global _DRAG_SIZE_ORIGIN
    win = getattr(qtile, "current_window", None)
    width, height = _drag_size_of(win) if win is not None else (0, 0)
    _DRAG_SIZE_ORIGIN = (win, width, height)
    return width, height


def _drag_split_extent(current, horizontal, win, qtile):
    node = getattr(current, "current", None)
    parent = getattr(node, "parent", None)
    while parent is not None and bool(getattr(parent, "split_horizontal", False)) != horizontal:
        node = parent
        parent = getattr(parent, "parent", None)
    if parent is not None:
        try:
            size = int(getattr(parent, "w" if horizontal else "h", 0))
            if size > 0:
                return size
        except Exception:
            pass
    screens = (
        getattr(getattr(win, "group", None), "screen", None),
        getattr(qtile, "current_screen", None),
    )
    for screen in screens:
        if screen is None:
            continue
        try:
            size = int(getattr(screen, "width" if horizontal else "height", 0))
            if size > 0:
                return size
        except Exception:
            pass
    width, height = _drag_size_of(win)
    return max(1, width if horizontal else height)


def _drag_set_position_floating(qtile, x, y):
    win = qtile.current_window
    if win is None or _is_desktop(win):
        return
    try:
        if bool(getattr(win, "floating", False)):
            win.set_position_floating(int(x), int(y))
            return
        if not _drag_tiled_swap_allowed(qtile, win):
            return
        win.set_position(int(x), int(y))
    except Exception:
        logger.exception("drag move failed")


def _drag_set_size_floating(qtile, x, y):
    win = qtile.current_window
    if win is None or _is_desktop(win):
        return
    try:
        if bool(getattr(win, "floating", False)):
            win.set_size_floating(int(x), int(y))
            return
        current = getattr(qtile, "current_layout", None)
        if current is None:
            current = getattr(getattr(win, "group", None), "layout", None)
        if not (isinstance(current, layout.Bsp)
                or getattr(current, "name", None) == "bsp"):
            return
        origin_win, width, height = _DRAG_SIZE_ORIGIN
        if origin_win is not win:
            width, height = _drag_size_of(win)
        dx = int(x) - int(width)
        dy = int(y) - int(height)
        if dx == 0 and dy == 0:
            return
        horizontal = abs(dx) >= abs(dy)
        delta_px = dx if horizontal else dy
        extent = _drag_split_extent(current, horizontal, win, qtile)
        delta = int(round(delta_px * 100.0 / max(1, extent)))
        if delta == 0 or not _bsp_adjust_split(current, delta, horizontal):
            return
        group = getattr(current, "group", None) or getattr(win, "group", None)
        layout_all = getattr(group, "layout_all", None)
        if callable(layout_all):
            layout_all()
    except Exception:
        logger.exception("drag resize failed")


mouse = [
    Drag([mod], "Button1", lazy.function(_drag_set_position_floating),
         start=lazy.window.get_position()),
    Drag([mod], "Button3", lazy.function(_drag_set_size_floating),
         start=lazy.function(_drag_start_size)),
    Click([mod], "Button2", lazy.window.bring_to_front()),
]


def _drag_tiled_self_test():
    """Offline assertions for Alt+drag tiled swap and Bsp split resize."""
    from types import SimpleNamespace

    class FakeScreen:
        def __init__(self, index, x, y, width=1000, height=800):
            self.index = index
            self.x = x
            self.y = y
            self.width = width
            self.height = height

    class FakeLayout:
        name = "bsp"

        def __init__(self, group, current):
            self.group = group
            self.current = current
            self.swaps = []

        def swap(self, first, second):
            self.swaps.append((first, second))
            windows = self.group.windows
            i, j = windows.index(first), windows.index(second)
            windows[i], windows[j] = windows[j], windows[i]

    class FakeGroup:
        def __init__(self, screen):
            self.screen = screen
            self.windows = []
            self.layout = None
            self.layout_calls = 0

        def layout_all(self):
            self.layout_calls += 1

    class FakeWindow:
        def __init__(self, name, group, x, y, width=500, height=300,
                     floating=False, desktop=False):
            self.name = name
            self.group = group
            self.screen = group.screen
            self.x = x
            self.y = y
            self.width = width
            self.height = height
            self._floating = bool(floating)
            self.floating_changes = 0
            self._desktop = desktop
            self.position_floating_calls = []
            self.size_floating_calls = []
            self.set_position_calls = []
            self.swap_target = None

        @property
        def floating(self):
            return self._floating

        @floating.setter
        def floating(self, value):
            value = bool(value)
            if value != self._floating:
                self._floating = value
                self.floating_changes += 1

        def get_wm_type(self):
            return "desktop" if self._desktop else "normal"

        def get_size(self):
            return self.width, self.height

        def get_position(self):
            return self.x, self.y

        @property
        def edges(self):
            return (self.x, self.y, self.x + self.width, self.y + self.height)

        def set_position_floating(self, x, y):
            self.position_floating_calls.append((x, y))
            self.x, self.y = x, y

        def set_size_floating(self, width, height):
            self.size_floating_calls.append((width, height))
            self.width, self.height = width, height

        def set_position(self, x, y):
            self.set_position_calls.append((x, y))
            if self.floating:
                return
            if self.swap_target is not None:
                self.swap_target(self, x, y)

    class FakeQtile:
        def __init__(self, screen):
            self.screens = [screen]
            self.current_screen = screen
            self.current_group = None
            self.current_layout = None
            self.current_window = None
            self.pointer = (0, 0)
            self.core = SimpleNamespace(
                get_mouse_position=lambda: self.pointer)

    def make_nodes(horizontal=True):
        root = SimpleNamespace(
            parent=None, children=[], split_horizontal=horizontal,
            split_ratio=50.0, w=1000, h=600)
        first = SimpleNamespace(
            parent=root, children=[], split_horizontal=False, split_ratio=50.0,
            w=500, h=600)
        second = SimpleNamespace(
            parent=root, children=[], split_horizontal=False, split_ratio=50.0,
            w=500, h=600)
        root.children = [first, second]
        return root, first

    s0 = FakeScreen(0, 0, 0)
    s1 = FakeScreen(1, 1000, 0)
    group = FakeGroup(s0)
    root, current_node = make_nodes(True)
    layout = FakeLayout(group, current_node)
    group.layout = layout
    q = FakeQtile(s0)
    q.current_group = group
    q.current_layout = layout
    first = FakeWindow("first", group, 0, 0)
    second = FakeWindow("second", group, 500, 0)
    desktop = FakeWindow("desktop", group, 0, 0, desktop=True)
    floating = FakeWindow("floating", group, 150, 80, 300, 200, floating=True)
    group.windows = [first, second]

    # Tiled Alt+Button1: swap under pointer, never floats, no float_change.
    def swap_target(dragged, _x, _y):
        px, py = q.pointer
        for other in dragged.group.windows:
            if other is dragged or other.floating:
                continue
            if other.x <= px <= other.x + other.width and \
                    other.y <= py <= other.y + other.height:
                dragged.group.layout.swap(dragged, other)
                return

    first.swap_target = swap_target
    q.current_window = first
    q.pointer = (600, 100)
    _drag_set_position_floating(q, 700, 400)
    assert first.set_position_calls == [(700, 400)]
    assert layout.swaps == [(first, second)]
    assert group.windows == [second, first]
    assert first.floating is False and first.floating_changes == 0
    assert not first.position_floating_calls

    # Cross-screen tiled Alt+Button1 is a no-op and never floats.
    group.windows = [first, second]
    first.set_position_calls.clear()
    layout.swaps.clear()
    q.pointer = (1100, 100)
    other_screen = FakeWindow("other", group, 1000, 0)
    other_screen.screen = s1
    q.screens = [s0, s1]
    _drag_set_position_floating(q, 1500, 100)
    assert not first.set_position_calls and not layout.swaps
    assert first.floating is False and first.floating_changes == 0

    # Floating Alt+Button1/Button3 unchanged.
    group.windows = [first, second, floating]
    q.pointer = (600, 100)
    q.current_window = floating
    _drag_set_position_floating(q, 120, 90)
    _drag_set_size_floating(q, 640, 480)
    assert floating.position_floating_calls == [(120, 90)]
    assert floating.size_floating_calls == [(640, 480)]
    assert not floating.set_position_calls and floating.floating is True
    assert floating.floating_changes == 0
    q.screens = [s0]

    # Tiled Alt+Button3: resize nearest Bsp split from cumulative delta.
    q.current_window = first
    q.pointer = (600, 100)
    group.windows = [first, second]
    origin = _drag_start_size(q)
    assert origin == (500, 300), origin
    _drag_set_size_floating(q, origin[0] + 100, origin[1])
    assert root.split_ratio == 60.0, root.split_ratio
    assert group.layout_calls == 1
    assert first.floating is False and first.floating_changes == 0
    assert not first.size_floating_calls
    assert floating.size_floating_calls == [(640, 480)]

    _drag_start_size(q)
    _drag_set_size_floating(q, origin[0] + 5000, origin[1])
    assert root.split_ratio == 95.0, root.split_ratio
    _drag_start_size(q)
    _drag_set_size_floating(q, origin[0] - 5000, origin[1])
    assert root.split_ratio == 5.0, root.split_ratio

    root2, node2 = make_nodes(False)
    layout2 = FakeLayout(group, node2)
    group.layout = layout2
    q.current_layout = layout2
    origin = _drag_start_size(q)
    _drag_set_size_floating(q, origin[0], origin[1] + 60)
    assert root2.split_ratio == 60.0, root2.split_ratio
    assert first.floating is False and first.floating_changes == 0
    group.layout = layout
    q.current_layout = layout

    # Desktop guard: neither Alt+Button1 nor Alt+Button3 touches it.
    q.current_window = desktop
    q.pointer = (600, 100)
    before = root.split_ratio
    _drag_set_position_floating(q, 200, 200)
    _drag_set_size_floating(q, 700, 500)
    assert not desktop.set_position_calls
    assert not desktop.position_floating_calls
    assert not desktop.size_floating_calls
    assert desktop.floating is False and desktop.floating_changes == 0
    assert root.split_ratio == before
    return True


def _glazewm_bindings_self_test():
    """Offline assertions for GlazeWM ignore rules/pause and Win+R."""
    class FakeWindow:
        def __init__(self, title="", wm_class=(), pid=None):
            self.name = title
            self._wm_class = tuple(wm_class)
            self._pid = pid

        def get_wm_class(self):
            return self._wm_class or None

        def get_wm_type(self):
            return "normal"

        def get_wm_role(self):
            return None

        def get_pid(self):
            return self._pid

        def has_fixed_size(self):
            return False

        def has_fixed_ratio(self):
            return False

        def match(self, rule):
            return rule.compare(self)

    def floats(window):
        return floating_layout.match(window)

    for title in ("Minecraft", "Roblox", "Task Manager", "Calculator",
                  "LocalSend", "WhatsApp"):
        assert floats(FakeWindow(title=title)), title
    for title in ("Minecraft Launcher", "Calculator Plus", "Task Manager "):
        assert not floats(FakeWindow(title=title)), title

    for process in _GLAZEWM_IGNORE_PROCESSES:
        assert floats(FakeWindow(wm_class=(process,))), process
        assert floats(FakeWindow(wm_class=(process.lower(),))), process
    for process in ("SpotifyHelper", "cs2_extra", "java-helper", "nope"):
        assert not floats(FakeWindow(wm_class=(process,))), process

    assert floats(FakeWindow(
        title="Picture-in-Picture", wm_class=("Chrome_WidgetWin_1",)))
    assert floats(FakeWindow(
        title="picture in picture", wm_class=("MozillaDialogClass",)))
    assert not floats(FakeWindow(
        title="Picture-in-Picture", wm_class=("kitty",)))
    assert not floats(FakeWindow(
        title="Editor", wm_class=("Chrome_WidgetWin_1",)))

    accent = "HwndWrapper[PowerToys.PowerAccent;1]"
    assert floats(FakeWindow(wm_class=("PowerToys", accent)))
    assert not floats(FakeWindow(wm_class=("kitty", accent)))
    assert floats(FakeWindow(
        title="Settings - Peek", wm_class=("PowerToys", "HwndWrapper[Other]")))
    assert not floats(FakeWindow(
        title="Settings - Peek", wm_class=("kitty", "HwndWrapper[Other]")))
    assert floats(FakeWindow(wm_class=("Lively", "HwndWrapper[Lively;1]")))
    assert not floats(FakeWindow(wm_class=("kitty", "HwndWrapper[Lively;1]")))

    def find_key(modifiers, name):
        matches = [
            key for key in keys
            if getattr(key, "key", None) == name
            and set(getattr(key, "modifiers", ())) == set(modifiers)
        ]
        assert len(matches) == 1, (modifiers, name, len(matches))
        return matches[0]

    win_r = find_key(["mod4"], "r").commands[0]
    assert win_r.name == "spawn", win_r.name
    assert win_r._args == ("rofi -show combi",), win_r._args
    # Alt+Space launcher was removed (T139); Alt+Ctrl+Space spotlight stays.
    assert not [
        key for key in keys
        if getattr(key, "key", None) == "space"
        and set(getattr(key, "modifiers", ())) == {"mod1"}
    ], "Alt+Space launcher bind must stay removed"

    pause_key = find_key([mod, "shift"], "p")
    assert pause_key is _WM_PAUSE_KEY
    assert pause_key.commands[0].name == "function"
    assert pause_key.commands[0]._args[0] is _wm_toggle_pause

    class FakeQtile:
        def __init__(self):
            self.grabbed = []
            self.ungrabs = 0

        def ungrab_keys(self):
            self.grabbed = []
            self.ungrabs += 1

        def grab_key(self, key):
            self.grabbed.append(key)

    global _WM_PAUSED
    previous = _WM_PAUSED
    fake = FakeQtile()
    try:
        _WM_PAUSED = False
        assert _wm_toggle_pause(fake) is True
        assert fake.grabbed == [_WM_PAUSE_KEY]
        assert _wm_toggle_pause(fake) is False
        assert fake.grabbed == list(keys)
        assert fake.ungrabs == 2
    finally:
        _WM_PAUSED = previous
    return True


def _tasklist_fallback_self_test():
    """Offline assertions for per-screen TaskList fallback."""
    from types import SimpleNamespace

    class FakeWindow:
        def __init__(self, name):
            self.name = name
            self.urgent = False

    class FakeScreen:
        def __init__(self, index):
            self.index = index

    s0, s1 = FakeScreen(0), FakeScreen(1)
    dock_widget = DockWidget.__new__(DockWidget)
    dock_widget.name = "dock"
    bar_with_dock = SimpleNamespace(screen=s0, widgets=[dock_widget])
    bar_failed = SimpleNamespace(screen=s1, widgets=[SimpleNamespace(name="spacer")])

    def fake_tasklist(bar):
        task = SimpleNamespace(
            bar=bar,
            windows=[FakeWindow("term"), FakeWindow("browser")],
            icon_size=0,
            max_width=400.0,
            margin_side=0.0,
            spacing=4.0,
            BUTTON_WIDTH=TaskList.BUTTON_WIDTH,
            _window_icon=lambda window: None,
        )
        return task

    active = fake_tasklist(bar_with_dock)
    failed = fake_tasklist(bar_failed)
    assert TaskList.calc_box_widths(active) == []
    boxes = TaskList.calc_box_widths(failed)
    assert len(boxes) == 2, boxes
    assert all(box[3] == TaskList.BUTTON_WIDTH for box in boxes), boxes
    # A failed dock on screen 1 does not suppress TaskList on that bar only.
    assert TaskList.calc_box_widths(fake_tasklist(bar_with_dock)) == []
    assert len(TaskList.calc_box_widths(fake_tasklist(bar_failed))) == 2
    return True


def _workspace_pair_self_test():
    """Offline assertions for paired workspaces, monitor moves, focus warp and bookkeeping no-warp sync."""
    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.label = name
            self.screen = None
            self.windows = []

        def hide(self):
            self.screen = None

        def set_screen(self, screen, warp=True, *args, **kwargs):
            self.screen = screen

    class FakeWindow:
        def __init__(self, name, group):
            self.name = name
            self.group = group
            self.floating = False
            self.minimized = False
            self.hidden = False
            self.togroup_calls = []

        def togroup(self, name, switch_group=False):
            self.togroup_calls.append((name, switch_group))

    class FakeScreen:
        def __init__(self, index, x, group):
            self.index = index
            self.x = x
            self.y = 0
            self.width = 1920
            self.height = 1080
            self.group = group
            self.set_group_calls = []

        def set_group(self, group, save_prev=True, warp=True):
            assert group.screen in (None, self), "unexpected mapped-group swap"
            old = self.group
            self.group = group
            self.set_group_calls.append((group.name, save_prev, warp))
            group.screen = self
            if old is not group:
                old.screen = None

        def focus(self, win, warp=True):
            pass

    names = [n for base in WORKSPACE_BASES for n in (base, base + "b")]
    groups_map = {name: FakeGroup(name) for name in names}
    groups_list = [groups_map[name] for name in names]
    g1, g1b, g2, g2b, g3, g3b = (
        groups_map[k] for k in ("1", "1b", "2", "2b", "3", "3b")
    )
    s0 = FakeScreen(0, 0, g1)
    s1 = FakeScreen(1, 1920, g1b)
    assert _screen_center(s0) == (960.0, 540.0), _screen_center(s0)
    assert _screen_center(s1) == (2880.0, 540.0), _screen_center(s1)
    g1.screen, g1b.screen = s0, s1
    s0.group, s1.group = g1, g1b

    class FakeQtile:
        def __init__(self):
            self.screens = [s0, s1]
            self.groups = groups_list
            self.groups_map = groups_map
            self.current_screen = s0
            self.current_window = None
            self.focus_screen_calls = []

        @property
        def current_group(self):
            return getattr(self.current_screen, "group", None)

        def focus_screen(self, index, warp=True):
            self.focus_screen_calls.append((index, warp))
            self.current_screen = self.screens[index]

    q = FakeQtile()
    _switch_workspace(q, "2")
    # Only the current screen switches; other monitors keep their workspace.
    assert s0.group is g2 and s1.group is g1b, (s0.group.name, s1.group.name)
    assert g2.screen is s0 and g1b.screen is s1
    assert g1.screen is None and g2b.screen is None
    calls_before = (len(s0.set_group_calls), len(s1.set_group_calls))
    _switch_workspace(q, "2")
    assert (len(s0.set_group_calls), len(s1.set_group_calls)) == calls_before
    assert all(entry[1] is False and entry[2] is False
               for entry in s0.set_group_calls + s1.set_group_calls)
    # The same base on another monitor resolves to its own "b" member.
    assert _pair_group_name("2", 0) == "2" and _pair_group_name("2", 1) == "2b"
    assert _pair_group_name("2b", 0) == "2"
    q.current_screen = s1
    _switch_workspace(q, "2")
    assert s0.group is g2 and s1.group is g2b, (s0.group.name, s1.group.name)
    assert s0.set_group_calls[-1] == ("2", False, False)
    assert s1.set_group_calls[-1] == ("2b", False, False)

    # Alt+Shift+N: move the focused window to the current screen's pair
    # member, then switch only that screen.
    win = FakeWindow("w", s1.group)
    q.current_window = win
    _win_togroup(q, "3")
    assert win.togroup_calls[-1] == ("3b", False), win.togroup_calls
    assert s0.group.name == "2" and s1.group.name == "3b", (
        s0.group.name, s1.group.name)
    win.group = s1.group

    # Win+Shift+Right moves the focused window to the neighbor screen group
    # and focuses it with warp=True.
    target_focus = []

    class FocusGroup(FakeGroup):
        def focus(self, w, warp=True):
            target_focus.append((w, warp))

    fg = FocusGroup("3b")
    fg.screen = s1
    s1.group = fg
    q.current_screen = s0
    win.group = s0.group
    win.togroup_calls.clear()
    _move_window_to_other_monitor(q, 1)
    assert win.togroup_calls[-1] == ("3b", False), win.togroup_calls
    assert target_focus and target_focus[-1][1] is True, target_focus
    assert q.focus_screen_calls and q.focus_screen_calls[-1] == (1, True), q.focus_screen_calls

    # CompactGroupBox collapses pair members into one logical dot each;
    # a click switches the workspace of its own bar's screen.
    cb = CompactGroupBox.__new__(CompactGroupBox)
    pair_groups = [groups_map[n] for n in ("1", "1b", "2", "2b")]
    cb.qtile = SimpleNamespace(groups=pair_groups)
    cb.hide_unused = False
    cb.visible_groups = None
    cb.DOT_WIDTH = CompactGroupBox.DOT_WIDTH
    cb.spacing = 2
    cb.margin_x = 2
    cb.margin_y = 1
    pairs = cb._workspace_pairs()
    assert [base for base, _members in pairs] == ["1", "2"], pairs
    assert cb.box_width(cb.groups) == 22, cb.box_width(cb.groups)
    assert cb.calculate_length() == 26, cb.calculate_length()
    q.groups = pair_groups
    cb.qtile = q
    cb.bar = SimpleNamespace(screen=s1)
    cb.click = 14.0
    q.current_screen = s0
    left_before = s0.group.name
    cb.select_group()
    assert s0.group.name == left_before, s0.group.name
    assert s1.group.name == "2b", s1.group.name
    assert q.current_screen is s1, q.current_screen.index

    # Startup/reload normalization repairs only the member suffix per screen
    # (e.g. screen1="2" -> "2b") and the active screen follows the cursor.
    n1, n1b, n2, n2b = (
        FakeGroup("1"), FakeGroup("1b"), FakeGroup("2"), FakeGroup("2b")
    )
    ns0 = FakeScreen(0, 1920, n1)
    ns1 = FakeScreen(1, 0, n2)
    n1.screen, n2.screen = ns0, ns1

    class NormQtile:
        def __init__(self):
            self.screens = [ns0, ns1]
            self.groups_map = {"1": n1, "1b": n1b, "2": n2, "2b": n2b}
            self.groups = [n1, n1b, n2, n2b]
            self.current_screen = ns1
            self.current_window = None
            self.focus_screen_calls = []

        @property
        def current_group(self):
            return getattr(self.current_screen, "group", None)

        def focus_screen(self, index, warp=True):
            self.focus_screen_calls.append((index, warp))
            self.current_screen = self.screens[index]

    nq = NormQtile()
    orig_ptr = getattr(switcher, "_pointer_root_xy", None) if switcher is not None else None
    try:
        if switcher is not None and hasattr(switcher, "_pointer_root_xy"):
            switcher._pointer_root_xy = lambda: (2500, 100)
        _normalize_workspace_pairs(nq)
        assert ns0.group is n1 and ns1.group is n2b, (
            ns0.group.name, ns1.group.name)
        assert n2b.screen is ns1 and n1.screen is ns0
        assert nq.current_screen is ns0, nq.current_screen.index
        assert nq.focus_screen_calls[-1] == (0, False), nq.focus_screen_calls

        # Directional focus crosses monitors with warp=True.
        class DirNode:
            def __init__(self, client):
                self.client = client

        class DirLayout:
            def __init__(self, left=None):
                self.left = left

            def find_left(self):
                return DirNode(self.left) if self.left is not None else None

            def find_right(self):
                return None

            def find_up(self):
                return None

            def find_down(self):
                return None

        class DirGroup(FakeGroup):
            def __init__(self, name):
                super().__init__(name)
                self.layout = DirLayout()
                self.current_window = None
                self.focus_calls = []

            def focus(self, w, warp=True):
                self.focus_calls.append((w, warp))
                self.current_window = w
                warp_focus = getattr(w, "focus", None)
                if callable(warp_focus):
                    warp_focus(warp)

        d_l, d_r = DirGroup("1"), DirGroup("1b")
        ds0 = FakeScreen(0, 0, d_l)
        ds1 = FakeScreen(1, 1920, d_r)
        d_l.screen, d_r.screen = ds0, ds1
        dw_l = FakeWindow("left", d_l)
        dw_l2 = FakeWindow("left2", d_l)
        dw_r = FakeWindow("right", d_r)
        d_l.windows = [dw_l, dw_l2]
        d_l.current_window = dw_l
        d_r.windows = [dw_r]
        d_r.current_window = dw_r

        class DirQtile:
            def __init__(self):
                self.screens = [ds0, ds1]
                self.groups_map = {"1": d_l, "1b": d_r}
                self.groups = [d_l, d_r]
                self.current_screen = ds0
                self.current_window = dw_l
                self.focus_screen_calls = []

            @property
            def current_group(self):
                return self.current_screen.group

            def focus_screen(self, index, warp=True):
                self.focus_screen_calls.append((index, warp))
                self.current_screen = self.screens[index]

        dq = DirQtile()
        _focus_direction(dq, "right")
        assert dq.current_screen is ds1, dq.current_screen.index
        assert d_r.focus_calls and d_r.focus_calls[-1] == (dw_r, True), d_r.focus_calls
        assert dq.focus_screen_calls[-1] == (1, True), dq.focus_screen_calls

        dq.current_screen = ds0
        dq.current_window = dw_l
        dq.focus_screen_calls.clear()
        d_l.layout.left = dw_l2
        _focus_direction(dq, "left")
        assert d_l.focus_calls and d_l.focus_calls[-1] == (dw_l2, True), d_l.focus_calls
        assert dq.current_screen is ds0

        # Warp coordinates: libqtile's X11 Window.focus warps the pointer to
        # the window center (width // 2, height // 2) when both warp and
        # cursor_warp are set (backend/x11/window.py). Simulate that contract.
        class WarpWindow:
            def __init__(self, width, height):
                self.width = width
                self.height = height
                self.warp_points = []

            def focus(self, warp=True):
                if warp and cursor_warp:
                    self.warp_points.append((self.width // 2, self.height // 2))

        warp_win = WarpWindow(800, 600)
        d_l.layout.left = warp_win
        d_l.focus_calls.clear()
        _focus_direction(dq, "left")
        assert d_l.focus_calls and d_l.focus_calls[-1] == (warp_win, True), d_l.focus_calls
        assert warp_win.warp_points == [(400, 300)], warp_win.warp_points

        # Alt+Shift+direction moves to the paired group on the neighbor
        # screen, focuses screen/window, and warps to the moved window.
        d_l.layout.left = None
        dw_l.group = d_l
        dw_l.togroup_calls.clear()
        dq.current_screen = ds0
        dq.current_window = dw_l
        dq.focus_screen_calls.clear()
        d_r.focus_calls.clear()
        _move_window_direction(dq, "right")
        assert dw_l.togroup_calls[-1] == ("1b", False), dw_l.togroup_calls
        assert dq.current_screen is ds1, dq.current_screen.index
        assert dq.focus_screen_calls[-1] == (1, True), dq.focus_screen_calls
        assert d_r.focus_calls and d_r.focus_calls[-1] == (dw_l, True), d_r.focus_calls

        dw_l.group = d_r
        d_r.current_window = dw_l
        dq.current_screen = ds1
        dq.current_window = dw_l
        d_l.focus_calls.clear()
        _move_window_direction(dq, "left")
        assert dw_l.togroup_calls[-1] == ("1", False), dw_l.togroup_calls
        assert dq.current_screen is ds0, dq.current_screen.index
        assert d_l.focus_calls and d_l.focus_calls[-1] == (dw_l, True), d_l.focus_calls

        # A sibling window on this monitor wins over the adjacent monitor:
        # a 2-window layout swaps in place instead of jumping screens.
        shuffle_calls = []
        d_l.layout.find_right = lambda: DirNode(dw_l2)
        d_l.layout.shuffle_right = lambda: shuffle_calls.append("right")
        dw_l.group = d_l
        dq.current_screen = ds0
        dq.current_window = dw_l
        dw_l.togroup_calls.clear()
        _move_window_direction(dq, "right")
        assert shuffle_calls == ["right"], shuffle_calls
        assert dw_l.togroup_calls == [], dw_l.togroup_calls
        # Floating windows stay out of the tiling tree: no in-group swap.
        floating = FakeWindow("float", d_l)
        floating.floating = True
        assert _directional_group_neighbor(d_l, floating, "right") is None
        # No sibling that way: the adjacent monitor is still the target.
        d_l.layout.find_right = lambda: None
        dw_l.togroup_calls.clear()
        _move_window_direction(dq, "right")
        assert dw_l.togroup_calls[-1] == ("1b", False), dw_l.togroup_calls
        # No sibling monitor either: native shuffle remains the fallback.
        d_l.layout.find_down = lambda: DirNode(dw_l2)
        d_l.layout.shuffle_down = lambda: shuffle_calls.append("down")
        dq.current_screen = ds0
        dq.current_window = dw_l
        _move_window_direction(dq, "down")
        assert shuffle_calls == ["right", "down"], shuffle_calls

        # Independent group names move to the neighbor screen's active group.
        class MoveQtile:
            def __init__(self, screens, groups, win):
                self.screens = screens
                self.groups_map = {g.name: g for g in groups}
                self.groups = groups
                self.current_screen = screens[0]
                self.current_window = win
                self.focus_screen_calls = []

            @property
            def current_group(self):
                return self.current_screen.group

            def focus_screen(self, index, warp=True):
                self.focus_screen_calls.append((index, warp))
                self.current_screen = self.screens[index]

        ig0, ig1 = DirGroup("scratch-a"), DirGroup("scratch-b")
        is0 = FakeScreen(0, 0, ig0)
        is1 = FakeScreen(1, 1920, ig1)
        ig0.screen, ig1.screen = is0, is1
        iw = FakeWindow("ind", ig0)
        ig0.windows, ig1.windows = [iw], []
        ig0.current_window = iw
        iq = MoveQtile([is0, is1], [ig0, ig1], iw)
        _move_window_direction(iq, "right")
        assert iw.togroup_calls[-1] == ("scratch-b", False), iw.togroup_calls
        assert iq.current_screen is is1 and iq.focus_screen_calls[-1] == (1, True)
        assert ig1.focus_calls and ig1.focus_calls[-1] == (iw, True), ig1.focus_calls

        # Vertical adjacency works down and up.
        vg0, vg1 = DirGroup("vtop"), DirGroup("vbottom")
        vs0 = FakeScreen(0, 0, vg0)
        vs1 = FakeScreen(1, 0, vg1)
        vs1.y = 1080
        vg0.screen, vg1.screen = vs0, vs1
        vw = FakeWindow("vert", vg0)
        vg0.windows, vg1.windows = [vw], []
        vg0.current_window = vw
        vq = MoveQtile([vs0, vs1], [vg0, vg1], vw)
        _move_window_direction(vq, "down")
        assert vw.togroup_calls[-1] == ("vbottom", False), vw.togroup_calls
        assert vq.current_screen is vs1 and vq.focus_screen_calls[-1] == (1, True)
        assert vg1.focus_calls and vg1.focus_calls[-1] == (vw, True), vg1.focus_calls
        vw.group = vg1
        vg1.current_window = vw
        vq.current_screen = vs1
        vq.current_window = vw
        _move_window_direction(vq, "up")
        assert vw.togroup_calls[-1] == ("vtop", False), vw.togroup_calls
        assert vq.current_screen is vs0 and vq.focus_screen_calls[-1] == (0, True)
        assert vg0.focus_calls and vg0.focus_calls[-1] == (vw, True), vg0.focus_calls

        # New windows route to the cursor screen before manage() adds them.
        if switcher is not None and hasattr(switcher, "_pointer_root_xy"):
            switcher._pointer_root_xy = lambda: (2500, 400)
        dq.current_screen = ds0
        _on_client_new_route(SimpleNamespace(qtile=dq))
        assert dq.current_screen is ds1, dq.current_screen.index
        assert dq.focus_screen_calls[-1] == (1, False), dq.focus_screen_calls
    finally:
        if switcher is not None and orig_ptr is not None:
            switcher._pointer_root_xy = orig_ptr

    # The desktop wallpaper window is pinned mapped: hiding its group must
    # never unmap it (that exposes the black root window = wallpaper blink).
    class FakeDesktop:
        def __init__(self):
            self.window = SimpleNamespace(get_wm_type=lambda: "desktop")
            self.floating = True
            self.minimized = False
            self.hidden = False
            self.below = None
            self.bottom = None
            self.hide_calls = 0

        def hide(self):
            self.hide_calls += 1

        def keep_below(self, value):
            self.below = value

        def move_to_bottom(self):
            self.bottom = True

    fd = FakeDesktop()
    _setup_desktop_window(q, fd)
    try:
        assert fd in _desktops
        assert fd.below is True and fd.bottom is True
        assert getattr(fd, "_wallpaper_pinned", False) is True
        fd.hide()
        assert fd.hide_calls == 0, fd.hide_calls
    finally:
        _desktops.remove(fd)

    assert cursor_warp is True
    return True


def _show_desktop_self_test():
    class FakeWindow:
        def __init__(self, name, group, floating=False, wm_type="normal",
                     kept_above=False, width=400, height=300, hidden=False,
                     wm_class=(), override_redirect=False):
            self.name = name
            self.group = group
            self.floating = floating
            self.minimized = False
            self.hidden = hidden
            self.wm_type = wm_type
            self.kept_above = kept_above
            self.width = width
            self.height = height
            self.borderwidth = 1
            self.bordercolor = "#ffffff"
            self.place_calls = []
            self._wm_class = tuple(wm_class)
            self.override_redirect = override_redirect

        def get_wm_class(self):
            return self._wm_class or None

        def get_wm_type(self):
            return self.wm_type

        def info(self):
            return {"x": 10, "y": 20, "width": self.width, "height": self.height}

        def unhide(self):
            self.hidden = False

        def place(self, *args):
            self.place_calls.append(args)

    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.windows = []
            self.screen = None

    class FakeScreen:
        def __init__(self, index, x, width, group):
            self.index = index
            self.x = x
            self.y = 0
            self.width = width
            self.height = 1080
            self.group = group
            group.screen = self
            self.set_group_calls = []

        def set_group(self, group, save_prev=False, warp=False):
            prev = self.group
            if prev is not None:
                prev.screen = None
            self.group = group
            if group is not None:
                group.screen = self
            self.set_group_calls.append((group.name if group else None, save_prev, warp))

    class FakeQtile:
        def __init__(self, screens):
            self.screens = list(screens)
            self.current_screen = screens[0]
            self.core = SimpleNamespace(get_mouse_position=lambda: (0, 0))
            self.current_group = screens[0].group

    g_left = FakeGroup("1")
    g_left2 = FakeGroup("2")
    g_right = FakeGroup("1b")
    g_right2 = FakeGroup("2b")
    s_left = FakeScreen(0, 0, 1920, g_left)
    s_right = FakeScreen(1, 1920, 1440, g_right)
    wl = FakeWindow("left-win", g_left)
    g_left.windows.append(wl)
    wr = FakeWindow("right-win", g_right)
    g_right.windows.append(wr)
    wf = FakeWindow("right-float", g_right, floating=True)
    g_right.windows.append(wf)
    wd = FakeWindow("desktop", g_right, wm_type="desktop")
    g_right.windows.append(wd)
    wtop = FakeWindow("top", g_right, kept_above=True)
    g_right.windows.append(wtop)
    wsmall = FakeWindow("small-float", g_right, floating=True, width=40, height=40)
    g_right.windows.append(wsmall)
    wblank = FakeWindow("", g_right, floating=True)
    g_right.windows.append(wblank)
    wr2 = FakeWindow("right-win-2", g_right2)
    g_right2.windows.append(wr2)
    q = FakeQtile([s_left, s_right])
    orig_query = getattr(switcher, "_pointer_root_xy", None) if switcher is not None else None

    def set_cursor(x, y):
        if switcher is not None and hasattr(switcher, "_pointer_root_xy"):
            switcher._pointer_root_xy = lambda: (x, y)
        else:
            q.core = SimpleNamespace(get_mouse_position=lambda: (x, y))

    try:
        _show_desktop.clear()
        # Cursor on right screen overrides keyboard-focused left current_screen.
        q.current_screen = s_left
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert wr.minimized and wf.minimized, (wr.minimized, wf.minimized)
        assert not wl.minimized, wl.minimized
        assert not any(w.minimized for w in (wd, wtop, wsmall, wblank))
        _toggle_show_desktop(q)
        assert not wr.minimized and not wf.minimized
        assert wf.place_calls, wf.place_calls

        # Each screen toggles and restores independently.
        _show_desktop.clear()
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert wr.minimized and not wl.minimized
        set_cursor(100, 100)
        _toggle_show_desktop(q)
        assert wl.minimized and wr.minimized
        _toggle_show_desktop(q)
        assert not wl.minimized and wr.minimized
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert not wr.minimized and not wl.minimized

        # Second press restores the stored previous group on that screen.
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert wr.minimized and len(_show_desktop) == 1
        s_right.set_group(g_right2)
        _toggle_show_desktop(q)
        assert s_right.group is g_right, s_right.group.name
        assert not wr.minimized and not wr2.minimized
        assert s_right.set_group_calls[-1][0] == "1b"

        # 12px strip click toggles its own bar's screen regardless of cursor.
        _show_desktop.clear()
        set_cursor(100, 100)
        strip = ShowDesktopStrip()
        assert strip.length == 12 == SHOW_DESKTOP_STRIP_WIDTH
        strip.qtile = q
        strip.bar = SimpleNamespace(screen=s_right, draw=lambda: None)
        strip.button_press(6, 18, 1)
        assert wr.minimized and not wl.minimized
        strip.button_press(6, 18, 1)
        assert not wr.minimized and not wl.minimized

        # T135 ignore rules: topmost/no-titlebar popups and ignored
        # classes/titles are skipped, a normal window hides and restores, and
        # a skipped window is never touched by either half of the toggle.
        _show_desktop.clear()
        g_ignore = FakeGroup("ignore")
        s_ignore = FakeScreen(2, 3840, 1920, g_ignore)
        q.screens.append(s_ignore)
        wnormal = FakeWindow("normal", g_ignore)
        wtopmost = FakeWindow("", g_ignore, kept_above=True)
        wpopup = FakeWindow("popup", g_ignore, wm_type="notification")
        wor = FakeWindow("or", g_ignore, override_redirect=True)
        wclass = FakeWindow("Calendar", g_ignore, wm_class=("GSIMPLEcal",))
        wtitle = FakeWindow("qtile-mouse-spotlight", g_ignore)
        skipped = [wtopmost, wpopup, wor, wclass, wtitle]
        g_ignore.windows.extend([wnormal] + skipped)
        set_cursor(3900, 500)
        _toggle_show_desktop(q)
        assert wnormal.minimized
        assert not any(w.minimized or w.place_calls for w in skipped)
        _toggle_show_desktop(q)
        assert not wnormal.minimized
        assert not any(w.minimized or w.place_calls for w in skipped)
        q.screens.remove(s_ignore)
    finally:
        _show_desktop.clear()
        if switcher is not None and orig_query is not None:
            switcher._pointer_root_xy = orig_query
    return True


def _volume_battery_popup_self_test():
    """Offline assertions for volume/battery popup helpers and builders."""
    assert _parse_pactl_volume("Volume: front-left: 32768 /  50% / -18.06 dB") == 50
    assert _parse_pactl_volume("Volume: mono: 65536 / 100% / 0.00 dB") == 100
    assert _parse_pactl_volume("Volume: mono: 98304 / 150% / 0.00 dB") == 100
    assert _parse_pactl_volume("garbage") is None
    assert _parse_pactl_mute("Mute: yes\n") is True
    assert _parse_pactl_mute("Mute: no\n") is False
    assert _parse_pactl_mute("Mute: 1") is True
    assert _parse_pactl_mute("Mute: 0") is False
    assert _parse_pactl_mute("") is None
    assert _clamp_percent(42.6) == 43
    assert _clamp_percent(-5) == 0
    assert _clamp_percent(140) == 100
    assert _clamp_percent("bad") is None
    assert _volume_popup_label(40, False) == "Volume 40%"
    assert _volume_popup_label(40, True) == "Volume 40% (muted)"
    sinks_text = (
        "982\talsa_output.pci-0000_00_1f.3.hdmi-stereo\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
        "983\talsa_output.usb-headset.analog-stereo\tPipeWire\ts32le 2ch 48000Hz\tRUNNING\n"
    )
    assert _parse_short_devices(sinks_text) == [
        {"index": 982, "name": "alsa_output.pci-0000_00_1f.3.hdmi-stereo"},
        {"index": 983, "name": "alsa_output.usb-headset.analog-stereo"},
    ]
    sources_text = (
        "982\talsa_output.pci-0000_00_1f.3.hdmi-stereo.monitor\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
        "990\talsa_input.pci-0000_00_1f.3.analog-stereo\tPipeWire\ts32le 2ch 48000Hz\tRUNNING\n"
    )
    assert _parse_short_devices(sources_text) == [
        {"index": 990, "name": "alsa_input.pci-0000_00_1f.3.analog-stereo"}
    ]
    assert _parse_short_devices("") == []
    assert _parse_pactl_default(
        "Server Name: PulseAudio\n"
        "Default Sample Specification: float32le 2ch 48000Hz\n"
        "Default Sink: sink-a\n"
        "Default Source: source-b\n"
    ) == {"sink": "sink-a", "source": "source-b"}
    assert _parse_pactl_default("") == {}
    inputs_text = (
        "Sink Input #42\n"
        "\tDriver: protocol-native.c\n"
        "\tMute: no\n"
        "\tVolume: front-left: 32768 /  50% / -18.06 dB,   front-right: 32768 /  50% / -18.06 dB\n"
        "\tProperties:\n"
        '\t\tapplication.name = "mpv"\n'
        '\t\tmedia.name = "movie.mkv"\n'
        "\n"
        "Sink Input #43\n"
        "\tDriver: protocol-native.c\n"
        "\tMute: yes\n"
        "\tVolume: mono: 26214 /  40% / -23.90 dB\n"
        "\tProperties:\n"
        '\t\tmedia.name = "YouTube"\n'
    )
    streams = _parse_sink_inputs(inputs_text)
    assert [(s["index"], s["app"], s["volume"], s["muted"]) for s in streams] == [
        (42, "mpv", 50, False),
        (43, "YouTube", 40, True),
    ]
    assert _parse_sink_inputs("") == []
    stream_rows = _volume_stream_rows(streams)
    assert [r["value"] for r in stream_rows] == [50, 40]
    assert [r["label"] for r in stream_rows] == ["mpv", "YouTube"]
    state_a = {
        "default_sink": "sink-a",
        "default_source": None,
        "sinks": _parse_short_devices(sinks_text),
        "sources": _parse_short_devices(sources_text),
        "streams": streams,
    }
    state_b = dict(state_a, streams=streams[:1])
    assert _volume_flyout_signature(state_a) == _volume_flyout_signature(dict(state_a))
    assert _volume_flyout_signature(state_a) != _volume_flyout_signature(state_b)

    fake = {"volume": 40, "muted": False, "calls": []}

    def fake_pactl(*args):
        fake["calls"].append(args)
        command = args[0]
        if command == "get-sink-volume":
            return f"Volume: mono: 32768 / {fake['volume']}% / -20.00 dB"
        if command == "get-sink-mute":
            return "Mute: yes" if fake["muted"] else "Mute: no"
        if command == "set-sink-volume":
            fake["volume"] = int(str(args[2]).rstrip("%"))
            return ""
        if command == "set-sink-mute":
            fake["muted"] = args[2] == "1"
            return ""
        return None

    original_pactl = globals()["_run_pactl"]
    globals()["_run_pactl"] = fake_pactl
    try:
        holder = {"mute_memory": None}
        assert _toggle_volume_icon(holder) == (0, True)
        assert holder["mute_memory"] == 40
        assert fake["volume"] == 0 and fake["muted"] is True
        assert _toggle_volume_icon(holder) == (40, False)
        assert holder["mute_memory"] is None
        assert fake["volume"] == 40 and fake["muted"] is False
    finally:
        globals()["_run_pactl"] = original_pactl

    if PopupGridLayout is not None and PopupSlider is not None and PopupText is not None:
        flyout_state = {
            "sink_volume": 40,
            "sink_muted": True,
            "source_volume": 60,
            "default_sink": "alsa_output.pci-0000_00_1f.3.hdmi-stereo",
            "default_source": "alsa_input.pci-0000_00_1f.3.analog-stereo",
            "sinks": _parse_short_devices(sinks_text),
            "sources": _parse_short_devices(sources_text),
            "streams": streams,
        }
        volume_popup = _build_volume_popup(None, None, flyout_state, {"expanded": True})
        assert volume_popup is not None
        controls = {getattr(c, "name", None): c for c in volume_popup.controls}
        assert controls["volume_label"].text == "Volume 40% (muted)"
        assert controls["volume_slider"].value == 40
        assert controls["volume_icon"].text == MUTE_ICON
        assert controls["sink_mark_0"].text == CHECK_ICON
        assert controls["sink_mark_1"].text == ""
        assert controls["source_mark_0"].text == CHECK_ICON
        assert controls["source_slider"].value == 60
        assert controls["app_name_0"].text == "mpv"
        assert controls["app_slider_0"].value == 50
        assert controls["app_slider_1"].value == 40
        collapsed = _build_volume_popup(None, None, flyout_state)
        collapsed_names = {getattr(c, "name", None) for c in collapsed.controls}
        assert "app_slider_0" not in collapsed_names
        assert "apps_toggle" in collapsed_names
    if DockWidget is not None:
        assert issubclass(VolumeDockWidget, DockWidget)
    return True


def _battery_flyout_self_test():
    """Offline assertions for multi-battery aggregation, flyout rows and auto-hide."""
    # progression math
    assert _battery_progress_cells(None) == 0
    assert _battery_progress_cells(0, 10) == 0
    assert _battery_progress_cells(5, 10) == 1
    assert _battery_progress_cells(42, 10) == 4
    assert _battery_progress_cells(50, 10) == 5
    assert _battery_progress_cells(99, 10) == 10
    assert _battery_progress_cells(100, 10) == 10
    assert _battery_progress_bar(50, 10) == "\u2588" * 5 + "\u2591" * 5
    assert len(_battery_progress_bar(42)) == BATTERY_PROGRESS_CELLS
    assert _battery_glyph(95) == "\uf240"
    assert _battery_glyph(10) == "\uf244"
    assert _format_battery_duration(3600) == "1h 00m"
    assert _format_battery_duration(3660) == "1h 01m"
    assert _format_battery_duration(59) == "0m"
    assert _format_battery_duration(None) is None

    # multi-battery sum: energy-weighted, not a plain average
    dev0 = {
        "name": "BAT0", "capacity": 50, "status": "discharging",
        "energy_now": 10_000_000, "energy_full": 20_000_000, "power_now": 1_000_000,
    }
    dev1 = {
        "name": "BAT1", "capacity": 75, "status": "discharging",
        "energy_now": 30_000_000, "energy_full": 40_000_000, "power_now": 3_000_000,
    }
    summary = _battery_summary([dev0, dev1], False)
    assert summary["percent"] == 67, summary["percent"]
    assert summary["status"] == "discharging"
    assert summary["seconds_left"] == 10 * 3600
    assert _battery_status_line(summary) == "Discharging \u00b7 10h 00m left"

    # charge fallback when energy is not reported
    charge_summary = _battery_summary([
        {"name": "BAT0", "charge_now": 500_000, "charge_full": 1_000_000},
        {"name": "BAT1", "charge_now": 1_500_000, "charge_full": 2_000_000},
    ])
    assert charge_summary["percent"] == 67

    # popup lines for charging / discharging / full
    charging = _battery_summary([{
        "name": "BAT0", "capacity": 50, "status": "charging",
        "energy_now": 30_000_000, "energy_full": 60_000_000, "power_now": 15_000_000,
    }], True)
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(
            charging, {"available": False, "reason": "no daemon"}
        )
    }
    assert rows["battery_big_percent"]["text"] == "50%"
    assert rows["battery_progress"]["text"] == _battery_progress_bar(50)
    assert rows["battery_status"]["text"] == "Charging \u00b7 2h 00m to full"
    assert rows["battery_ac"]["text"] == "AC online"
    assert rows["power_mode_hint"]["text"] == "no daemon"
    assert "battery_device_0" not in rows

    full = _battery_summary([{"name": "BAT0", "capacity": 100, "status": "full"}], True)
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(full, {"available": False})
    }
    assert rows["battery_status"]["text"] == "Full \u00b7 plugged in"

    discharging = _battery_summary([{
        "name": "BAT0", "capacity": 40, "status": "discharging",
        "energy_now": 20_000_000, "energy_full": 50_000_000, "power_now": 5_000_000,
    }], False)
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(discharging, {"available": False})
    }
    assert rows["battery_status"]["text"] == "Discharging \u00b7 4h 00m left"
    assert rows["battery_ac"]["text"] == "On battery"

    # one row per battery when there is more than one
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(summary, {"available": False})
    }
    assert rows["battery_device_0"]["text"].startswith("BAT0")
    assert rows["battery_device_1"]["text"].startswith("BAT1")

    # power mode parsing + honest degradation
    assert _parse_powerprofiles_list(
        "  power-saver:\n    Driver: placeholder\n"
        "* balanced:\n    Driver: placeholder\n  performance:\n"
    ) == ["power-saver", "balanced", "performance"]
    assert _parse_platform_profile(
        "low-power balanced performance", "balanced"
    ) == ["low-power", "balanced", "performance"]

    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1] == "get":
            return SimpleNamespace(stdout="balanced\n", returncode=0)
        return SimpleNamespace(
            stdout="* balanced:\n  power-saver:\n  performance:\n", returncode=0
        )

    pp = _power_mode_state(
        sysfs_root="/nonexistent",
        which=lambda name: "/usr/bin/powerprofilesctl",
        run=fake_run,
    )
    assert pp["available"] is True
    assert pp["source"] == "powerprofilesctl"
    assert pp["current"] == "balanced"
    assert pp["modes"] == ["balanced", "power-saver", "performance"]
    assert calls and calls[0][1] == "get"

    with tempfile.TemporaryDirectory() as td:
        missing = _power_mode_state(sysfs_root=td, which=lambda name: None)
        assert missing["available"] is False
        assert "No power daemon" in missing["reason"]

        # no-battery hide decision, then re-show when a battery appears
        assert _battery_present(td) is False
        widget = SysBattery(sysfs_root=td)
        assert widget._present() is False
        assert widget.calculate_length() == 0
        assert widget.poll() == ""
        os.makedirs(os.path.join(td, "BAT0"))
        for name, value in (
            ("type", "Battery"),
            ("present", "1"),
            ("status", "Discharging"),
            ("capacity", "42"),
            ("energy_now", "4200000"),
            ("energy_full", "10000000"),
            ("power_now", "1000000"),
        ):
            with open(os.path.join(td, "BAT0", name), "w", encoding="utf-8") as fh:
                fh.write(value)
        os.makedirs(os.path.join(td, "AC"))
        with open(os.path.join(td, "AC", "online"), "w", encoding="utf-8") as fh:
            fh.write("0")
        assert _battery_present(td) is True
        assert widget._present() is True
        assert widget.calculate_length() > 0
        assert widget.poll() == "BAT 42%"

        os.makedirs(os.path.join(td, "firmware", "acpi"))
        with open(
            os.path.join(td, "firmware", "acpi", "platform_profile"),
            "w", encoding="utf-8",
        ) as fh:
            fh.write("balanced")
        with open(
            os.path.join(td, "firmware", "acpi", "platform_profile_choices"),
            "w", encoding="utf-8",
        ) as fh:
            fh.write("low-power balanced performance")
        available = _power_mode_state(sysfs_root=td, which=lambda name: None)
        assert available["available"] is True
        assert available["source"] == "platform_profile"
        assert available["current"] == "balanced"
        assert available["modes"] == ["low-power", "balanced", "performance"]
        rows = {
            row["name"]: row
            for row in _battery_popup_lines(widget._summary(), available)
        }
        assert rows["power_mode_label_1"]["text"] == "Balanced"
        assert rows["power_mode_mark_1"]["text"] == CHECK_ICON
        assert _set_power_mode("performance", available) is True
        assert available["current"] == "performance"
        assert _set_power_mode("turbo", available) is False

        if PopupGridLayout is not None and PopupText is not None:
            holder = {}
            unavailable = {
                "available": False,
                "reason": "No power daemon (powerprofilesctl or platform_profile)",
            }
            popup = _build_battery_popup(None, summary, unavailable, holder)
            assert popup is not None
            controls = holder["controls"]
            assert controls["battery_big_icon"].text == _battery_glyph(
                summary["percent"]
            )
            assert controls["battery_progress"].text == _battery_progress_bar(
                summary["percent"]
            )
            assert controls["power_mode_hint"].text == unavailable["reason"]
    return True


def _gsimplecal_self_test():
    """Offline assertions for the Clock gsimplecal toggle and float placement."""

    class FakeWin:
        def __init__(self, wm_class, name="Calendar"):
            self._wm_class = wm_class
            self.name = name
            self.width = 300
            self.height = 200
            self.x = 0
            self.y = 0
            self.float_x = None
            self.float_y = None
            self.can_steal_focus = True
            self.group = None
            self.keep_above_calls = []
            self.bring_to_front_calls = 0
            self.focus_calls = []

        def get_wm_class(self):
            return self._wm_class

        def keep_above(self, enable=None):
            self.keep_above_calls.append(enable)

        def bring_to_front(self):
            self.bring_to_front_calls += 1

        def focus(self, warp=True):
            self.focus_calls.append(warp)

    assert _is_gsimplecal_window(FakeWin(("gsimplecal", "GSimpleCal")))
    assert _is_gsimplecal_window(FakeWin((), name="gsimplecal"))
    assert not _is_gsimplecal_window(FakeWin(("gsimplecal2",)))
    assert not _is_gsimplecal_window(FakeWin(("kitty",)))
    assert not _is_gsimplecal_window(None)

    s0 = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    s1 = SimpleNamespace(x=1920, y=0, width=1920, height=1080)
    bar = SimpleNamespace(x=0, y=1042, width=1920, height=38,
                          screen=s0, widgets=[])
    clock = SimpleNamespace(bar=bar, offsetx=10, width=100,
                            screen=s0, name="clock")
    assert _clock_anchor(clock) == {"bar": bar, "screen": s0, "anchor_x": 60.0}
    bar.widgets = [clock]
    s0.bottom = bar
    assert _find_clock_anchor(s0)["anchor_x"] == 60.0
    assert _find_clock_anchor(SimpleNamespace()) is None

    qtile = SimpleNamespace(current_screen=s0, windows_map={},
                            screens=[s0, s1], groups_map={})
    scheduled = []
    qtile.call_later = lambda delay, callback, *args: scheduled.append(
        (delay, callback, args))
    clock.qtile = qtile
    group = SimpleNamespace(qtile=qtile, screen=s0)
    win = FakeWin(("gsimplecal",))
    globals()["_gsimplecal_anchor"] = _clock_anchor(clock)
    assert _place_gsimplecal_window(win, qtile, group)
    assert win.can_steal_focus is False
    assert (win.x, win.y) == (0, 836)
    assert (win.float_x, win.float_y) == (0, 836)
    assert _gsimplecal_anchor is None

    bar1 = SimpleNamespace(x=1920, y=1042, width=1920, height=38,
                           screen=s1, widgets=[])
    clock1 = SimpleNamespace(bar=bar1, offsetx=0, width=100,
                             screen=s1, name="clock", qtile=qtile)
    group1 = SimpleNamespace(qtile=qtile, screen=s1)
    win1 = FakeWin(("gsimplecal",))
    globals()["_gsimplecal_anchor"] = _clock_anchor(clock1)
    assert _place_gsimplecal_window(win1, qtile, group1)
    assert (win1.x, win1.y) == (1920, 836)
    assert (win1.float_x, win1.float_y) == (0, 836)

    bare = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    win2 = FakeWin(("gsimplecal",))
    globals()["_gsimplecal_anchor"] = None
    assert _place_gsimplecal_window(
        win2, SimpleNamespace(current_screen=bare),
        SimpleNamespace(qtile=qtile, screen=bare))
    assert (win2.x, win2.y) == (810, 440)

    # T119: gsimplecal is raised above normal windows and focused exactly
    # once after the group add, without warping the pointer off the Clock;
    # every other popup keeps no-focus-steal.
    class FakeGroup:
        def __init__(self, qtile, screen):
            self.qtile = qtile
            self.screen = screen
            self.windows = []
            self.focus_calls = []

        def focus(self, target, warp=True):
            self.focus_calls.append((target, warp))

    fgroup = FakeGroup(qtile, bare)
    gwin = FakeWin(("gsimplecal",))
    gwin.group = fgroup
    fgroup.windows.append(gwin)
    scheduled.clear()
    _on_gsimplecal_group_window_add(fgroup, gwin)
    assert len(scheduled) == 1, scheduled
    delay, callback, args = scheduled[0]
    assert delay == 0
    # Placement, raise and focus run after group.add(), never inside the hook.
    assert (gwin.x, gwin.y) == (0, 0)
    assert gwin.keep_above_calls == [] and gwin.bring_to_front_calls == 0
    assert callback(*args) is True
    assert (gwin.x, gwin.y) == (810, 440)
    assert (gwin.float_x, gwin.float_y) == (810, 440)
    assert gwin.keep_above_calls == [True]
    assert gwin.bring_to_front_calls == 1
    assert fgroup.focus_calls == [(gwin, False)]
    # Group on a non-current screen: Group.focus() cannot set input focus,
    # so the popup is focused directly (still no pointer warp).
    assert gwin.focus_calls == [False]
    other = FakeWin(("dunst",), name="notification")
    other.group = fgroup
    fgroup.windows.append(other)
    _on_gsimplecal_group_window_add(fgroup, other)
    assert len(scheduled) == 1, scheduled
    assert other.keep_above_calls == [] and other.bring_to_front_calls == 0
    assert fgroup.focus_calls == [(gwin, False)]
    # Group on the current screen: Group.focus() alone gives input focus.
    qtile.current_screen = bare
    fgroup.focus_calls.clear()
    gwin2 = FakeWin(("gsimplecal",))
    gwin2.group = fgroup
    fgroup.windows.append(gwin2)
    scheduled.clear()
    _on_gsimplecal_group_window_add(fgroup, gwin2)
    delay, callback, args = scheduled[0]
    assert callback(*args) is True
    assert fgroup.focus_calls == [(gwin2, False)]
    assert gwin2.focus_calls == []
    qtile.current_screen = s0

    orig_which = shutil.which
    orig_spawn = _spawn
    calls = []
    try:
        shutil.which = lambda name: None
        globals()["_gsimplecal_anchor"] = {"stale": True}
        assert _toggle_gsimplecal(clock) is False
        assert _gsimplecal_anchor is None
        shutil.which = lambda name: "/usr/bin/gsimplecal"
        globals()["_spawn"] = lambda argv: calls.append(list(argv))
        assert _toggle_gsimplecal(clock) is True
        assert calls == [["/usr/bin/gsimplecal"]]
        assert _gsimplecal_anchor["anchor_x"] == 60.0
        qtile.windows_map = {1: win}
        assert _toggle_gsimplecal(clock) is True
        assert _gsimplecal_anchor is None
        assert len(calls) == 2
    finally:
        shutil.which = orig_which
        globals()["_spawn"] = orig_spawn
        globals()["_gsimplecal_anchor"] = None
    return True


def _adaptive_poll_self_test():
    """Offline assertions for T107 bounded adaptive bar/widget polling."""
    defaults = {name: value for name, value, _desc in FloatingPillBar.EXTRA_DEFAULTS}
    assert defaults["poll_interval"] > 0
    assert defaults["idle_poll_interval"] >= defaults["poll_interval"]
    assert defaults["approach_zone"] >= defaults["hot_zone"]

    handles = []

    class Handle:
        def __init__(self, delay, callback):
            self.delay = float(delay)
            self.callback = callback
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

    pos = [50, 500]
    screen = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    qtile = SimpleNamespace(
        core=SimpleNamespace(get_mouse_position=lambda: tuple(pos)),
        call_later=lambda delay, callback: handles.append(Handle(delay, callback)) or handles[-1],
    )
    actions = []
    window = SimpleNamespace(
        hide=lambda: actions.append("hide"),
        unhide=lambda: actions.append("unhide"),
    )
    pill = object.__new__(FloatingPillBar)
    pill.auto_hide = True
    pill.hot_zone = defaults["hot_zone"]
    pill.approach_zone = defaults["approach_zone"]
    pill.hide_delay = defaults["hide_delay"]
    pill.poll_interval = defaults["poll_interval"]
    pill.idle_poll_interval = defaults["idle_poll_interval"]
    pill.qtile = qtile
    pill.screen = screen
    pill.height = 38
    pill.window = window
    pill.geometry = lambda: (0, 1042, 1920, 38)
    pill.set_layer = lambda: None
    pill.draw = lambda: None
    pill.widgets = []
    pill._hidden = False
    pill._hide_deadline = None
    pill._poll_fast = True
    pill._poll_handle = None
    pill._finalized = False

    pos[:] = [50, 1060]
    pill._update_auto_hide()
    assert pill._poll_fast is True
    assert pill._poll_delay() == defaults["poll_interval"]

    pos[:] = [50, 500]
    pill._update_auto_hide()
    assert pill._hidden is False
    assert pill._poll_fast is True
    assert pill._poll_delay() == defaults["poll_interval"]
    pill._hide_deadline = time.monotonic() - 0.01
    pill._update_auto_hide()
    assert pill._hidden is True
    assert "hide" in actions
    assert pill._poll_fast is False
    assert pill._poll_delay() == defaults["idle_poll_interval"]

    pos[:] = [50, 1000]
    pill._update_auto_hide()
    assert pill._hidden is True
    assert pill._poll_fast is True
    assert pill._poll_delay() == defaults["poll_interval"]

    refreshed = []
    fake_poll = object.__new__(widget_base.InLoopPollText)
    fake_poll.force_update = lambda: refreshed.append("poll")
    plain = SimpleNamespace(force_update=lambda: refreshed.append("plain"))
    pill.widgets = [fake_poll, plain]
    pos[:] = [50, 1075]
    pill._update_auto_hide()
    assert pill._hidden is False
    assert "unhide" in actions
    assert refreshed == ["poll"]
    assert pill._poll_fast is True

    pos[:] = [50, 500]
    pill._hidden = True
    pill._hide_deadline = None
    pill._poll_fast = False
    for _ in range(5):
        pill._schedule_poll(defaults["poll_interval"])
    assert sum(not handle.cancelled for handle in handles) == 1
    before = len(handles)
    pill._poll_tick()
    assert len(handles) == before + 1
    assert handles[-1].delay == defaults["idle_poll_interval"]

    old_total = 2 * (1 / 0.08 + 1 / 1.0 + 1 / 10.0 + 1 / 30.0)
    new_total = 2 * (1 / defaults["idle_poll_interval"] + 1 / 60.0 + 1 / 30.0 + 1 / 60.0)
    assert new_total < old_total * 0.30
    return True


def _desktop_layer_self_test():
    """Offline assertions that desktops end below normal windows in the X stack."""
    # QueryTree order is bottom -> top.
    assert _desktop_stack_plan([10, 20, 30], {20}) == [(20, 10)]
    assert _desktop_stack_plan([20, 10, 30], {20}) == []
    assert _desktop_stack_plan([10, 20, 30, 40], {20, 40}) == [(20, 10), (40, 10)]
    assert _desktop_stack_plan([7], {7}) == []
    assert _desktop_stack_plan([], {1}) == []

    import xcffib.xproto as xproto

    class _Group:
        name = "1"

    class _Screen:
        x = 0
        y = 0
        width = 1920
        height = 1080

    class _Root:
        def __init__(self, stack):
            self.stack = [int(wid) for wid in stack]

        def query_tree(self):
            return list(self.stack)

        def move_below(self, wid, sibling):
            self.stack.remove(wid)
            self.stack.insert(self.stack.index(sibling), wid)

    class _Core:
        def __init__(self, root):
            self._root = root

    class _XWindow:
        def __init__(self, wid, root):
            self.wid = wid
            self.root = root
            self.calls = []

        def configure(self, **kwargs):
            self.calls.append(kwargs)
            if kwargs.get("stackmode") == xproto.StackMode.Below:
                self.root.move_below(self.wid, kwargs["sibling"])

    class _Desktop:
        def __init__(self, wid, group, root):
            self.window = _XWindow(wid, root)
            self.group = group
            self.floating = True
            self.minimized = False
            self.hidden = False
            self.can_steal_focus = True
            self.borderwidth = 0
            self.bordercolor = "#000000"
            self.placed = []
            self.lowered = []

        def place(self, *args):
            self.placed.append(args)

        def keep_below(self, enable):
            self.lowered.append(("below", enable))

        def move_to_bottom(self):
            self.lowered.append(("bottom",))

    class _Qtile:
        def __init__(self, root, windows):
            self.screens = [screen]
            self.current_screen = screen
            self.core = _Core(root)
            self.windows_map = windows

    screen = _Screen()
    screen.group = _Group()
    desktop_wid, normal_wid = 0x1000008, 0x120000E
    root = _Root([normal_wid, desktop_wid])
    desktop = _Desktop(desktop_wid, screen.group, root)
    qtile = _Qtile(root, {desktop_wid: desktop})
    _desktops.append(desktop)
    try:
        _sync_desktops(qtile)
        assert desktop.placed, "desktop not placed on the virtual screen"
        assert desktop.lowered[-1] == ("bottom",)
        assert desktop.window.calls == [
            {"stackmode": xproto.StackMode.Below, "sibling": normal_wid}
        ], desktop.window.calls
        assert root.stack == [desktop_wid, normal_wid]
        desktop.window.calls.clear()
        _sync_desktops(qtile)
        assert desktop.window.calls == [], "desktop restacked while already below"
    finally:
        _desktops.remove(desktop)
    return True


def _task_menu_self_test():

    """Offline assertions for taskbar menus opening upward across monitors."""
    s0 = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    s1 = SimpleNamespace(x=1920, y=0, width=1920, height=1080)
    bar = SimpleNamespace(x=1920, y=1042, width=1920, height=38, screen=s1)
    qtile = SimpleNamespace(current_screen=s1)
    assert _task_menu_position(bar, qtile, 3500, 240, 110) == (1460, 926)
    qtile.current_screen = s0
    assert _task_menu_position(bar, qtile, 3500, 240, 110) == (3380, 926)
    bar = SimpleNamespace(x=0, y=0, width=1920, height=38, screen=s0)
    qtile.current_screen = s1
    assert _task_menu_position(bar, qtile, 100, 240, 110) == (-1920, 44)
    bar = SimpleNamespace(x=0, y=1042, width=1920, height=38, screen=s0)
    qtile.current_screen = s0
    assert _task_menu_position(bar, qtile, 100, 240, 110) == (0, 926)
    return True


def _network_flyout_self_test():
    """Offline assertions for the nmcli network flyout parsers, rows and actions."""
    # nmcli -t escaping: only unescaped ':' splits fields
    assert _nmcli_split(r"wlan0:wifi:connected:My\:Net") == [
        "wlan0", "wifi", "connected", "My:Net",
    ]
    assert _nmcli_split(r"a:b\\c:d") == ["a", r"b\c", "d"]

    # device status: loopback rows dropped, fields kept
    devices = _parse_nmcli_device_status(
        "wlan0:wifi:connected:HomeNet\n"
        "lo:loopback:unmanaged:\n"
        "enp0s31f6:ethernet:connected:Wired connection 1\n"
    )
    assert [d["device"] for d in devices] == ["wlan0", "enp0s31f6"], devices
    assert devices[1]["connection"] == "Wired connection 1"
    assert _parse_nmcli_device_status("garbage") == []
    assert _device_connected({"state": "connected (site only)"}) is True
    assert _device_connected({"state": "disconnected"}) is False
    assert _device_connected(None) is False

    # primary device: a connected wifi wins, else ethernet, else first
    assert _network_primary_device(devices)["device"] == "wlan0"
    wired_only = _parse_nmcli_device_status(
        "enp0s31f6:ethernet:connected:Wired\nwlan0:wifi:disconnected:\n"
    )
    assert _network_primary_device(wired_only)["device"] == "enp0s31f6"
    assert _network_primary_device([]) is None

    # addresses and wifi list parsing
    addresses = _parse_nmcli_addresses(
        "IP4.ADDRESS[1]:192.168.1.5/24\n"
        "IP4.ADDRESS[2]:192.168.1.6/24\n"
        "IP6.ADDRESS[1]:fe80::1/64\n"
        "IP6.ADDRESS[2]:2001:db8::5/64\n"
    )
    assert addresses["ipv4"] == ["192.168.1.5/24", "192.168.1.6/24"]
    assert len(addresses["ipv6"]) == 2
    wifi_list = _parse_nmcli_wifi_list(" :OtherNet:40\n*:HomeNet:82\n")
    assert [n["in_use"] for n in wifi_list] == [False, True]
    assert wifi_list[1]["ssid"] == "HomeNet" and wifi_list[1]["signal"] == 82

    # full state query: wifi connected (link-local IPv6 filtered out)
    def wifi_run(*args):
        joined = " ".join(args)
        if "device status" in joined:
            return "wlan0:wifi:connected:HomeNet\nlo:loopback:unmanaged:\n"
        if "device show" in joined:
            return (
                "IP4.ADDRESS[1]:192.168.1.5/24\n"
                "IP6.ADDRESS[1]:fe80::1/64\n"
                "IP6.ADDRESS[2]:2001:db8::5/64\n"
            )
        if joined == "radio wifi":
            return "enabled\n"
        if "wifi list" in joined:
            return " :OtherNet:40\n*:HomeNet:82\n"
        return None

    wifi_state = _query_network_flyout_state(
        run=wifi_run, which=lambda name: f"/usr/bin/{name}"
    )
    assert wifi_state["available"] is True and wifi_state["editor"] is True
    assert wifi_state["primary"]["device"] == "wlan0"
    assert wifi_state["ipv4"] == ["192.168.1.5/24"]
    assert wifi_state["ipv6"] == ["2001:db8::5/64"]
    assert wifi_state["wifi_radio"] is True
    assert wifi_state["wifi_ssid"] == "HomeNet"
    assert wifi_state["wifi_signal"] == 82

    # wired only, editor missing: addresses read, no wifi SSID
    def wired_run(*args):
        joined = " ".join(args)
        if "device status" in joined:
            return "enp0s31f6:ethernet:connected:Wired connection 1\nwlan0:wifi:disconnected:\n"
        if "device show" in joined:
            return "IP4.ADDRESS[1]:192.168.0.30/24\nIP6.ADDRESS[1]:fe80::2/64\n"
        if joined == "radio wifi":
            return "enabled\n"
        return None

    wired_state = _query_network_flyout_state(
        run=wired_run,
        which=lambda name: "/usr/bin/nmcli" if name == "nmcli" else None,
    )
    assert wired_state["editor"] is False
    assert wired_state["primary"]["device"] == "enp0s31f6"
    assert wired_state["ipv4"] == ["192.168.0.30/24"]
    assert wired_state["ipv6"] == []
    assert wired_state["wifi_ssid"] is None

    # nothing installed: honest degradation, no crash
    empty_state = _query_network_flyout_state(
        run=lambda *args: None, which=lambda name: None
    )
    assert empty_state["available"] is False
    assert empty_state["devices"] == []
    empty_rows = {row["name"]: row for row in _network_popup_lines(empty_state)}
    assert empty_rows["network_header"]["text"] == "NetworkManager not found"
    assert "networkmanager" in empty_rows["network_hint"]["text"]

    # nmcli present but no devices: radio row still actionable
    def radio_only_run(*args):
        return "disabled\n" if args == ("radio", "wifi") else ""

    idle_state = _query_network_flyout_state(
        run=radio_only_run,
        which=lambda name: "/usr/bin/nmcli" if name == "nmcli" else None,
    )
    idle_rows = {row["name"]: row for row in _network_popup_lines(idle_state)}
    assert idle_rows["network_empty"]["text"] == "No network devices"
    assert idle_rows["network_ipv4"]["text"] == "IPv4: none"
    assert idle_rows["network_action_wifi"]["text"] == "Enable Wi-Fi"

    # popup rows: wifi case has wifi/editor actions, no wired row
    rows = {row["name"]: row for row in _network_popup_lines(wifi_state)}
    assert rows["network_header"]["text"] == "wlan0  connected"
    assert rows["network_device_0"]["text"] == "wlan0  connected  HomeNet"
    assert rows["network_ipv4"]["text"] == "IPv4: 192.168.1.5/24"
    assert rows["network_ipv6"]["text"] == "IPv6: 2001:db8::5/64"
    assert rows["network_wifi"]["text"] == "Wi-Fi: HomeNet  82%"
    assert rows["network_action_wifi"]["text"] == "Disable Wi-Fi"
    assert rows["network_action_wifi"]["action"] == "wifi"
    assert rows["network_action_editor"]["action"] == "editor"
    assert "network_action_wired" not in rows
    wired_rows = {row["name"]: row for row in _network_popup_lines(wired_state)}
    assert wired_rows["network_action_wired"]["text"] == "Disconnect enp0s31f6"
    assert wired_rows["network_action_wired"]["action"] == "wired"
    assert wired_rows["network_wifi"]["text"] == "Wi-Fi: on"
    for state in (wifi_state, wired_state, idle_state, empty_state):
        lines = _network_popup_lines(state)
        names = [row["name"] for row in lines]
        assert len(names) == len(set(names)), names
        assert all(0 <= row["col"] and row["col"] + row["span"] <= 4 for row in lines)
        assert [row["row"] for row in lines] == list(range(len(lines)))

    # label helpers
    assert _network_address_line("IPv4", []) == "IPv4: none"
    assert _network_address_line("IPv4", ["a", "b"]) == "IPv4: a  +1"
    assert _wifi_action_label(True) == "Disable Wi-Fi"
    assert _wifi_action_label(False) == "Enable Wi-Fi"
    assert _wifi_action_label(None) == "Toggle Wi-Fi"

    # structure signature changes with the structure, not with values
    assert _network_flyout_signature(wifi_state) == _network_flyout_signature(
        dict(wifi_state)
    )
    assert _network_flyout_signature(wifi_state) != _network_flyout_signature(
        wired_state
    )
    assert _network_flyout_signature(None) is None

    # actions shell out to nmcli (never sudo) and report failures honestly
    calls = []

    def action_run(*args):
        calls.append(args)
        return ""

    assert _set_wifi_radio(False, run=action_run) is True
    assert calls[-1] == ("radio", "wifi", "off")
    assert _set_wifi_radio(True, run=action_run) is True
    assert calls[-1] == ("radio", "wifi", "on")
    assert _set_device_connected("wlan0", False, run=action_run) is True
    assert calls[-1] == ("device", "disconnect", "wlan0")
    assert _set_device_connected("wlan0", True, run=action_run) is True
    assert calls[-1] == ("device", "connect", "wlan0")
    assert _set_device_connected(None, True, run=action_run) is False
    assert _set_wifi_radio(True, run=lambda *args: None) is False

    # editor launches only when installed
    launched = []
    assert (
        _open_connection_editor(
            which=lambda name: "/usr/bin/nm-connection-editor",
            popen=lambda argv, **kwargs: launched.append(argv),
        )
        is True
    )
    assert launched == [["/usr/bin/nm-connection-editor"]]
    assert _open_connection_editor(which=lambda name: None) is False

    # the bar widget exposes the click handler
    assert hasattr(SysNetwork, "button_press")
    return True


def _flyout_framework_self_test():
    """Offline assertions for the shared Flyout lifecycle (T156/T159)."""
    global _active_flyout

    class _FakePopup:
        _killed = False

        def __init__(self):
            self.killed = False

        def kill(self):
            self.killed = True
            self._killed = True

    class _FakeQtile:
        def __init__(self):
            self.timers = []

        def call_later(self, delay, callback):
            self.timers.append((delay, callback))
            return len(self.timers)

    class _FakeFlyout(Flyout):
        KIND = "fake"
        POLL_INTERVAL = 1.0

        def __init__(self):
            super().__init__(None)
            self.popup = _FakePopup()
            self.holder["popup"] = self.popup
            self.queries = 0
            self.dragging_now = False
            self.rebuilds = 0
            self.applied = []

        def query_state(self):
            self.queries += 1
            return {"value": self.queries}

        def signature(self, state):
            return state["value"]

        def build(self, qtile):
            return self.popup

        def dragging(self):
            return self.dragging_now

        def apply_update(self, state):
            self.applied.append(state["value"])
            return True

        def rebuild(self):
            self.rebuilds += 1
            return True

    qtile = _FakeQtile()
    fake = _FakeFlyout()
    # poll scheduling never doubles a pending timer
    assert fake.schedule_poll(qtile) is True
    assert fake.schedule_poll(qtile) is False
    assert len(qtile.timers) == 1
    # a fired poll updates in place, then schedules exactly one next timer
    delay, callback = qtile.timers[-1]
    assert delay == 1.0
    fake.holder["signature"] = 1
    fake.qtile = qtile
    assert callback() is True
    assert len(qtile.timers) == 2 and fake.applied == [1]
    # close cancels the pending generation: the old callback is inert
    stale_callback = qtile.timers[-1][1]
    assert fake.close() is True
    assert stale_callback() is False
    assert len(qtile.timers) == 2
    assert fake.poll_tick() is False and fake.queries == 1
    # a structural change rebuilds, but never while a control is dragged
    fake.holder["popup"] = fake.popup
    fake.popup._killed = False
    fake.holder["signature"] = -1
    fake.dragging_now = True
    assert fake.poll_tick() is True and fake.rebuilds == 0
    fake.dragging_now = False
    assert fake.poll_tick() is True and fake.rebuilds == 1
    # one registry: _close_active_flyout closes and clears whoever is registered
    other = _FakeFlyout()
    _active_flyout = other
    assert _close_active_flyout() is True
    assert _active_flyout is None and other.popup.killed
    assert _close_active_flyout() is False
    # closing a stale flyout does not clear a newer registry entry
    newer = _FakeFlyout()
    _active_flyout = newer
    other.close()
    assert _active_flyout is newer
    _active_flyout = None
    return True


if __name__ == "__main__":
    _drag_tiled_self_test()
    _glazewm_bindings_self_test()
    _tasklist_fallback_self_test()
    _workspace_pair_self_test()
    _show_desktop_self_test()
    _desktop_layer_self_test()
    _task_menu_self_test()
    _volume_battery_popup_self_test()
    _battery_flyout_self_test()
    _network_flyout_self_test()
    _flyout_framework_self_test()
    _gsimplecal_self_test()
    _adaptive_poll_self_test()
    _mouse_spotlight_self_test()
    _screen_ruler_self_test()
    print("config self-test: OK")

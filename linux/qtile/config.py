"""Qtile 0.37.1 X11 config: GlazeWM-style Alt keymap, alternating Bsp layout,
pcmanfm-qt desktop handling, MRU Alt+Tab, Win+D and standalone startup.
"""

import math
import os
import re
import shutil
import subprocess
import sys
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


def _focus_screen_by_obj(qtile, screen):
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
                focus_screen(index, warp=False)
            except TypeError:
                focus_screen(index, False)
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
    """Restore paired workspaces after startup/reload/display reconfigure."""
    if qtile is None:
        return
    screens = list(getattr(qtile, "screens", None) or ())
    if not screens:
        return
    base = None
    for screen in screens:
        name = getattr(getattr(screen, "group", None), "name", "")
        candidate = _workspace_base_name(name)
        if candidate in WORKSPACE_BASES:
            base = candidate
            break
    if base is None:
        base = WORKSPACE_BASES[0]
    for index, screen in enumerate(screens):
        group = _group_by_name(qtile, _pair_group_name(base, index))
        if group is None or getattr(screen, "group", None) is group:
            continue
        try:
            try:
                screen.set_group(group, save_prev=False, warp=False)
            except TypeError:
                screen.set_group(group)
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
    """Directional window focus that crosses monitor boundaries without warp."""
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
                _focus_screen_by_obj(qtile, screen)
                try:
                    try:
                        group.focus(target, warp=False)
                    except TypeError:
                        group.focus(target, False)
                except Exception:
                    logger.exception("directional focus %s failed", direction)
                return
    neighbor = _neighbor_screen(qtile, screen, str(direction))
    if neighbor is None:
        return
    target_group = getattr(neighbor, "group", None)
    _focus_screen_by_obj(qtile, neighbor)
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
                target_group.focus(target_win, warp=False)
            except TypeError:
                target_group.focus(target_win, False)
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


@hook.subscribe.group_window_add
def _on_group_window_add(group, win):
    global _q
    try:
        _q = group.qtile
    except Exception:
        pass
    if not _is_desktop(win):
        return
    if win in _desktops:
        return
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
    if _q is not None:
        try:
            _q.call_later(0, _sync_desktops, _q)
        except Exception:
            pass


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


def _show_task_context_menu(qtile, win):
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
        _task_menu_popup = menu
        try:
            menu.show(relative_to=0)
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
    """Bind every screen to this workspace's persistent group pair, no swaps."""
    base = _workspace_base_name(name)
    if base not in WORKSPACE_BASES:
        return
    screens = list(getattr(qtile, "screens", None) or ())
    targets = []
    for index, screen in enumerate(screens):
        group = _group_by_name(qtile, _pair_group_name(base, index))
        if group is not None:
            targets.append((screen, group))
    if not targets:
        return
    # Target pair groups are normally unassigned (switching away) or already
    # on their own screens (switching to the active pair). Skip mapped ones so
    # Screen.set_group's cross-screen swap branch is never used in normal use.
    for screen, group in targets:
        try:
            if getattr(group, "screen", None) is screen:
                continue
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
    """Move the focused window to the directional neighbor screen without warping."""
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
            focus_screen(screen_index, warp=False)
        except Exception:
            logger.exception("focusing neighbor screen failed")
    try:
        try:
            target_group.focus(win, warp=False)
        except TypeError:
            target_group.focus(win, False)
    except Exception:
        logger.exception("focusing moved window failed")


def _move_window_direction(qtile, direction):
    """Alt+Shift+direction: cross to the directional monitor, else shuffle."""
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
    if _neighbor_screen(qtile, screen, direction) is not None:
        _move_window_to_other_monitor(qtile, direction)
        return
    layout_obj = getattr(group, "layout", None) if group is not None else None
    shuffle = getattr(layout_obj, "shuffle_" + direction, None)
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
    """Keep every mapped taskbar above eligible windows and below fullscreen."""
    if qtile is None:
        return
    try:
        bars = _taskbar_windows(qtile)
        if not bars:
            return
        root = getattr(getattr(qtile, "core", None), "_root", None)
        query_tree = getattr(root, "query_tree", None)
        if not callable(query_tree):
            return
        stack = [int(wid) for wid in (query_tree() or ())]
        if not stack:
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


def _skip_show_desktop(win):
    if _is_desktop(win) or win.minimized:
        return True
    if _is_kept_above(win):
        return True
    if win.floating:
        name = (getattr(win, "name", None) or "").strip()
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
    ]

    def __init__(self, widgets, size, **config):
        super().__init__(widgets, size, **config)
        self.add_defaults(self.EXTRA_DEFAULTS)
        self._pill_rect = (0, 0, 0, 0)
        self._poll_handle = None
        self._poll_started = False
        self._hidden = False
        self._hide_deadline = None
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

    def _poll_tick(self):
        self._poll_handle = None
        if self._finalized:
            return
        try:
            self._update_auto_hide()
        except Exception:
            logger.debug("FloatingPillBar: auto-hide tick failed", exc_info=True)
        self._schedule_poll(self.poll_interval)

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
        in_bar = bx <= x <= bx + bw and by <= y <= by + bh
        in_hot = float(screen.x) <= x <= float(screen.x + screen.width) and y >= bottom - hot
        now = time.monotonic()
        if in_bar or in_hot:
            self._hide_deadline = None
            if self._hidden:
                self._reveal_bar()
            return
        if self._hidden:
            return
        if self._hide_deadline is None:
            self._hide_deadline = now + max(0.0, float(self.hide_delay))
            return
        if now >= self._hide_deadline:
            self._hide_bar()

    def _hide_bar(self):
        self._hide_deadline = None
        try:
            if not self._hidden and self.window is not None:
                self.window.hide()
            self._hidden = True
        except Exception:
            logger.debug("FloatingPillBar: hide failed", exc_info=True)

    def _reveal_bar(self):
        self._hidden = False
        self._hide_deadline = None
        try:
            if self.window is not None:
                self.window.unhide()
                self.set_layer()
        except Exception:
            logger.debug("FloatingPillBar: reveal failed", exc_info=True)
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
        _show_task_context_menu(qtile, win)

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


def _status_notifier():
    if extra is not None:
        try:
            return extra.StatusNotifier(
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
            item_width=56,
            icon_size=24,
            item_gap=6,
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


def _volume_widget():
    if DockWidget is None:
        return widget.Spacer(length=0)
    try:
        return DockWidget(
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

    def __init__(self, battery_name=None, **config):
        config.setdefault("font", FONT)
        config.setdefault("fontsize", 10)
        config.setdefault("background", TRANSPARENT)
        config.setdefault("foreground", FG)
        config.setdefault("padding", 4)
        config.setdefault("update_interval", 30)
        self.battery_name = battery_name or BATTERY_NAME
        super().__init__("BAT --", **config)

    def _read(self, device, name):
        try:
            with open(os.path.join(self.SYSFS, device, name), "r", encoding="utf-8") as fh:
                return fh.read().strip()
        except (OSError, TypeError):
            return None

    def _battery_device(self):
        if self.battery_name and os.path.isdir(os.path.join(self.SYSFS, self.battery_name)):
            return self.battery_name
        try:
            names = sorted(
                name for name in os.listdir(self.SYSFS)
                if name.startswith("BAT") and os.path.isdir(os.path.join(self.SYSFS, name))
            )
        except OSError:
            names = []
        return names[0] if names else None

    def _ac_online(self):
        try:
            names = sorted(name for name in os.listdir(self.SYSFS) if name.startswith(("AC", "ADP")))
        except OSError:
            names = []
        for name in names:
            if self._read(name, "online") == "1":
                return True
        return False

    def poll(self):
        device = self._battery_device()
        if device is None:
            return "BAT --"
        raw = self._read(device, "capacity")
        try:
            capacity = max(0, min(100, int(raw)))
        except (TypeError, ValueError):
            return "BAT --"
        status = (self._read(device, "status") or "").strip().lower()
        suffix = ""
        if status == "charging":
            suffix = " CHG"
        elif status in ("full", "not charging") and self._ac_online():
            suffix = " AC"
        elif status == "discharging":
            suffix = ""
        return f"BAT {capacity}%{suffix}"

    def calculate_length(self):
        return int(self.padding * 2 + 28)

    def draw(self):
        try:
            self.drawer.clear(self.background or TRANSPARENT)
        except Exception:
            pass
        text = getattr(self, "text", "") or ""
        match = re.search(r"(\d+)%", text)
        capacity = None
        if match:
            try:
                capacity = max(0, min(100, int(match.group(1))))
            except Exception:
                capacity = None
        charging = "CHG" in text
        if capacity is None:
            glyph = "\uf244"
        elif capacity >= 90:
            glyph = "\uf240"
        elif capacity >= 70:
            glyph = "\uf241"
        elif capacity >= 45:
            glyph = "\uf242"
        elif capacity >= 20:
            glyph = "\uf243"
        else:
            glyph = "\uf244"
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


def _battery():
    return SysBattery(
        battery_name=BATTERY_NAME,
        font=FONT,
        fontsize=10,
        background=TRANSPARENT,
        foreground=FG,
        accent=ACCENT,
        padding=4,
        update_interval=30,
    )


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
        config.setdefault("update_interval", 10)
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


def _network():
    return SysNetwork(
        font=FONT,
        fontsize=10,
        background=TRANSPARENT,
        foreground=FG,
        accent=ACCENT,
        padding=4,
        update_interval=10,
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


def _make_bar():
    lead = PillSpacer(length=bar.STRETCH)
    lead._pill_role = "lead"
    gap1 = PillSpacer(length=bar.STRETCH)
    gap1._pill_role = "gap1"
    gap2 = PillSpacer(length=bar.STRETCH)
    gap2._pill_role = "gap2"
    trail = PillSpacer(length=bar.STRETCH)
    trail._pill_role = "trail"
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
        widget.Clock(
            format="%I:%M %p\n%m/%d/%Y",
            font=FONT,
            fontsize=9,
            background=TRANSPARENT,
            foreground=FG,
            padding=6,
            update_interval=1,
        ),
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
cursor_warp = False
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
    Key([mod], "space", lazy.spawn("rofi -show combi")),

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
    alt_space = find_key([mod], "space").commands[0]
    assert alt_space.name == "spawn", alt_space.name
    assert alt_space._args == ("rofi -show combi",), alt_space._args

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
    """Offline assertions for paired workspaces, monitor moves and no-warp sync."""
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
    assert s0.group is g2 and s1.group is g2b, (s0.group.name, s1.group.name)
    assert g2.screen is s0 and g2b.screen is s1
    assert g1.screen is None and g1b.screen is None
    calls_before = (len(s0.set_group_calls), len(s1.set_group_calls))
    _switch_workspace(q, "2")
    assert (len(s0.set_group_calls), len(s1.set_group_calls)) == calls_before
    assert all(entry[1] is False and entry[2] is False
               for entry in s0.set_group_calls + s1.set_group_calls)

    # Alt+Shift+N: move focused window to the current screen's pair member,
    # then bind both screens to the target workspace pair.
    q.current_screen = s1
    win = FakeWindow("w", s1.group)
    q.current_window = win
    _win_togroup(q, "3")
    assert win.togroup_calls[-1] == ("3b", False), win.togroup_calls
    assert s0.group.name == "3" and s1.group.name == "3b"
    win.group = s1.group

    # Win+Shift+Right moves the focused window to the neighbor screen group
    # and focuses it with warp=False only.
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
    assert target_focus and target_focus[-1][1] is False, target_focus
    assert q.focus_screen_calls and q.focus_screen_calls[-1] == (1, False), q.focus_screen_calls

    # CompactGroupBox collapses pair members into one logical dot each and
    # click selection switches the whole pair.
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
    cb.click = 14.0
    _switch_workspace(q, "1")
    cb.select_group()
    assert s0.group.name == "2" and s1.group.name == "2b"

    # Startup/reload normalization restores paired groups from stale state
    # (e.g. screen0="1", screen1="2") and active screen follows the cursor.
    n1, n1b, n2 = FakeGroup("1"), FakeGroup("1b"), FakeGroup("2")
    ns0 = FakeScreen(0, 1920, n1)
    ns1 = FakeScreen(1, 0, n2)
    n1.screen, n2.screen = ns0, ns1

    class NormQtile:
        def __init__(self):
            self.screens = [ns0, ns1]
            self.groups_map = {"1": n1, "1b": n1b, "2": n2}
            self.groups = [n1, n1b, n2]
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
        assert ns0.group is n1 and ns1.group is n1b, (ns0.group.name, ns1.group.name)
        assert n1b.screen is ns1 and n1.screen is ns0
        assert nq.current_screen is ns0, nq.current_screen.index
        assert nq.focus_screen_calls[-1] == (0, False), nq.focus_screen_calls

        # Directional focus crosses monitors with warp=False.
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
        assert d_r.focus_calls and d_r.focus_calls[-1] == (dw_r, False), d_r.focus_calls
        assert dq.focus_screen_calls[-1] == (1, False), dq.focus_screen_calls

        dq.current_screen = ds0
        dq.current_window = dw_l
        dq.focus_screen_calls.clear()
        d_l.layout.left = dw_l2
        _focus_direction(dq, "left")
        assert d_l.focus_calls and d_l.focus_calls[-1] == (dw_l2, False), d_l.focus_calls
        assert dq.current_screen is ds0

        # Alt+Shift+direction moves to the paired group on the neighbor
        # screen, focuses screen/window, and never warps the pointer.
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
        assert dq.focus_screen_calls[-1] == (1, False), dq.focus_screen_calls
        assert d_r.focus_calls and d_r.focus_calls[-1] == (dw_l, False), d_r.focus_calls

        dw_l.group = d_r
        d_r.current_window = dw_l
        dq.current_screen = ds1
        dq.current_window = dw_l
        d_l.focus_calls.clear()
        _move_window_direction(dq, "left")
        assert dw_l.togroup_calls[-1] == ("1", False), dw_l.togroup_calls
        assert dq.current_screen is ds0, dq.current_screen.index
        assert d_l.focus_calls and d_l.focus_calls[-1] == (dw_l, False), d_l.focus_calls

        # An adjacent monitor wins even when the tiling layout has a sibling
        # in that direction; shuffle remains the single-monitor fallback.
        shuffle_calls = []
        d_l.layout.find_right = lambda: DirNode(dw_l2)
        d_l.layout.shuffle_right = lambda: shuffle_calls.append("right")
        dw_l.group = d_l
        dq.current_screen = ds0
        dq.current_window = dw_l
        dw_l.togroup_calls.clear()
        _move_window_direction(dq, "right")
        assert dw_l.togroup_calls[-1] == ("1b", False), dw_l.togroup_calls
        assert shuffle_calls == [], shuffle_calls
        # With no neighbor monitor in a direction, native shuffle still runs.
        d_l.layout.find_down = lambda: DirNode(dw_l2)
        d_l.layout.shuffle_down = lambda: shuffle_calls.append("down")
        dq.current_screen = ds0
        dq.current_window = dw_l
        _move_window_direction(dq, "down")
        assert shuffle_calls == ["down"], shuffle_calls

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
        assert iq.current_screen is is1 and iq.focus_screen_calls[-1] == (1, False)
        assert ig1.focus_calls and ig1.focus_calls[-1] == (iw, False), ig1.focus_calls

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
        assert vq.current_screen is vs1 and vq.focus_screen_calls[-1] == (1, False)
        assert vg1.focus_calls and vg1.focus_calls[-1] == (vw, False), vg1.focus_calls
        vw.group = vg1
        vg1.current_window = vw
        vq.current_screen = vs1
        vq.current_window = vw
        _move_window_direction(vq, "up")
        assert vw.togroup_calls[-1] == ("vtop", False), vw.togroup_calls
        assert vq.current_screen is vs0 and vq.focus_screen_calls[-1] == (0, False)
        assert vg0.focus_calls and vg0.focus_calls[-1] == (vw, False), vg0.focus_calls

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

    assert cursor_warp is False
    return True


def _show_desktop_self_test():
    class FakeWindow:
        def __init__(self, name, group, floating=False, wm_type="normal",
                     kept_above=False, width=400, height=300, hidden=False):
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
    finally:
        _show_desktop.clear()
        if switcher is not None and orig_query is not None:
            switcher._pointer_root_xy = orig_query
    return True


if __name__ == "__main__":
    _drag_tiled_self_test()
    _glazewm_bindings_self_test()
    _tasklist_fallback_self_test()
    _workspace_pair_self_test()
    _show_desktop_self_test()
    print("config self-test: OK")

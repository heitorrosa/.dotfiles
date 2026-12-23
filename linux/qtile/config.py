"""Qtile 0.37.1 X11 config: GlazeWM-style Alt keymap, alternating Bsp layout,
thunar file manager handling, MRU Alt+Tab, Win+D and standalone startup.
"""

import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import cairocffi

try:  # XShape is only used to confine picom's blur to the pill
    import xcffib
    import xcffib.shape
    import xcffib.xproto as xcffib_xproto
except Exception:  # pragma: no cover - xcffib ships with the X11 backend
    xcffib = None
    xcffib_xproto = None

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

import ui.battery as ui_battery
import ui.flyout as ui_flyout
import ui.network as ui_network
import ui.tray as ui_tray
import ui.tween as ui_tween
from ui.flyout import Flyout
from ui.flyout import popup_is_active as _popup_is_active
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

from ui.tray import (
    TRAY_HIDE_PATTERNS,
    TrayStatusNotifier,
    TrayStatusNotifierBase,
    _split_tray_items,
    _tray_item_hidden,
)
from ui.battery import (
    BATTERY_NAME,
    BATTERY_PROGRESS_CELLS,
    BATTERY_ROW_HEIGHT,
    BatteryFlyout,
    PALETTE,
    POWER_SUPPLY_ROOT,
    SysBattery,
    _apply_power_mode,
    _battery_device_line,
    _battery_device_names,
    _battery_device_state,
    _battery_glyph,
    _battery_percent,
    _battery_popup_data,
    _battery_popup_lines,
    _battery_present,
    _battery_progress_bar,
    _battery_progress_cells,
    _battery_seconds_left,
    _battery_status,
    _battery_status_line,
    _battery_summary,
    _detect_battery_name,
    _format_battery_duration,
    _format_battery_status,
    _parse_platform_profile,
    _parse_powerprofiles_list,
    _power_mode_label,
    _power_mode_state,
    _read_text_file,
    _set_power_mode,
    _show_battery_popup,
    _sysfs_int,
    _sysfs_text,
)
from ui.network import (
    NETWORK_EDITOR_PACKAGE,
    NETWORK_MAX_DEVICE_ROWS,
    NETWORK_PACKAGE,
    NETWORK_POLL_INTERVAL,
    NETWORK_POPUP_WIDTH,
    NETWORK_ROW_HEIGHT,
    NetworkFlyout,
    PALETTE,
    SysNetwork,
    _apply_network_action,
    _connection_editor_available,
    _device_connected,
    _network_address_line,
    _network_device_line,
    _network_flyout_signature,
    _network_popup_lines,
    _network_primary_device,
    _network_state_label,
    _nmcli_available,
    _nmcli_split,
    _open_connection_editor,
    _parse_nmcli_addresses,
    _parse_nmcli_device_status,
    _parse_nmcli_wifi_list,
    _query_network_flyout_state,
    _rebuild_network_popup,
    _run_nmcli,
    _set_device_connected,
    _set_wifi_radio,
    _show_network_popup,
    _update_network_flyout,
    _wifi_action_label,
)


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

# Extracted ui modules carry rice-palette defaults; config is the source of truth.
ui_tray.PALETTE.update(
    FONT=FONT, FG=FG, ACCENT=ACCENT, BAR_BG=BAR_BG,
    BORDER=BORDER, TRANSPARENT=TRANSPARENT,
)
ui_battery.PALETTE.update(
    FONT=FONT, FG=FG, FG_DIM=FG_DIM, FG_MUTED=FG_MUTED,
    ACCENT=ACCENT, TRANSPARENT=TRANSPARENT,
)
ui_network.PALETTE.update(
    FONT=FONT, FG=FG, FG_DIM=FG_DIM, FG_MUTED=FG_MUTED,
    ACCENT=ACCENT, TRANSPARENT=TRANSPARENT,
)

HOME = os.path.expanduser("~")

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
    if shutil.which("lxqt-config-input"):
        _spawn(["lxqt-config-input", "--load-touchpad"])


# Same image and command as ~/.xprofile. feh sizes the root pixmap to the
# layout it finds at paint time, so after a RandR change (monitor hotplug,
# xrandr toggle, an LXQt layout apply) the area added later stays bare root
# (black) until repainted.
WALLPAPER = "/home/h/.dotfiles/wallpapers/kaworu.png"


def _repaint_wallpaper():
    """Repaint the root wallpaper; fire-and-forget like the xprofile paint."""
    if shutil.which("feh") is None:
        return
    _spawn(["feh", "--no-fehbg", "--bg-fill", WALLPAPER])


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
                mouse_callbacks={
                    "Button1": lazy.spawn("light-locker-command -l")
                },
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


_restack_pending = False


def _schedule_restack(qtile):
    """Coalesce a burst of restack requests into one deferred restack.

    Focus changes and layer changes arrive in bursts (each mapped window can
    request one), and every restack is a QueryTree plus one layering query per
    window. A dirty flag plus one call_later(0) keeps it to one run per burst.
    """
    global _restack_pending
    if qtile is None or _restack_pending:
        return
    _restack_pending = True

    def _run_restack():
        global _restack_pending
        _restack_pending = False
        _restack_taskbars(qtile)

    call_later = getattr(qtile, "call_later", None)
    if callable(call_later):
        try:
            call_later(0, _run_restack)
            return
        except Exception:
            logger.debug("taskbar restack scheduling failed", exc_info=True)
    _restack_pending = False
    _restack_taskbars(qtile)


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


def _show_desktop_record(qtile):
    """Return the Win+D record, keeping it on the qtile object across reloads.

    A reload re-executes this module (resetting the module-level dict) while
    the minimized windows stay minimized, since QtileState does not unminimize
    them. Living on the qtile object means the second Win+D still restores.
    """
    global _show_desktop
    if qtile is None:
        return _show_desktop
    saved = getattr(qtile, "_show_desktop_record", None)
    if isinstance(saved, dict):
        _show_desktop = saved
    else:
        qtile._show_desktop_record = _show_desktop
    return _show_desktop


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


SHOW_DESKTOP_STRIP_WIDTH = 12


def _rounded_rect_shape_rows(x, y, width, height, radius):
    """Approximate a rounded rect as 1px-high (x, y, w, 1) XShape rectangles.

    XShape regions only take rectangles, so every corner row gets its own
    inset. Rows are generous by at most one pixel so the drawn pill border
    is never clipped.
    """
    x, y, width, height = int(x), int(y), int(width), int(height)
    if width <= 0 or height <= 0:
        return []
    radius = max(0, min(int(radius), width // 2, height // 2))
    rows = []
    for row in range(height):
        dy = min(row, height - 1 - row)
        if dy < radius:
            # The row spans [dy, dy+1] from the edge, so its widest drawn point
            # is the chord at dy+1; round the inset down to cover it fully.
            far = radius - min(dy + 1, radius)
            chord = math.sqrt(max(0.0, float(radius * radius - far * far)))
            inset = radius - int(math.ceil(chord))
        else:
            inset = 0
        inset = max(0, min(inset, width // 2))
        rows.append((x + inset, y + row, max(1, width - 2 * inset), 1))
    return rows


def _show_desktop_strip():
    """12px screen-edge click strip that toggles show desktop on its screen."""
    strip = widget.TextBox("", width=SHOW_DESKTOP_STRIP_WIDTH)
    strip.mouse_callbacks = {
        "Button1": lambda: _toggle_show_desktop(
            getattr(strip, "qtile", None),
            screen=getattr(getattr(strip, "bar", None), "screen", None),
        )
    }
    return strip


class FloatingPillBar(bar.Bar):
    """Full-width transparent bar window painting one centered floating pill.

    Widgets tile the full bar width so the bar keeps correct full-screen
    geometry for layout/tests, but only pixels inside the content-sized pill
    are visible. Auto-hide is event-driven: leaving the bar schedules a hide
    that keeps the window mapped with only the bottom hot zone on screen;
    entering that strip reveals it again. bar.fullsize/reserve stay intact.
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
        ("auto_hide", True, "Hide the bar when the pointer leaves."),
        ("hide_delay", 0.55, "Seconds after pointer leaves before hiding."),
        ("hot_zone", 8, "Bottom edge reveal zone in pixels."),
    ]

    # ANIMATION.md §4.2: show decelerates in over 180 ms, hide accelerates out
    # over 120 ms; frames come from the bar's own 16 ms timer.
    SLIDE_SHOW_MS = 180.0
    SLIDE_HIDE_MS = 120.0
    SLIDE_FRAME_INTERVAL = 0.016

    # Slide state; class defaults keep bare object.__new__ harnesses working.
    _slide = None
    _slide_handle = None
    _slide_target_hidden = False
    _slide_showing = True

    def __init__(self, widgets, size, **config):
        super().__init__(widgets, size, **config)
        self.add_defaults(self.EXTRA_DEFAULTS)
        self._pill_rect = (0, 0, 0, 0)
        self._hidden = False
        self._hide_handle = None
        self._fullscreen_hidden = False
        self._finalized = False

    def _configure(self, qtile, screen, reconfigure=False):
        super()._configure(qtile, screen, reconfigure)
        _restack_taskbars(qtile)
        if self._hidden:
            try:
                self._place_window(hidden=True)
            except Exception:
                logger.debug("FloatingPillBar: re-place hidden bar failed", exc_info=True)

    def set_layer(self):
        super().set_layer()
        _restack_taskbars(getattr(self, "qtile", None))

    def finalize(self):
        self._finalized = True
        self._cancel_hide()
        self._cancel_slide()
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
            if getattr(self, "_hidden", False):
                # While hidden only the bottom hot strip is on screen. A widget
                # redraw (the Clock polls every 60s) must not repaint the pill
                # underlay nor copy pixels into that strip, or the pill leaks
                # back after _clear_reveal_strip. Muting the drawer keeps
                # draw()'s recording-surface reset but skips the X copy.
                try:
                    drawer.disable()
                except Exception:
                    logger.debug("FloatingPillBar: drawer mute failed", exc_info=True)
                    return None
                try:
                    return orig_draw(*args, **kwargs)
                finally:
                    try:
                        drawer.enable()
                    except Exception:
                        logger.debug("FloatingPillBar: drawer unmute failed", exc_info=True)
            try:
                self._paint_pill_underlay(widget, drawer)
            except Exception:
                logger.debug("FloatingPillBar: pill underlay failed", exc_info=True)
            return orig_draw(*args, **kwargs)

        try:
            drawer.draw = wrapped
            drawer._pill_wrapped = True
        except Exception:
            logger.debug("FloatingPillBar: could not wrap widget drawer", exc_info=True)

    def _paint_pill_underlay(self, widget, drawer):
        px, py, pw, ph = getattr(self, "_pill_rect", (0, 0, 0, 0))
        ctx = getattr(drawer, "ctx", None)
        width = getattr(widget, "width", 0)
        height = getattr(widget, "height", 0)
        if ctx is None or pw <= 0 or ph <= 0 or width <= 0 or height <= 0:
            return
        local_x = float(px) - float(getattr(widget, "offsetx", 0))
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
        roles = {getattr(w, "_pill_role", None): w for w in widgets}
        if not all(r in roles for r in ("lead", "gap1", "gap2", "trail")):
            return super()._resize(length, widgets)
        lead, gap1, gap2, trail = (roles[r] for r in ("lead", "gap1", "gap2", "trail"))
        i_lead, i_gap1, i_gap2, i_trail = (widgets.index(w) for w in (lead, gap1, gap2, trail))
        left_group = widgets[i_lead + 1:i_gap1]
        center_group = widgets[i_gap1 + 1:i_gap2]
        right_group = widgets[i_gap2 + 1:i_trail]
        edge_widgets = widgets[i_trail + 1:]
        widths = [self._widget_width(w) for w in widgets]
        left_w = sum(widths[i_lead + 1:i_gap1])
        center_w = sum(widths[i_gap1 + 1:i_gap2])
        right_w = sum(widths[i_gap2 + 1:i_trail])
        content_w = left_w + center_w + right_w
        length = int(length)
        pad = max(0, int(round(float(self.pill_padding_x))))
        gap = max(0, int(round(float(self.pill_gap))))
        inset_x = max(0, int(round(float(self.pill_inset_x))))
        inset_y = max(0, int(round(float(self.pill_inset_y))))
        max_w = max(1, length - 2 * inset_x)
        min_ratio = max(0.0, min(1.0, float(self.pill_min_ratio)))
        pill_w = min(max_w, max(int(round(length * min_ratio)), content_w + 2 * pad + 2 * gap))
        if content_w + 2 * pad > pill_w:
            pad = max(0, (pill_w - content_w) // 2)
        x0 = max(inset_x, min(int(round((length - pill_w) / 2.0)), length - inset_x - pill_w))
        self._pill_rect = (x0, inset_y, pill_w, max(1, int(self.height) - 2 * inset_y))
        left_x = x0 + pad
        right_x = x0 + pill_w - pad - right_w
        center_x = max(left_x + left_w + 2, min((length - center_w) // 2, right_x - center_w - 2))

        def v_offset(w):
            # Widgets usually fill the bar, but centre any shorter one.
            h = max(0, int(getattr(w, "height", self.height) or 0))
            return int(self.border_width[0]) + max(0, (int(self.height) - h) // 2)

        def place(group, start):
            cur = int(start)
            for w in group:
                w.offsetx, w.offsety = cur, v_offset(w)
                cur += self._widget_width(w)
            return cur

        left_end = place(left_group, left_x)
        center_end = place(center_group, center_x)
        right_end = place(right_group, right_x)
        edge_x = max(right_end, length - sum(widths[i_trail + 1:]))
        for spacer, start, end in (
            (lead, 0, left_x),
            (gap1, left_end, center_x),
            (gap2, center_end, right_x),
            (trail, right_end, edge_x),
        ):
            spacer.offsetx, spacer.offsety = start, v_offset(spacer)
            spacer.length = max(0, end - start)
        cur = edge_x
        for w, width in zip(edge_widgets, widths[i_trail + 1:]):
            w.offsetx, w.offsety = cur, v_offset(w)
            cur += width
        self._edge_shape_rects = [
            (int(w.offsetx), 0, self._widget_width(w), int(self.height))
            for w in edge_widgets
        ]
        self._apply_pill_shape()

    # -------------------------------------------------------------- auto-hide
    def _cancel_hide(self):
        if self._hide_handle is not None:
            try:
                self._hide_handle.cancel()
            except Exception:
                pass
            self._hide_handle = None

    def _place_window(self, hidden):
        """Place the window on screen, or shifted so only the hot strip shows."""
        height = int(self.height)
        hot = max(1, min(height - 1, int(self.hot_zone)))
        y = int(self.y) + (height - hot if hidden else 0)
        self.window.place(int(self.x), y, int(self.width), height, 0, None)
        self._apply_pill_shape(hidden)
        return hot

    # -------------------------------------------------------------- slide
    def _slide_span(self):
        """Distance between the shown y and the hidden hot-strip offset."""
        height = int(self.height)
        hot = max(1, min(height - 1, int(self.hot_zone)))
        return height - hot

    def _cancel_slide(self):
        handle = getattr(self, "_slide_handle", None)
        self._slide_handle = None
        if handle is not None:
            try:
                handle.cancel()
            except Exception:
                pass
        self._slide = None

    def _schedule_slide_tick(self):
        qtile = getattr(self, "qtile", None)
        if self._finalized or qtile is None:
            return
        try:
            self._slide_handle = qtile.call_later(
                self.SLIDE_FRAME_INTERVAL, self._slide_tick
            )
        except Exception:
            self._slide_handle = None
            logger.debug("FloatingPillBar: slide timer failed", exc_info=True)

    def _slide_tick(self):
        self._slide_handle = None
        slide = self._slide
        if slide is None or self._finalized:
            return
        if slide.step(ui_tween.monotonic_ms()):
            self._schedule_slide_tick()

    def _slide_frame(self, eased):
        """Move only the window's y offset: no layout, pill or shape work."""
        window = getattr(self, "window", None)
        if window is None:
            return
        fraction = (1.0 - eased) if self._slide_showing else eased
        offset = int(round(self._slide_span() * fraction))
        window.place(
            int(self.x), int(self.y) + offset, int(self.width), int(self.height), 0, None
        )

    def _start_slide(self, target_hidden):
        """Slide between the shown and hidden offsets (ANIMATION.md §4.2)."""
        self._cancel_slide()
        self._slide_target_hidden = bool(target_hidden)
        self._slide_showing = not target_hidden
        easing = ui_tween.ease_in_quad if target_hidden else ui_tween.ease_out_cubic
        duration = self.SLIDE_HIDE_MS if target_hidden else self.SLIDE_SHOW_MS
        self._slide = ui_tween.Tween(
            duration, self._slide_frame, self._slide_done, easing=easing
        )
        if ui_tween.ANIMATION_SCALE <= 0:
            # Scale 0 snaps to the end state exactly like the pre-animation code.
            self._slide = None
            self._slide_done()
            return
        self._slide.start(ui_tween.monotonic_ms())
        self._schedule_slide_tick()

    def _slide_done(self):
        """Settle on the exact final offset, then commit the hidden state."""
        target = self._slide_target_hidden
        self._slide = None
        try:
            hot = self._place_window(hidden=target)
        except Exception:
            logger.debug("FloatingPillBar: slide settle failed", exc_info=True)
            hot = max(1, min(int(self.height) - 1, int(self.hot_zone)))
        self._hidden = target
        if target:
            try:
                self._clear_reveal_strip(hot)
            except Exception:
                logger.debug("FloatingPillBar: reveal strip clear failed", exc_info=True)
            return
        try:
            self.set_layer()
        except Exception:
            logger.debug("FloatingPillBar: reveal layer failed", exc_info=True)
        self._refresh_poll_widgets()
        try:
            self.draw()
        except Exception:
            logger.debug("FloatingPillBar: reveal draw failed", exc_info=True)

    # -------------------------------------------------------------- pill shape
    def _pill_shape_rects(self, hidden=None):
        """XShape bounding rects: only the pill rows, so nothing outside blurs.

        picom blurs the bounding region, so it must hold nothing but the
        rounded pill (with the generous chord inset from T31). Clickable areas
        outside the pill belong to the input region instead.
        """
        px, py, pw, ph = getattr(self, "_pill_rect", (0, 0, 0, 0))
        width = int(getattr(self, "width", 0) or 0)
        height = int(getattr(self, "height", 0) or 0)
        if pw <= 0 or ph <= 0 or width <= 0 or height <= 0:
            return None
        return _rounded_rect_shape_rows(px, py, pw, ph, int(self.pill_radius))

    def _pill_input_rects(self, hidden=None):
        """XShape input rects: the pill rows plus the clickable areas outside.

        The show-desktop strip must keep its clicks and, while the bar is
        hidden, the full-width hot zone must stay reachable. One extra bottom
        row keeps a reveal under the pointer from flickering.
        """
        rects = self._pill_shape_rects(hidden)
        if not rects:
            return None
        px, py, pw, ph = getattr(self, "_pill_rect", (0, 0, 0, 0))
        width = int(getattr(self, "width", 0) or 0)
        height = int(getattr(self, "height", 0) or 0)
        bottom = min(height, int(py) + int(ph) + 1)
        if bottom > int(py) + int(ph):
            rects.extend(_rounded_rect_shape_rows(px, bottom - 1, pw, 1, int(self.pill_radius)))
        for x, _y, w, _h in getattr(self, "_edge_shape_rects", ()) or ():
            if w > 0:
                rects.append((max(0, int(x)), 0, max(1, min(int(w), width - int(x))), height))
        if hidden is None:
            hidden = getattr(self, "_hidden", False)
        if hidden:
            hot = max(1, min(height - 1, int(self.hot_zone)))
            rects.append((0, 0, width, hot))
        return rects

    def _shape_connection(self):
        core = getattr(getattr(self, "qtile", None), "core", None)
        conn = getattr(core, "conn", None)
        return getattr(conn, "conn", None)

    def _apply_pill_shape(self, hidden=None):
        """Set the bar window's bounding (pill only) and input (pill + strips)."""
        if xcffib is None:
            return False
        try:
            bounding = self._pill_shape_rects(hidden)
            conn = self._shape_connection()
            window = getattr(self, "window", None)
            wid = getattr(window, "wid", None)
            if not bounding or conn is None or wid is None:
                return False
            ext = conn(xcffib.shape.key)

            def set_region(kind, rects):
                ext.Rectangles(
                    xcffib.shape.SO.Set,
                    kind,
                    xcffib_xproto.ClipOrdering.Unsorted,
                    wid, 0, 0, len(rects),
                    [xcffib_xproto.RECTANGLE.synthetic(x, y, w, h) for x, y, w, h in rects],
                )

            set_region(xcffib.shape.SK.Bounding, bounding)
            try:
                input_rects = self._pill_input_rects(hidden)
                if input_rects:
                    set_region(xcffib.shape.SK.Input, input_rects)
            except Exception:
                # Bounding alone still confines the blur; only outside clicks lose out.
                logger.debug("FloatingPillBar: pill input shape failed", exc_info=True)
            conn.flush()
            return True
        except Exception:
            logger.debug("FloatingPillBar: pill shape failed", exc_info=True)
            return False
    def _clear_reveal_strip(self, hot):
        """Erase the on-screen reveal strip left by a hidden bar.

        The strip is the only visible part of the window while hidden, so it
        must show no dock pixels. ``clear_rect`` only clears the drawer's
        backing pixmap; the cleared area must then be copied to the window or
        the pill edge stays on screen until the next full draw.
        """
        drawer = getattr(self, "drawer", None)
        if drawer is None:
            return
        width, height = int(self.width), max(0, int(hot))
        drawer.clear_rect(0, 0, width, height)
        drawer.draw(0, 0, width, height)

    def process_pointer_enter(self, x, y):
        super().process_pointer_enter(x, y)
        self._cancel_hide()
        if self._fullscreen_active():
            return
        if self._hidden or (self._slide is not None and self._slide_target_hidden):
            self._reveal_bar()

    def process_pointer_leave(self, x, y):
        super().process_pointer_leave(x, y)
        self._schedule_hide()

    def _schedule_hide(self):
        if self._finalized or self._hidden or not self.auto_hide:
            return
        if self._slide is not None and self._slide_target_hidden:
            return
        qtile = getattr(self, "qtile", None)
        if qtile is None or self.window is None:
            return
        self._cancel_hide()
        try:
            self._hide_handle = qtile.call_later(
                max(0.0, float(self.hide_delay)), self._hide_bar
            )
        except Exception:
            logger.debug("FloatingPillBar: hide schedule failed", exc_info=True)

    def _hide_bar(self):
        self._hide_handle = None
        if self._hidden or self._finalized or not self.auto_hide or self.window is None:
            return
        if self._slide is not None:
            if not self._slide_target_hidden:
                # A show is in flight: retrace it instead of jumping.
                self._slide_target_hidden = True
                self._slide.reverse()
            return
        self._start_slide(True)

    def _refresh_poll_widgets(self):
        for child in getattr(self, "widgets", ()) or ():
            if not isinstance(child, widget_base.InLoopPollText):
                continue
            try:
                child.force_update()
            except Exception:
                logger.debug("FloatingPillBar: widget refresh failed", exc_info=True)

    def _reveal_bar(self):
        self._cancel_hide()
        if self._slide is not None:
            if self._slide_target_hidden:
                # A hide is in flight: retrace it instead of jumping.
                self._slide_target_hidden = False
                self._slide.reverse()
            return
        if not self._hidden:
            return
        self._hidden = False
        self._start_slide(False)

    # ------------------------------------------------------------ fullscreen
    def _fullscreen_active(self):
        """True when the focused window on this bar's screen is fullscreen.

        Only the focused window counts: an unfocused fullscreen window sits
        in the normal layer below the focused window, so the bar stays usable
        (taskbar clicks must work while another window is focused).
        """
        screen = getattr(self, "screen", None)
        group = getattr(screen, "group", None)
        win = getattr(group, "current_window", None)
        return bool(getattr(win, "fullscreen", False))

    def _pointer_on_screen(self):
        """True when the pointer sits on this bar's screen (reveal target)."""
        qtile = getattr(self, "qtile", None) or _current_qtile(self)
        if qtile is None:
            return True
        target = _pointer_screen(qtile)
        return target is None or target is self.screen

    def _sync_fullscreen(self):
        """Hide under a fullscreen window, restore when it leaves.

        A fullscreen window is stacked above the explicitly placed bar, so the
        bar cannot rely on pointer leave: it must follow the fullscreen state
        of its screen (float_change hook).
        """
        if self._finalized:
            return
        if self._fullscreen_active():
            if not self._hidden:
                self._cancel_hide()
                self._hide_bar()
            self._fullscreen_hidden = self._hidden or (
                self._slide is not None and self._slide_target_hidden
            )
        elif self._fullscreen_hidden:
            self._fullscreen_hidden = False
            if self._pointer_on_screen():
                self._reveal_bar()

    def draw(self):
        if self._hidden:
            return
        super().draw()

    def _actual_draw(self):
        if self._hidden:
            self._draw_queued = False
            return
        super()._actual_draw()


@hook.subscribe.float_change
def _on_fullscreen_float_change():
    """Fullscreen changes are float changes: free the layout, reconcile bars."""
    qtile = _current_qtile()
    if qtile is not None:
        for win in list((getattr(qtile, "windows_map", None) or {}).values()):
            if getattr(win, "fullscreen", False):
                _detach_fullscreen_from_layout(win)
    _sync_bars(qtile)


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


TRAY_MAX_VISIBLE = 4  # icons shown before the overflow chevron takes the last slot


def _status_notifier():
    if extra is not None:
        try:
            return TrayStatusNotifier(
                background=TRANSPARENT,
                foreground=FG,
                padding=3,
                icon_size=16,
                icon_theme="Adwaita",
                mask=False,
                max_visible=TRAY_MAX_VISIBLE,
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
            # item_width = ceil(icon_size * hover_scale) + 2 = 31: the slot
            # always fits the fully magnified icon (dock.py _slot_width).
            item_width=31,
            icon_size=20,
            item_gap=5,
            hover_scale=1.45,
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


DockWidgetBase = DockWidget if DockWidget is not None else object


class VolumeDockWidget(DockWidgetBase):
    """DockWidget volume item; left click falls through to the dock default."""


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
            item_width=22,
            # One bar status-icon scale: 16 px, the fixed tray slot size
            # (ui/tray.py TRAY_ICON_SIZE); the battery text glyph draws at 16 too.
            icon_size=16,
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


def _make_bar():
    lead = widget.Spacer(length=bar.STRETCH)
    lead._pill_role = "lead"
    gap1 = widget.Spacer(length=bar.STRETCH)
    gap1._pill_role = "gap1"
    gap2 = widget.Spacer(length=bar.STRETCH)
    gap2._pill_role = "gap2"
    trail = widget.Spacer(length=bar.STRETCH)
    trail._pill_role = "trail"
    clock = widget.Clock(
        format="%I:%M %p\n%m/%d/%Y",
        font=FONT,
        fontsize=9,
        background=TRANSPARENT,
        foreground=FG,
        padding=6,
        update_interval=60,
    )
    widgets = [
        lead,
        _groupbox(),
        gap1,
        _dock_widget(),
        TaskList(**TASKLIST),
        gap2,
        _status_notifier(),
        _volume_widget(),
        _battery(),
        clock,
        trail,
        _show_desktop_strip(),
    ]
    return FloatingPillBar(
        widgets,
        44,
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
    # starts from ~/.xprofile.
    Key([], "Print", lazy.spawn("flameshot gui")),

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


if __name__ == "__main__":
    from tests.config_selftest import main
    main(globals())

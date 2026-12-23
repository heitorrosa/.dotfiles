"""Desktop layer, show-desktop and restack helpers extracted from config.py.

config.py owns the mutable state (the desktop window list, the Win+D record,
the restack dirty flag) and the ignore-list constants its checks read. It hands
those, plus the helpers they depend on, to this module through
:func:`configure`; this module never imports config back.
"""

from libqtile.log_utils import logger


# --------------------------------------------------------------- interface
# Defaults keep the helpers importable and inspectable standalone; config.py
# binds the real implementations once, before any of them runs.

_DEFAULT_DESKTOPS = []


def _wm_type(win):
    return None


def _window_info(win):
    return {}


def _is_kept_above(win):
    return False


def _virtual_geom(qtile):
    return None


def _geom(win):
    return (0, 0, 0, 0)


def _get_desktops():
    return _DEFAULT_DESKTOPS


def _sync_desktops(qtile):
    return None


def _restack_taskbars(qtile):
    return None


def _get_show_desktop():
    return {}


def _set_show_desktop(record):
    return None


def _get_restack_pending():
    return False


def _set_restack_pending(pending):
    return None


SHOW_DESKTOP_IGNORE_CLASSES = ()
SHOW_DESKTOP_IGNORE_TITLES = ()
SHOW_DESKTOP_POPUP_TYPES = frozenset()


_CALLBACKS = (
    "_wm_type",
    "_window_info",
    "_is_kept_above",
    "_virtual_geom",
    "_geom",
    "_get_desktops",
    "_sync_desktops",
    "_restack_taskbars",
    "_get_show_desktop",
    "_set_show_desktop",
    "_get_restack_pending",
    "_set_restack_pending",
    "SHOW_DESKTOP_IGNORE_CLASSES",
    "SHOW_DESKTOP_IGNORE_TITLES",
    "SHOW_DESKTOP_POPUP_TYPES",
)


def configure(**callbacks):
    """Bind config.py's helpers, state accessors and constants; unknown names raise."""
    unknown = sorted(set(callbacks) - set(_CALLBACKS))
    if unknown:
        raise TypeError("unknown desktop callback(s): " + ", ".join(unknown))
    globals().update(callbacks)


# ----------------------------------------------------------- desktop layer

def _is_desktop(win):
    return win is not None and _wm_type(win) == "desktop"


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
    desktops = _get_desktops()
    if qtile is None or not desktops:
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
        for win in list(desktops):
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
    desktops = _get_desktops()
    if win not in desktops:
        desktops.append(win)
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


# ------------------------------------------------------------ show desktop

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
    if qtile is None:
        return _get_show_desktop()
    saved = getattr(qtile, "_show_desktop_record", None)
    if isinstance(saved, dict):
        _set_show_desktop(saved)
    else:
        qtile._show_desktop_record = _get_show_desktop()
    return _get_show_desktop()


# --------------------------------------------------------------- restacking

def _schedule_restack(qtile):
    """Coalesce a burst of restack requests into one deferred restack.

    Focus changes and layer changes arrive in bursts (each mapped window can
    request one), and every restack is a QueryTree plus one layering query per
    window. A dirty flag plus one call_later(0) keeps it to one run per burst.
    """
    if qtile is None or _get_restack_pending():
        return
    _set_restack_pending(True)

    def _run_restack():
        _set_restack_pending(False)
        _restack_taskbars(qtile)

    call_later = getattr(qtile, "call_later", None)
    if callable(call_later):
        try:
            call_later(0, _run_restack)
            return
        except Exception:
            logger.debug("taskbar restack scheduling failed", exc_info=True)
    _set_restack_pending(False)
    _restack_taskbars(qtile)

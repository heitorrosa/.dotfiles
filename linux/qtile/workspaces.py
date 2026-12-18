"""Workspace, monitor and popup-geometry helpers for the Qtile switcher.

Cursor-monitor resolution (XQueryPointer root coordinates matched against
qtile.screens geometry), the active group, paired persistent workspace
members and the all-monitor group union. Extracted from switcher.py so the
switcher core and the config share one implementation.
"""

from __future__ import annotations

import ctypes

import thumbnails


def _pointer_root_xy():
    """Return the X pointer's root coordinates via XQueryPointer, or None."""
    if not thumbnails._init_xlib() or thumbnails._X11 is None:
        return None
    dpy = thumbnails._xopen()
    if not dpy:
        return None
    try:
        root = thumbnails._X11.XDefaultRootWindow(dpy)
        root_ret = ctypes.c_ulong()
        child_ret = ctypes.c_ulong()
        root_x = ctypes.c_int()
        root_y = ctypes.c_int()
        win_x = ctypes.c_int()
        win_y = ctypes.c_int()
        mask = ctypes.c_uint()
        ok = thumbnails._X11.XQueryPointer(
            dpy,
            root,
            ctypes.byref(root_ret),
            ctypes.byref(child_ret),
            ctypes.byref(root_x),
            ctypes.byref(root_y),
            ctypes.byref(win_x),
            ctypes.byref(win_y),
            ctypes.byref(mask),
        )
        if not ok:
            return None
        return int(root_x.value), int(root_y.value)
    except Exception:
        return None
    finally:
        thumbnails._xclose(dpy)


def _screen_at_xy(qtile, x, y):
    """Return the screen containing root coordinates (x, y), or None."""
    finder = getattr(qtile, "find_screen", None)
    if callable(finder):
        try:
            screen = finder(x, y)
            if screen is not None:
                return screen
        except Exception:
            pass
    try:
        screens = list(getattr(qtile, "screens", None) or [])
    except Exception:
        screens = []
    for screen in screens:
        try:
            sx = int(screen.x)
            sy = int(screen.y)
            sw = int(screen.width)
            sh = int(screen.height)
        except Exception:
            continue
        if sw > 0 and sh > 0 and sx <= x < sx + sw and sy <= y < sy + sh:
            return screen
    return None


def _pointer_screen(qtile):
    """Return the cursor's monitor screen, falling back to current_screen."""
    try:
        screens = list(getattr(qtile, "screens", None) or [])
    except Exception:
        screens = []
    if screens:
        xy = _pointer_root_xy()
        if xy is not None:
            try:
                screen = _screen_at_xy(qtile, xy[0], xy[1])
                if screen is not None:
                    return screen
            except Exception:
                pass
    return getattr(qtile, "current_screen", None)


def _popup_anchor(qtile, screen, popup_w, popup_h):
    """Return the x/y for ``popup.show(relative_to=1)`` centering on ``screen``.

    qtile_extras offsets x/y by the *current* screen's origin, so the target
    screen's origin is applied as a delta. This keeps the popup on the cursor
    monitor even when the focused window lives on another monitor.
    """
    if screen is None:
        return None
    try:
        sx = int(screen.x)
        sy = int(screen.y)
        sw = int(screen.width)
        sh = int(screen.height)
    except Exception:
        return None
    current = getattr(qtile, "current_screen", None)
    try:
        cx = int(getattr(current, "x", 0) or 0)
        cy = int(getattr(current, "y", 0) or 0)
    except Exception:
        cx = cy = 0
    return (
        sx - cx + max(0, (sw - popup_w) // 2),
        sy - cy + max(0, (sh - popup_h) // 2),
    )


def _active_group(qtile, current=None):
    """Return the cursor screen's current group, with active-screen fallbacks."""
    try:
        screen = _pointer_screen(qtile)
        if screen is None:
            screen = getattr(qtile, "current_screen", None)
        group = getattr(screen, "group", None) if screen is not None else None
        if group is not None:
            return group
    except Exception:
        pass
    try:
        group = getattr(qtile, "current_group", None)
        if group is not None:
            return group
    except Exception:
        pass
    if current is None:
        try:
            current = getattr(qtile, "current_window", None)
        except Exception:
            current = None
    try:
        return getattr(current, "group", None) if current is not None else None
    except Exception:
        return None


def _pair_group_members(qtile, active_group):
    """Return the active group plus its persistent workspace pair partner."""
    if active_group is None:
        return []
    members = [active_group]
    name = getattr(active_group, "name", "") or ""
    if not name:
        return members
    try:
        known = getattr(qtile, "groups_map", None)
        if not isinstance(known, dict):
            known = {
                getattr(g, "name", ""): g
                for g in (getattr(qtile, "groups", None) or [])
            }
    except Exception:
        known = {}
    partners = []
    if name.endswith("b") and len(name) > 1:
        partners.append(name[:-1])
    partners.append(name + "b")
    for partner_name in partners:
        partner = known.get(partner_name)
        if partner is not None and partner not in members:
            members.append(partner)
    return members


def _all_monitor_groups(qtile, active_group=None):
    """Return the distinct current groups shown on every monitor screen."""
    groups = []
    try:
        for screen in getattr(qtile, "screens", None) or []:
            group = getattr(screen, "group", None)
            if group is not None and group not in groups:
                groups.append(group)
    except Exception:
        pass
    if active_group is not None and active_group not in groups:
        groups.append(active_group)
    return groups


# ---------------------------------------------------------------------------
# Offline self-check (no X required)


def _self_test():
    class G:
        def __init__(self, name):
            self.name = name
            self.screen = None
            self.windows = []

    class S:
        def __init__(self, x, width, group):
            self.x, self.y = x, 0
            self.width, self.height = width, 1080
            self.group = group

    class Q:
        def __init__(self, groups, screens):
            self.groups = groups
            self.screens = screens
            self.groups_map = {g.name: g for g in groups}
            self.current_screen = screens[0]
            self.current_group = screens[0].group

    g1, g1b, g2 = G("1"), G("1b"), G("2")
    s1, s2 = S(0, 1920, g1), S(1920, 1440, g2)
    g1.screen, g2.screen = s1, s2
    q = Q([g1, g1b, g2], [s1, s2])

    assert _screen_at_xy(q, 10, 10) is s1
    assert _screen_at_xy(q, 2500, 10) is s2
    assert _screen_at_xy(q, 5000, 10) is None
    assert _pair_group_members(q, g1) == [g1, g1b]
    assert _pair_group_members(q, g2) == [g2]
    assert _all_monitor_groups(q, g1) == [g1, g2]

    orig = _pointer_root_xy
    try:
        globals()["_pointer_root_xy"] = lambda: (2500, 500)
        assert _pointer_screen(q) is s2
        assert _active_group(q).name == "2"
        anchor = _popup_anchor(q, s2, 400, 200)
        assert anchor == (1920 + (1440 - 400) // 2, (1080 - 200) // 2), anchor
        globals()["_pointer_root_xy"] = lambda: None
        assert _pointer_screen(q) is s1
        q.current_screen = s2
        assert _pointer_screen(q) is s2
        assert _popup_anchor(q, None, 400, 200) is None
    finally:
        globals()["_pointer_root_xy"] = orig
    print("workspaces self-test: ok")


if __name__ == "__main__":
    _self_test()

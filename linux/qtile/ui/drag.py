"""Mouse drag, floating move/resize and edge-snap helpers extracted from config.py.

config.py owns the mouse bindings, the BSP split helper and the desktop
predicate; it hands those to this module through :func:`configure`; this module
never imports config back.
"""

from libqtile import layout
from libqtile.log_utils import logger


# --------------------------------------------------------------- interface
# Defaults keep the helpers importable and inspectable standalone; config.py
# binds the real implementations once, before any of them runs.

def _is_desktop(win):
    return False


def _bsp_adjust_split(current, delta, horizontal):
    return False


_CALLBACKS = (
    "_is_desktop",
    "_bsp_adjust_split",
)


def configure(**callbacks):
    """Bind config.py's helpers; unknown names raise."""
    unknown = sorted(set(callbacks) - set(_CALLBACKS))
    if unknown:
        raise TypeError("unknown drag callback(s): " + ", ".join(unknown))
    globals().update(callbacks)


# ------------------------------------------------------- drag, resize, snap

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

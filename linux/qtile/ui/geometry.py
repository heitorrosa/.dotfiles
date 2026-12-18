"""Popup and menu placement shared by the Qtile bar and the dock."""


def _get(obj, name, default=None):
    """getattr that never raises (Qtile proxies can raise on odd attributes)."""
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def menu_position(bar, qtile, anchor_x, width, height, gap=6):
    """Return PopupGridLayout.show(relative_to=1) coords for a menu on a bar.

    The menu opens above the bar (below it when it would overflow the top of
    the screen), is clamped to the bar's screen and is returned relative to
    the current screen because ``relative_to=1`` offsets by ``current_screen``
    even when the popup belongs to another monitor.
    """
    bar_x = float(_get(bar, "x", 0) or 0)
    bar_y = float(_get(bar, "y", 0) or 0)
    bar_h = float(_get(bar, "height", 0) or 0)
    current_screen = _get(qtile, "current_screen", None)
    screen = _get(bar, "screen", None) or current_screen
    sx = float(_get(screen, "x", 0) or 0)
    sy = float(_get(screen, "y", 0) or 0)
    sw = float(_get(screen, "width", 0) or 0)
    sh = float(_get(screen, "height", 0) or 0)
    abs_x = float(anchor_x) - float(width) / 2.0
    abs_y = bar_y - float(height) - float(gap)
    if sh > 0 and abs_y < sy:
        abs_y = bar_y + bar_h + float(gap)
    if sw > 0:
        abs_x = min(max(abs_x, sx), sx + sw - float(width))
    if sh > 0:
        abs_y = min(max(abs_y, sy), sy + sh - float(height))
    origin = current_screen if current_screen is not None else screen
    origin_x = float(_get(origin, "x", 0) or 0)
    origin_y = float(_get(origin, "y", 0) or 0)
    return int(round(abs_x - origin_x)), int(round(abs_y - origin_y))

"""Screen Ruler: click-to-measure overlay for Qtile X11 (T131b).

``Win+Ctrl+Shift+M`` opens one transparent ARGB Popup spanning the union of
all screens.  The first click sets the origin, pointer motion redraws a live
box with its dimensions at 30 fps (only the damaged rectangles are repainted
to the X server) and the second click or Escape closes the overlay.

The overlay never grabs the pointer: Qtile internal windows already select
PointerMotion and ButtonPress (backend/x11/window.py ``Internal``), so an
extra ``GrabPointer`` could only get stuck.  Escape is a temporary key grab,
released on close.

Offline check: ``python3 screen_ruler.py --self-test``.
"""

import sys
import time

from libqtile import popup
from libqtile.config import Key
from libqtile.lazy import lazy
from libqtile.log_utils import logger

FPS = 30
FRAME = 1.0 / FPS

BOX_COLOR = "#d2b48c"
FILL_COLOR = "#d2b48c22"
LABEL_BG = "#1a1714dd"
LABEL_FG = "#f2eee8"
FONT = "JetBrainsMono Nerd Font"
PALETTE = {
    "BG": "#1a1714", "ACCENT": BOX_COLOR, "FG": LABEL_FG,
}


def configure(palette=None, loaded=None):
    global BOX_COLOR, FILL_COLOR, LABEL_BG, LABEL_FG
    if not palette:
        return
    accent = palette.get("ACCENT", BOX_COLOR)
    bg = palette.get("BG", LABEL_BG[:7])
    BOX_COLOR = accent
    FILL_COLOR = accent + "22" if len(accent) == 7 else accent
    LABEL_BG = bg + "dd" if len(bg) == 7 else bg
    LABEL_FG = palette.get("FG", LABEL_FG)
    PALETTE.update(palette)
    PALETTE.update(BOX_COLOR=BOX_COLOR, LABEL_BG=LABEL_BG, LABEL_FG=LABEL_FG)


FONT_SIZE = 12
LABEL_PAD = 4
LABEL_GAP = 8
BOX_PAD = 2

_STATE = {
    "popup": None,
    "origin": None,
    "pos": (0, 0),
    "escape": None,
    "handle": None,
    "last": 0.0,
    "drawn": None,
    "finishing": False,
}


def _measure(origin, pos):
    """Normalised box ``(x, y, width, height)`` between two points."""
    x0, y0 = origin
    x1, y1 = pos
    return (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))


def _dims_label(width, height):
    """Dimension label shown next to the box."""
    return f"{width} x {height} px"


def _rects_overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def _rect_union(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x0, y0 = min(ax, bx), min(ay, by)
    x1, y1 = max(ax + aw, bx + bw), max(ay + ah, by + bh)
    return (x0, y0, x1 - x0, y1 - y0)


def _damage_rects(prev, cur):
    """Minimal repaint list for the previous and current frame regions.

    ``prev``/``cur`` are ``(x, y, width, height)`` tuples or None when
    nothing was drawn.  Overlapping regions merge into their union; disjoint
    ones stay separate so a jump across the screen repaints two small areas
    instead of everything between them.
    """
    if prev is None and cur is None:
        return []
    if prev is None:
        return [cur]
    if cur is None:
        return [prev]
    if prev == cur:
        return []
    if _rects_overlap(prev, cur):
        return [_rect_union(prev, cur)]
    return [prev, cur]


def _bbox(rects):
    """Bounding rectangle of ``rects``, or None when empty."""
    result = None
    for rect in rects:
        result = rect if result is None else _rect_union(result, rect)
    return result


def _clip(rect, width, height):
    """Intersect ``rect`` with the ``width`` x ``height`` window, or None."""
    x, y, w, h = rect
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(width, x + w), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def _screen_union(qtile):
    """``(x, y, width, height)`` covering every screen."""
    screens = list(getattr(qtile, "screens", ()) or ())
    if not screens:
        return (0, 0, 1, 1)
    x0 = min(screen.x for screen in screens)
    y0 = min(screen.y for screen in screens)
    x1 = max(screen.x + screen.width for screen in screens)
    y1 = max(screen.y + screen.height for screen in screens)
    return (x0, y0, x1 - x0, y1 - y0)


def _label_rect(overlay, box, width, height):
    """Place the dimension label beside the box, clamped into the overlay."""
    x, y, box_width, box_height = box
    lx = x + box_width + LABEL_GAP
    ly = y + box_height + LABEL_GAP
    if lx + width + 2 * LABEL_PAD > overlay.width:
        lx = x - width - 2 * LABEL_PAD - LABEL_GAP
    if ly + height + 2 * LABEL_PAD > overlay.height:
        ly = y - height - 2 * LABEL_PAD - LABEL_GAP
    lx = max(0, min(lx, overlay.width - width - 2 * LABEL_PAD))
    ly = max(0, min(ly, overlay.height - height - 2 * LABEL_PAD))
    return (lx, ly, width + 2 * LABEL_PAD, height + 2 * LABEL_PAD)


def _paint(drawer, box, layout=None, label=None):
    """Draw the current box, its translucent fill and the dimension label."""
    x, y, width, height = box
    drawer.set_source_rgb(FILL_COLOR)
    drawer.ctx.rectangle(x, y, width, height)
    drawer.ctx.fill()
    drawer.set_source_rgb(BOX_COLOR)
    drawer.ctx.set_line_width(1)
    drawer.ctx.rectangle(x + 0.5, y + 0.5, width, height)
    drawer.ctx.stroke()
    if layout is not None and label is not None:
        lx, ly, lw, lh = label
        drawer.set_source_rgb(LABEL_BG)
        drawer.ctx.rectangle(lx, ly, lw, lh)
        drawer.ctx.fill()
        layout.draw(lx + LABEL_PAD, ly + LABEL_PAD)


def _draw(qtile, force=False):
    """Paint one throttled frame, repainting only the damaged rectangles."""
    state = _STATE
    overlay = state["popup"]
    if overlay is None:
        return
    now = time.monotonic()
    if not force and now - state["last"] < FRAME:
        _schedule(qtile)
        return
    state["last"] = now

    box = None
    layout = None
    label = None
    if state["origin"] is not None:
        box = _measure(state["origin"], state["pos"])
        layout = overlay.drawer.textlayout(
            _dims_label(box[2], box[3]), LABEL_FG, FONT, FONT_SIZE, None,
        )
        label = _label_rect(overlay, box, layout.width, layout.height)

    current = []
    if box is not None:
        current = [
            (box[0] - BOX_PAD, box[1] - BOX_PAD,
             box[2] + 2 * BOX_PAD, box[3] + 2 * BOX_PAD),
            label,
        ]
    cur = _bbox(current)
    damage = _damage_rects(state["drawn"], cur)
    for rect in damage:
        clipped = _clip(rect, overlay.width, overlay.height)
        if clipped is None:
            continue
        overlay.drawer.clear_rect(*clipped)
        if box is not None:
            _paint(overlay.drawer, box, layout, label)
        # Copy the same region out of the drawer's pixmap that we painted in:
        # draw() blits src_x/src_y to offsetx/offsety, so both must match.
        overlay.drawer.draw(*clipped, clipped[0], clipped[1])
    state["drawn"] = cur
    if layout is not None:
        layout.finalize()


def _schedule(qtile):
    """Coalesce motion events into at most one repaint per frame."""
    state = _STATE
    if state["handle"] is not None or state["popup"] is None:
        return
    wait = FRAME - (time.monotonic() - state["last"])
    if wait <= 0:
        _draw(qtile)
        return
    try:
        state["handle"] = qtile.call_later(wait, _tick, qtile)
    except Exception:
        logger.debug("screen ruler frame timer failed", exc_info=True)


def _tick(qtile):
    _STATE["handle"] = None
    _draw(qtile)


def _on_expose(qtile):
    # The X server clears the window content on map/re-expose: repaint it all.
    state = _STATE
    state["drawn"] = None
    overlay = state["popup"]
    if overlay is not None:
        overlay.drawer.clear_rect(0, 0, overlay.width, overlay.height)
        overlay.drawer.draw(0, 0, overlay.width, overlay.height)
    _draw(qtile, force=True)


def _on_motion(qtile, x, y):
    _STATE["pos"] = (x, y)
    if _STATE["origin"] is not None:
        _schedule(qtile)


def _on_button(qtile, x, y, button):
    state = _STATE
    if button != 1 or state["popup"] is None or state["finishing"]:
        return
    state["pos"] = (x, y)
    if state["origin"] is None:
        state["origin"] = (x, y)
        state["drawn"] = None
        _draw(qtile, force=True)
        return
    # Destroying the window from inside its own event handler is unsafe:
    # let the event loop return first.
    state["finishing"] = True
    try:
        qtile.call_later(0, _close, qtile)
    except Exception:
        _close(qtile)


def _close(qtile):
    """Hide and destroy the overlay, release the Escape grab and timer."""
    state = _STATE
    handle = state["handle"]
    state["handle"] = None
    if handle is not None:
        try:
            handle.cancel()
        except Exception:
            pass
    overlay = state["popup"]
    state["popup"] = None
    state["origin"] = None
    state["drawn"] = None
    state["finishing"] = False
    escape = state["escape"]
    state["escape"] = None
    if escape is not None and qtile is not None:
        keys_map = getattr(qtile, "keys_map", None)
        if keys_map is None or any(key is escape for key in keys_map.values()):
            try:
                qtile.ungrab_key(escape)
            except Exception:
                logger.debug("screen ruler Escape ungrab failed", exc_info=True)
    if overlay is not None:
        try:
            overlay.hide()
            overlay.kill()
        except Exception:
            logger.debug("screen ruler close failed", exc_info=True)


def _escape(qtile):
    _close(qtile)


_ESCAPE_KEY = Key([], "Escape", lazy.function(_escape))


def start(qtile):
    """Open the ruler over the screen union (idempotent while open)."""
    state = _STATE
    if state["popup"] is not None:
        return
    x, y, width, height = _screen_union(qtile)
    try:
        overlay = popup.Popup(
            qtile, x=x, y=y, width=width, height=height,
            background="#00000000", foreground=LABEL_FG, font=FONT,
            fontsize=FONT_SIZE,
        )
    except Exception:
        logger.debug("screen ruler popup creation failed", exc_info=True)
        return
    state.update(
        popup=overlay, origin=None, pos=(0, 0), escape=None, handle=None,
        last=0.0, drawn=None, finishing=False,
    )
    overlay.win.process_button_click = (
        lambda bx, by, button: _on_button(qtile, bx, by, button))
    overlay.win.process_pointer_motion = (
        lambda mx, my: _on_motion(qtile, mx, my))
    overlay.win.process_window_expose = lambda: _on_expose(qtile)
    try:
        overlay.place()
        overlay.unhide()
        overlay.win.window.set_cursor("crosshair")
    except Exception:
        logger.debug("screen ruler popup show failed", exc_info=True)
        _close(qtile)
        return
    try:
        qtile.grab_key(_ESCAPE_KEY)
        state["escape"] = _ESCAPE_KEY
    except Exception:
        logger.debug("screen ruler Escape grab failed", exc_info=True)
    _on_expose(qtile)


def cancel(qtile):
    """Close the ruler (Escape)."""
    _close(qtile)


def _hex_rgba(colour):
    value = colour.lstrip("#")
    alpha = int(value[6:8], 16) / 255.0 if len(value) == 8 else 1.0
    return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)) + (alpha,)


def _self_test():
    """Offline assertions for geometry, damage tracking and painting."""
    assert FRAME == 1.0 / 30
    assert _measure((10, 20), (30, 60)) == (10, 20, 20, 40)
    assert _measure((30, 60), (10, 20)) == (10, 20, 20, 40)
    assert _measure((5, 5), (5, 5)) == (5, 5, 0, 0)
    assert _dims_label(200, 100) == "200 x 100 px"
    assert _dims_label(0, 0) == "0 x 0 px"

    assert _damage_rects(None, None) == []
    assert _damage_rects(None, (0, 0, 10, 10)) == [(0, 0, 10, 10)]
    assert _damage_rects((0, 0, 10, 10), None) == [(0, 0, 10, 10)]
    assert _damage_rects((0, 0, 10, 10), (0, 0, 10, 10)) == []
    assert _damage_rects((0, 0, 10, 10), (20, 20, 5, 5)) == [
        (0, 0, 10, 10), (20, 20, 5, 5)]
    assert _damage_rects((0, 0, 10, 10), (5, 5, 10, 10)) == [(0, 0, 15, 15)]

    assert _bbox([]) is None
    assert _bbox([(0, 0, 2, 2), (4, 4, 2, 2)]) == (0, 0, 6, 6)
    assert _clip((5, 5, 10, 10), 8, 8) == (5, 5, 3, 3)
    assert _clip((-5, -5, 3, 3), 8, 8) is None
    assert _clip((8, 0, 4, 4), 8, 8) is None

    class Screen:
        def __init__(self, x, y, width, height):
            self.x, self.y = x, y
            self.width, self.height = width, height

    class Qtile:
        screens = [Screen(-1920, 0, 1920, 1080), Screen(0, 0, 3840, 1080)]

    assert _screen_union(Qtile()) == (-1920, 0, 5760, 1080)
    assert _screen_union(object()) == (0, 0, 1, 1)

    class Overlay:
        width = 200
        height = 150

    assert _label_rect(Overlay(), (10, 10, 20, 10), 50, 12) == (38, 28, 58, 20)
    assert _label_rect(Overlay(), (180, 140, 10, 5), 50, 12) == (114, 112, 58, 20)
    assert _label_rect(Overlay(), (0, 0, 0, 0), 500, 500) == (0, 0, 508, 508)

    import cairocffi

    surface = cairocffi.ImageSurface(cairocffi.FORMAT_ARGB32, 120, 80)
    ctx = cairocffi.Context(surface)

    class Drawer:
        def __init__(self, context):
            self.ctx = context

        def set_source_rgb(self, colour):
            self.ctx.set_source_rgba(*_hex_rgba(colour))

    def pixel(x, y):
        surface.flush()
        data = bytes(surface.get_data())
        offset = y * surface.get_stride() + x * 4
        return tuple(data[offset:offset + 4])

    _paint(Drawer(ctx), (10, 10, 40, 20))
    border = pixel(10, 10)
    border_rgb = _hex_rgba(BOX_COLOR)
    assert border == (
        int(round(border_rgb[2] * 255)),
        int(round(border_rgb[1] * 255)),
        int(round(border_rgb[0] * 255)),
        255,
    )  # current border, opaque (BGRA)
    fill = pixel(30, 20)
    assert fill[3] == 0x22  # translucent fill
    assert pixel(5, 5)[3] == 0  # untouched area stays transparent
    assert _hex_rgba("#d2b48c") == (0xD2 / 255, 0xB4 / 255, 0x8C / 255, 1.0)
    assert _hex_rgba(LABEL_BG)[3] == 0xDD / 255
    return True


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["--self-test"]:
        _self_test()
        print("screen_ruler self-test: OK")
        return 0
    print("usage: screen_ruler.py --self-test", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

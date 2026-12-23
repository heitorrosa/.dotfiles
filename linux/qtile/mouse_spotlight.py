"""Pointer-spotlight overlay for Qtile X11 (T128, Find My Mouse parity).

Double-press the trigger chord to dim the desktop around the pointer.  The
spotlight is a single override-redirect ARGB window owned by the Qtile
process: no daemon, no extra process and no new package.  It is click-through
(an empty X shape input region), never takes focus, follows the pointer and
dismisses after ``SPOTLIGHT_TIMEOUT`` seconds or on any key/click.

Why not a bare ``Control_L`` grab: Qtile replays an unswallowed grabbed
key with XTEST (release, press, release), which leaves the physically held
Ctrl logically released and would break Ctrl+C/V/A; swallowing bare Ctrl
would hide the modifier from applications.  The trigger is therefore the
dedicated chord Alt+Ctrl+Space.

Offline check: ``python3 mouse_spotlight.py --self-test``.
"""

import math
import time

try:
    import cairocffi
except Exception:  # cairo is optional for the offline self-test
    cairocffi = None

try:
    import xcffib
    import xcffib.shape
    from xcffib import xproto
except Exception:  # X bindings are only needed for the live overlay
    xcffib = None
    xproto = None

try:
    from libqtile.log_utils import logger
except Exception:  # standalone self-test outside Qtile
    import logging

    logger = logging.getLogger(__name__)

SPOTLIGHT_TIMEOUT = 2.0
SPOTLIGHT_POLL = 0.05
SPOTLIGHT_RADIUS = 110.0
SPOTLIGHT_FEATHER = 70.0
SPOTLIGHT_DIM = 0.62
SPOTLIGHT_DOUBLE_TAP = 0.35
SPOTLIGHT_BG = "#1a1714"
SPOTLIGHT_RING = "#d2b48c"
WINDOW_NAME = "qtile-mouse-spotlight"
PALETTE = {"BG": SPOTLIGHT_BG, "ACCENT": SPOTLIGHT_RING}


def configure(palette=None, loaded=None):
    global SPOTLIGHT_BG, SPOTLIGHT_RING
    if not palette:
        return
    SPOTLIGHT_BG = palette.get("BG", SPOTLIGHT_BG)
    SPOTLIGHT_RING = palette.get("ACCENT", SPOTLIGHT_RING)
    PALETTE.update(palette)
    PALETTE.update(BG=SPOTLIGHT_BG, ACCENT=SPOTLIGHT_RING)

# Button1..Button5 bits of a QueryPointer mask.
BUTTON_MASK = 0x1F00

_STATE = {
    "first_tap": 0.0,
    "handle": None,
    "wid": None,
    "ctx": None,
    "size": (0, 0),
    "center": (0, 0),
    "started": 0.0,
    "ignore_keys": frozenset(),
    "ignore_buttons": 0,
    "conn": None,
}


def _rgb(color):
    """'#rrggbb' -> three floats in 0..1."""
    value = color.lstrip("#")
    return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def bitmap_has(bitmap, code):
    """True when keycode ``code`` is set in a 32-byte QueryKeymap bitmap."""
    index = code // 8
    return 0 <= index < len(bitmap) and bool(bitmap[index] & (1 << (code % 8)))


def keymap_codes(bitmap):
    """Set of keycodes held down in a QueryKeymap bitmap."""
    return {code for code in range(len(bitmap) * 8) if bitmap_has(bitmap, code)}


def new_codes(bitmap, ignore):
    """Keycodes pressed now that were not held when the overlay opened."""
    return keymap_codes(bitmap) - set(ignore)


def button_bits(mask):
    """Button1..Button5 bits of a QueryPointer mask (modifiers dropped)."""
    return mask & BUTTON_MASK


def new_buttons(mask, ignore):
    """Buttons pressed now that were not held when the overlay opened."""
    return button_bits(mask) & ~ignore


def keep_ignore(mask, ignore):
    """Ignored buttons that are still held (released ones count again)."""
    return button_bits(mask) & ignore


def double_tap(first_at, now):
    """True when ``now`` is a second tap within SPOTLIGHT_DOUBLE_TAP."""
    return 0.0 < now - first_at <= SPOTLIGHT_DOUBLE_TAP


def clamp_center(x, y, width, height):
    """Pointer position clamped into the overlay so the hole stays visible."""
    return (
        min(max(int(x), 0), max(width - 1, 0)),
        min(max(int(y), 0), max(height - 1, 0)),
    )


def dismiss_reason(elapsed, keys, ignore_keys, buttons, ignore_buttons):
    """Why the overlay must close now, or None to keep it open."""
    if elapsed >= SPOTLIGHT_TIMEOUT:
        return "timeout"
    if new_codes(keys, ignore_keys):
        return "key"
    if new_buttons(buttons, ignore_buttons):
        return "click"
    return None


def draw_overlay(ctx, width, height, cx, cy, radius=SPOTLIGHT_RADIUS,
                 feather=SPOTLIGHT_FEATHER, dim=SPOTLIGHT_DIM):
    """Paint the dim layer with a soft hole at (cx, cy) on a cairo context."""
    ctx.set_operator(cairocffi.OPERATOR_SOURCE)
    ctx.set_source_rgba(0.0, 0.0, 0.0, 0.0)
    ctx.paint()  # clear the previous frame (the hole moves with the pointer)

    red, green, blue = _rgb(SPOTLIGHT_BG)
    ctx.set_operator(cairocffi.OPERATOR_OVER)
    ctx.set_source_rgba(red, green, blue, dim)
    ctx.paint()

    ctx.set_operator(cairocffi.OPERATOR_DEST_OUT)
    inner = max(0.0, radius - feather)
    gradient = cairocffi.RadialGradient(cx, cy, inner, cx, cy, radius)
    gradient.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 1.0)
    gradient.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.0)
    ctx.set_source(gradient)
    ctx.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
    ctx.fill()

    red, green, blue = _rgb(SPOTLIGHT_RING)
    ctx.set_operator(cairocffi.OPERATOR_OVER)
    ctx.set_source_rgba(red, green, blue, 0.55)
    ctx.set_line_width(1.5)
    ctx.arc(cx, cy, max(radius - 1.0, 0.5), 0.0, 2.0 * math.pi)
    ctx.stroke()


def _set_property(conn, xcbq_conn, wid, name, type_name, fmt, data):
    conn.core.ChangeProperty(
        xproto.PropMode.Replace,
        wid,
        xcbq_conn.atoms[name],
        xcbq_conn.atoms[type_name],
        fmt,
        len(data),
        data,
    )


def _paint():
    state = _STATE
    ctx = state["ctx"]
    if ctx is None:
        return
    width, height = state["size"]
    cx, cy = clamp_center(state["center"][0], state["center"][1], width, height)
    draw_overlay(ctx, width, height, cx, cy)
    ctx.get_target().flush()


def _tick(qtile):
    state = _STATE
    if state["wid"] is None:
        return
    if getattr(qtile.core, "conn", None) is not state["conn"]:
        dismiss()  # a reload replaced the X connection; drop the orphan
        return
    conn = state["conn"].conn
    root = state["conn"].default_screen.root.wid
    try:
        bitmap = bytes(conn.core.QueryKeymap().reply().keys)
        pointer = conn.core.QueryPointer(root).reply()
    except Exception:
        logger.debug("Mouse spotlight poll failed", exc_info=True)
        dismiss()
        return
    reason = dismiss_reason(
        time.monotonic() - state["started"],
        bitmap,
        state["ignore_keys"],
        pointer.mask,
        state["ignore_buttons"],
    )
    if reason is not None:
        dismiss()
        return
    # Released modifiers/buttons count again if pressed a second time.
    state["ignore_keys"] = frozenset(keymap_codes(bitmap)) & state["ignore_keys"]
    state["ignore_buttons"] = keep_ignore(pointer.mask, state["ignore_buttons"])
    center = (pointer.root_x, pointer.root_y)
    if center != state["center"]:
        state["center"] = center
        _paint()
    try:
        state["handle"] = qtile.call_later(SPOTLIGHT_POLL, _tick, qtile)
    except Exception:
        logger.debug("Mouse spotlight timer failed", exc_info=True)
        dismiss()


def dismiss():
    """Destroy the overlay, cancel the poll and forget the state."""
    state = _STATE
    handle = state["handle"]
    state["handle"] = None
    if handle is not None:
        try:
            handle.cancel()
        except Exception:
            pass
    ctx = state["ctx"]
    state["ctx"] = None
    if ctx is not None:
        try:
            ctx.get_target().finish()
        except Exception:
            pass
    wid = state["wid"]
    state["wid"] = None
    conn = state["conn"]
    state["conn"] = None
    if wid is not None and conn is not None:
        try:
            conn.conn.core.DestroyWindow(wid)
            conn.conn.flush()
        except Exception:
            logger.debug("Mouse spotlight destroy failed", exc_info=True)
    state["size"] = (0, 0)
    state["center"] = (0, 0)
    state["started"] = 0.0
    state["ignore_keys"] = frozenset()
    state["ignore_buttons"] = 0
    state["first_tap"] = 0.0


def show(qtile):
    """Open the spotlight over the whole X root at the pointer position."""
    state = _STATE
    if state["wid"] is not None or xcffib is None or cairocffi is None:
        return
    try:
        core = qtile.core
        xcbq_conn = core.conn
        conn = xcbq_conn.conn
        screen = xcbq_conn.default_screen
        width = screen.x_screen.width_in_pixels
        height = screen.x_screen.height_in_pixels
        depth, visual = screen._get_depth_and_visual(32)
        if depth != 32 or visual is None:
            logger.warning("Mouse spotlight needs a 32-bit ARGB visual")
            return
        shape = conn(xcffib.shape.key)
        pointer = conn.core.QueryPointer(screen.root.wid).reply()
        bitmap = bytes(conn.core.QueryKeymap().reply().keys)

        wid = conn.generate_id()
        # Value list order follows the mask bit order, not the OR order.
        mask = (
            xproto.CW.BackPixmap
            | xproto.CW.BorderPixel
            | xproto.CW.OverrideRedirect
            | xproto.CW.EventMask
            | xproto.CW.Colormap
        )
        values = [
            xproto.BackPixmap._None,
            0,
            1,  # override_redirect: unmanaged, no focus, no map request
            xproto.EventMask.NoEvent,
            xcbq_conn.colormap(depth),
        ]
        conn.core.CreateWindow(
            depth,
            wid,
            screen.root.wid,
            0,
            0,
            width,
            height,
            0,
            xproto.WindowClass.InputOutput,
            visual.visual_id,
            mask,
            values,
        )
        _set_property(
            conn, xcbq_conn, wid, "_NET_WM_NAME", "UTF8_STRING", 8,
            WINDOW_NAME.encode(),
        )
        _set_property(
            conn, xcbq_conn, wid, "_NET_WM_WINDOW_TYPE", "ATOM", 32,
            [xcbq_conn.atoms["_NET_WM_WINDOW_TYPE_NOTIFICATION"]],
        )
        # Empty input region: every click goes to the window below.
        shape.Rectangles(
            xcffib.shape.SO.Set, xcffib.shape.SK.Input, 0, wid, 0, 0, 0, [],
        )
        conn.core.MapWindow(wid)
        conn.core.ConfigureWindow(
            wid, xproto.ConfigWindow.StackMode, [xproto.StackMode.Above],
        )
        conn.flush()

        surface = cairocffi.XCBSurface(conn, wid, visual, width, height)
        state.update(
            wid=wid,
            conn=xcbq_conn,
            ctx=cairocffi.Context(surface),
            size=(width, height),
            center=(pointer.root_x, pointer.root_y),
            started=time.monotonic(),
            ignore_keys=frozenset(keymap_codes(bitmap)),
            ignore_buttons=button_bits(pointer.mask),
        )
        _paint()
        state["handle"] = qtile.call_later(SPOTLIGHT_POLL, _tick, qtile)
    except Exception:
        logger.exception("Mouse spotlight failed to open")
        dismiss()


def toggle(qtile):
    """Double-press handler: second press within the window opens/closes."""
    state = _STATE
    if state["wid"] is not None:
        dismiss()
        return
    now = time.monotonic()
    if double_tap(state["first_tap"], now):
        state["first_tap"] = 0.0
        show(qtile)
    else:
        state["first_tap"] = now


def self_test():
    """Offline assertions for geometry, dismissal and rendering."""
    assert SPOTLIGHT_TIMEOUT == 2.0
    assert SPOTLIGHT_POLL == 0.05
    assert 0.0 < SPOTLIGHT_DIM < 1.0
    assert SPOTLIGHT_RADIUS > SPOTLIGHT_FEATHER > 0

    assert double_tap(10.0, 10.1) is True
    assert double_tap(10.0, 10.0 + SPOTLIGHT_DOUBLE_TAP) is True
    assert double_tap(10.0, 10.0 + SPOTLIGHT_DOUBLE_TAP + 0.01) is False
    assert double_tap(0.0, 5.0) is False
    assert double_tap(10.0, 9.9) is False

    bitmap = bytearray(32)
    bitmap[133 // 8] |= 1 << (133 % 8)
    bitmap = bytes(bitmap)
    assert bitmap_has(bitmap, 133) is True
    assert bitmap_has(bitmap, 134) is False
    assert bitmap_has(bitmap, 999) is False
    assert keymap_codes(bitmap) == {133}
    assert new_codes(bitmap, frozenset()) == {133}
    assert new_codes(bitmap, frozenset({133})) == set()

    assert button_bits(0x100) == 0x100
    assert button_bits(0x400) == 0x400
    assert button_bits(0x1) == 0
    assert new_buttons(0x300, 0x100) == 0x200
    assert keep_ignore(0x300, 0x100) == 0x100
    assert keep_ignore(0x100, 0x300) == 0x100

    assert dismiss_reason(0.1, b"", set(), 0, 0) is None
    assert dismiss_reason(SPOTLIGHT_TIMEOUT, b"", set(), 0, 0) == "timeout"
    assert dismiss_reason(0.1, bitmap, frozenset(), 0, 0) == "key"
    assert dismiss_reason(0.1, bitmap, frozenset({133}), 0, 0) is None
    assert dismiss_reason(0.1, b"", set(), 0x100, 0) == "click"
    assert dismiss_reason(0.1, b"", set(), 0x100, 0x100) is None
    assert dismiss_reason(0.1, b"", set(), 0x100, 0x300) is None

    assert clamp_center(-5, 5000, 1920, 1080) == (0, 1079)
    assert clamp_center(500, 400, 1920, 1080) == (500, 400)
    assert clamp_center(0, 0, 0, 0) == (0, 0)

    assert _rgb("#000000") == (0.0, 0.0, 0.0)
    assert _rgb("#ffffff") == (1.0, 1.0, 1.0)

    if cairocffi is not None:
        surface = cairocffi.ImageSurface(cairocffi.FORMAT_ARGB32, 200, 120)
        ctx = cairocffi.Context(surface)

        def alpha(x, y):
            surface.flush()
            data = bytes(surface.get_data())
            return data[y * surface.get_stride() + x * 4 + 3]

        draw_overlay(ctx, 200, 120, 60, 60, radius=30, feather=20, dim=0.5)
        assert alpha(60, 60) == 0  # hole is fully clear
        assert abs(alpha(0, 0) - 127) <= 2  # dim layer elsewhere
        assert alpha(60, 31) > 127  # warm ring
        draw_overlay(ctx, 200, 120, 150, 60, radius=30, feather=20, dim=0.5)
        assert alpha(60, 60) >= 120  # previous hole was repainted
        assert alpha(150, 60) == 0  # new hole
    return True


if __name__ == "__main__":
    self_test()
    print("mouse_spotlight self-test: OK")

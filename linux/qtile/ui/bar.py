"""Bar and widget construction: the floating pill bar, its widgets and screens.

config.py owns the rice palette, workspaces, focus and the show-desktop record.
It passes those helpers and values in through :func:`configure` (and keeps
calling the same entry points), so this module never imports config back.
"""

import math

import cairocffi

try:  # XShape is only used to confine picom's blur to the pill
    import xcffib
    import xcffib.shape
    import xcffib.xproto as xcffib_xproto
except Exception:  # pragma: no cover - xcffib ships with the X11 backend
    xcffib = None
    xcffib_xproto = None

from libqtile import bar, widget
from libqtile.config import Screen
from libqtile.log_utils import logger
from libqtile.widget import base as widget_base
from libqtile.widget.tasklist import TaskList as _TaskList

try:  # qtile-extras is optional; core widgets still work
    from qtile_extras import widget as extra
except Exception:
    extra = None

try:
    from qtile_extras.popup.menu import PopupMenu, PopupMenuItem
except Exception:
    PopupMenu = None
    PopupMenuItem = None

try:
    from dock import DockWidget
except Exception:
    DockWidget = None

from . import tween as ui_tween
from .battery import BATTERY_NAME, SysBattery
from .tray import TrayStatusNotifier


# Rice palette defaults; config.py passes its own values through configure().
FONT = "JetBrainsMono Nerd Font"
BAR_BG = "#1a1714"
PILL_BG = "#1a1714ee"
TRANSPARENT = "#00000000"
FG = "#f2eee8"
FG_DIM = "#b3aba0"
FG_MUTED = "#8a8276"
ACCENT = "#d2b48c"
SEL = "#3a3028"
HOVER = "#2f2822"
HAIR = "#3b332b"
BORDER = "#4a4035"
DANGER = "#d25a4e"
CURSOR = ACCENT
ANSI_COLORS = (
    "#1c1916", "#d25a4e", "#9fbf7a", "#d8bd94",
    "#7fa6c9", "#b987b5", "#8fb8b0", "#d8d6d2",
    "#5f574f", "#e07a6e", "#b6d69b", "#e8cba6",
    "#9bbddb", "#d0a8cd", "#abd1c8", "#f2eee8",
)


# --------------------------------------------------------------- interface
# config.py owns workspaces, focus and the show-desktop record, so it binds its
# helpers here instead of this module importing config back. The defaults keep
# the widgets importable and usable standalone.

def _workspace_base_name(name):
    name = str(name)
    return name[:-1] if name.endswith("b") else name


def _focus_screen_by_obj(qtile, screen, warp=False):
    return None


def _switch_workspace(qtile, name):
    return None


def _toggle_show_desktop(qtile, screen=None):
    return None


def _show_task_context_menu(qtile, win, widget=None):
    return None


def _is_desktop(win):
    return False


def _current_qtile(obj=None):
    return None


def _pointer_screen(qtile):
    return None


def _restack_taskbars(qtile):
    return None


_CALLBACKS = (
    "_workspace_base_name",
    "_focus_screen_by_obj",
    "_switch_workspace",
    "_toggle_show_desktop",
    "_show_task_context_menu",
    "_is_desktop",
    "_current_qtile",
    "_pointer_screen",
    "_restack_taskbars",
)

_PALETTE = (
    "FONT", "BAR_BG", "PILL_BG", "TRANSPARENT", "FG", "FG_DIM", "FG_MUTED",
    "ACCENT", "SEL", "HOVER", "HAIR", "BORDER", "DANGER", "CURSOR",
    "ANSI_COLORS",
)


def configure(palette=None, **callbacks):
    """Bind config.py's helpers and palette values; unknown names raise."""
    unknown = sorted(set(callbacks) - set(_CALLBACKS))
    if unknown:
        raise TypeError("unknown bar callback(s): " + ", ".join(unknown))
    if palette:
        unknown = sorted(set(palette) - set(_PALETTE))
        if unknown:
            raise TypeError("unknown bar palette name(s): " + ", ".join(unknown))
        globals().update(palette)
        _refresh_palette_views()
    globals().update(callbacks)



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
    urgent_border=DANGER,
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
            danger=DANGER,
            background=TRANSPARENT,
            clear_color=TRANSPARENT,
            pill_background=PILL_BG,
            controls_background=PILL_BG,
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
            danger=DANGER,
            background=TRANSPARENT,
            clear_color=TRANSPARENT,
            pill_background=PILL_BG,
            controls_background=PILL_BG,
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


def _refresh_palette_views():
    """Re-sync palette-derived dicts captured at import time."""
    GROUPBOX_CORE.update(
        font=FONT,
        foreground=FG_DIM,
        active=FG,
        inactive=FG_MUTED,
        urgent_text=BAR_BG,
        block_highlight_text_color=BAR_BG,
        this_current_screen_border=ACCENT,
        this_screen_border=FG_DIM,
        other_current_screen_border=FG_MUTED,
        other_screen_border=FG_MUTED,
        urgent_border=DANGER,
        background=TRANSPARENT,
    )
    TASKLIST.update(
        font=FONT,
        background=TRANSPARENT,
        foreground=FG,
        border=SEL,
        unfocused_border=HAIR,
        urgent_border=ACCENT,
    )
    defaults = FloatingPillBar.EXTRA_DEFAULTS
    for i, (name, _value, desc) in enumerate(defaults):
        if name == "pill_background":
            defaults[i] = (name, PILL_BG, desc)
        elif name == "pill_border":
            defaults[i] = (name, HAIR, desc)
    for mapping in (widget_defaults, extension_defaults):
        mapping.update(font=FONT, background=TRANSPARENT, foreground=FG)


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


def build_screens():
    """Rebuild the bars in place against the current palette and bindings."""
    screens[:] = [Screen(bottom=_make_bar()) for _ in range(MONITOR_COUNT)]
    return screens

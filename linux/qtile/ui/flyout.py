"""Shared flyout framework: one registry, one generic PopupGridLayout builder."""

from libqtile.log_utils import logger

try:
    from qtile_extras.popup.toolkit import PopupGridLayout, PopupSlider, PopupText
except Exception:  # pragma: no cover - qtile-extras is optional
    PopupGridLayout = PopupSlider = PopupText = None

from . import tween as ui_tween
from .geometry import menu_position

_active_flyout = None


def active_flyout():
    return _active_flyout


def close_active_flyout():
    """Close the one open flyout; True when there was one."""
    global _active_flyout
    flyout = _active_flyout
    _active_flyout = None
    if flyout is not None:
        flyout.close()
    return flyout is not None


def popup_is_active(popup):
    return popup is not None and not (
        getattr(popup, "_killed", False) or getattr(popup, "finalized", False)
    )


# -- popup enter/exit tween (ANIMATION.md §4) ------------------------------
# One popup animation at a time: a new popup finishes an old exit, and a close
# during an enter reverses from the current offset/opacity (no jump).
POPUP_ENTER_MS = 160
POPUP_EXIT_MS = 90
POPUP_OFFSET = 8
POPUP_FRAME_INTERVAL = 0.016

_popup_anim = None


def _popup_base(popup):
    """The toolkit's underlying popup (PopupGridLayout and PopupMenu wrap one)."""
    base = getattr(popup, "popup", None)
    return popup if base is None else base


def _popup_now():
    return ui_tween.monotonic_ms()


def _popup_anchor_offset(grow):
    """8 px on the bar side of the final spot: where the popup slides from/to."""
    return -POPUP_OFFSET * grow


def _popup_grow(bar, y, height, qtile=None):
    """+1 when the popup grows downward from the bar, -1 when upward."""
    if bar is None:
        return -1
    screen = getattr(bar, "screen", None)
    origin = getattr(qtile, "current_screen", None) or screen
    origin_y = float(getattr(origin, "y", 0) or 0) if origin is not None else 0.0
    bar_y = float(getattr(bar, "y", 0) or 0) - origin_y
    bar_h = float(getattr(bar, "height", 0) or 0)
    above = float(y) + float(height) / 2.0 <= bar_y + bar_h / 2.0
    return -1 if above else 1


def _popup_apply(base, x, y, offset, opacity):
    """Move the popup window and set its opacity; content is never redrawn."""
    base.x = int(round(x))
    base.y = int(round(y + offset))
    place = getattr(base, "place", None)
    if callable(place):
        place()
    win = getattr(base, "win", None)
    if win is not None:
        win.opacity = max(0.0, min(1.0, opacity))


def _popup_stop(anim):
    """Take an animation over: stop its clock without ending it."""
    timer = anim.get("timer")
    if timer is not None:
        try:
            timer.cancel()
        except Exception:
            pass
        anim["timer"] = None
    tween = anim.get("tween")
    if tween is not None:
        tween.cancel()


def _popup_finish(anim):
    """Jump an animation to its end state (an exit then kills the popup)."""
    timer = anim.get("timer")
    if timer is not None:
        try:
            timer.cancel()
        except Exception:
            pass
        anim["timer"] = None
    tween = anim.get("tween")
    if tween is not None:
        tween.step(_popup_now() + 1e9)


def _popup_drive(popup, duration, easing, frame, done):
    """Run one tween on qtile's event loop; None means it snapped immediately."""
    if ui_tween.ANIMATION_SCALE <= 0:
        frame(1.0)
        done()
        return None
    base = _popup_base(popup)
    qtile = getattr(popup, "qtile", None) or getattr(base, "qtile", None)
    if not callable(getattr(qtile, "call_later", None)):
        frame(1.0)
        done()
        return None
    anim = {"popup": popup, "timer": None, "tween": None}

    def tick():
        anim["timer"] = None
        if not popup_is_active(popup):
            return
        if tween.step(_popup_now()):
            try:
                anim["timer"] = qtile.call_later(POPUP_FRAME_INTERVAL, tick)
            except Exception:
                logger.debug("popup frame timer failed", exc_info=True)

    tween = ui_tween.Tween(duration, frame, done, easing=easing)
    anim["tween"] = tween
    tween.start(_popup_now())
    try:
        anim["timer"] = qtile.call_later(POPUP_FRAME_INTERVAL, tick)
    except Exception:
        logger.debug("popup frame timer failed", exc_info=True)
        tween.step(_popup_now() + 1e9)
        return None
    return anim


def _popup_kill(popup):
    try:
        popup.kill()
    except Exception:
        logger.debug("popup kill failed", exc_info=True)


def show_qtile_popup(popup, x=None, y=None, bar=None):
    """Show a popup and slide/fade it in from the bar side (160 ms)."""
    global _popup_anim
    if popup is None:
        return False
    if _popup_anim is not None:
        _popup_finish(_popup_anim)
        _popup_anim = None
    if x is not None and y is not None:
        try:
            popup.show(x=x, y=y, relative_to=1)
        except TypeError:
            popup.show()
    else:
        popup.show()
    popup._flyout_shown = True
    base = _popup_base(popup)
    final_x = float(getattr(base, "x", 0) or 0)
    final_y = float(getattr(base, "y", 0) or 0)
    growth = _popup_grow(
        bar, final_y, float(getattr(base, "height", 0) or 0),
        getattr(popup, "qtile", None),
    )
    popup._flyout_xy = (final_x, final_y)
    popup._flyout_grow = growth
    start = _popup_anchor_offset(growth)
    _popup_apply(base, final_x, final_y, start, 0.0)

    def frame(eased):
        _popup_apply(base, final_x, final_y, start * (1.0 - eased), eased)

    anim = _popup_drive(popup, POPUP_ENTER_MS, ui_tween.ease_out_cubic, frame, lambda: None)
    if anim is not None:
        anim["kind"] = "enter"
    _popup_anim = anim
    return True


def close_qtile_popup(popup):
    """Close a live popup: exit tween first (90 ms), then kill; never raises."""
    global _popup_anim
    if popup is None:
        return
    try:
        if not popup_is_active(popup):
            return
        anim = _popup_anim
        if anim is not None and anim.get("popup") is popup and anim.get("kind") == "enter":
            _popup_stop(anim)
            _popup_anim = None
        elif anim is not None:
            _popup_finish(anim)
            _popup_anim = None
        if not popup_is_active(popup):
            return
        if not getattr(popup, "_flyout_shown", False):
            _popup_kill(popup)
            return
        base = _popup_base(popup)
        final_x, final_y = getattr(popup, "_flyout_xy", (None, None))
        if final_x is None:
            final_x = float(getattr(base, "x", 0) or 0)
            final_y = float(getattr(base, "y", 0) or 0)
        growth = int(getattr(popup, "_flyout_grow", -1) or -1)
        win = getattr(base, "win", None)
        start_offset = float(getattr(base, "y", final_y) or final_y) - final_y
        start_opacity = (
            float(getattr(win, "opacity", 1.0) or 0.0) if win is not None else 1.0
        )
        end_offset = _popup_anchor_offset(growth)

        def frame(eased):
            offset = start_offset + (end_offset - start_offset) * eased
            _popup_apply(base, final_x, final_y, offset, start_opacity * (1.0 - eased))

        def done():
            _popup_kill(popup)

        anim = _popup_drive(popup, POPUP_EXIT_MS, ui_tween.ease_in_quad, frame, done)
        if anim is not None:
            anim["kind"] = "exit"
        _popup_anim = anim
    except Exception:
        logger.debug("popup close failed", exc_info=True)


def build_grid(
    qtile, rows, cols=1, width=280, row_height=26, holder=None, on_action=None,
    font=None, foreground=None, background=None, border=None, accent=None,
    marker=None, above=None, margin=6,
):
    """Build one PopupGridLayout from row dicts (kind text/slider, named actions)."""
    if PopupGridLayout is None:
        return None
    controls = []
    row_count = 1
    for row in rows or ():
        action = row.get("action")
        row_span = int(row.get("row_span", 1) or 1)
        span = int(row.get("span", 1) or 1)
        row_count = max(row_count, int(row.get("row", 0) or 0) + row_span)
        if row.get("kind") == "slider":
            if PopupSlider is None:
                continue
            drag = (
                (lambda value, action=action: on_action(action, value))
                if on_action is not None
                else None
            )
            controls.append(PopupSlider(
                name=row.get("name"), value=row.get("value") or 0,
                min_value=0, max_value=100, row=row.get("row", 0),
                col=row.get("col", 0), row_span=row_span, col_span=span,
                horizontal=True, colour_below=accent, colour_above=above,
                bar_size=4, marker_size=10, marker_colour=marker,
                end_margin=6, drag_callback=drag, can_focus=False,
            ))
            continue
        if PopupText is None:
            continue
        kwargs = {
            "name": row.get("name"), "text": row.get("text", ""),
            "row": row.get("row", 0), "col": row.get("col", 0),
            "row_span": row_span, "col_span": span, "font": font,
            "fontsize": row.get("size", 10),
            "foreground": row.get("colour") or foreground,
            "h_align": "left", "v_align": "middle", "can_focus": False,
        }
        if action is not None and on_action is not None:
            kwargs["mouse_callbacks"] = {"Button1": lambda action=action: on_action(action)}
        controls.append(PopupText(**kwargs))
    popup = PopupGridLayout(
        qtile, rows=row_count, cols=cols, controls=controls, width=width,
        height=12 + row_count * row_height, margin=margin,
        background=background, border=border, border_width=1, opacity=1,
        close_on_click=False, keyboard_navigation=False, initial_focus=None,
        hide_on_mouse_leave=True, hide_interval=0.35, hide_on_timeout=0,
    )
    if holder is not None:
        holder["popup"] = popup
        named = (c for c in controls if getattr(c, "name", None) is not None)
        holder["controls"] = {c.name: c for c in named}
    return popup


class Flyout:
    """Shared base for bar flyouts (one registry, optional poll, anchor)."""

    KIND = "flyout"
    COLS = 1
    WIDTH = 280
    ROW_HEIGHT = 26
    POLL_INTERVAL = None
    STYLE = {}

    def __init__(self, widget, slot=None):
        self.widget = widget
        self.slot = slot
        self.qtile = getattr(widget, "qtile", None)
        self.bar = getattr(widget, "bar", None)
        self.holder = {
            "widget": widget, "slot": slot, "popup": None, "controls": {},
            "state": {}, "signature": None, "expanded": False, "mute_memory": None,
        }
        self._poll_pending = False
        self._poll_generation = 0

    # -- subclass hooks: describe the flyout, never the popup -------------
    def ready(self):
        return True
    def query_state(self):
        return {}
    def signature(self, state):
        return None
    def lines(self, state):
        return []
    def dragging(self):
        return False
    def apply_update(self, state):
        return False
    def on_action(self, action, value=None):
        return False

    # -- lifecycle --------------------------------------------------------
    def is_open(self):
        return popup_is_active(self.holder.get("popup"))

    def anchor_x(self, bar):
        """Popup anchor: the dock slot when known, else the widget centre."""
        slot_cx = self.slot.get("cx") if isinstance(self.slot, dict) else None
        offset = float(getattr(self.widget, "offsetx", 0) or 0)
        bar_x = float(getattr(bar, "x", 0) or 0)
        if slot_cx is not None:
            return bar_x + offset + float(slot_cx)
        return bar_x + offset + float(getattr(self.widget, "width", 0) or 0) / 2.0

    def build(self, qtile):
        return build_grid(
            qtile, self.lines(self.holder.get("state") or ()),
            cols=self.COLS, width=self.WIDTH, row_height=self.ROW_HEIGHT,
            holder=self.holder, on_action=self.on_action, **self.STYLE,
        )

    def open(self):
        global _active_flyout
        if not self.ready() or self.qtile is None or self.bar is None:
            return False
        close_active_flyout()
        self.holder["state"] = self.query_state()
        self.holder["signature"] = self.signature(self.holder["state"])
        try:
            popup = self.build(self.qtile)
            if popup is None:
                return False
            width = float(getattr(popup, "width", self.WIDTH) or self.WIDTH)
            height = float(getattr(popup, "height", 100) or 100)
            popup_x, popup_y = menu_position(
                self.bar, self.qtile, self.anchor_x(self.bar), width, height
            )
            show_qtile_popup(popup, popup_x, popup_y, bar=self.bar)
            _active_flyout = self
            self.schedule_poll(self.qtile)
            return True
        except Exception:
            logger.debug("%s flyout failed", self.KIND, exc_info=True)
            close_qtile_popup(self.holder.get("popup"))
            self.holder["popup"] = None
            return False

    def close(self):
        global _active_flyout
        was_open = self.is_open()
        self._poll_generation += 1
        self._poll_pending = False
        popup = self.holder.get("popup")
        self.holder["popup"] = None
        if _active_flyout is self:
            _active_flyout = None
        close_qtile_popup(popup)
        return was_open

    def rebuild(self):
        expanded = bool(self.holder.get("expanded"))
        mute_memory = self.holder.get("mute_memory")
        self.close()
        self.holder["expanded"] = expanded
        self.holder["mute_memory"] = mute_memory
        return self.open()

    def poll_tick(self):
        if not self.is_open():
            return False
        state = self.query_state()
        structure = self.signature(state) != self.holder.get("signature")
        if structure and not self.dragging():
            return self.rebuild()
        if isinstance(state, dict):
            self.apply_update(state)
        return True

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

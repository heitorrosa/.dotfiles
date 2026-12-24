"""Hover-preview popup machinery for the dock widget.

Owns the preview lifecycle behind the dock: hover-delay gating, thumbnail
image resolution (consuming ``thumbnails.py`` as the single preview source),
popup placement clamped across monitors, and drag-to-reorder handling.
``dock.py`` keeps the bar widget and mixes in :class:`PreviewMixin`.

The popup toolkit import is optional, mirroring dock.py: every entry point
degrades to a no-op when ``qtile_extras`` is unavailable.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
import time

try:
    from qtile_extras.popup.toolkit import PopupGridLayout, PopupImage, PopupText
except Exception:  # pragma: no cover - optional dependency
    PopupGridLayout = PopupImage = PopupText = None

logger = logging.getLogger(__name__)

_DEFAULT_GLYPH = "\uf15b"
PALETTE = {"THUMB_BG": "#241f1b"}


def configure(palette=None, loaded=None):
    """Apply the wallpaper palette; keep the warm thumbnail fallback unthemed."""
    if not palette:
        return
    if loaded is None:
        loaded = True
    if loaded:
        PALETTE["THUMB_BG"] = palette.get("HOVER", PALETTE["THUMB_BG"])
    PALETTE.update(palette)
_PREVIEW_SYNC_BUDGET = 0.15
_PREVIEW_PREWARM_SLICE = 0.03


def _safe_getattr(obj, name, default=None):
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def _preview_strip_index(x, count, cell_width, margin=4):
    """Map popup-local x to a thumbnail column index (clamped)."""
    if count <= 0:
        return None
    try:
        width = float(cell_width) or 1.0
        index = int((float(x) - float(margin)) // width)
    except Exception:
        return None
    return max(0, min(int(count) - 1, index))


class PreviewMixin:
    """Preview-popup methods mixed into :class:`dock.DockWidget`."""

    def _pointer_in_preview(self, pointer_root=None):
        rect = getattr(self, "_preview_rect", None)
        if not rect:
            return False
        if pointer_root is None:
            pointer_root = self._get_pointer_root()
        if pointer_root is None:
            return False
        try:
            x = float(pointer_root[0])
            y = float(pointer_root[1])
            rx, ry, rw, rh = [float(v) for v in rect]
            return rx <= x <= rx + rw and ry <= y <= ry + rh
        except Exception:
            return False

    def _on_hover_key_changed(self, now, new_key):
        if new_key is not None:
            # Subtle bounce on hover enter/icon change; reuses the click pulse.
            self._trigger_pulse(new_key, 0.35)
        if self._preview_key is not None and self._preview_key != new_key:
            self._hide_preview()
            self._preview_key = None
        if new_key is None:
            self._preview_deadline = None
            self._prewarm = None
        elif new_key != self._preview_key:
            try:
                delay = max(0.0, float(self.preview_delay))
            except Exception:
                delay = 0.5
            self._preview_deadline = now + delay
            self._prewarm = None

    def _update_preview(self, now):
        if (
            not self.preview_enabled
            or self._auto_hidden
            or not self._hovering
            or self._hovered_key is None
        ):
            if self._preview is not None or self._preview_key is not None or self._preview_deadline is not None:
                self._hide_preview()
                self._preview_key = None
                self._preview_deadline = None
            return
        key = self._hovered_key
        if self._preview_key == key:
            return
        if self._preview_deadline is None:
            try:
                delay = max(0.0, float(self.preview_delay))
            except Exception:
                delay = 0.5
            self._preview_deadline = now + delay
        if now < self._preview_deadline:
            try:
                self._prewarm_preview(now, key)
            except Exception:
                logger.debug("DockWidget: preview prewarm skipped", exc_info=True)
            return
        self._preview_deadline = None
        self._prewarm = None
        try:
            shown = self._show_preview(key)
        except Exception:
            logger.debug("DockWidget: preview show failed", exc_info=True)
            self._hide_preview()
            shown = False
        self._preview_key = key if shown else None

    def _hide_preview(self):
        self._prewarm = None
        self._preview_strip = None
        self._preview_drag = None
        self._preview_rect = None
        popup = getattr(self, "_preview", None)
        self._preview = None
        if popup is None:
            return
        kill = _safe_getattr(popup, "kill", None)
        if callable(kill):
            try:
                kill()
                return
            except Exception:
                pass
        hide = _safe_getattr(popup, "hide", None)
        if callable(hide):
            try:
                hide()
            except Exception:
                pass

    def _preview_file(self, wid):
        """Scratch path used to present one dock preview image."""
        path = getattr(self, "_preview_tmpdir", None)
        if not path or not os.path.isdir(path):
            try:
                path = tempfile.mkdtemp(prefix="qtile-dock-preview-")
            except Exception:
                return None
            self._preview_tmpdir = path
        return os.path.join(path, f"preview_{wid}.png")

    def _drop_preview_cache(self, win):
        """Forget a destroyed window's preview; X window ids get reused."""
        wid = 0
        try:
            import thumbnails as thumbs
        except Exception:
            thumbs = None
        if thumbs is not None:
            wid_of = _safe_getattr(thumbs, "_wid_of", None)
            if callable(wid_of):
                try:
                    wid = wid_of(win) or 0
                except Exception:
                    wid = 0
            cache = _safe_getattr(thumbs, "_THUMB_CACHE", None)
            if wid and isinstance(cache, dict):
                cache.pop(wid, None)
        path = getattr(self, "_preview_tmpdir", None)
        if wid and path:
            try:
                os.unlink(os.path.join(path, f"preview_{wid}.png"))
            except OSError:
                pass
        strip = getattr(self, "_preview_strip", None)
        if strip is not None and win in (strip.get("windows") or []):
            self._hide_preview()
            self._preview_key = None

    def _preview_targets(self, key):
        """Return (slot, windows) for a hover key, or (None, [])."""
        slots = self._slots or self._compute_slots()
        slot = None
        for candidate in slots:
            if candidate["item"].key == key:
                slot = candidate
                break
        if slot is None:
            return None, []
        item = slot["item"]
        windows = self._ordered_windows(key, item.windows)
        if not windows:
            win = self._target_window(item)
            if win is not None:
                windows = [win]
        return slot, windows

    def _prewarm_preview(self, now, key):
        """Capture at most one thumbnail per tick during the hover delay.

        Fills the in-RAM thumbnail cache so the synchronous _show_preview at the
        deadline presents images instead of stalling on capture.
        """
        if getattr(self, "qtile", None) is None:
            return
        state = getattr(self, "_prewarm", None)
        if not isinstance(state, dict) or state.get("key") != key:
            slot, windows = self._preview_targets(key)
            state = {"key": key, "windows": list(windows), "index": 0}
            self._prewarm = state
        if state["index"] >= len(state["windows"]):
            return
        win = state["windows"][state["index"]]
        state["index"] += 1
        try:
            import thumbnails as thumbs
        except Exception:
            return
        get_cached = _safe_getattr(thumbs, "_thumb_cache_get", None)
        resolve = _safe_getattr(thumbs, "_resolve_thumbnail", None)
        wid_of = _safe_getattr(thumbs, "_wid_of", None)
        if not callable(get_cached) or not callable(resolve) or not callable(wid_of):
            return
        try:
            wid = wid_of(win)
        except Exception:
            wid = 0
        fresh = _safe_getattr(thumbs, "_THUMB_CACHE_FRESH_SECONDS", None)
        try:
            if get_cached(wid, max_age=fresh) is not None:
                return
        except Exception:
            pass
        out_path = self._preview_file(wid)
        if not out_path:
            return
        try:
            width = max(24, int(self.preview_width))
            height = max(24, int(self.preview_height))
        except Exception:
            width, height = 200, 120
        dpy = None
        try:
            opener = _safe_getattr(thumbs, "_xopen", None)
            if callable(opener):
                dpy = opener()
            resolve(
                dpy,
                win,
                width,
                height,
                out_path,
                deadline=time.monotonic() + _PREVIEW_PREWARM_SLICE,
            )
        except Exception:
            logger.debug("DockWidget: preview prewarm failed", exc_info=True)
        finally:
            closer = _safe_getattr(thumbs, "_xclose", None)
            if dpy is not None and callable(closer):
                try:
                    closer(dpy)
                except Exception:
                    pass

    def _preview_image_path(self, win, item, width, height):
        path = None
        try:
            import thumbnails as thumbs
        except Exception:
            thumbs = None
        if thumbs is not None:
            resolve = _safe_getattr(thumbs, "_resolve_thumbnail", None)
            wid = 0
            wid_of = _safe_getattr(thumbs, "_wid_of", None)
            if callable(wid_of):
                try:
                    wid = wid_of(win)
                except Exception:
                    wid = 0
            out_path = self._preview_file(wid)
            get_cached = _safe_getattr(thumbs, "_thumb_cache_get", None)
            materialize = _safe_getattr(thumbs, "_thumb_cache_materialize", None)
            if callable(get_cached) and callable(materialize) and out_path:
                try:
                    max_age = _safe_getattr(
                        thumbs, "_THUMB_CACHE_FRESH_SECONDS", None
                    )
                    data = get_cached(wid, max_age=max_age)
                except Exception:
                    data = None
                if data:
                    try:
                        if materialize(data, out_path):
                            path = out_path
                    except Exception:
                        path = None
            if path is None and callable(resolve) and out_path:
                dpy = None
                try:
                    opener = _safe_getattr(thumbs, "_xopen", None)
                    if callable(opener):
                        dpy = opener()
                    path = resolve(
                        dpy,
                        win,
                        width,
                        height,
                        out_path,
                        deadline=time.monotonic() + _PREVIEW_SYNC_BUDGET,
                    )
                except Exception:
                    logger.debug(
                        "DockWidget: thumbnail resolve failed", exc_info=True
                    )
                    path = None
                finally:
                    closer = _safe_getattr(thumbs, "_xclose", None)
                    if dpy is not None and callable(closer):
                        try:
                            closer(dpy)
                        except Exception:
                            pass
        if path:
            try:
                if os.path.isfile(path) and os.path.getsize(path) > 0:
                    return path
            except Exception:
                pass
        try:
            icon = self._window_icon(win, max(32, min(width, height)))
        except Exception:
            icon = None
        if icon:
            return icon
        try:
            return self._item_icon_path(item)
        except Exception:
            return None

    def _preview_position(self, slot, width, height):
        bar = getattr(self, "bar", None)
        qtile = getattr(self, "qtile", None)
        bar_x = float(_safe_getattr(bar, "x", 0) or 0)
        bar_y = float(_safe_getattr(bar, "y", 0) or 0)
        bar_h = float(_safe_getattr(bar, "height", 0) or 0)
        ox = float(getattr(self, "offsetx", 0) or 0)
        oy = float(getattr(self, "offsety", 0) or 0)
        current_screen = _safe_getattr(qtile, "current_screen", None)
        bar_screen = _safe_getattr(bar, "screen", None)
        screen = bar_screen if bar_screen is not None else current_screen
        sx = float(_safe_getattr(screen, "x", 0) or 0)
        sy = float(_safe_getattr(screen, "y", 0) or 0)
        sw = float(_safe_getattr(screen, "width", 0) or 0)
        sh = float(_safe_getattr(screen, "height", 0) or 0)
        abs_x = bar_x + ox + float(slot["cx"]) - width / 2.0
        abs_y = bar_y + oy - height - 6.0
        if sh > 0 and abs_y < sy:
            abs_y = bar_y + bar_h + 6.0
        if sw > 0:
            abs_x = min(max(abs_x, sx), sx + sw - width)
        if sh > 0:
            abs_y = min(max(abs_y, sy), sy + sh - height)
        # PopupGridLayout.show(relative_to=1) offsets by current_screen, even
        # when bar.screen differs (follow_mouse_focus=False).
        origin = current_screen if current_screen is not None else screen
        origin_x = float(_safe_getattr(origin, "x", 0) or 0)
        origin_y = float(_safe_getattr(origin, "y", 0) or 0)
        return int(round(abs_x - origin_x)), int(round(abs_y - origin_y))

    def _bind_preview_drag(self, popup, strip):
        orig_click = _safe_getattr(popup, "process_button_click", None)
        orig_motion = _safe_getattr(popup, "process_pointer_motion", None)
        orig_release = _safe_getattr(popup, "process_button_release", None)

        def on_click(x, y, button):
            if button == 1 and self._preview_drag_press(x, y, button):
                return
            if callable(orig_click):
                orig_click(x, y, button)

        def on_motion(x, y):
            if self._preview_drag_motion(x, y):
                return
            if callable(orig_motion):
                orig_motion(x, y)

        def on_release(x, y, button):
            if self._preview_drag_release(x, y, button):
                return
            if callable(orig_release):
                orig_release(x, y, button)

        popup.process_button_click = on_click
        popup.process_pointer_motion = on_motion
        popup.process_button_release = on_release

    def _preview_drag_press(self, x, y, button=1):
        if button != 1:
            return False
        strip = getattr(self, "_preview_strip", None)
        if not strip:
            return False
        windows = strip.get("windows") or []
        index = _preview_strip_index(
            x, len(windows), strip.get("cell_width", 1.0), strip.get("margin", 4)
        )
        if index is None:
            return False
        self._preview_drag = {
            "key": strip.get("key"),
            "source": index,
            "start_x": float(x),
            "target": index,
            "active": False,
        }
        return True

    def _preview_drag_motion(self, x, y):
        drag = getattr(self, "_preview_drag", None)
        strip = getattr(self, "_preview_strip", None)
        if not drag or not strip or drag.get("key") != strip.get("key"):
            return False
        try:
            threshold = max(1.0, float(getattr(self, "preview_drag_threshold", 6)))
        except Exception:
            threshold = 6.0
        try:
            dx = abs(float(x) - float(drag.get("start_x", x)))
        except Exception:
            dx = 0.0
        if dx >= threshold:
            drag["active"] = True
        if drag.get("active"):
            windows = strip.get("windows") or []
            index = _preview_strip_index(
                x, len(windows), strip.get("cell_width", 1.0), strip.get("margin", 4)
            )
            if index is not None:
                drag["target"] = index
        return bool(drag.get("active"))

    def _preview_drag_release(self, x, y, button=1):
        drag = getattr(self, "_preview_drag", None)
        self._preview_drag = None
        strip = getattr(self, "_preview_strip", None)
        if button != 1 or not drag or not strip or drag.get("key") != strip.get("key"):
            return False
        windows = strip.get("windows") or []
        index = _preview_strip_index(
            x, len(windows), strip.get("cell_width", 1.0), strip.get("margin", 4)
        )
        if drag.get("active") and index is not None:
            source = drag.get("source", 0)
            if source != index:
                self._reorder_group_window(drag.get("key"), source, index)
                self._hide_preview()
                self._preview_key = None
                self._preview_deadline = 0.0
                schedule = getattr(self, "_schedule_next", None)
                if callable(schedule):
                    try:
                        schedule(0.001)
                    except Exception:
                        pass
            return True
        source = drag.get("source", 0)
        if 0 <= source < len(windows):
            win = windows[source]
            try:
                self._focus_window(win)
                self._trigger_pulse(drag.get("key"))
            except Exception:
                logger.debug("DockWidget: preview thumbnail click failed", exc_info=True)
        return True

    def _show_preview(self, key):
        if PopupGridLayout is None or PopupImage is None or PopupText is None:
            return False
        qtile = getattr(self, "qtile", None)
        if qtile is None or getattr(self, "bar", None) is None:
            return False
        slot, windows = self._preview_targets(key)
        if slot is None or not windows:
            return False
        item = slot["item"]
        try:
            width = max(24, int(self.preview_width))
            height = max(24, int(self.preview_height))
        except Exception:
            width, height = 200, 120
        count = len(windows)
        total_width = width * count
        margin = 4
        controls = []
        for index, win in enumerate(windows):
            path = self._preview_image_path(win, item, width, height)
            control_kwargs = {
                "row": 0,
                "col": index,
                "row_span": 1,
                "col_span": 1,
                "background": PALETTE["THUMB_BG"],
                "can_focus": False,
            }
            control = None
            if path:
                try:
                    control = PopupImage(filename=path, **control_kwargs)
                except Exception:
                    logger.debug("DockWidget: preview image failed", exc_info=True)
                    control = None
            if control is None:
                try:
                    glyph = self._item_glyph(item) or _DEFAULT_GLYPH
                    control = PopupText(
                        text=glyph,
                        font=self.font,
                        fontsize=max(12, min(width, height) // 3),
                        foreground=self.foreground,
                        h_align="center",
                        v_align="middle",
                        **control_kwargs,
                    )
                except Exception:
                    logger.debug("DockWidget: preview fallback text failed", exc_info=True)
                    return False
            controls.append(control)
        try:
            popup = PopupGridLayout(
                qtile,
                rows=1,
                cols=count,
                controls=controls,
                width=total_width,
                height=height,
                margin=margin,
                background=self.menu_background,
                border=self.pill_border or self.foreground_dim,
                border_width=1,
                opacity=1,
                close_on_click=False,
                keyboard_navigation=False,
                initial_focus=None,
                hide_on_mouse_leave=False,
                hide_on_timeout=0,
            )
        except Exception:
            logger.debug("DockWidget: preview popup creation failed", exc_info=True)
            return False
        strip = {
            "key": key,
            "windows": list(windows),
            "cell_width": float(_safe_getattr(popup, "col_width", None) or width),
            "margin": float(margin),
            "count": count,
        }
        self._preview_strip = strip
        if count > 1:
            self._bind_preview_drag(popup, strip)
        self._preview = popup
        try:
            x, y = self._preview_position(slot, total_width, height)
            current_screen = _safe_getattr(qtile, "current_screen", None)
            origin = current_screen if current_screen is not None else _safe_getattr(
                getattr(self, "bar", None), "screen", None
            )
            origin_x = float(_safe_getattr(origin, "x", 0) or 0)
            origin_y = float(_safe_getattr(origin, "y", 0) or 0)
            self._preview_rect = (
                origin_x + float(x),
                origin_y + float(y),
                float(total_width),
                float(height),
            )
            try:
                popup.show(x=x, y=y, relative_to=1)
            except TypeError:
                popup.show(x=x, y=y)
        except Exception:
            logger.debug("DockWidget: preview popup show failed", exc_info=True)
            self._hide_preview()
            return False
        return True


def _dock_widget_class():
    """Resolve DockWidget whether dock.py runs as __main__ or is imported."""
    main = sys.modules.get("__main__")
    widget = getattr(main, "DockWidget", None)
    if isinstance(widget, type):
        return widget
    import dock

    return dock.DockWidget


def _preview_gating_self_test(dock_cls=None):
    """Offline assertions for hover preview delay/show/hide gating."""
    dock_cls = dock_cls or _dock_widget_class()
    dock = dock_cls.__new__(dock_cls)
    dock.preview_enabled = True
    dock.preview_delay = 0.5
    dock._auto_hidden = False
    dock._hovering = True
    dock._hovered_key = "a"
    dock._preview = None
    dock._preview_key = None
    dock._preview_deadline = None
    shown = []
    hidden = [0]

    def fake_show(key):
        shown.append(key)
        return True

    def fake_hide():
        hidden[0] += 1
        dock._preview = None

    dock._show_preview = fake_show
    dock._hide_preview = fake_hide

    dock._on_hover_key_changed(10.0, "a")
    assert dock._preview_deadline == 10.5, dock._preview_deadline
    dock_cls._update_preview(dock, 10.2)
    assert shown == [], shown
    dock_cls._update_preview(dock, 10.5)
    assert shown == ["a"], shown
    dock_cls._update_preview(dock, 10.9)
    assert shown == ["a"], shown

    # Moving to another item hides the old preview and restarts the delay.
    dock._hovered_key = "b"
    dock._on_hover_key_changed(11.0, "b")
    assert hidden[0] == 1 and dock._preview_key is None
    assert dock._preview_deadline == 11.5
    dock_cls._update_preview(dock, 11.4)
    assert shown == ["a"], shown
    dock_cls._update_preview(dock, 11.5)
    assert shown == ["a", "b"], shown

    # Leaving clears the pending/shown preview immediately.
    dock._hovering = False
    dock._hovered_key = None
    dock_cls._update_preview(dock, 12.0)
    assert dock._preview_key is None and dock._preview_deadline is None

    # A failed show must not latch _preview_key; it retries after the delay.
    dock.preview_enabled = True
    dock._hovering = True
    attempts = [0]

    def fail_then_ok(key):
        attempts[0] += 1
        return attempts[0] >= 2

    dock._show_preview = fail_then_ok
    dock._hovered_key = "retry"
    dock._on_hover_key_changed(20.0, "retry")
    assert dock._preview_deadline == 20.5, dock._preview_deadline
    dock_cls._update_preview(dock, 20.5)
    assert attempts == [1] and dock._preview_key is None, (attempts, dock._preview_key)
    dock_cls._update_preview(dock, 20.6)
    assert dock._preview_deadline == 21.1, dock._preview_deadline
    dock_cls._update_preview(dock, 21.1)
    assert attempts == [2] and dock._preview_key == "retry"
    shown_after_retry = list(shown)

    # Disabled or unavailable toolkit is inert and never raises.
    dock.preview_enabled = False
    dock._hovering = True
    dock._hovered_key = "c"
    dock._on_hover_key_changed(12.0, "c")
    dock_cls._update_preview(dock, 13.0)
    assert shown == shown_after_retry == ["a", "b"], shown

    dock.preview_enabled = True
    dock.qtile = None
    dock.bar = None
    dock._slots = []
    dock._compute_slots = lambda: []
    global PopupGridLayout
    saved = PopupGridLayout
    PopupGridLayout = None
    try:
        assert dock_cls._show_preview(dock, "c") is False
    finally:
        PopupGridLayout = saved
    return True


def _preview_geometry_self_test(dock_cls=None):
    """Offline assertions for preview clamping across monitors."""
    dock_cls = dock_cls or _dock_widget_class()
    from types import SimpleNamespace

    s0 = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    s1 = SimpleNamespace(x=1920, y=0, width=1920, height=1080)
    slot = {"cx": 1900.0}
    dock = dock_cls.__new__(dock_cls)
    dock.offsetx = 0
    dock.offsety = 0
    dock.bar = SimpleNamespace(x=1920, y=1042, height=38, screen=s1)
    dock.qtile = SimpleNamespace(current_screen=s1)
    # Focused screen1: clamp at its right edge, return screen1-relative coords.
    assert dock_cls._preview_position(dock, slot, 200, 120) == (1720, 916)
    # Screen0 focused while bar lives on screen1: clamp against bar.screen and
    # convert to current_screen-relative coordinates for relative_to=1.
    dock.qtile.current_screen = s0
    assert dock_cls._preview_position(dock, slot, 200, 120) == (3640, 916)
    # Bar on screen0 while screen1 is focused: screen-relative x is negative.
    dock.bar = SimpleNamespace(x=0, y=1042, height=38, screen=s0)
    dock.qtile.current_screen = s1
    assert dock_cls._preview_position(dock, slot, 200, 120) == (-200, 916)
    # Top-positioned bar flips popup below the bar within its own screen.
    dock.bar = SimpleNamespace(x=1920, y=0, height=38, screen=s1)
    dock.qtile.current_screen = s0
    assert dock_cls._preview_position(dock, slot, 200, 120) == (3640, 44)
    return True


def _preview_strip_self_test(dock_cls=None):
    """T92: offline assertions for grouped preview strip, drag-reorder and clicks."""
    dock_cls = dock_cls or _dock_widget_class()
    from types import SimpleNamespace

    class FakeWin:
        def __init__(self, wid):
            self.wid = wid
            self.minimized = False
            self.hidden = False

    class FakeImage:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeText:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakePopup:
        col_width = 196.0

        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            self.col_width = 196.0
            self.shown = []
            self.killed = False
            self.process_button_click = None
            self.process_pointer_motion = None
            self.process_button_release = None
            created.append(self)

        def show(self, **kwargs):
            self.shown.append(kwargs)

        def kill(self):
            self.killed = True

    created = []
    global PopupGridLayout, PopupImage, PopupText
    saved = (PopupGridLayout, PopupImage, PopupText)
    PopupGridLayout, PopupImage, PopupText = FakePopup, FakeImage, FakeText
    dock_item_cls = sys.modules[dock_cls.__module__]._DockItem
    try:
        w1, w2, w3, w4 = FakeWin(1), FakeWin(2), FakeWin(3), FakeWin(4)
        key = ("app", "term")
        item = dock_item_cls("app", key, spec={"id": "term"}, windows=[w1, w2, w3])
        screen = SimpleNamespace(x=0, y=0)
        dock = dock_cls.__new__(dock_cls)
        dock.qtile = SimpleNamespace(current_screen=screen)
        dock.bar = SimpleNamespace(screen=screen)
        dock._slots = [{"item": item, "cx": 100.0, "w": 42.0}]
        dock.preview_width = 200
        dock.preview_height = 120
        dock.menu_background = "#000000"
        dock.pill_border = "#111111"
        dock.foreground_dim = "#222222"
        dock.foreground = "#ffffff"
        dock.font = None
        dock._preview = None
        dock._preview_key = None
        dock._preview_deadline = None
        dock._preview_strip = None
        dock._preview_drag = None
        dock._preview_rect = None
        dock._group_orders = {}
        dock._items = [item]
        dock._preview_image_path = lambda win, it, w, h: f"/tmp/win-{win.wid}.png"
        dock._preview_position = lambda slot, w, h: (10, 20)
        focused, pulses, schedules = [], [], []
        dock._focus_window = lambda win: focused.append(win)
        dock._trigger_pulse = lambda k: pulses.append(k)
        dock._schedule_next = lambda delay: schedules.append(delay)

        assert _preview_strip_index(0, 3, 196.0, 4) == 0
        assert _preview_strip_index(200, 3, 196.0, 4) == 1
        assert _preview_strip_index(999, 3, 196.0, 4) == 2
        assert _preview_strip_index(0, 0, 196.0, 4) is None

        assert dock_cls._show_preview(dock, key) is True
        popup = dock._preview
        assert popup is created[-1]
        assert popup.kwargs["cols"] == 3 and popup.kwargs["rows"] == 1
        assert popup.kwargs["width"] == 600 and popup.kwargs["height"] == 120
        assert popup.kwargs["margin"] == 4
        controls = popup.kwargs["controls"]
        assert len(controls) == 3
        for index, control in enumerate(controls):
            assert control.kwargs["filename"] == f"/tmp/win-{index + 1}.png"
            assert control.kwargs["row"] == 0 and control.kwargs["col"] == index
            assert control.kwargs["can_focus"] is False
        assert dock._preview_strip["windows"] == [w1, w2, w3]
        assert dock._preview_strip["cell_width"] == 196.0
        assert dock._preview_strip["count"] == 3
        assert dock._preview_rect == (10.0, 20.0, 600.0, 120.0)
        assert popup.shown and popup.shown[0].get("relative_to") == 1

        # Pointer over the preview keeps hover alive across dock mouse_leave.
        dock._hovering = True
        dock._get_pointer_root = lambda: (20, 30)
        assert dock_cls._pointer_in_preview(dock) is True
        dock_cls.mouse_leave(dock, 0.0, 0.0)
        assert dock._hovering is True and dock._preview is popup
        dock._get_pointer_root = lambda: (1, 1)
        assert dock_cls._pointer_in_preview(dock) is False

        # Clicking a thumbnail focuses its window and pulses the item.
        popup.process_button_click(50.0, 10.0, 1)
        popup.process_button_release(50.0, 10.0, 1)
        assert focused == [w1], focused
        assert pulses == [key], pulses
        assert dock._preview_drag is None

        # Dragging a thumbnail across the strip reorders the item's windows.
        popup.process_button_click(50.0, 10.0, 1)
        assert dock._preview_drag["source"] == 0
        popup.process_pointer_motion(250.0, 10.0)
        popup.process_button_release(250.0, 10.0, 1)
        assert item.windows == [w2, w1, w3], item.windows
        assert dock._group_orders[key] == [2, 1, 3]
        assert dock._preview_strip is None and dock._preview_drag is None
        assert dock._preview_rect is None
        assert popup.killed is True
        assert dock._preview_key is None and dock._preview_deadline == 0.0
        assert schedules and schedules[-1] == 0.001

        # A short motion is a click, not a drag: release still focuses.
        focused.clear()
        assert dock_cls._show_preview(dock, key) is True
        popup2 = dock._preview
        popup2.process_button_click(50.0, 10.0, 1)
        popup2.process_pointer_motion(52.0, 10.0)
        assert dock._preview_drag["active"] is False
        popup2.process_button_release(52.0, 10.0, 1)
        assert focused == [w2], focused
        assert item.windows == [w2, w1, w3]

        # Order persists when windows are refreshed/recollected.
        assert dock_cls._ordered_windows(dock, key, [w3, w1, w2, w4]) == [
            w2,
            w1,
            w3,
            w4,
        ]
        reordered = dock_cls._reorder_group_window(dock, key, 0, 2)
        assert reordered == [w1, w3, w2], reordered
        assert item.windows == [w1, w3, w2]
        assert dock._group_orders[key] == [1, 3, 2]
        assert dock_cls._ordered_windows(dock, key, [w2, w1, w3]) == [
            w1,
            w3,
            w2,
        ]

        # Single-window items use one column and do not bind drag wrappers.
        item.windows = [w4]
        assert dock_cls._show_preview(dock, key) is True
        single = dock._preview
        assert single.kwargs["cols"] == 1 and single.kwargs["width"] == 200
        assert single.process_button_click is None
        assert dock._preview_strip["count"] == 1
    finally:
        PopupGridLayout, PopupImage, PopupText = saved
    return True


def _preview_cache_self_test(dock_cls=None):
    """T120: memory hit opens no X; bounded miss captures; prewarm fills RAM."""
    dock_cls = dock_cls or _dock_widget_class()
    import sys
    import types
    from types import SimpleNamespace

    dock = dock_cls.__new__(dock_cls)
    win = SimpleNamespace(wid=77)
    with tempfile.TemporaryDirectory() as td:
        dock._preview_tmpdir = td
        calls = {"gets": [], "opens": 0, "closes": 0, "resolve": [], "put": []}
        state = {"hit": True}

        def fake_get(wid, max_age=None):
            calls["gets"].append((wid, max_age))
            return b"png" if state["hit"] else None

        def fake_materialize(data, out_path):
            calls["put"].append((data, out_path))
            with open(out_path, "wb") as fh:
                fh.write(data)
            return True

        def fake_open():
            calls["opens"] += 1
            return "dpy"

        def fake_close(dpy):
            calls["closes"] += 1
            assert dpy == "dpy"

        def fake_resolve(dpy, w, width, height, out_path, deadline=None):
            calls["resolve"].append((dpy, w, width, height, out_path, deadline))
            with open(out_path, "wb") as fh:
                fh.write(b"captured")
            return out_path

        fake = types.SimpleNamespace(
            _THUMB_CACHE_FRESH_SECONDS=2.0,
            _THUMB_CACHE={77: b"png"},
            _wid_of=lambda w: w.wid,
            _thumb_cache_get=fake_get,
            _thumb_cache_materialize=fake_materialize,
            _resolve_thumbnail=fake_resolve,
            _xopen=fake_open,
            _xclose=fake_close,
        )
        saved = sys.modules.get("thumbnails")
        sys.modules["thumbnails"] = fake
        try:
            expected = os.path.join(td, "preview_77.png")
            path = dock_cls._preview_image_path(dock, win, object(), 200, 120)
            assert path == expected, path
            assert calls["gets"] == [(77, 2.0)], calls
            assert calls["opens"] == 0 and calls["resolve"] == [], calls
            assert calls["put"] == [(b"png", expected)], calls

            state["hit"] = False
            path2 = dock_cls._preview_image_path(dock, win, object(), 200, 120)
            assert path2 == expected, path2
            assert calls["opens"] == 1 and calls["closes"] == 1, calls
            assert len(calls["resolve"]) == 1, calls
            dpy, w, width, height, out_path, deadline = calls["resolve"][0]
            assert dpy == "dpy" and w is win and (width, height) == (200, 120)
            assert out_path == expected, out_path
            assert deadline is not None

            # WindowDestroy drops the RAM entry and the scratch image, so a
            # reused X id cannot show the dead window's preview.
            hidden = []
            dock._preview_key = "app"
            dock._preview_strip = {"windows": [win]}
            dock._hide_preview = lambda: hidden.append(True)
            dock_cls._drop_preview_cache(dock, win)
            assert 77 not in fake._THUMB_CACHE, fake._THUMB_CACHE
            assert not os.path.exists(expected), expected
            assert hidden == [True] and dock._preview_key is None

            # Prewarm captures one window per tick during the hover delay and
            # skips windows already in the in-RAM cache.
            prewarmed = []
            fake._thumb_cache_get = lambda wid, max_age=None: (
                b"png" if wid in prewarmed else None
            )

            def prewarm_resolve(dpy, w, width, height, out_path, deadline=None):
                prewarmed.append(w.wid)
                return out_path

            fake._resolve_thumbnail = prewarm_resolve
            dock.preview_width = 200
            dock.preview_height = 120
            dock.qtile = SimpleNamespace()
            dock._slots = [
                {"item": SimpleNamespace(key="app", windows=[win]), "cx": 0.0}
            ]
            dock._ordered_windows = lambda key, windows: list(windows)
            dock._prewarm = None
            dock_cls._prewarm_preview(dock, 1.0, "app")
            assert prewarmed == [77], prewarmed
            dock._prewarm = None
            dock_cls._prewarm_preview(dock, 1.1, "app")
            assert prewarmed == [77], prewarmed
        finally:
            if saved is None:
                sys.modules.pop("thumbnails", None)
            else:
                sys.modules["thumbnails"] = saved
    return True

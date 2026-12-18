"""Context-menu construction for the dock widget.

Owns the popup menu built from dock items (window, app and volume actions) and
the cross-monitor placement helper. ``dock.py`` keeps the bar widget and mixes
in :class:`MenuMixin`.
"""

from __future__ import annotations

import logging

from .geometry import menu_position
from .previews import _safe_getattr

try:
    from qtile_extras.popup.menu import PopupMenu, PopupMenuItem
except Exception:  # pragma: no cover - optional dependency
    PopupMenu = None
    PopupMenuItem = None

logger = logging.getLogger(__name__)


def _taskbar_menu_position(bar, qtile, anchor_x, width, height, gap=6):
    """Return PopupGridLayout.show(relative_to=1) coords above the taskbar."""
    if anchor_x is None:
        anchor_x = float(_safe_getattr(bar, "x", 0) or 0) + float(
            _safe_getattr(bar, "width", 0) or 0
        ) / 2.0
    return menu_position(bar, qtile, anchor_x, width, height, gap)


class MenuMixin:
    """Context-menu methods mixed into :class:`dock.DockWidget`."""

    def _menu_item(self, text, callback):
        if PopupMenuItem is None:
            return None
        kwargs = {
            "text": text,
            "font": self.font,
            "fontsize": int(self.menu_fontsize),
            "foreground": self.foreground,
            "foreground_highlighted": self.foreground,
            "highlight": self.menu_highlight,
            "highlight_method": "block",
            "mouse_callbacks": {"Button1": callback},
        }
        try:
            return PopupMenuItem(**kwargs)
        except Exception:
            try:
                return PopupMenuItem(text=text, mouse_callbacks={"Button1": callback})
            except Exception:
                logger.exception("DockWidget: could not create menu item %r", text)
                return None

    def _open_context_menu(self, slot):
        if slot is None:
            return
        if PopupMenu is None or PopupMenuItem is None:
            logger.warning("DockWidget: qtile_extras PopupMenu unavailable; context menu disabled")
            return
        if getattr(self, "finalized", False) or not getattr(self, "configured", False):
            return
        item = slot["item"]
        try:
            old = self._menu
            self._menu = None
            if old is not None:
                fn = _safe_getattr(old, "kill", None) or _safe_getattr(old, "hide", None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
            entries = []
            if item.kind == "volume":
                entries.append(("Mute" if not self._muted else "Unmute", self._toggle_mute))
                entries.append(("Volume +2%", lambda: self._adjust_volume(2)))
                entries.append(("Volume -2%", lambda: self._adjust_volume(-2)))
            else:
                win = self._target_window(item)
                if win is not None:
                    entries.append(("Minimize", lambda w=win: self._minimize_window(w)))
                    entries.append(("Maximize", lambda w=win: self._maximize_window(w)))
                    above_label = "Unkeep above" if self._is_kept_above(win) else "Keep above"
                    entries.append((above_label, lambda w=win: self._toggle_keep_above(w)))
                    entries.append(("Close", lambda w=win: self._close_window(w)))
                    if item.kind == "app" and len(item.windows) > 1:
                        windows = list(item.windows)
                        entries.append(
                            (
                                f"Close all ({len(windows)})",
                                lambda ws=windows: [self._close_window(w) for w in ws],
                            )
                        )
                elif item.kind == "app" and item.spec is not None:
                    spec = item.spec
                    entries.append(("Launch", lambda s=spec: self._launch(s)))
            menu_items = []
            for text, callback in entries:
                widget = self._menu_item(text, callback)
                if widget is not None:
                    menu_items.append(widget)
            if not menu_items:
                return
            menu = PopupMenu.generate(
                self.qtile,
                menuitems=menu_items,
                font=self.font,
                fontsize=int(self.menu_fontsize),
                menu_width=int(self.menu_width),
                background=self.menu_background,
                border=self.pill_border or self.foreground_dim,
                border_width=1,
                margin=6,
                hide_on_mouse_leave=True,
            )
            menu_h = int(round(float(_safe_getattr(menu, "height", 0) or 0)))
            if menu_h <= 0:
                rows = sum(int(_safe_getattr(it, "row_span", 2) or 2) for it in menu_items)
                menu_h = rows * int(self.menu_fontsize)
            menu_w = int(round(float(_safe_getattr(menu, "width", 0) or 0)))
            if menu_w <= 0:
                menu_w = int(self.menu_width)
            bar = getattr(self, "bar", None)
            bar_x = float(_safe_getattr(bar, "x", 0) or 0)
            ox = float(getattr(self, "offsetx", 0) or 0)
            cx = slot["cx"] if "cx" in slot else None
            anchor_x = bar_x + ox + float(cx) if cx is not None else None
            menu_x, menu_y = _taskbar_menu_position(
                bar, self.qtile, anchor_x, menu_w, menu_h
            )
            self._menu = menu
            try:
                menu.show(x=menu_x, y=menu_y, relative_to=1)
            except TypeError:
                try:
                    menu.show()
                except Exception:
                    logger.debug("DockWidget: menu show failed", exc_info=True)
        except Exception:
            logger.exception("DockWidget: context menu failed")
            self._menu = None

    def _menu_open(self):
        menu = self._menu
        if menu is None:
            return False
        for attr in ("_killed", "killed"):
            if bool(_safe_getattr(menu, attr, False)):
                self._menu = None
                return False
        widget = _safe_getattr(menu, "widget", None)
        if widget is not None:
            visible = _safe_getattr(widget, "visible", None)
            if visible is False:
                self._menu = None
                return False
        return True


def _menu_geometry_self_test():
    """Offline assertions for context menus opening upward across monitors."""
    from types import SimpleNamespace

    s0 = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    s1 = SimpleNamespace(x=1920, y=0, width=1920, height=1080)
    bar = SimpleNamespace(x=1920, y=1042, width=1920, height=38, screen=s1)
    qtile = SimpleNamespace(current_screen=s1)
    # Bottom taskbar: bottom edge sits above the bar, clamped to screen1.
    assert _taskbar_menu_position(bar, qtile, 3820, 240, 110) == (1680, 926)
    # Current screen differs from bar screen: coords stay current-relative.
    qtile.current_screen = s0
    assert _taskbar_menu_position(bar, qtile, 3820, 240, 110) == (3600, 926)
    bar = SimpleNamespace(x=0, y=1042, width=1920, height=38, screen=s0)
    qtile.current_screen = s1
    assert _taskbar_menu_position(bar, qtile, 1900, 240, 110) == (-240, 926)
    # Top taskbar flips the menu below the bar.
    bar = SimpleNamespace(x=1920, y=0, width=1920, height=38, screen=s1)
    qtile.current_screen = s0
    assert _taskbar_menu_position(bar, qtile, 3820, 240, 110) == (3600, 44)
    return True

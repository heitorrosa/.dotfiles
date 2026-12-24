"""System tray: the SNI tray widget with the T91 hide filter.

config.py keeps ``_status_notifier()`` wiring and imports the widget from here.

T35 forwards clicks to the SNI items: left click calls Activate(x, y), middle
click SecondaryActivate, right click ContextMenu (falling back to
SecondaryActivate or the qtile-extras menu). XEmbed apps are only served by the
core ``widget.Systray`` fallback, which is not an SNI item, so there is no
XEmbed window here to send synthetic button events to.

T37 follows a left click with a focus of the app's own window: config.py keeps
``focus_on_window_activation = "smart"`` (a global ``"focus"`` would let every
app steal focus), so the tray resolves the clicked app by its SNI Id/Title and
switches to the workspace of its most recent window instead.

T87 caps the tray at ``max_visible`` slots with a chevron overflow popup above
the bar, and persists the icon order by SNI Id. The bar forwards ButtonPress and
ButtonRelease to widgets but MotionNotify only as enter/leave, so reordering is
press-to-pick then release-to-place (a release on the picked icon is a normal
click) instead of a live drag. Leaving the tray or releasing on dead space
cancels the pick, and the order file is shared and re-read so both bars agree.
Right click prefers the app's qtile-extras DBusMenu and only falls back to the
SNI ContextMenu when that path fails.
"""

import asyncio
import json
import os
from pathlib import Path

from libqtile.log_utils import logger

from .flyout import close_qtile_popup, show_qtile_popup
from .geometry import menu_position

try:  # pragma: no cover - qtile-extras is optional
    from qtile_extras import widget as extra
except Exception:  # pragma: no cover
    extra = None

try:  # pragma: no cover - qtile-extras is optional
    from qtile_extras.popup.toolkit import PopupGridLayout, PopupText
except Exception:  # pragma: no cover
    PopupGridLayout = PopupText = None


# Default palette; config.py passes its rice palette explicitly.
PALETTE = {
    "FONT": "JetBrainsMono Nerd Font",
    "FG": "#f2eee8",
    "ACCENT": "#d2b48c",
    "BAR_BG": "#1a1714",
    "BORDER": "#4a4035",
    "TRANSPARENT": "#00000000",
}


TRAY_HIDE_PATTERNS = ("mic", "microphone", "audio-input", "audioinput")


def _tray_item_hidden(item, patterns=TRAY_HIDE_PATTERNS):
    """Per-SNI hide filter: match Windhawk-style microphone tray icons."""
    if not patterns or item is None:
        return False
    needles = [str(pattern).lower() for pattern in patterns if pattern]
    if not needles:
        return False
    for attr in ("title", "id", "last_icon_name", "icon", "service", "path"):
        value = getattr(item, attr, None)
        if isinstance(value, str):
            lowered = value.lower()
            if any(needle in lowered for needle in needles):
                return True
    return False


def _split_tray_items(items, patterns=TRAY_HIDE_PATTERNS):
    visible = []
    hidden = []
    for item in items or ():
        if _tray_item_hidden(item, patterns):
            hidden.append(item)
        else:
            visible.append(item)
    return visible, hidden


# --- T87: capped tray, persisted order and the overflow popup ---------------

TRAY_ORDER_PATH = "~/.cache/qtile/tray-order.json"
TRAY_ICON_SIZE = 16
TRAY_ROW_HEIGHT = 22
TRAY_POPUP_WIDTH = 190


def _tray_item_id(item):
    """Persisted order key: cached SNI Title, then Id, then service+path.

    nm-tray's Id is pid-keyed, so title keying keeps its slot across restarts;
    an empty title falls back to the Id. Two items with the same title share
    one key.
    """
    if item is None:
        return ""
    for attr in ("_tray_title", "title"):
        value = getattr(item, attr, None)
        if value:
            return str(value)
    for attr in ("_tray_id", "id"):
        value = getattr(item, attr, None)
        if value:
            return str(value)
    service = str(getattr(item, "service", "") or "")
    if service:
        return service + str(getattr(item, "path", "") or "")
    for attr in ("title", "last_icon_name"):
        value = getattr(item, attr, None)
        if value:
            return str(value)
    return ""


def _tray_item_title(item):
    """Overflow row label: cached SNI Title, then icon name, then the id."""
    if item is None:
        return ""
    for attr in ("_tray_title", "title"):
        value = getattr(item, attr, None)
        if value:
            return str(value)
    for attr in ("last_icon_name", "service"):
        value = getattr(item, attr, None)
        if value:
            return str(value)
    return _tray_item_id(item)


def _tray_apply_order(items, order):
    """Saved id order first, unknown items after it in arrival order."""
    rank = {}
    for index, item_id in enumerate(order or ()):
        rank.setdefault(str(item_id), index)
    known = []
    unknown = []
    for item in items or ():
        key = _tray_item_id(item)
        if key in rank:
            known.append((rank[key], item))
        else:
            unknown.append(item)
    known.sort(key=lambda pair: pair[0])
    return [item for _rank, item in known] + unknown


def _tray_prune_order(order, items):
    """Order restricted to live ids: saved order, then new ids in arrival order."""
    live = []
    for item in items or ():
        key = _tray_item_id(item)
        if key and key not in live:
            live.append(key)
    saved = []
    for item_id in order or ():
        key = str(item_id)
        if key in live and key not in saved:
            saved.append(key)
    return saved + [key for key in live if key not in saved]


def _tray_move_order(order, source, target):
    """Id order with source moved into target's slot; others shift.

    The target index is taken before the removal, so moving onto the next
    icon (source right before target) still swaps them instead of re-inserting
    source at its old position.
    """
    order = [str(item_id) for item_id in order or ()]
    source, target = str(source), str(target)
    if source == target or source not in order or target not in order:
        return order
    index = order.index(target)
    order.remove(source)
    order.insert(min(index, len(order)), source)
    return order


def _tray_cap(shown, max_visible):
    """Split ordered shown items into (visible, overflow) for the slot cap.

    ``max_visible`` counts slots: while overflowing, the last slot is the
    chevron, so ``max_visible - 1`` icons stay visible. 0 or less disables
    the cap.
    """
    shown = list(shown or ())
    cap = int(max_visible or 0)
    if cap <= 0 or len(shown) <= cap:
        return shown, []
    return shown[: cap - 1], shown[cap - 1 :]


def _tray_partition(items, max_visible, patterns=TRAY_HIDE_PATTERNS):
    """(visible, overflow, hidden) after the hide filter and the slot cap."""
    shown, hidden = _split_tray_items(items, patterns)
    visible, overflow = _tray_cap(shown, max_visible)
    return visible, overflow, hidden


def _tray_slot_at(pos, padding, icon_size, count):
    """Index of a tray slot at bar coordinate pos, or None outside the slots.

    Mirrors libqtile's find_icon_at_pos: leading padding and the trailing
    padding after the last icon are dead; a gap after an icon belongs to the
    next icon.
    """
    count = int(count or 0)
    step = int(icon_size) + int(padding)
    if count <= 0 or step <= 0:
        return None
    offset = float(pos) - float(padding)
    if offset < 0:
        return None
    index = int(offset // step)
    if index >= count:
        return None
    if offset - index * step >= int(icon_size):
        index += 1
    return index if index < count else None


def _tray_chevron_points(size):
    """Polyline of the overflow '>' arrow drawn inside a square slot."""
    size = float(size)
    mid = size / 2.0
    half = size * 0.18
    return [(size * 0.36, mid - half), (size * 0.58, mid), (size * 0.36, mid + half)]


_TRAY_ORDER_UNSET = object()


def _tray_order_signature(path):
    """Cheap order-file fingerprint: (mtime_ns, size, inode), None if absent."""
    try:
        stat = os.stat(Path(path).expanduser())
    except Exception:
        return None
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def _tray_load_order(path):
    """Order ids from the JSON file; a missing or broken file is ignored."""
    try:
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except Exception:
        return []
    if isinstance(data, dict):
        data = data.get("order")
    if not isinstance(data, (list, tuple)):
        return []
    return [str(item_id) for item_id in data if item_id]


def _tray_save_order(path, order):
    """Persist the order ids atomically; best effort, True when written.

    A crash mid-write must not truncate the shared order file: write a
    sibling temp file first, then rename it over the target.
    """
    tmp = None
    try:
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(
            json.dumps([str(item_id) for item_id in order or ()], indent=1),
            encoding="utf-8",
        )
        os.replace(tmp, target)
        tmp = None
        return True
    except Exception:
        logger.debug("tray order save failed", exc_info=True)
        return False
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


TrayPopupRowBase = PopupText if PopupText is not None else object


class TrayPopupRow(TrayPopupRowBase):
    """Overflow row: a 16 px SNI icon followed by the item title."""

    ICON_LEFT = 4
    TEXT_LEFT = 24

    def __init__(self, icon=None, text="", **config):
        super().__init__(text=text, **config)
        self.icon = icon

    def _configure(self, qtile, container):
        super()._configure(qtile, container)
        self.layout.width = max(0, self.width - self.TEXT_LEFT)

    def paint(self):
        self._set_layout_colour()
        self.clear(self._background)
        if self.icon is not None:
            try:
                self.drawer.draw_image(
                    self.icon,
                    self.ICON_LEFT,
                    max(0, (self.height - self.icon.height) // 2),
                )
            except Exception:
                logger.debug("tray overflow icon paint failed", exc_info=True)
        self.layout.draw(self.TEXT_LEFT, max(0, (self.height - self.layout.height) // 2))


TrayOverflowPopupBase = PopupGridLayout if PopupGridLayout is not None else object


class TrayOverflowPopup(TrayOverflowPopupBase):
    """Overflow popup that tells the tray when it killed or hid itself."""

    def __init__(self, qtile=None, on_close=None, **config):
        self._tray_on_close = on_close
        super().__init__(qtile, **config)

    def _tray_notify_closed(self):
        callback, self._tray_on_close = self._tray_on_close, None
        if callback is not None:
            callback(self)

    def kill(self):
        self._tray_notify_closed()
        super().kill()

    def hide(self):
        self._tray_notify_closed()
        super().hide()


# SNI click routing: mouse button -> (action, DBus proxy methods in preference
# order). Activate/PrimaryActivate are the spec's left-click methods.
_TRAY_CLICK_ROUTES = {
    1: ("activate", ("call_activate", "call_primary_activate")),
    2: ("secondary_activate", ("call_secondary_activate",)),
    3: ("context_menu", ("call_context_menu", "call_secondary_activate")),
}


def _tray_click_action(button):
    """SNI action name for a mouse button, or None for wheel/other buttons."""
    route = _TRAY_CLICK_ROUTES.get(int(button))
    return route[0] if route else None


def _tray_run(result):
    """Run an awaitable DBus call on Qtile's loop; sync fakes pass through.

    A done callback reads the task's exception back so a failed DBus call is
    logged instead of being dropped by asyncio.
    """
    if result is None or not hasattr(result, "__await__"):
        return result
    from libqtile.utils import create_task

    task = create_task(result)

    def _tray_report(task):
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.debug("tray DBus call failed", exc_info=error)

    if hasattr(task, "add_done_callback"):
        task.add_done_callback(_tray_report)
    return task


def _tray_forward_click(item, button, x=0, y=0, menu_callback=None):
    """Forward a click to an SNI item; returns the action used or None.

    x and y are global pointer coordinates. For the right button ``menu_callback``
    is tried first when the item provides a DBusMenu: it returns True when the
    qtile-extras menu path took over, so the SNI ContextMenu chain (and the
    item-level show_menu helper) is only the fallback.
    """
    action = _tray_click_action(button)
    if item is None or action is None:
        return None
    if action == "context_menu" and menu_callback is not None:
        if getattr(item, "menu", None) is not None and menu_callback(item):
            return action
    proxy_methods = _TRAY_CLICK_ROUTES[int(button)][1]
    proxy = getattr(item, "item", None)
    for name in proxy_methods:
        method = getattr(proxy, name, None)
        if callable(method):
            _tray_run(method(int(x), int(y)))
            return action
    fallbacks = (action, "show_menu") if action == "context_menu" else (action,)
    for name in fallbacks:
        method = getattr(item, name, None)
        if callable(method):
            _tray_run(method())
            return action
    return None


# T37 focus follow: SNI identity -> the app's most recent Qtile window.
_TRAY_MATCH_MIN = 3


def _tray_normalize(value):
    """Lowercased identity text for window/SNI matching."""
    return str(value or "").strip().lower()


def _tray_identity_tokens(item_id="", title=""):
    """App identity strings from an SNI item's Id and Title properties."""
    tokens = []
    for value in (item_id, title):
        text = _tray_normalize(value)
        if len(text) >= _TRAY_MATCH_MIN and text not in tokens:
            tokens.append(text)
    return tokens


def _tray_window_names(window):
    """Identity strings of a Qtile window: WM_CLASS parts and title."""
    names = []
    try:
        wm_class = window.get_wm_class()
    except Exception:
        wm_class = None
    for value in list(wm_class or ()) + [getattr(window, "name", "")]:
        text = _tray_normalize(value)
        if text and text not in names:
            names.append(text)
    return names


def _tray_window_score(window, tokens):
    """Match strength of the SNI identity against a window (0 = no match)."""
    names = _tray_window_names(window)
    best = 0
    for token in tokens:
        for name in names:
            if token == name:
                best = 2
            elif best < 1 and (token in name or name in token):
                best = 1
    return best


def _tray_window_rank(window):
    """Focus recency within the window's group; higher is more recent."""
    history = list(getattr(getattr(window, "group", None), "focus_history", None) or ())
    # focus_history runs oldest first, current window last (libqtile group.py).
    try:
        return history.index(window)
    except ValueError:
        return -1


def _tray_pick_window(windows, tokens, screen=None):
    """Best-matching managed window of the app, most recent on ties.

    Windows on the current screen win over equally matching windows
    elsewhere; within a screen the focus history decides.
    """
    best = None
    best_key = (0, 0, 0)
    # Reversed so creation order breaks ties in favour of the newest.
    for win in reversed(list(windows or ())):
        group = getattr(win, "group", None)
        if group is None:
            continue
        on_screen = (
            1 if screen is not None and getattr(group, "screen", None) is screen else 0
        )
        key = (_tray_window_score(win, tokens), on_screen, _tray_window_rank(win))
        if key > best_key:
            best, best_key = win, key
    return best if best_key[0] else None


def _tray_focus_window(qtile, window):
    """Focus the window on its screen/group, restoring and raising it."""
    if window is None or getattr(window, "group", None) is None:
        return False
    if getattr(window, "minimized", False):
        window.minimized = False
    try:
        window.urgent = False
    except Exception:
        pass
    group = window.group
    if hasattr(group, "dropdowns"):
        # Scratchpad windows need their dropdown toggled, not focused.
        activate = getattr(window, "activate", None)
        return bool(activate()) if callable(activate) else False
    screen = getattr(group, "screen", None)
    current = getattr(qtile, "current_screen", None)
    if screen is None:
        if current is not None:
            current.set_group(group)
    elif current is not None and screen is not current:
        screens = list(getattr(qtile, "screens", None) or ())
        if screen in screens:
            qtile.focus_screen(screens.index(screen), warp=False)
        else:
            current.set_group(group)
    group.focus(window)
    raise_window = getattr(window, "bring_to_front", None)
    if callable(raise_window):
        raise_window()
    return True


async def _tray_item_identity(item):
    """Read the SNI item's Id and Title; unavailable properties become ''."""
    proxy = getattr(item, "item", None)
    values = []
    for name in ("get_id", "get_title"):
        getter = getattr(proxy, name, None)
        try:
            value = getter() if callable(getter) else ""
            if hasattr(value, "__await__"):
                value = await value
            values.append(value)
        except Exception:
            values.append("")
    return values


async def _tray_focus_app_async(widget, item):
    """Focus the most recent window of the SNI app after a forwarded click."""
    tokens = _tray_identity_tokens(*await _tray_item_identity(item))
    if not tokens:
        return
    qtile = getattr(widget, "qtile", None)
    windows = list(getattr(qtile, "windows_map", {}).values())
    screen = getattr(qtile, "current_screen", None)
    _tray_focus_window(qtile, _tray_pick_window(windows, tokens, screen))


def _tray_focus_app(widget, item):
    """Schedule T37 focus follow for a tray click; no item keeps plain Activate."""
    if item is None or getattr(widget, "qtile", None) is None:
        return
    from libqtile.utils import create_task

    create_task(_tray_focus_app_async(widget, item))


TrayStatusNotifierBase = extra.StatusNotifier if extra is not None else object


class TrayStatusNotifier(TrayStatusNotifierBase):
    """SNI tray hiding microphone icons, capped with an overflow popup (T87)."""

    def __init__(self, **config):
        self.order_path = str(config.pop("order_path", TRAY_ORDER_PATH))
        self.max_visible = int(config.pop("max_visible", 0) or 0)
        self._tray_order = _tray_load_order(self.order_path)
        self._tray_order_stamp = _TRAY_ORDER_UNSET
        self._tray_picked = None
        self._tray_popup = None
        super().__init__(**config)

    def _tray_items(self):
        try:
            return list(super().available_icons)
        except Exception:
            return []

    def _tray_ordered(self):
        """SNI items in persisted order; unknown ids keep arrival order.

        The order file is shared by every bar's tray, so it is re-read instead
        of trusting the copy loaded at init: a reorder on one screen shows on
        the other and a stale tray cannot overwrite it on its next place.
        Skip the read while (mtime_ns, size, inode) matches the last load.
        """
        stamp = _tray_order_signature(self.order_path)
        if stamp != getattr(self, "_tray_order_stamp", _TRAY_ORDER_UNSET):
            saved = _tray_load_order(self.order_path)
            self._tray_order_stamp = stamp
            if saved:
                self._tray_order = saved
        return _tray_apply_order(self._tray_items(), self._tray_order)

    def _tray_layout(self):
        """(visible, overflow, hidden) after the hide filter and slot cap."""
        return _tray_partition(self._tray_ordered(), self.max_visible)

    def _tray_slot(self, pos):
        """(kind, item) at bar coordinate pos: icon, overflow chevron or none."""
        visible, overflow, _hidden = self._tray_layout()
        count = len(visible) + (1 if overflow else 0)
        index = _tray_slot_at(pos, self.padding, self.icon_size, count)
        if index is None:
            return None, None
        if index < len(visible):
            return "icon", visible[index]
        return "overflow", None

    def _tray_place(self, source, target):
        """Move a picked icon into another's slot and persist the new order."""
        order = [_tray_item_id(item) for item in self._tray_ordered()]
        self._tray_order = _tray_move_order(
            order, _tray_item_id(source), _tray_item_id(target)
        )
        self._tray_order = _tray_prune_order(self._tray_order, self._tray_items())
        self._tray_picked = None
        _tray_save_order(self.order_path, self._tray_order)
        self._tray_order_stamp = _TRAY_ORDER_UNSET
        self.draw()

    def _tray_cancel_pick(self):
        """Drop a pick without moving anything (release outside, pointer left)."""
        if self._tray_picked is None:
            return
        self._tray_picked = None
        self.draw()

    def _tray_close_overflow(self):
        """Kill the overflow popup; True when a live one was closed.

        A popup that killed or hid itself (Escape, focus loss, hide timer)
        was already cleared by ``_tray_popup_closed``; a stale reference must
        not swallow the next chevron click.
        """
        popup, self._tray_popup = self._tray_popup, None
        if popup is None or getattr(popup, "_killed", False) or getattr(popup, "finalized", False):
            return False
        close_qtile_popup(popup)
        return True

    def _tray_popup_closed(self, popup):
        """Forget the overflow popup once it killed or hid itself."""
        if self._tray_popup is popup:
            self._tray_popup = None

    def _tray_show_overflow(self):
        """Open the popup above the bar, right-aligned to the tray (T87)."""
        if PopupGridLayout is None or TrayPopupRowBase is object:
            return False
        qtile = getattr(self, "qtile", None)
        bar = getattr(self, "bar", None)
        if qtile is None or bar is None:
            return False
        _visible, overflow, _hidden = self._tray_layout()
        if not overflow:
            return False
        rows = []
        for index, item in enumerate(overflow):
            try:
                icon = item.get_icon(TRAY_ICON_SIZE)
            except Exception:
                icon = None
            rows.append(
                TrayPopupRow(
                    icon=icon,
                    text=_tray_item_title(item),
                    row=index,
                    col=0,
                    font=getattr(self, "font", None) or PALETTE["FONT"],
                    fontsize=10,
                    foreground=getattr(self, "foreground", None) or PALETTE["FG"],
                    foreground_highlighted=getattr(self, "foreground", None)
                    or PALETTE["FG"],
                    highlight=PALETTE["BORDER"],
                    highlight_method="block",
                    mouse_callbacks={
                        "Button1": lambda item=item, row=index: self._tray_popup_click(
                            item, 1, row
                        ),
                        "Button3": lambda item=item, row=index: self._tray_popup_click(
                            item, 3, row
                        ),
                    },
                )
            )
        try:
            popup = TrayOverflowPopup(
                qtile,
                on_close=self._tray_popup_closed,
                rows=len(rows),
                cols=1,
                controls=rows,
                width=TRAY_POPUP_WIDTH,
                height=len(rows) * TRAY_ROW_HEIGHT + 12,
                margin=6,
                background=PALETTE["BAR_BG"],
                border=PALETTE["BORDER"],
                border_width=1,
                opacity=1,
                close_on_click=True,
                keyboard_navigation=True,
                initial_focus=None,
                hide_on_mouse_leave=True,
                hide_interval=0.25,
                hide_on_timeout=0,
            )
            width = float(getattr(popup, "width", TRAY_POPUP_WIDTH) or TRAY_POPUP_WIDTH)
            height = float(getattr(popup, "height", 100) or 100)
            right = (
                float(getattr(bar, "x", 0) or 0)
                + float(getattr(self, "offsetx", 0) or 0)
                + float(getattr(self, "width", 0) or 0)
            )
            popup_x, popup_y = menu_position(
                bar, qtile, right - width / 2.0, width, height
            )
            show_qtile_popup(popup, popup_x, popup_y, bar=bar)
        except Exception:
            logger.debug("tray overflow popup failed", exc_info=True)
            return False
        self._tray_popup = popup
        return True

    def _tray_popup_row_position(self, popup, row):
        """Global centre of an overflow row, for SNI and menu coordinates."""
        window = getattr(popup, "popup", None)
        base_x = int(getattr(window, "x", 0) or 0)
        base_y = int(getattr(window, "y", 0) or 0)
        controls = list(getattr(popup, "controls", None) or ())
        index = int(row)
        control = controls[index] if 0 <= index < len(controls) else None
        if control is None:
            return base_x + TRAY_POPUP_WIDTH // 2, base_y + TRAY_ROW_HEIGHT // 2
        return (
            base_x
            + int(getattr(control, "offsetx", 0) or 0)
            + int(getattr(control, "width", 0) or 0) // 2,
            base_y
            + int(getattr(control, "offsety", 0) or 0)
            + int(getattr(control, "height", 0) or 0) // 2,
        )

    def _tray_popup_click(self, item, button, row=0):
        """Overflow row click routes like the icon at the row's real position."""
        popup, self._tray_popup = self._tray_popup, None
        x, y = self._tray_popup_row_position(popup, row)
        self.selected_item = item
        if int(button) == 3 and self._tray_open_menu(item, x, y):
            return
        if _tray_forward_click(item, button, x, y) is not None and int(button) == 1:
            _tray_focus_app(self, item)

    @property
    def available_icons(self):
        shown, _hidden = _split_tray_items(self._tray_ordered())
        return shown

    def _tray_global_position(self, x, y):
        """Global screen position of a click the bar forwarded widget-local."""
        bar = getattr(self, "bar", None)
        if bar is None:
            return int(x), int(y)
        if getattr(bar, "horizontal", True):
            return (
                int(getattr(bar, "x", 0) or 0)
                + int(getattr(self, "offsetx", 0) or 0)
                + int(x),
                int(getattr(bar, "y", 0) or 0) + int(y),
            )
        return (
            int(getattr(bar, "x", 0) or 0) + int(x),
            int(getattr(bar, "y", 0) or 0)
            + int(getattr(self, "offsety", 0) or 0)
            + int(y),
        )

    def _tray_menu_position(self, x, y):
        """display_menu kwargs for a global click position.

        display_menu takes coordinates relative to the current screen for
        ``relative_to=1`` and places y itself from the bar side, so only the
        horizontal axis is overridden (the tray sits on a horizontal bar).
        """
        bar = getattr(self, "bar", None)
        screen = getattr(bar, "screen", None) if bar is not None else None
        if screen is None or not getattr(bar, "horizontal", True):
            return {}
        width = int(getattr(self, "menu_width", 200) or 200)
        border = int(getattr(self, "menu_border_width", 0) or 0)
        left = int(x) - int(getattr(screen, "x", 0) or 0) - width // 2
        max_left = int(getattr(screen, "width", 0) or 0) - width - 2 * border
        return {"x": min(max(left, 0), max(0, max_left))}

    def _tray_open_menu(self, item, x, y):
        """Start the qtile-extras DBusMenu for item; False when unavailable."""
        menu = getattr(item, "menu", None)
        if menu is None:
            return False
        from libqtile.utils import create_task

        create_task(self._tray_open_menu_async(item, menu, x, y))
        return True

    async def _tray_open_menu_async(self, item, menu, x, y):
        """Fetch and show the item's DBusMenu; SNI ContextMenu on failure.

        StatusNotifierItem.get_menu() runs the fetch in a task whose errors
        asyncio drops, so the same fetch is driven here to observe them.
        """
        fetch = getattr(menu, "_get_menu", None)
        parse = getattr(menu, "parse_menu", None)
        shown = False
        if callable(fetch) and callable(parse):
            task = asyncio.ensure_future(fetch(0))
            try:
                update_needed, _layout = await task
            except Exception:
                logger.debug("tray DBusMenu fetch failed", exc_info=True)
                update_needed = None
            if update_needed is not None:

                def show(menu_items):
                    nonlocal shown
                    if not menu_items:
                        return
                    self.display_menu(menu_items, **self._tray_menu_position(x, y))
                    shown = True

                try:
                    parse(0, show, task)
                except Exception:
                    logger.debug("tray DBusMenu display failed", exc_info=True)
        if not shown:
            _tray_forward_click(item, 3, x, y)

    def _tray_click_global(self, icon, button, x, y):
        """Forward a widget-local click with global coordinates; True if handled."""
        global_x, global_y = self._tray_global_position(x, y)
        forwarded = _tray_forward_click(
            icon,
            button,
            global_x,
            global_y,
            menu_callback=lambda target: self._tray_open_menu(
                target, global_x, global_y
            ),
        )
        return forwarded is not None

    def button_press(self, x, y, button):
        """Forward clicks to the SNI item; keep the old callback fallback."""
        was_open = self._tray_close_overflow()
        kind, icon = self._tray_slot(x if self.bar.horizontal else y)
        if kind == "overflow":
            if int(button) == 1 and not was_open:
                self._tray_show_overflow()
            return
        if kind == "icon" and int(button) == 1:
            picked = self._tray_picked
            if picked is None:
                self._tray_picked = icon
                self.draw()
                return
            if picked is not icon:
                self._tray_place(picked, icon)
                return
            self._tray_picked = None
            self.selected_item = icon
            if self._tray_click_global(icon, button, x, y):
                _tray_focus_app(self, icon)
            self.draw()
            return
        self.selected_item = icon if icon else None
        if icon is not None and self._tray_click_global(icon, button, x, y):
            if int(button) == 1:
                _tray_focus_app(self, icon)
            return
        callback = self.mouse_callbacks.get(f"Button{button}")
        if callback is not None:
            callback()

    def button_release(self, x, y, button):
        """Release over another icon commits a pick; over the pick it is a click.

        A release on dead space (padding, chevron, outside the widget after a
        drag) drops the pick instead of leaving it armed for the next click.
        """
        if int(button) != 1 or self._tray_picked is None:
            return
        picked = self._tray_picked
        kind, icon = self._tray_slot(x if self.bar.horizontal else y)
        if kind == "icon" and icon is not picked:
            self._tray_place(picked, icon)
            return
        if kind == "icon" and icon is picked:
            self._tray_picked = None
            self.selected_item = icon
            if self._tray_click_global(icon, 1, x, y):
                _tray_focus_app(self, icon)
            self.draw()
            return
        self._tray_cancel_pick()

    def mouse_leave(self, x, y):
        """Leaving the tray while an icon is picked cancels the pick.

        The bar forwards the release to the widget under the pointer, so a
        drag that ends outside this widget would never reach button_release
        and the pick would stay armed.
        """
        self._tray_cancel_pick()

    async def _config_async(self):
        await super()._config_async()
        if getattr(self, "_tray_hooked", False):
            return
        self._tray_hooked = True
        try:
            from libqtile.widget.helpers.status_notifier import host

            await host.start(on_item_added=self._tray_cache_identity)
        except Exception:
            logger.debug("tray identity cache hook failed", exc_info=True)

    def finalize(self):
        """Unregister the identity callback so reloads do not stack widgets."""
        if getattr(self, "_tray_hooked", False):
            try:
                from libqtile.widget.helpers.status_notifier import host

                host.unregister_callbacks(on_item_added=self._tray_cache_identity)
            except Exception:
                logger.debug("tray identity cache unhook failed", exc_info=True)
            self._tray_hooked = False
        super().finalize()

    def _tray_cache_identity(self, item):
        from libqtile.utils import create_task

        create_task(self._tray_cache_identity_async(item))

    async def _tray_cache_identity_async(self, item):
        item_id, title = await _tray_item_identity(item)
        if item_id:
            item._tray_id = item_id
        if title:
            item._tray_title = title
        bar = getattr(self, "bar", None)
        if bar is not None:
            try:
                bar.draw()
            except Exception:
                logger.debug("tray identity redraw failed", exc_info=True)

    def calculate_length(self):
        shown, _hidden = _split_tray_items(self._tray_ordered())
        visible, overflow = _tray_cap(shown, self.max_visible)
        if not visible and not overflow:
            return 0
        slots = len(visible) + (1 if overflow else 0)
        return slots * (self.icon_size + self.padding) + self.padding

    def draw(self):
        self.drawer.clear(self.background or self.bar.background)
        xoffset = self.padding
        yoffset = (self.bar.size - self.icon_size) // 2
        scaled_icon_size = int(self.icon_size * self.drawer.output_scale)
        visible, overflow, _hidden = self._tray_layout()
        for item in visible:
            icon = item.get_icon(scaled_icon_size)
            icon.resize(height=self.icon_size)
            if self.bar.horizontal:
                self._draw_icon(icon, xoffset, yoffset)
            else:
                self._draw_icon(icon, yoffset, xoffset)
            if item is self._tray_picked:
                self._tray_draw_pick(xoffset, yoffset)
            xoffset += self.icon_size + self.padding
        if overflow:
            self._tray_draw_chevron(xoffset, yoffset)
        self.draw_at_default_position()

    def _tray_draw_pick(self, x, y):
        """Outline the icon picked for reordering."""
        ctx = self.drawer.ctx
        ctx.save()
        ctx.set_line_width(1.5)
        self.drawer.set_source_rgb(getattr(self, "foreground", None) or PALETTE["FG"])
        ctx.rectangle(x - 1, y - 2, self.icon_size + 2, self.icon_size + 4)
        ctx.stroke()
        ctx.restore()

    def _tray_draw_chevron(self, x, y):
        """Draw the overflow '>' with lines, independent of the font."""
        ctx = self.drawer.ctx
        ctx.save()
        ctx.set_line_width(1.5)
        self.drawer.set_source_rgb(getattr(self, "foreground", None) or PALETTE["FG"])
        for index, (px, py) in enumerate(_tray_chevron_points(self.icon_size)):
            if index == 0:
                ctx.move_to(x + px, y + py)
            else:
                ctx.line_to(x + px, y + py)
        ctx.stroke()
        ctx.restore()


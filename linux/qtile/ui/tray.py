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
"""

try:  # pragma: no cover - qtile-extras is optional
    from qtile_extras import widget as extra
except Exception:  # pragma: no cover
    extra = None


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
    """Run an awaitable DBus call on Qtile's loop; sync fakes pass through."""
    if result is not None and hasattr(result, "__await__"):
        from libqtile.utils import create_task

        create_task(result)


def _tray_forward_click(item, button, x=0, y=0):
    """Forward a click to an SNI item; returns the action used or None.

    Prefers the item's DBus proxy with pointer coordinates and falls back to
    the item-level helpers so the qtile-extras context menu still opens when
    an app does not implement ContextMenu.
    """
    action = _tray_click_action(button)
    if item is None or action is None:
        return None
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
    """SNI tray hiding microphone icons; hidden icons are simply not drawn."""

    def _tray_items(self):
        try:
            return list(super().available_icons)
        except Exception:
            return []

    @property
    def available_icons(self):
        visible, _hidden = _split_tray_items(self._tray_items())
        return visible

    def button_press(self, x, y, button):
        """Forward clicks to the SNI item; keep the old callback fallback."""
        icon = self.find_icon_at_pos(x, y)
        self.selected_item = icon if icon else None
        if icon is not None and _tray_forward_click(icon, button, x, y) is not None:
            if int(button) == 1:
                _tray_focus_app(self, icon)
            return
        callback = self.mouse_callbacks.get(f"Button{button}")
        if callback is not None:
            callback()

    def calculate_length(self):
        visible, _hidden = _split_tray_items(self._tray_items())
        if not visible:
            return 0
        return len(visible) * (self.icon_size + self.padding) + self.padding

    def draw(self):
        self.drawer.clear(self.background or self.bar.background)
        xoffset = self.padding
        yoffset = (self.bar.size - self.icon_size) // 2
        scaled_icon_size = int(self.icon_size * self.drawer.output_scale)
        visible, _hidden = _split_tray_items(self._tray_items())
        for item in visible:
            icon = item.get_icon(scaled_icon_size)
            icon.resize(height=self.icon_size)
            if self.bar.horizontal:
                self._draw_icon(icon, xoffset, yoffset)
            else:
                self._draw_icon(icon, yoffset, xoffset)
            xoffset += self.icon_size + self.padding
        self.draw_at_default_position()

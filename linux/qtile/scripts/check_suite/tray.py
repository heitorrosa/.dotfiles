"""Tray filter, click, focus and overflow checks."""
import json
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

from .common import REPO
from .helpers import (
    _class_method_source,
    _combined_source,
    _literal_assignment,
    _read_source,
    _read_ui_source,
    _source_class,
    _source_function,
)


def tray_filter_problems(config_path=None, tray_path=None, bar_path=None):
    """Static checks for T91 per-SNI hide filter (no overflow menu)."""
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(
        source, _read_ui_source("tray.py", tray_path), _read_ui_source("bar.py", bar_path)
    )
    patterns = _literal_assignment(source, "TRAY_HIDE_PATTERNS")
    if not isinstance(patterns, (tuple, list)) or not patterns:
        problems.append("config.py missing TRAY_HIDE_PATTERNS hide list")
    else:
        lowered = [str(pattern).lower() for pattern in patterns]
        if not any(p == "mic" or "microphone" in p for p in lowered):
            problems.append("TRAY_HIDE_PATTERNS does not hide microphone icons")
    hidden_src = _source_function(source, "_tray_item_hidden")
    if hidden_src is None:
        problems.append("config.py missing _tray_item_hidden() filter")
    else:
        for token, label in (
            ("last_icon_name", "SNI icon name"),
            ("service", "SNI service"),
            ("path", "SNI path"),
            ("title", "SNI title"),
        ):
            if token not in hidden_src:
                problems.append(f"_tray_item_hidden missing {label} ({token})")
    class_src = _source_class(source, "TrayStatusNotifier")
    if class_src is None:
        problems.append("config.py missing TrayStatusNotifier SNI tray class")
    else:
        for method in ("available_icons", "button_press", "calculate_length", "draw"):
            if _class_method_source(source, "TrayStatusNotifier", method) is None:
                problems.append(f"TrayStatusNotifier missing {method}()")
        for method in (
            "hidden_icons",
            "_draw_overflow",
            "_overflow_at_pos",
            "_show_overflow_menu",
        ):
            if _class_method_source(source, "TrayStatusNotifier", method) is not None:
                problems.append(f"TrayStatusNotifier still has {method}()")
        press_src = _class_method_source(source, "TrayStatusNotifier", "button_press") or ""
        if "_tray_click_global" not in press_src or "mouse_callbacks" not in press_src:
            problems.append(
                "TrayStatusNotifier.button_press does not forward clicks and keep callbacks"
            )
        click_src = (
            _class_method_source(source, "TrayStatusNotifier", "_tray_click_global") or ""
        )
        if "_tray_forward_click" not in click_src:
            problems.append(
                "TrayStatusNotifier._tray_click_global does not forward clicks"
            )
        length_src = _class_method_source(
            source, "TrayStatusNotifier", "calculate_length"
        ) or ""
        if "_split_tray_items" not in length_src or "overflow_width" in length_src:
            problems.append(
                "TrayStatusNotifier.calculate_length does not size visible icons only"
            )
        draw_src = _class_method_source(source, "TrayStatusNotifier", "draw") or ""
        if "_draw_overflow" in draw_src or "draw_at_default_position" not in draw_src:
            problems.append(
                "TrayStatusNotifier.draw does not paint only the visible icons"
            )
    if not re.search(
        r"TrayStatusNotifierBase\s*=\s*extra\.StatusNotifier\s+if\s+extra\s+is\s+not\s+None\s+else\s+object",
        source,
    ):
        problems.append("TrayStatusNotifier does not subclass extra.StatusNotifier")
    notifier_src = _source_function(source, "_status_notifier") or ""
    if "TrayStatusNotifier(" not in notifier_src:
        problems.append("_status_notifier does not use filtered TrayStatusNotifier")
    if "widget.Systray(" not in notifier_src:
        problems.append("_status_notifier lost core widget.Systray fallback")
    return problems


def tray_filter_behavior_problems(config_path=None, tray_path=None):
    """Offline fake-SNI checks for T91 mic filtering."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(source, _read_ui_source("tray.py", tray_path))
    parts = []
    for name in ("_tray_item_hidden", "_split_tray_items"):
        body = _source_function(source, name)
        if body is None:
            return [f"config.py missing {name}() tray helper"]
        parts.append(body)
    patterns = _literal_assignment(source, "TRAY_HIDE_PATTERNS")
    if not isinstance(patterns, (tuple, list)):
        return ["config.py missing TRAY_HIDE_PATTERNS tuple/list"]
    ns = {"TRAY_HIDE_PATTERNS": tuple(patterns)}
    try:
        exec(compile("\n\n".join(parts), "<config.tray_filter>", "exec"), ns)
    except Exception as exc:
        return [f"cannot load tray filter helpers: {exc}"]

    class Item:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    mic = Item(
        last_icon_name="audio-input-microphone",
        service=":1.42",
        path="/StatusNotifierItem",
    )
    mic_gain = Item(last_icon_name="microphone-sensitivity-high")
    by_title = Item(title="Microphone")
    net = Item(last_icon_name="network-wireless-signal-excellent", service=":1.43")
    battery = Item(
        last_icon_name="battery-good",
        service="org.kde.StatusNotifierItem-123-1",
        path="/StatusNotifierItem",
    )
    problems = []
    try:
        visible, hidden = ns["_split_tray_items"]([mic, mic_gain, net, by_title, battery])
        if hidden != [mic, mic_gain, by_title]:
            problems.append(
                f"mic/SNI hide filter mismatch: hidden={len(hidden)} expected=3"
            )
        if visible != [net, battery]:
            problems.append(
                f"mic/SNI hide filter visible mismatch: visible={len(visible)} expected=2"
            )
        vis_all, hid_all = ns["_split_tray_items"]([mic, net], patterns=())
        if hid_all or vis_all != [mic, net]:
            problems.append("empty hide patterns do not disable tray filtering")
    except Exception as exc:
        problems.append(f"tray filter behavior raised: {exc}")
    return problems


def tray_click_problems(config_path=None, tray_path=None):
    """T35: offline fake-SNI checks for tray click forwarding."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(source, _read_ui_source("tray.py", tray_path))
    parts = []
    for name in ("_tray_click_action", "_tray_run", "_tray_forward_click"):
        body = _source_function(source, name)
        if body is None:
            return [f"config.py missing {name}() tray click helper"]
        parts.append(body)
    routes = _literal_assignment(source, "_TRAY_CLICK_ROUTES")
    if not isinstance(routes, dict):
        return ["config.py missing _TRAY_CLICK_ROUTES click map"]
    ns = {"_TRAY_CLICK_ROUTES": routes}
    try:
        exec(compile("\n\n".join(parts), "<config.tray_click>", "exec"), ns)
    except Exception as exc:
        return [f"cannot load tray click helpers: {exc}"]

    class Proxy:
        def __init__(self, log, methods):
            self.log = log
            self.methods = set(methods)

        def __getattr__(self, name):
            if name not in self.methods:
                raise AttributeError(name)

            def call(*args):
                self.log.append((name,) + args)

            return call

    class Item:
        def __init__(self, log, proxy_methods=None, item_methods=()):
            self.item = Proxy(log, proxy_methods) if proxy_methods is not None else None
            for name in item_methods:
                setattr(self, name, lambda *a, _n=name: log.append((_n,) + a))

    problems = []
    forward = ns["_tray_forward_click"]
    try:
        log = []
        item = Item(
            log,
            proxy_methods=("call_activate", "call_context_menu", "call_secondary_activate"),
        )
        if forward(item, 1, 7, 9) != "activate" or log != [("call_activate", 7, 9)]:
            problems.append(f"left click does not call Activate(x, y): {log}")
        log.clear()
        if forward(item, 3, 7, 9) != "context_menu" or log != [("call_context_menu", 7, 9)]:
            problems.append(f"right click does not call ContextMenu(x, y): {log}")
        log.clear()
        if forward(item, 2, 1, 2) != "secondary_activate" or log != [
            ("call_secondary_activate", 1, 2)
        ]:
            problems.append(f"middle click does not call SecondaryActivate(x, y): {log}")
        log.clear()
        fallback = Item(log, proxy_methods=("call_secondary_activate",))
        if forward(fallback, 3, 0, 0) != "context_menu" or log != [
            ("call_secondary_activate", 0, 0)
        ]:
            problems.append(f"right click does not fall back to SecondaryActivate: {log}")
        log.clear()
        legacy = Item(log, item_methods=("activate",))
        if forward(legacy, 1) != "activate" or log != [("activate",)]:
            problems.append(f"left click does not fall back to item.activate(): {log}")
        log.clear()
        menu = Item(log, item_methods=("show_menu",))
        if forward(menu, 3) != "context_menu" or log != [("show_menu",)]:
            problems.append(f"right click does not fall back to show_menu(): {log}")
        log.clear()
        opened = []
        dbus_item = Item(log, proxy_methods=("call_context_menu",))
        dbus_item.menu = object()
        if (
            forward(
                dbus_item,
                3,
                4,
                5,
                menu_callback=lambda target: opened.append(target) or True,
            )
            != "context_menu"
            or opened != [dbus_item]
            or log
        ):
            problems.append(f"right click does not prefer the DBusMenu path: {log}")
        log.clear()
        opened.clear()
        if (
            forward(
                dbus_item,
                3,
                4,
                5,
                menu_callback=lambda target: opened.append(target) or False,
            )
            != "context_menu"
            or log != [("call_context_menu", 4, 5)]
        ):
            problems.append(f"right click does not fall back when the menu fails: {log}")
        log.clear()
        no_menu = Item(log, proxy_methods=("call_context_menu",))
        if (
            forward(no_menu, 3, 1, 2, menu_callback=lambda target: True)
            != "context_menu"
            or log != [("call_context_menu", 1, 2)]
        ):
            problems.append("right click skips ContextMenu without a DBusMenu")
        log.clear()
        if forward(item, 9) is not None or log:
            problems.append("unknown mouse button is forwarded")
        if forward(None, 1) is not None:
            problems.append("missing tray item is forwarded")
    except Exception as exc:
        problems.append(f"tray click behavior raised: {exc}")
    return problems


def tray_focus_problems(config_path=None, tray_path=None):
    """T37: a tray click follows the app window; activation stays "smart"."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(source, _read_ui_source("tray.py", tray_path))
    problems = []
    if _literal_assignment(source, "focus_on_window_activation") != "smart":
        problems.append("focus_on_window_activation is not 'smart'")
    press_src = _class_method_source(source, "TrayStatusNotifier", "button_press") or ""
    if "_tray_focus_app" not in press_src:
        problems.append("TrayStatusNotifier.button_press does not focus the app window")
    parts = []
    for name in (
        "_tray_normalize",
        "_tray_identity_tokens",
        "_tray_window_names",
        "_tray_window_score",
        "_tray_window_rank",
        "_tray_pick_window",
        "_tray_focus_window",
    ):
        body = _source_function(source, name)
        if body is None:
            return problems + [f"config.py missing {name}() tray focus helper"]
        parts.append(body)
    match_min = _literal_assignment(source, "_TRAY_MATCH_MIN")
    if not isinstance(match_min, int):
        return problems + ["config.py missing _TRAY_MATCH_MIN"]
    ns = {"_TRAY_MATCH_MIN": match_min}
    try:
        exec(compile("\n\n".join(parts), "<config.tray_focus>", "exec"), ns)
    except Exception as exc:
        return problems + [f"cannot load tray focus helpers: {exc}"]

    class Group:
        def __init__(self, name="g", screen=None):
            self.name = name
            self.screen = screen
            self.focus_history = []
            self.focused = []

        def focus(self, win):
            self.focused.append(win)

    class Screen:
        def __init__(self, group):
            self.group = group
            self.switched = []

        def set_group(self, group):
            self.switched.append(group)

    class Window:
        def __init__(self, name, wm_class=(), group=None, minimized=False):
            self.name = name
            self.wm_class = wm_class
            self.group = group
            self.minimized = minimized
            self.urgent = True
            self.raised = 0
            if group is not None:
                group.focus_history.append(self)

        def get_wm_class(self):
            return self.wm_class

        def bring_to_front(self):
            self.raised += 1

    class Qtile:
        def __init__(self, screen, screens=None):
            self.current_screen = screen
            self.screens = list(screens) if screens is not None else [screen]
            self.focused_screens = []

        def focus_screen(self, index, warp=True):
            self.focused_screens.append(index)
            self.current_screen = self.screens[index]

    try:
        tokens = ns["_tray_identity_tokens"]("com.discord.libdiscord", "Discord Phoenix")
        if tokens != ["com.discord.libdiscord", "discord phoenix"]:
            problems.append(f"SNI identity tokens wrong: {tokens}")
        if ns["_tray_identity_tokens"]("", "ab"):
            problems.append("short/empty SNI identity tokens are not dropped")

        group3 = Group("3")
        discord = Window(
            "Discord chat", ("com.discord.libdiscord", "com.discord.libdiscord"), group3
        )
        firefox = Window("YouTube", ("Navigator", "firefox"), Group("1"))
        if ns["_tray_window_score"](discord, tokens) != 2:
            problems.append("Discord window does not match its SNI Id")
        if ns["_tray_window_score"](firefox, tokens):
            problems.append("unrelated window matches Discord identity")
        firefox_tokens = ns["_tray_identity_tokens"]("firefox", "Firefox")
        if ns["_tray_window_score"](firefox, firefox_tokens) != 2:
            problems.append("Firefox window does not match its SNI Id")

        older = Window("Discord old", ("com.discord.libdiscord",), group3)
        group3.focus_history = [discord, older]
        if ns["_tray_pick_window"]([older, discord], tokens) is not older:
            problems.append("multiple app windows: most recent is not picked")
        newest = Window("Discord new", ("com.discord.libdiscord",), group3)
        group3.focus_history = []
        if ns["_tray_pick_window"]([older, discord, newest], tokens) is not newest:
            problems.append("multiple app windows: newest fallback is not picked")
        browser = Window("Discord - Chromium", ("chromium",), group3)
        group3.focus_history = [discord, browser]
        if ns["_tray_pick_window"]([discord, browser], tokens) is not discord:
            problems.append("title substring match outranks the app's own window")
        if ns["_tray_pick_window"]([Window("loose", ("discord",))], tokens) is not None:
            problems.append("window without group is picked")
        screen_a = Screen(Group("1"))
        screen_b = Screen(group3)
        screen_a.group.screen = screen_a
        group3.screen = screen_b
        near = Window("Discord near", ("com.discord.libdiscord",), screen_a.group)
        far = Window("Discord far", ("com.discord.libdiscord",), group3)
        group3.focus_history = [older, far]
        screen_a.group.focus_history = [near]
        if ns["_tray_pick_window"]([far, near], tokens, screen_a) is not near:
            problems.append("window on the current screen is not preferred")
        if ns["_tray_pick_window"]([far, near], tokens) is not far:
            problems.append("most recent window is not preferred without a screen")
        if ns["_tray_pick_window"]([Window("zzz", ("zzz",), Group("x"))], tokens) is not None:
            problems.append("non-matching window is picked")

        current = Screen(Group("1"))
        group3.screen = Screen(group3)
        qtile = Qtile(current, [current, group3.screen])
        target = Window("Discord", ("com.discord.libdiscord",), group3, minimized=True)
        if not ns["_tray_focus_window"](qtile, target):
            problems.append("focus window failed")
        if target.minimized or target.urgent or target.raised != 1:
            problems.append(
                "focus window did not restore/raise: "
                f"minimized={target.minimized} urgent={target.urgent} "
                f"raised={target.raised}"
            )
        if qtile.focused_screens != [1] or group3.focused != [target]:
            problems.append(
                "focus window did not switch to the window's screen: "
                f"screens={qtile.focused_screens} focused={group3.focused}"
            )
        if current.switched:
            problems.append("focus window moved the group onto the current screen")
        hidden_group = Group("hidden")
        hidden = Window("Discord hidden", ("com.discord.libdiscord",), hidden_group)
        hidden_qtile = Qtile(current)
        if not ns["_tray_focus_window"](hidden_qtile, hidden):
            problems.append("hidden group focus failed")
        if current.switched != [hidden_group] or hidden_group.focused != [hidden]:
            problems.append("hidden group was not shown on the current screen")
        same_group = Group("same")
        same_screen = Screen(same_group)
        same_group.screen = same_screen
        same_win = Window("Discord same", ("com.discord.libdiscord",), same_group)
        same_qtile = Qtile(same_screen)
        if not ns["_tray_focus_window"](same_qtile, same_win):
            problems.append("same-screen focus failed")
        if same_qtile.focused_screens or same_screen.switched:
            problems.append("same-screen focus switched screens or groups")
        if same_group.focused != [same_win]:
            problems.append("same-screen focus did not focus the window")
        if ns["_tray_focus_window"](qtile, None):
            problems.append("focusing None succeeded")
    except Exception as exc:
        problems.append(f"tray focus behavior raised: {exc}")
    return problems


def tray_overflow_problems(config_path=None, tray_path=None, bar_path=None):
    """T87: capped tray, overflow popup, persisted order and press/release reorder."""
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(
        source, _read_ui_source("tray.py", tray_path), _read_ui_source("bar.py", bar_path)
    )
    cap = _literal_assignment(source, "TRAY_MAX_VISIBLE")
    if not isinstance(cap, int) or cap < 1:
        problems.append("config.py missing TRAY_MAX_VISIBLE int cap")
    notifier_src = _source_function(source, "_status_notifier") or ""
    if "max_visible=TRAY_MAX_VISIBLE" not in notifier_src:
        problems.append("_status_notifier does not pass max_visible")
    for name in (
        "_tray_item_id",
        "_tray_cap",
        "_tray_partition",
        "_tray_apply_order",
        "_tray_prune_order",
        "_tray_move_order",
        "_tray_slot_at",
        "_tray_load_order",
        "_tray_save_order",
    ):
        if _source_function(source, name) is None:
            problems.append(f"config.py missing {name}() tray helper")
    for method in ("_tray_show_overflow", "_tray_close_overflow", "button_release"):
        if _class_method_source(source, "TrayStatusNotifier", method) is None:
            problems.append(f"TrayStatusNotifier missing {method}()")
    release_src = _class_method_source(source, "TrayStatusNotifier", "button_release") or ""
    if "_tray_cancel_pick(" not in release_src:
        problems.append("button_release does not cancel a pick on dead space")
    leave_src = _class_method_source(source, "TrayStatusNotifier", "mouse_leave") or ""
    if "_tray_cancel_pick(" not in leave_src:
        problems.append("mouse_leave does not cancel a pick")
    ordered_src = _class_method_source(source, "TrayStatusNotifier", "_tray_ordered") or ""
    if "_tray_load_order(" not in ordered_src:
        problems.append("_tray_ordered does not re-read the shared order file")
    press_src = _class_method_source(source, "TrayStatusNotifier", "button_press") or ""
    if "_tray_slot(" not in press_src or "_tray_show_overflow(" not in press_src:
        problems.append("button_press does not hit-test slots or open the overflow")
    draw_src = _class_method_source(source, "TrayStatusNotifier", "draw") or ""
    if "_tray_draw_chevron(" not in draw_src:
        problems.append("draw does not paint the overflow chevron")
    place_src = _class_method_source(source, "TrayStatusNotifier", "_tray_place") or ""
    if "_tray_save_order(" not in place_src:
        problems.append("_tray_place does not persist the order")
    popup_src = (
        _class_method_source(source, "TrayStatusNotifier", "_tray_show_overflow") or ""
    )
    if "TrayOverflowPopup(" not in popup_src:
        problems.append("_tray_show_overflow does not build the popup")
    close_src = (
        _class_method_source(source, "TrayStatusNotifier", "_tray_close_overflow") or ""
    )
    if "_killed" not in close_src:
        problems.append("_tray_close_overflow does not ignore dead popups")
    popup_click_src = (
        _class_method_source(source, "TrayStatusNotifier", "_tray_popup_click") or ""
    )
    if "_tray_popup_row_position" not in popup_click_src:
        problems.append("_tray_popup_click does not use the row position")
    menu_src = (
        _class_method_source(source, "TrayStatusNotifier", "_tray_open_menu_async") or ""
    )
    if "_get_menu" not in menu_src or "_tray_forward_click" not in menu_src:
        problems.append("_tray_open_menu_async does not observe the menu or fall back")
    finalize_src = _class_method_source(source, "TrayStatusNotifier", "finalize") or ""
    if "unregister_callbacks" not in finalize_src or "_tray_cache_identity" not in finalize_src:
        problems.append("finalize does not unregister the identity cache callback")
    save_src = _source_function(source, "_tray_save_order") or ""
    if "os.replace" not in save_src:
        problems.append("_tray_save_order does not rename the temp file into place")
    if re.search(r"target\.write_text", save_src):
        problems.append("_tray_save_order still writes the order file in place")
    parts = []
    for name in (
        "_tray_item_hidden",
        "_split_tray_items",
        "_tray_item_id",
        "_tray_cap",
        "_tray_partition",
        "_tray_apply_order",
        "_tray_prune_order",
        "_tray_move_order",
        "_tray_slot_at",
        "_tray_load_order",
        "_tray_save_order",
    ):
        body = _source_function(source, name)
        if body is None:
            return problems + [f"config.py missing {name}() tray helper"]
        parts.append(body)
    patterns = _literal_assignment(source, "TRAY_HIDE_PATTERNS")
    ns = {
        "TRAY_HIDE_PATTERNS": tuple(patterns or ()),
        "json": json,
        "os": os,
        "Path": Path,
        "logger": SimpleNamespace(debug=lambda *a, **k: None),
    }
    try:
        exec(compile("\n\n".join(parts), "<config.tray_overflow>", "exec"), ns)
    except Exception as exc:
        return problems + [f"cannot load tray overflow helpers: {exc}"]

    class Item:
        def __init__(self, item_id, **kwargs):
            self._tray_id = item_id
            self.__dict__.update(kwargs)

    a, b, c, d = Item("a"), Item("b"), Item("c"), Item("d")
    try:
        if ns["_tray_cap"]([a, b, c, d], 4) != ([a, b, c, d], []):
            problems.append("tray cap trims a tray that fits")
        visible, overflow = ns["_tray_cap"]([a, b, c, d, Item("e")], 4)
        if visible != [a, b, c] or len(overflow) != 2:
            problems.append("tray cap does not reserve the chevron slot")
        if ns["_tray_cap"]([a, b, c], 0)[0] != [a, b, c]:
            problems.append("tray cap 0 does not disable the cap")
        if ns["_tray_apply_order"]([a, b, c], ["c", "a"]) != [c, a, b]:
            problems.append("tray order does not apply the saved order")
        if ns["_tray_apply_order"]([a, b], ["stale"]) != [a, b]:
            problems.append("tray order drops unknown ids incorrectly")
        if ns["_tray_prune_order"](["stale", "b", "a", "b"], [a, b, c]) != [
            "b",
            "a",
            "c",
        ]:
            problems.append("tray order prune keeps stale or drops new ids")
        if ns["_tray_move_order"](["a", "b", "c"], "c", "a") != ["c", "a", "b"]:
            problems.append("tray move does not shift the order")
        if ns["_tray_move_order"](["a", "b", "c"], "a", "b") != ["b", "a", "c"]:
            problems.append("tray move onto the next icon does not take its slot")
        if ns["_tray_move_order"](["a", "b", "c"], "b", "c") != ["a", "c", "b"]:
            problems.append("tray move onto the last icon does not take its slot")
        slot = ns["_tray_slot_at"]
        if slot(3, 3, 16, 3) != 0 or slot(22, 3, 16, 3) != 1:
            problems.append("tray slot hit-test misses icons")
        if slot(2, 3, 16, 3) is not None or slot(60, 3, 16, 3) is not None:
            problems.append("tray slot hit-test hits dead space")
        if slot(19, 3, 16, 3) != 1 or slot(21, 3, 16, 3) != 1:
            problems.append("tray slot hit-test does not give a gap to the next icon")
        if slot(57, 3, 16, 3) is not None:
            problems.append("tray slot hit-test hits the trailing padding")
        mic = Item("m", last_icon_name="audio-input-microphone")
        vis, over, hid = ns["_tray_partition"]([mic, a, b, c, d], 3)
        if vis != [a, b] or over != [c, d] or hid != [mic]:
            problems.append("tray partition mixes hidden, visible and overflow")
        with tempfile.TemporaryDirectory() as td:
            order_path = Path(td) / "tray.json"
            if not ns["_tray_save_order"](order_path, ["b", "a"]):
                problems.append("tray order save reported failure")
            if ns["_tray_load_order"](order_path) != ["b", "a"]:
                problems.append("tray order round-trip lost ids")
            if [p.name for p in Path(td).iterdir() if p.name != "tray.json"]:
                problems.append("tray order save left its temp file")
            saved_os = ns["os"]

            class FailingOS:
                @staticmethod
                def replace(*args):
                    raise OSError("boom")

            ns["os"] = FailingOS
            try:
                ok = ns["_tray_save_order"](order_path, ["c"])
            finally:
                ns["os"] = saved_os
            if ok is not False:
                problems.append("tray order save claims success after a failed rename")
            if ns["_tray_load_order"](order_path) != ["b", "a"]:
                problems.append("failed tray order save corrupted the saved order")
            if [p.name for p in Path(td).iterdir() if p.name != "tray.json"]:
                problems.append("failed tray order save left its temp file")
    except Exception as exc:
        problems.append(f"tray overflow behavior raised: {exc}")
    return problems

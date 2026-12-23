"""Bar, pill bar and fullscreen bar checks."""
import ast
import importlib.util
import math
import re
from pathlib import Path
from types import SimpleNamespace

from .common import BAR_CONFIG, REPO
from .helpers import (
    _class_defaults,
    _class_method_source,
    _combined_source,
    _config_module,
    _numeric_call_value,
    _read_source,
    _read_ui_source,
    _source_class,
    _source_function,
    config_bar_auto_hide,
)
from .logic import effective_hover_scale


def bar_layout_problems(
    config_path=None, battery_path=None, network_path=None, bar_path=None
):
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(
        source,
        _read_ui_source("bar.py", bar_path),
        _read_ui_source("battery.py", battery_path),
        _read_ui_source("network.py", network_path),
    )
    if not re.search(r"(?m)^class\s+FloatingPillBar\s*\(\s*bar\.Bar\s*\)\s*:", source):
        problems.append("config.py missing FloatingPillBar(bar.Bar) floating pill class")
    _auto_enabled, auto_problems = config_bar_auto_hide(config_path)
    problems.extend(auto_problems)
    pill_cls = _source_class(source, "FloatingPillBar") or ""
    for token in ("pill_background", "pill_border", "pill_inset_x", "pill_radius", "auto_hide"):
        if token not in pill_cls:
            problems.append(f"FloatingPillBar missing {token} default")
    body = _source_function(source, "_make_bar") or ""
    if not body:
        problems.append("config.py missing _make_bar() builder")
    for token in (
        "widget.Spacer(",
        "FloatingPillBar(",
        "_groupbox()",
        "TaskList(",
        "_status_notifier()",
        "_volume_widget()",
        "_battery()",
    ):
        if token not in body:
            problems.append(f"_make_bar missing {token}")
    if "_network()" in body:
        problems.append(
            "_make_bar still builds the removed built-in network widget (_network())"
        )
    if body:
        if not re.search(r"FloatingPillBar\([^)]*\bbackground\s*=\s*TRANSPARENT", body):
            problems.append("_make_bar floating pill bar is not transparent")
        if not re.search(r"FloatingPillBar\([^)]*\breserve\s*=\s*False", body):
            problems.append("_make_bar floating pill bar must set reserve=False")
        if not re.search(r"FloatingPillBar\(\s*widgets\s*,\s*44\b", body):
            problems.append("_make_bar floating pill bar height must be 44")
        for role in ("lead", "gap1", "gap2", "trail"):
            if f'_pill_role = "{role}"' not in body:
                problems.append(f"_make_bar missing pill spacer role {role}")
        wl_match = re.search(r"(?ms)^    widgets\s*=\s*\[(.*?)^    \]", body)
        widget_list = wl_match.group(1) if wl_match else body
        positions = {}
        for token in (
            "_groupbox()",
            "TaskList(",
            "_status_notifier()",
            "_volume_widget()",
            "_battery()",
            "widget.Clock(",
        ):
            if token in widget_list:
                positions[token] = widget_list.index(token)
        clock_pos = positions.get("widget.Clock(")
        if clock_pos is None:
            clock_assign = re.search(
                r"(?m)^    ([A-Za-z_]\w*)\s*=\s*widget\.Clock\(",
                body,
            )
            if clock_assign:
                clock_ref = re.search(
                    r"(?m)^\s*" + re.escape(clock_assign.group(1)) + r"\s*,",
                    widget_list,
                )
                if clock_ref:
                    clock_pos = clock_ref.start()
        if (
            "_groupbox()" in positions
            and "TaskList(" in positions
            and positions["_groupbox()"] > positions["TaskList("]
        ):
            problems.append("workspaces/groupbox must be left of centered tasklist")
        right_cluster = (
            "_status_notifier()",
            "_volume_widget()",
            "_battery()",
        )
        for token in right_cluster:
            if (
                token in positions
                and "TaskList(" in positions
                and positions[token] < positions["TaskList("]
            ):
                problems.append(f"{token} must be right of centered tasklist")
        if "widget.Clock(" not in body:
            problems.append("_make_bar missing widget.Clock(")
        elif all(token in positions for token in right_cluster):
            if [positions[token] for token in right_cluster] != sorted(
                positions[token] for token in right_cluster
            ):
                problems.append(
                    "right cluster order must be StatusNotifier, volume, battery"
                )
            if clock_pos is None or clock_pos < max(
                positions[token] for token in right_cluster
            ):
                problems.append(
                    "Clock must be last after StatusNotifier/volume/battery"
                )
    if not re.search(r"Screen\(\s*bottom\s*=\s*_make_bar\(\)\s*\)", source):
        problems.append("config.py does not place the bar on Screen(bottom=_make_bar())")
    volume_body = _source_function(source, "_volume_widget") or ""
    if volume_body:
        if "volume_enabled=True" not in volume_body:
            problems.append("_volume_widget is not volume-enabled")
        if "show_labels=False" not in volume_body:
            problems.append("_volume_widget must be icon-only (show_labels=False)")
    battery_cls = _source_class(source, "SysBattery") or ""
    if battery_cls:
        if "textlayout(glyph" not in battery_cls:
            problems.append("SysBattery does not draw icon glyph (icon-only battery)")
        if re.search(r"textlayout\(\s*text\b", battery_cls):
            problems.append("SysBattery draws text instead of icon-only glyph")
    network_cls = _source_class(source, "SysNetwork") or ""
    if not network_cls:
        problems.append("config.py missing SysNetwork sysfs network widget")
    else:
        if "textlayout(glyph" not in network_cls:
            problems.append("SysNetwork does not draw icon glyph (icon-only network)")
        if re.search(r"textlayout\(\s*text\b", network_cls):
            problems.append("SysNetwork draws text instead of icon-only glyph")
        for token in ("/sys/class/net", "wireless", "operstate", "offline"):
            if token not in network_cls:
                problems.append(f"SysNetwork missing {token} detection/fallback")
    return problems


def bar_poll_problems(
    config_path=None, battery_path=None, network_path=None, bar_path=None
):
    """Validate event-driven FloatingPillBar auto-hide and lower-rate bar widgets."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(
        source,
        _read_ui_source("bar.py", bar_path),
        _read_ui_source("battery.py", battery_path),
        _read_ui_source("network.py", network_path),
    )
    problems = []
    defaults = _class_defaults(source, "FloatingPillBar", attr_name="EXTRA_DEFAULTS")
    for removed in ("poll_interval", "idle_poll_interval", "approach_zone"):
        if removed in defaults:
            problems.append(f"FloatingPillBar still defines pointer-poll default {removed}")
    hot = defaults.get("hot_zone")
    if not isinstance(hot, (int, float)) or hot <= 0:
        problems.append("FloatingPillBar hot_zone must be a positive number")
    cls = _source_class(source, "FloatingPillBar") or ""
    for token, label in (
        ("process_pointer_enter", "pointer enter reveal"),
        ("process_pointer_leave", "pointer leave scheduling"),
        ("call_later", "hide scheduling"),
        ("window.place(", "mapped-window placement"),
        ("_refresh_poll_widgets", "reveal widget refresh"),
        ("widget_base.InLoopPollText", "poll-widget refresh filter"),
        ("force_update()", "immediate widget refresh"),
    ):
        if token not in cls:
            problems.append(f"FloatingPillBar missing {label} ({token})")
    if "get_mouse_position" in cls:
        problems.append("FloatingPillBar still polls the pointer (get_mouse_position)")
    body = _source_function(source, "_make_bar") or ""
    clock_start = body.find("widget.Clock(")
    if clock_start < 0:
        problems.append("_make_bar missing widget.Clock(")
    else:
        clock_snip = body[clock_start:clock_start + 700]
        clock_interval = _numeric_call_value(clock_snip, "update_interval")
        if clock_interval != 60:
            problems.append(
                f"widget.Clock update_interval={clock_interval!r} != 60 (minute-aligned T107)"
            )
        if "%S" in clock_snip.split("update_interval", 1)[0]:
            problems.append("widget.Clock format must not show seconds with 60s polling")
    for fn_name, cls_name, minimum in (
        (None, "SysNetwork", 30.0),
        ("_battery", "SysBattery", 60.0),
    ):
        if fn_name is not None:
            fn = _source_function(source, fn_name) or ""
            value = _numeric_call_value(fn, "update_interval")
            if value is None or value < minimum:
                problems.append(
                    f"{fn_name} update_interval={value!r} < {minimum:g} (T107 lower-rate)"
                )
        widget_cls = _source_class(source, cls_name) or ""
        default_match = re.search(
            r'setdefault\(\s*"update_interval"\s*,\s*([0-9]+(?:\.[0-9]+)?)\s*\)',
            widget_cls,
        )
        default_value = float(default_match.group(1)) if default_match else None
        if default_value is None or default_value < minimum:
            problems.append(
                f"{cls_name} default update_interval={default_value!r} < {minimum:g} (T107 lower-rate)"
            )
    return problems


def _pill_harness(cfg):
    """Bare FloatingPillBar with fake window/drawer/qtile for offline behavior checks."""
    calls, handles = [], []
    pill = object.__new__(cfg.FloatingPillBar)
    defaults = {name: value for name, value, _desc in pill.EXTRA_DEFAULTS}
    for name, value in defaults.items():
        setattr(pill, name, value)
    pill.height, pill.width = 44, 1920
    pill.x, pill.y = 0, 1042
    pill.horizontal, pill.size, pill.border_width = True, 44, [0, 0, 0, 0]
    pill.widgets, pill._has_cursor = [], None
    pill._hidden, pill._hide_handle, pill._finalized = False, None, False

    def call_later(delay, callback):
        handle = SimpleNamespace(
            delay=float(delay), callback=callback, cancelled=False, fired=False
        )
        handle.cancel = lambda: setattr(handle, "cancelled", True)
        handles.append(handle)
        return handle

    pill.qtile = SimpleNamespace(call_later=call_later)
    pill.window = SimpleNamespace(place=lambda *args: calls.append(("place",) + args))
    pill.drawer = SimpleNamespace(
        clear_rect=lambda *args: calls.append(("clear",) + args),
        draw=lambda *args: calls.append(("flush",) + args),
    )
    pill.set_layer = lambda: calls.append(("layer",))
    pill.draw = lambda: calls.append(("draw",))
    pill._refresh_poll_widgets = lambda: calls.append(("refresh",))
    return pill, handles, calls


def _run_pill_slide(pill, handles, calls, clock, limit=200):
    """Drive FloatingPillBar slide frames on a fake clock; returns placed y values."""
    placed = []
    for _ in range(limit):
        pending = [
            h
            for h in handles
            if not h.cancelled
            and not getattr(h, "fired", False)
            and h.delay == pill.SLIDE_FRAME_INTERVAL
        ]
        if not pending:
            break
        clock[0] += pill.SLIDE_FRAME_INTERVAL * 1000.0
        before = len(calls)
        pending[-1].fired = True
        pending[-1].callback()
        placed.extend(entry[2] for entry in calls[before:] if entry[0] == "place")
    return placed


def bar_autohide_behavior_problems(config_path=None):
    """T10: exercise FloatingPillBar hide/reveal offline instead of regex-pinning it."""
    try:
        cfg = _config_module(config_path)
    except Exception as exc:
        return [f"cannot import config.py offline: {exc}"]
    problems = []
    defaults = {name: value for name, value, _desc in cfg.FloatingPillBar.EXTRA_DEFAULTS}
    if defaults.get("auto_hide") is not True:
        problems.append(f"FloatingPillBar auto_hide={defaults.get('auto_hide')!r} != True")
    for removed in ("poll_interval", "idle_poll_interval", "approach_zone"):
        if removed in defaults:
            problems.append(f"FloatingPillBar still defines {removed}")
    clock = [0.0]
    real_clock = cfg.ui_tween.monotonic_ms
    cfg.ui_tween.monotonic_ms = lambda: clock[0]
    try:
        pill, handles, calls = _pill_harness(cfg)
        height, hot = pill.height, int(pill.hot_zone)
        span = height - hot
        shown_y, hidden_y = pill.y, pill.y + span

        # pointer leave schedules exactly one hide; enter cancels it
        pill.process_pointer_leave(0, 0)
        if len(handles) != 1 or handles[0].delay != defaults["hide_delay"]:
            problems.append("pointer leave does not schedule exactly one hide")
        pill.process_pointer_enter(0, 0)
        if not handles[0].cancelled or pill._hide_handle is not None:
            problems.append("pointer enter does not cancel the pending hide")

        # hide slides down: monotonic y, intermediate offsets, exact end
        pill.process_pointer_leave(0, 0)
        handles[-1].fired = True
        handles[-1].callback()
        if pill._hidden:
            problems.append("hide marked the bar hidden before the slide finished")
        ys = _run_pill_slide(pill, handles, calls, clock)
        if not ys or ys != sorted(ys):
            problems.append(f"hide slide y is not monotonic: {ys[:6]}")
        if not any(shown_y < y < hidden_y for y in ys):
            problems.append(f"hide slide never placed an intermediate y: {ys[:6]}")
        if not ys or ys[-1] != hidden_y:
            problems.append(f"hide slide ended at {ys[-1:] or None} != {hidden_y}")
        if pill._hidden is not True:
            problems.append("hide callback did not hide the bar")
        if ("place", 0, hidden_y, 1920, height, 0, None) not in calls:
            problems.append("hide did not shift the window down by height-hot_zone")
        if (pill.y + height) - hidden_y != hot:
            problems.append("hidden offset leaves dock pixels above the hot zone")
        if ("clear", 0, 0, 1920, hot) not in calls:
            problems.append("hide did not clear the visible hot strip")
        if ("flush", 0, 0, 1920, hot) not in calls:
            problems.append("hide did not flush the cleared hot strip to the window")
        scheduled = len(handles)
        pill.process_pointer_leave(0, 0)
        if len(handles) != scheduled:
            problems.append("hidden bar rescheduled a hide")

        # reveal slides up to the exact shown y, then applies its side effects
        calls.clear()
        pill.process_pointer_enter(0, 0)
        if pill._hidden is not False:
            problems.append("pointer enter did not reveal the bar")
        ys = _run_pill_slide(pill, handles, calls, clock)
        if not ys or ys != sorted(ys, reverse=True) or ys[-1] != shown_y:
            problems.append(f"reveal slide y is not descending to {shown_y}: {ys[:6]}")
        if not any(shown_y < y < hidden_y for y in ys):
            problems.append(f"reveal slide never placed an intermediate y: {ys[:6]}")
        for entry in (("layer",), ("refresh",), ("draw",)):
            if entry not in calls:
                problems.append(f"reveal missing {entry[0]}")

        # a pointer enter mid-hide reverses the same tween instead of jumping
        pill.process_pointer_leave(0, 0)
        handles[-1].fired = True
        handles[-1].callback()
        clock[0] += pill.SLIDE_FRAME_INTERVAL * 1000.0
        pending = [
            h for h in handles
            if not h.cancelled and not h.fired and h.delay == pill.SLIDE_FRAME_INTERVAL
        ]
        pending[-1].fired = True
        pending[-1].callback()
        slide = pill._slide
        before_y = [entry[2] for entry in calls if entry[0] == "place"][-1]
        pill.process_pointer_enter(0, 0)
        if pill._slide is not slide or pill._slide_target_hidden:
            problems.append("pointer enter did not reverse the running hide tween")
        clock[0] += pill.SLIDE_FRAME_INTERVAL * 1000.0
        pending = [
            h for h in handles
            if not h.cancelled and not h.fired and h.delay == pill.SLIDE_FRAME_INTERVAL
        ]
        pending[-1].fired = True
        pending[-1].callback()
        after_y = [entry[2] for entry in calls if entry[0] == "place"][-1]
        if not shown_y <= after_y <= before_y:
            problems.append(f"reversed hide jumped: {before_y} -> {after_y}")
        _run_pill_slide(pill, handles, calls, clock)
        if pill._hidden is not False:
            problems.append("reversed hide did not end shown")

        # pointer leaves during a show: the hide request reverses the show
        pill.process_pointer_leave(0, 0)
        handles[-1].fired = True
        handles[-1].callback()
        _run_pill_slide(pill, handles, calls, clock)
        pill.process_pointer_enter(0, 0)
        clock[0] += pill.SLIDE_FRAME_INTERVAL * 1000.0
        pending = [
            h for h in handles
            if not h.cancelled and not h.fired and h.delay == pill.SLIDE_FRAME_INTERVAL
        ]
        pending[-1].fired = True
        pending[-1].callback()
        slide = pill._slide
        pill.process_pointer_leave(0, 0)
        handles[-1].fired = True
        handles[-1].callback()
        if pill._slide is not slide or not pill._slide_target_hidden:
            problems.append("hide request did not reverse the running show tween")
        ys = _run_pill_slide(pill, handles, calls, clock)
        if pill._hidden is not True or not ys or ys[-1] != hidden_y:
            problems.append("reversed show did not end hidden at the hot-zone offset")

        # ANIMATION_SCALE=0 snaps in one step, exactly like the instant path
        scale = cfg.ui_tween.ANIMATION_SCALE
        cfg.ui_tween.ANIMATION_SCALE = 0
        try:
            pill.process_pointer_enter(0, 0)
            if pill._hidden is not False:
                problems.append("scale 0 reveal did not snap shown")
            calls.clear()
            pill.process_pointer_leave(0, 0)
            handles[-1].fired = True
            handles[-1].callback()
            if pill._hidden is not True:
                problems.append("scale 0 hide did not snap hidden")
            placed = [entry[2] for entry in calls if entry[0] == "place"]
            if placed != [hidden_y]:
                problems.append(f"scale 0 hide placed {placed} != [{hidden_y}] in one step")
        finally:
            cfg.ui_tween.ANIMATION_SCALE = scale
    except Exception as exc:
        problems.append(f"auto-hide behavior raised: {exc!r}")
    finally:
        cfg.ui_tween.monotonic_ms = real_clock
    return problems


def fullscreen_bar_problems(config_path=None):
    """T76: the bar hides under the FOCUSED fullscreen window and restores."""
    try:
        cfg = _config_module(config_path)
    except Exception as exc:
        return [f"cannot import config.py offline: {exc}"]
    problems = []
    pill, handles, calls = _pill_harness(cfg)
    clock = [0.0]
    real_clock = cfg.ui_tween.monotonic_ms
    cfg.ui_tween.monotonic_ms = lambda: clock[0]
    win = SimpleNamespace(fullscreen=False)
    other = SimpleNamespace(fullscreen=False)
    group = SimpleNamespace(windows=[win, other], current_window=win)
    pill.screen = SimpleNamespace(group=group)
    pill._fullscreen_hidden = False
    try:
        if pill._fullscreen_active():
            problems.append("fullscreen predicate true without a fullscreen window")
        win.fullscreen = True
        if not pill._fullscreen_active():
            problems.append("fullscreen predicate misses a fullscreen window")
        group.current_window = other
        if pill._fullscreen_active():
            problems.append("fullscreen predicate follows an unfocused window")
        group.current_window = win
        pill._sync_fullscreen()
        _run_pill_slide(pill, handles, calls, clock)
        if pill._hidden is not True or pill._fullscreen_hidden is not True:
            problems.append("fullscreen did not hide the bar")
        pill.process_pointer_enter(0, 0)
        _run_pill_slide(pill, handles, calls, clock)
        if pill._hidden is not True:
            problems.append("pointer enter revealed the bar under a fullscreen window")
        win.fullscreen = False
        pill._sync_fullscreen()
        _run_pill_slide(pill, handles, calls, clock)
        if pill._hidden is not False or pill._fullscreen_hidden is not False:
            problems.append("leaving fullscreen did not restore the bar")
    finally:
        cfg.ui_tween.monotonic_ms = real_clock
    return problems


def pill_hidden_draw_problems(config_path=None):
    """T44: a wrapped widget draw while the bar is hidden must not repaint the
    pill underlay nor copy pixels into the visible hot strip (the Clock's 60s
    redraw re-leaked the pill after _clear_reveal_strip)."""
    try:
        cfg = _config_module(config_path)
    except Exception as exc:
        return [f"cannot import config.py offline: {exc}"]
    problems = []
    pill, _handles, _calls = _pill_harness(cfg)
    pill._pill_rect = (10, 1, 100, 42)
    painted, copies = [], []

    class FakeCtx:
        def __getattr__(self, name):
            def record(*args, **kwargs):
                painted.append((name,) + args)
            return record

    class FakeDrawer:
        ctx = FakeCtx()
        width = height = 44
        disabled = False

        def set_source_rgb(self, colour):
            painted.append(("source", colour))

        def draw(self, *args, **kwargs):
            copies.append((self.disabled, args, kwargs))

        def disable(self):
            self.disabled = True

        def enable(self):
            self.disabled = False

    drawer = FakeDrawer()
    widget = SimpleNamespace(drawer=drawer, width=100, height=44, offsetx=10)
    pill._wrap_widget_drawer(widget)
    if not getattr(drawer, "_pill_wrapped", False):
        return ["wrapped widget drawer is not marked _pill_wrapped"]
    pill._hidden = True
    drawer.draw(offsetx=10, offsety=0, width=100, height=44)
    if painted:
        problems.append(f"hidden wrapped draw painted the pill underlay: {painted[:3]}")
    if not copies or any(not muted for muted, _a, _k in copies):
        problems.append("hidden wrapped draw copied pixels into the bar window")
    painted.clear()
    copies.clear()
    pill._hidden = False
    drawer.draw(offsetx=10, offsety=0, width=100, height=44)
    if ("source", pill.pill_background) not in painted:
        problems.append("visible wrapped draw stopped painting the pill underlay")
    if not copies or any(muted for muted, _a, _k in copies):
        problems.append("visible wrapped draw did not copy pixels to the bar window")
    return problems


PILL_MIN_PADDING = 14


def pill_geometry_problems(geometry, min_padding=PILL_MIN_PADDING):
    try:
        length = int(geometry["length"])
        inset_x = int(geometry["inset_x"])
        pill_x = int(geometry["pill_x"])
        pill_w = int(geometry["pill_w"])
        left_x = int(geometry["left_x"])
        left_w = int(geometry["left_w"])
        center_x = int(geometry["center_x"])
        center_w = int(geometry["center_w"])
        right_x = int(geometry["right_x"])
        right_w = int(geometry["right_w"])
    except (TypeError, ValueError, KeyError) as exc:
        return [f"pill geometry missing/invalid field: {exc}"]
    problems = []
    if length <= 0:
        problems.append(f"pill width rule: non-positive screen length {length}")
    if inset_x < 0:
        problems.append(f"pill width rule: negative inset_x {inset_x}")
    if min(left_w, center_w, right_w) < 0:
        problems.append("pill geometry: negative cluster width")
    max_w = length - 2 * inset_x
    if pill_w <= 0 or pill_w > max_w:
        problems.append(
            f"pill width rule: width {pill_w} outside 1..{max_w} "
            f"(length {length}, inset {inset_x})"
        )
    if pill_x < inset_x or pill_x + pill_w > length - inset_x:
        problems.append(
            f"pill width rule: pill x={pill_x}..{pill_x + pill_w} outside inset "
            f"bounds {inset_x}..{length - inset_x}"
        )
    if abs(2 * pill_x + pill_w - length) > 1:
        problems.append(
            f"pill not centered: 2*x+width={2 * pill_x + pill_w} vs screen {length}"
        )
    left_pad = left_x - pill_x
    right_pad = (pill_x + pill_w) - (right_x + right_w)
    if left_pad < min_padding:
        problems.append(f"pill left padding {left_pad} < {min_padding}")
    if right_pad < min_padding:
        problems.append(f"pill right padding {right_pad} < {min_padding}")
    if center_x < pill_x or center_x + center_w > pill_x + pill_w:
        problems.append(
            f"pill center cluster x={center_x}..{center_x + center_w} outside pill "
            f"x={pill_x}..{pill_x + pill_w}"
        )
    if left_x + left_w > center_x:
        problems.append(
            f"pill overlap: left cluster ends at {left_x + left_w} > center starts {center_x}"
        )
    if center_x + center_w > right_x:
        problems.append(
            f"pill overlap: center cluster ends at {center_x + center_w} > right starts {right_x}"
        )
    return problems


def pill_rect_problems():
    """T48: exercise FloatingPillBar._resize offline instead of regex-pinning it."""
    try:
        cfg = _config_module()
    except Exception as exc:
        return [f"cannot import config.py offline: {exc}"]

    class Widget:
        def __init__(self, length=0, role=None):
            self.length = length
            self.offsetx = self.offsety = 0
            if role is not None:
                self._pill_role = role

    def pill_rect(widgets):
        pill = object.__new__(cfg.FloatingPillBar)
        for name, value, _desc in pill.EXTRA_DEFAULTS:
            setattr(pill, name, value)
        pill.horizontal = True
        pill.height = 44
        pill.border_width = [0, 0, 0, 0]
        pill._pill_rect = (0, 0, 0, 0)
        pill._resize(1920, widgets)
        return pill._pill_rect

    lead, gap1, gap2, trail = (Widget(role=r) for r in ("lead", "gap1", "gap2", "trail"))
    problems = []
    rect = pill_rect([lead, Widget(100), gap1, Widget(100), gap2, Widget(100), trail])
    if rect != (269, 1, 1382, 42):
        problems.append(f"FloatingPillBar pill rect {rect} != (269, 1, 1382, 42)")
    rect = pill_rect([lead, Widget(800), gap1, Widget(800), gap2, Widget(800), trail])
    if rect != (12, 1, 1896, 42):
        problems.append(f"FloatingPillBar overflow pill rect {rect} != (12, 1, 1896, 42)")
    rows = cfg._rounded_rect_shape_rows(5, 3, 100, 20, 0)
    if rows != [(5, 3 + row, 100, 1) for row in range(20)]:
        problems.append(f"radius-0 shape rows are not full-width: {rows[:2]}")
    rows = cfg._rounded_rect_shape_rows(5, 3, 100, 20, 10)
    if len(rows) != 20:
        problems.append(f"rounded shape row count {len(rows)} != 20")
    for x, y, w, h in rows:
        if h != 1 or w < 1 or x < 5 or x + w > 105 or y < 3 or y > 23:
            problems.append(f"rounded shape row outside the rect: {(x, y, w, h)}")
            break
    if rows and (rows[0][0] != 10 or rows[0][2] != 90):
        problems.append(f"rounded shape corner row {rows[0]} does not cover the corner chord")
    if rows and rows[10][2] < 98:
        problems.append(f"rounded shape middle row {rows[10]} is not full width")
    pill = object.__new__(cfg.FloatingPillBar)
    for name, value, _desc in pill.EXTRA_DEFAULTS:
        setattr(pill, name, value)
    pill.horizontal = True
    pill.height = 44
    pill.border_width = [0, 0, 0, 0]
    pill._pill_rect = (0, 0, 0, 0)
    pill._hidden = False
    pill.width = 1920
    short = Widget(100)
    short.height = 20
    pill._resize(1920, [lead, Widget(100), gap1, short, gap2, Widget(100), trail])
    if short.offsety != (44 - 20) // 2:
        problems.append(
            f"short widget offsety {short.offsety} != {(44 - 20) // 2} (not centred)"
        )
    shape_rows = pill._pill_shape_rects(hidden=False) or []
    if not shape_rows:
        problems.append("FloatingPillBar produced no pill shape rows")
    else:
        px, py, pw, ph = pill._pill_rect
        rows_by_y = {}
        for x, y, w, h in shape_rows:
            if x < 0 or y < 0 or x + w > 1920 or y + h > 44:
                problems.append(f"pill shape row outside the bar: {(x, y, w, h)}")
                break
            if h == 1:
                rows_by_y.setdefault(y, []).append((x, w))
        missing_y = [y for y in range(py, py + ph) if y not in rows_by_y]
        if missing_y:
            problems.append(f"pill shape misses pill rows {missing_y[:3]}")
        mid_spans = rows_by_y.get(py + ph // 2) or []
        if not any(x <= px and x + w >= px + pw for x, w in mid_spans):
            problems.append("pill shape does not cover the pill mid row")
        area = sum(sum(w for _x, w in spans) for spans in rows_by_y.values())
        if area < (pw * ph) * 9 // 10:
            problems.append(f"pill shape covers {area} < 90% of the pill")
    # T33: the bounding region is the pill only; the input region carries the
    # click strips outside it (and must still be a superset of the bounding).
    edge = Widget(12)
    pill._resize(1920, [lead, Widget(100), gap1, short, gap2, Widget(100), trail, edge])
    px, py, pw, ph = pill._pill_rect
    bounding = pill._pill_shape_rects(hidden=False) or []
    expected = cfg._rounded_rect_shape_rows(px, py, pw, ph, pill.pill_radius)
    if bounding != expected:
        problems.append(
            f"bounding shape {bounding[:2]}... is not exactly the pill rows {expected[:2]}..."
        )
    edge_rects = pill._edge_shape_rects
    if not edge_rects:
        problems.append("edge widget produced no _edge_shape_rects")
    inputs = pill._pill_input_rects(hidden=False) or []

    def covered(rect, rects):
        x, y, w, h = rect
        return any(
            rx <= x and ry <= y and rx + rw >= x + w and ry + rh >= y + h
            for rx, ry, rw, rh in rects
        )

    for rect in edge_rects:
        if not covered(rect, inputs):
            problems.append(f"input shape misses edge strip {rect}")
    if not all(covered(rect, inputs) for rect in bounding):
        problems.append("input shape is not a superset of the bounding shape")
    hot = max(1, min(43, int(pill.hot_zone)))
    hidden_inputs = pill._pill_input_rects(hidden=True) or []
    if not covered((0, 0, 1920, hot), hidden_inputs):
        problems.append(f"hidden input shape misses hot zone {(0, 0, 1920, hot)}")
    # Offline pixel measurement at the right end (x 1908..1920): the bounding
    # region is what picom blurs, so it must be empty there while shown.
    right = 1920 - 12

    def area_at_right(rects):
        total = 0
        for x, y, w, h in rects:
            lo, hi = max(x, right), min(x + w, 1920)
            if hi > lo:
                total += (hi - lo) * h
        return total

    blur_area = area_at_right(bounding)
    click_area = area_at_right(inputs)
    if blur_area != 0:
        problems.append(f"blur area at x {right}..1920 is {blur_area} != 0")
    if click_area != 12 * 44:
        problems.append(f"clickable area at x {right}..1920 is {click_area} != {12 * 44}")
    return problems


def pill_shape_cover_problems():
    """T31: every 1px shape row covers the drawn rounded-rect chord, inside the pill."""
    try:
        cfg = _config_module()
    except Exception as exc:
        return [f"cannot import config.py offline: {exc}"]

    def chord(radius, row, height):
        dy = min(row, height - 1 - row)
        far = radius - min(dy + 1, radius)
        return math.sqrt(max(0.0, float(radius * radius - far * far)))

    problems = []
    for radius in (0, 18):
        for x, y, width, height in ((269, 1, 1382, 42), (12, 1, 1896, 42)):
            r = max(0, min(radius, width // 2, height // 2))
            rows = cfg._rounded_rect_shape_rows(x, y, width, height, radius)
            if len(rows) != height:
                problems.append(
                    f"shape rows {len(rows)} != {height} for radius {radius} "
                    f"pill {(x, y, width, height)}"
                )
                continue
            for row, (rx, ry, rw, rh) in enumerate(rows):
                drawn = chord(r, row, height)
                left = x + r - drawn
                right = x + width - r + drawn
                if rh != 1 or ry != y + row or rx > left or rx + rw < right:
                    problems.append(
                        f"shape row {row} {(rx, ry, rw, rh)} clips the drawn chord "
                        f"{left:.2f}..{right:.2f} (radius {radius})"
                    )
                    break
                if rx < x or rx + rw > x + width:
                    problems.append(
                        f"shape row {row} {(rx, ry, rw, rh)} exceeds the pill rect"
                    )
                    break
                if rx < left - 1 or rx + rw > right + 1:
                    problems.append(
                        f"shape row {row} {(rx, ry, rw, rh)} spills >1px past the "
                        f"chord {left:.2f}..{right:.2f}"
                    )
                    break
    return problems


def pill_geometry_config_problems(config_path=None):
    problems = []
    path = Path(config_path) if config_path else BAR_CONFIG
    source = _read_source(path)
    if source is None:
        return [f"cannot read bar config: {path}"]
    defaults = _class_defaults(source, "FloatingPillBar", attr_name="EXTRA_DEFAULTS")
    if not defaults:
        problems.append("FloatingPillBar missing EXTRA_DEFAULTS geometry defaults")
    pad_val = defaults.get("pill_padding_x")
    try:
        pad = int(pad_val)
    except (TypeError, ValueError):
        pad = None
    if pad is None or pad < PILL_MIN_PADDING:
        problems.append(
            f"FloatingPillBar pill_padding_x={pad_val!r} < {PILL_MIN_PADDING}"
        )
    shape_src = _source_function(source, "_rounded_rect_shape_rows")
    if shape_src is None:
        problems.append("config.py missing _rounded_rect_shape_rows() shape helper")
    else:
        for token in ("range(height)", "inset", "math.sqrt"):
            if token not in shape_src:
                problems.append(f"_rounded_rect_shape_rows missing {token}")
    for method in ("_pill_shape_rects", "_pill_input_rects", "_apply_pill_shape"):
        if _class_method_source(source, "FloatingPillBar", method) is None:
            problems.append(f"FloatingPillBar missing {method}()")
    shape_body = _class_method_source(source, "FloatingPillBar", "_apply_pill_shape") or ""
    for token in ("SK.Bounding", "SK.Input"):
        if token not in shape_body:
            problems.append(f"_apply_pill_shape does not set {token}")
    for method in ("_resize", "_place_window"):
        body = _class_method_source(source, "FloatingPillBar", method) or ""
        if "_apply_pill_shape" not in body:
            problems.append(f"FloatingPillBar.{method} does not apply the pill shape")
    if config_path is None:
        problems.extend(pill_rect_problems())
    return problems


def config_hover_scale_problems(config_path=None, dock_path=None):
    problems = []
    cpath = Path(config_path) if config_path else BAR_CONFIG
    dpath = Path(dock_path) if dock_path else REPO / "dock.py"
    dock_src = _read_source(dpath)
    defaults = {}
    if dock_src is None:
        problems.append(f"cannot read dock.py: {dpath}")
    else:
        defaults = _class_defaults(dock_src, "DockWidget")
        if not defaults:
            problems.append("dock.py DockWidget missing defaults")
        for method in ("_normalize_motion_config", "_effective_hover_scale"):
            if _class_method_source(dock_src, "DockWidget", method) is None:
                problems.append(f"DockWidget missing {method}()")
        try:
            spec = importlib.util.spec_from_file_location(
                "checks_dock_hover_scale", dpath
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            probe = mod.DockWidget.__new__(mod.DockWidget)
            for scale, animation, expected in (
                (1.30, 200, 1.30),
                (1.45, 200, 1.45),
                (1.0, 0, 1.0),
                (0, 200, 1.0),
            ):
                probe.hover_scale = scale
                probe.animation_ms = animation
                got = mod.DockWidget._effective_hover_scale(probe)
                if abs(float(got) - expected) > 1e-9:
                    problems.append(
                        "DockWidget _effective_hover_scale does not honor the "
                        f"configured scale: {scale!r} -> {got!r} "
                        f"(expected {expected!r})"
                    )
        except Exception as exc:
            problems.append(f"cannot load dock.py for hover scale probe: {exc}")
    cfg_src = _read_source(cpath)
    if cfg_src is None:
        problems.append(f"cannot read config.py: {cpath}")
        return problems
    fn_src = _source_function(cfg_src, "_dock_widget")
    if fn_src is None:
        problems.append("config.py missing _dock_widget()")
        return problems
    hover_scale = None
    animation_ms = None
    icon_size = None
    item_width = None
    try:
        tree = ast.parse(cfg_src)
    except Exception as exc:
        problems.append(f"cannot parse config.py for _dock_widget: {exc}")
        tree = None
    if tree is not None:
        for top in tree.body:
            if not (isinstance(top, ast.FunctionDef) and top.name == "_dock_widget"):
                continue
            for node in ast.walk(top):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if not (isinstance(func, ast.Name) and func.id == "DockWidget"):
                    continue
                for kw in node.keywords:
                    if kw.arg == "hover_scale":
                        try:
                            hover_scale = ast.literal_eval(kw.value)
                        except Exception:
                            problems.append(
                                "config _dock_widget hover_scale is not a static literal"
                            )
                    elif kw.arg == "animation_ms":
                        try:
                            animation_ms = ast.literal_eval(kw.value)
                        except Exception:
                            problems.append(
                                "config _dock_widget animation_ms is not a static literal"
                            )
                    elif kw.arg == "icon_size":
                        try:
                            icon_size = ast.literal_eval(kw.value)
                        except Exception:
                            problems.append(
                                "config _dock_widget icon_size is not a static literal"
                            )
                    elif kw.arg == "item_width":
                        try:
                            item_width = ast.literal_eval(kw.value)
                        except Exception:
                            problems.append(
                                "config _dock_widget item_width is not a static literal"
                            )
    if hover_scale is None:
        if not any("hover_scale" in p for p in problems):
            problems.append("config _dock_widget missing hover_scale")
    else:
        if animation_ms is None:
            animation_ms = defaults.get("animation_ms", 200.0)
        try:
            effective = effective_hover_scale(hover_scale, animation_ms)
            if abs(float(effective) - float(hover_scale)) > 1e-9:
                problems.append(
                    f"config _dock_widget hover_scale={hover_scale!r} "
                    f"animation_ms={animation_ms!r} effective={effective!r} "
                    "does not honor configured scale"
                )
        except (TypeError, ValueError) as exc:
            problems.append(f"config _dock_widget hover_scale invalid: {exc}")
    # Reference-matched dock scale (Windows/Windhawk ~18-20 px glyphs, MaxScale
    # 145): icon_size 20, hover_scale 1.45, and a slot that fits the fully
    # magnified icon (dock.py _slot_width: max(item_width, icon*scale + 2)).
    if icon_size != 20:
        problems.append(
            f"config _dock_widget icon_size={icon_size!r}, expected 20"
        )
    if hover_scale is not None and icon_size is not None:
        try:
            expected_width = int(math.ceil(float(icon_size) * float(hover_scale))) + 2
        except (TypeError, ValueError):
            expected_width = None
        if expected_width is not None and item_width != expected_width:
            problems.append(
                f"config _dock_widget item_width={item_width!r}, expected "
                f"{expected_width} (icon_size * hover_scale + 2)"
            )
    return problems


def hover_falloff_problems(dock_path=None):
    """T132: offline cosine neighbor falloff, spacing and hover bounce case."""
    problems = []
    dpath = Path(dock_path) if dock_path else REPO / "dock.py"
    try:
        spec = importlib.util.spec_from_file_location("checks_dock_hover_falloff", dpath)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, "_hover_falloff_self_test", None)
        if not callable(fn):
            problems.append("dock.py missing _hover_falloff_self_test()")
        elif fn() is not True:
            problems.append("_hover_falloff_self_test() did not return True")
    except Exception as exc:
        problems.append(f"hover falloff self-test raised: {exc}")
    return problems


def fullscreen_layout_problems(config_path=None, bar_path=None):
    """T76: fullscreen frees its tiling slot and only focus hides the bar."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(source, _read_ui_source("bar.py", bar_path))
    problems = []
    detach = _source_function(source, "_detach_fullscreen_from_layout")
    if not detach:
        problems.append("config.py missing _detach_fullscreen_from_layout()")
    elif "tiled_windows" not in detach or "layout_all" not in detach:
        problems.append("fullscreen detach does not free tiled_windows/layout")
    hook_fn = _source_function(source, "_on_fullscreen_float_change")
    if not hook_fn or "_detach_fullscreen_from_layout" not in hook_fn:
        problems.append("float_change hook does not free the fullscreen layout slot")
    active = _class_method_source(source, "FloatingPillBar", "_fullscreen_active")
    if active is None:
        problems.append("config.py missing FloatingPillBar._fullscreen_active()")
    elif "current_window" not in active:
        problems.append("_fullscreen_active() does not follow the focused window")
    if "_sync_bars(qtile)" not in (_source_function(source, "_on_focus_change") or ""):
        problems.append("focus_change hook does not re-sync bars")
    for event in ("group_window_add", "focus_change", "setgroup", "startup", "startup_complete"):
        count = len(re.findall(rf"(?m)^@hook\.subscribe\.{event}$", source))
        if count != 1:
            problems.append(f"hook {event} registered {count} times, expected 1")
    return problems

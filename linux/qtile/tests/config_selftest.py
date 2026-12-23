"""Offline self-test for the Qtile config, moved verbatim out of config.py.

Runs standalone as a script (`python3 tests/config_selftest.py`, which imports
config) or through config.py's __main__ shim, which passes its namespace in so
every assertion still reads and writes the same globals it used to.
"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


_TEST_FUNCS = (
    "_mouse_spotlight_self_test",
    "_screen_ruler_self_test",
    "_drag_tiled_self_test",
    "_window_rules_self_test",
    "_tasklist_fallback_self_test",
    "_workspace_pair_self_test",
    "_show_desktop_self_test",
    "_volume_battery_popup_self_test",
    "_battery_flyout_self_test",
    "_auto_hide_self_test",
    "_fullscreen_layout_self_test",
    "_desktop_layer_self_test",
    "_taskbar_stack_plan_self_test",
    "_task_menu_self_test",
    "_network_flyout_self_test",
    "_flyout_framework_self_test",
)


def _bind(namespace):
    """Run each test function with config.py's namespace as its globals.

    Several tests assign module globals (`global _show_desktop`, ...) that the
    production helpers they call read back, so they must execute in config.py's
    namespace rather than this module's.
    """
    for name in _TEST_FUNCS:
        fn = globals()[name]
        globals()[name] = types.FunctionType(
            fn.__code__, namespace, fn.__name__, fn.__defaults__, fn.__closure__
        )


def _mouse_spotlight_self_test():
    """Offline assertions for the pointer spotlight trigger."""
    if mouse_spotlight is None:
        return True
    assert mouse_spotlight.self_test()
    matches = [
        key for key in keys
        if key.key == "space" and sorted(key.modifiers) == ["control", "mod1"]
    ]
    assert matches == [_MOUSE_SPOTLIGHT_KEY], matches
    return True


def _screen_ruler_self_test():
    """Offline assertions for the screen ruler trigger."""
    if screen_ruler is None:
        return True
    assert screen_ruler._self_test()
    matches = [
        key for key in keys
        if key.key == "m" and sorted(key.modifiers) == ["control", "mod4", "shift"]
    ]
    assert matches == [_SCREEN_RULER_KEY], matches
    return True


def _drag_tiled_self_test():
    """Offline assertions for Alt+drag tiled swap and Bsp split resize."""
    from types import SimpleNamespace

    class FakeScreen:
        def __init__(self, index, x, y, width=1000, height=800):
            self.index = index
            self.x = x
            self.y = y
            self.width = width
            self.height = height

    class FakeLayout:
        name = "bsp"

        def __init__(self, group, current):
            self.group = group
            self.current = current
            self.swaps = []

        def swap(self, first, second):
            self.swaps.append((first, second))
            windows = self.group.windows
            i, j = windows.index(first), windows.index(second)
            windows[i], windows[j] = windows[j], windows[i]

    class FakeGroup:
        def __init__(self, screen):
            self.screen = screen
            self.windows = []
            self.layout = None
            self.layout_calls = 0

        def layout_all(self):
            self.layout_calls += 1

    class FakeWindow:
        def __init__(self, name, group, x, y, width=500, height=300,
                     floating=False, desktop=False):
            self.name = name
            self.group = group
            self.screen = group.screen
            self.x = x
            self.y = y
            self.width = width
            self.height = height
            self._floating = bool(floating)
            self.floating_changes = 0
            self._desktop = desktop
            self.position_floating_calls = []
            self.size_floating_calls = []
            self.set_position_calls = []
            self.swap_target = None

        @property
        def floating(self):
            return self._floating

        @floating.setter
        def floating(self, value):
            value = bool(value)
            if value != self._floating:
                self._floating = value
                self.floating_changes += 1

        def get_wm_type(self):
            return "desktop" if self._desktop else "normal"

        def get_size(self):
            return self.width, self.height

        def get_position(self):
            return self.x, self.y

        @property
        def edges(self):
            return (self.x, self.y, self.x + self.width, self.y + self.height)

        def set_position_floating(self, x, y):
            self.position_floating_calls.append((x, y))
            self.x, self.y = x, y

        def set_size_floating(self, width, height):
            self.size_floating_calls.append((width, height))
            self.width, self.height = width, height

        def set_position(self, x, y):
            self.set_position_calls.append((x, y))
            if self.floating:
                return
            if self.swap_target is not None:
                self.swap_target(self, x, y)

    class FakeQtile:
        def __init__(self, screen):
            self.screens = [screen]
            self.current_screen = screen
            self.current_group = None
            self.current_layout = None
            self.current_window = None
            self.pointer = (0, 0)
            self.core = SimpleNamespace(
                get_mouse_position=lambda: self.pointer)

    def make_nodes(horizontal=True):
        root = SimpleNamespace(
            parent=None, children=[], split_horizontal=horizontal,
            split_ratio=50.0, w=1000, h=600)
        first = SimpleNamespace(
            parent=root, children=[], split_horizontal=False, split_ratio=50.0,
            w=500, h=600)
        second = SimpleNamespace(
            parent=root, children=[], split_horizontal=False, split_ratio=50.0,
            w=500, h=600)
        root.children = [first, second]
        return root, first

    s0 = FakeScreen(0, 0, 0)
    s1 = FakeScreen(1, 1000, 0)
    group = FakeGroup(s0)
    root, current_node = make_nodes(True)
    layout = FakeLayout(group, current_node)
    group.layout = layout
    q = FakeQtile(s0)
    q.current_group = group
    q.current_layout = layout
    first = FakeWindow("first", group, 0, 0)
    second = FakeWindow("second", group, 500, 0)
    desktop = FakeWindow("desktop", group, 0, 0, desktop=True)
    floating = FakeWindow("floating", group, 150, 80, 300, 200, floating=True)
    group.windows = [first, second]

    # Tiled Alt+Button1: swap under pointer, never floats, no float_change.
    def swap_target(dragged, _x, _y):
        px, py = q.pointer
        for other in dragged.group.windows:
            if other is dragged or other.floating:
                continue
            if other.x <= px <= other.x + other.width and \
                    other.y <= py <= other.y + other.height:
                dragged.group.layout.swap(dragged, other)
                return

    first.swap_target = swap_target
    q.current_window = first
    q.pointer = (600, 100)
    _drag_set_position_floating(q, 700, 400)
    assert first.set_position_calls == [(700, 400)]
    assert layout.swaps == [(first, second)]
    assert group.windows == [second, first]
    assert first.floating is False and first.floating_changes == 0
    assert not first.position_floating_calls

    # Cross-screen tiled Alt+Button1 is a no-op and never floats.
    group.windows = [first, second]
    first.set_position_calls.clear()
    layout.swaps.clear()
    q.pointer = (1100, 100)
    other_screen = FakeWindow("other", group, 1000, 0)
    other_screen.screen = s1
    q.screens = [s0, s1]
    _drag_set_position_floating(q, 1500, 100)
    assert not first.set_position_calls and not layout.swaps
    assert first.floating is False and first.floating_changes == 0

    # Floating Alt+Button1/Button3 unchanged.
    group.windows = [first, second, floating]
    q.pointer = (600, 100)
    q.current_window = floating
    _drag_set_position_floating(q, 120, 90)
    _drag_set_size_floating(q, 640, 480)
    assert floating.position_floating_calls == [(120, 90)]
    assert floating.size_floating_calls == [(640, 480)]
    assert not floating.set_position_calls and floating.floating is True
    assert floating.floating_changes == 0
    q.screens = [s0]

    # Tiled Alt+Button3: resize nearest Bsp split from cumulative delta.
    q.current_window = first
    q.pointer = (600, 100)
    group.windows = [first, second]
    origin = _drag_start_size(q)
    assert origin == (500, 300), origin
    _drag_set_size_floating(q, origin[0] + 100, origin[1])
    assert root.split_ratio == 60.0, root.split_ratio
    assert group.layout_calls == 1
    assert first.floating is False and first.floating_changes == 0
    assert not first.size_floating_calls
    assert floating.size_floating_calls == [(640, 480)]

    _drag_start_size(q)
    _drag_set_size_floating(q, origin[0] + 5000, origin[1])
    assert root.split_ratio == 95.0, root.split_ratio
    _drag_start_size(q)
    _drag_set_size_floating(q, origin[0] - 5000, origin[1])
    assert root.split_ratio == 5.0, root.split_ratio

    root2, node2 = make_nodes(False)
    layout2 = FakeLayout(group, node2)
    group.layout = layout2
    q.current_layout = layout2
    origin = _drag_start_size(q)
    _drag_set_size_floating(q, origin[0], origin[1] + 60)
    assert root2.split_ratio == 60.0, root2.split_ratio
    assert first.floating is False and first.floating_changes == 0
    group.layout = layout
    q.current_layout = layout

    # Desktop guard: neither Alt+Button1 nor Alt+Button3 touches it.
    q.current_window = desktop
    q.pointer = (600, 100)
    before = root.split_ratio
    _drag_set_position_floating(q, 200, 200)
    _drag_set_size_floating(q, 700, 500)
    assert not desktop.set_position_calls
    assert not desktop.position_floating_calls
    assert not desktop.size_floating_calls
    assert desktop.floating is False and desktop.floating_changes == 0
    assert root.split_ratio == before
    return True


def _window_rules_self_test():
    """Offline assertions for GlazeWM ignore rules/pause and Win+R."""
    class FakeWindow:
        def __init__(self, title="", wm_class=(), pid=None, wm_type="normal"):
            self.name = title
            self._wm_class = tuple(wm_class)
            self._pid = pid
            self._wm_type = wm_type
            self.kept_above = False

        def get_wm_class(self):
            return self._wm_class or None

        def get_wm_type(self):
            return self._wm_type

        def keep_above(self, enable=None):
            self.kept_above = True if enable is None else enable

        def get_wm_role(self):
            return None

        def get_pid(self):
            return self._pid

        def has_fixed_size(self):
            return False

        def has_fixed_ratio(self):
            return False

        def match(self, rule):
            return rule.compare(self)

    def floats(window):
        return floating_layout.match(window)

    for title in ("Minecraft", "Roblox", "Task Manager", "Calculator",
                  "LocalSend", "WhatsApp"):
        assert floats(FakeWindow(title=title)), title
    for title in ("Minecraft Launcher", "Calculator Plus", "Task Manager "):
        assert not floats(FakeWindow(title=title)), title

    for process in _WINDOW_RULE_IGNORE_PROCESSES:
        assert floats(FakeWindow(wm_class=(process,))), process
        assert floats(FakeWindow(wm_class=(process.lower(),))), process
    for process in ("SpotifyHelper", "cs2_extra", "java-helper", "nope"):
        assert not floats(FakeWindow(wm_class=(process,))), process

    assert floats(FakeWindow(title="Picture-in-Picture"))
    assert floats(FakeWindow(title="picture in picture"))
    assert floats(FakeWindow(title="YouTube - Picture-in-picture"))
    assert not floats(FakeWindow(title="Editor"))
    assert not floats(FakeWindow(title="Picture frame in picture mode"))

    pip_win = FakeWindow(title="Picture-in-Picture")
    _on_window_rule_client_managed(pip_win)
    assert pip_win.kept_above
    plain_win = FakeWindow(title="Editor")
    _on_window_rule_client_managed(plain_win)
    assert not plain_win.kept_above

    for process in ("sober", "org.vinegarhq.Sober"):
        assert process in _WINDOW_RULE_IGNORE_PROCESSES, process
        assert floats(FakeWindow(wm_class=(process,))), process

    for wm_type in ("tooltip", "utility", "menu", "dropdown", "dialog",
                    "splash", "notification"):
        assert floats(FakeWindow(wm_type=wm_type)), wm_type

    accent = "HwndWrapper[PowerToys.PowerAccent;1]"
    assert floats(FakeWindow(wm_class=("PowerToys", accent)))
    assert not floats(FakeWindow(wm_class=("kitty", accent)))
    assert floats(FakeWindow(
        title="Settings - Peek", wm_class=("PowerToys", "HwndWrapper[Other]")))
    assert not floats(FakeWindow(
        title="Settings - Peek", wm_class=("kitty", "HwndWrapper[Other]")))
    assert floats(FakeWindow(wm_class=("Lively", "HwndWrapper[Lively;1]")))
    assert not floats(FakeWindow(wm_class=("kitty", "HwndWrapper[Lively;1]")))

    def find_key(modifiers, name):
        matches = [
            key for key in keys
            if getattr(key, "key", None) == name
            and set(getattr(key, "modifiers", ())) == set(modifiers)
        ]
        assert len(matches) == 1, (modifiers, name, len(matches))
        return matches[0]

    win_r = find_key(["mod4"], "r").commands[0]
    assert win_r.name == "spawn", win_r.name
    assert win_r._args == ("rofi -show combi",), win_r._args
    # Alt+Space launcher was removed (T139); Alt+Ctrl+Space spotlight stays.
    assert not [
        key for key in keys
        if getattr(key, "key", None) == "space"
        and set(getattr(key, "modifiers", ())) == {"mod1"}
    ], "Alt+Space launcher bind must stay removed"

    pause_key = find_key([mod, "shift"], "p")
    assert pause_key is _WM_PAUSE_KEY
    assert pause_key.commands[0].name == "function"
    assert pause_key.commands[0]._args[0] is _wm_toggle_pause

    # T24 GlazeWM parity: no duplicated chord, and the moved Super bindings
    # (Super+q close, Super+w focus up, Super+Ctrl+d show desktop).
    chords = {
        (frozenset(getattr(key, "modifiers", ())), getattr(key, "key", None))
        for key in keys
    }
    assert len(chords) == len(keys), "duplicate key chord in keys"
    close_key = find_key(["mod4"], "q").commands[0]
    assert close_key.name == "function" and close_key._args[0] is _win_close
    focus_up = find_key(["mod4"], "w").commands[0]
    assert focus_up.name == "function" and focus_up._args[0] is _focus_direction
    show_desktop = find_key(["mod4", "control"], "d").commands[0]
    assert show_desktop.name == "function"
    assert show_desktop._args[0] is _toggle_show_desktop
    # Win+D (Windows muscle memory) shows the desktop too (T76).
    show_desktop_win = find_key(["mod4"], "d").commands[0]
    assert show_desktop_win.name == "function"
    assert show_desktop_win._args[0] is _toggle_show_desktop

    class FakeQtile:
        def __init__(self):
            self.grabbed = []
            self.ungrabs = 0

        def ungrab_keys(self):
            self.grabbed = []
            self.ungrabs += 1

        def grab_key(self, key):
            self.grabbed.append(key)

    global _WM_PAUSED
    previous = _WM_PAUSED
    fake = FakeQtile()
    try:
        _WM_PAUSED = False
        assert _wm_toggle_pause(fake) is True
        assert fake.grabbed == [_WM_PAUSE_KEY]
        assert _wm_toggle_pause(fake) is False
        assert fake.grabbed == list(keys)
        assert fake.ungrabs == 2
    finally:
        _WM_PAUSED = previous
    return True


def _tasklist_fallback_self_test():
    """Offline assertions for per-screen TaskList fallback."""
    from types import SimpleNamespace

    class FakeWindow:
        def __init__(self, name):
            self.name = name
            self.urgent = False

    class FakeScreen:
        def __init__(self, index):
            self.index = index

    s0, s1 = FakeScreen(0), FakeScreen(1)
    dock_widget = DockWidget.__new__(DockWidget)
    dock_widget.name = "dock"
    bar_with_dock = SimpleNamespace(screen=s0, widgets=[dock_widget])
    bar_failed = SimpleNamespace(screen=s1, widgets=[SimpleNamespace(name="spacer")])

    def fake_tasklist(bar):
        task = SimpleNamespace(
            bar=bar,
            windows=[FakeWindow("term"), FakeWindow("browser")],
            icon_size=0,
            max_width=400.0,
            margin_side=0.0,
            spacing=4.0,
            BUTTON_WIDTH=TaskList.BUTTON_WIDTH,
            _window_icon=lambda window: None,
        )
        return task

    active = fake_tasklist(bar_with_dock)
    failed = fake_tasklist(bar_failed)
    assert TaskList.calc_box_widths(active) == []
    boxes = TaskList.calc_box_widths(failed)
    assert len(boxes) == 2, boxes
    assert all(box[3] == TaskList.BUTTON_WIDTH for box in boxes), boxes
    # A failed dock on screen 1 does not suppress TaskList on that bar only.
    assert TaskList.calc_box_widths(fake_tasklist(bar_with_dock)) == []
    assert len(TaskList.calc_box_widths(fake_tasklist(bar_failed))) == 2
    return True


def _workspace_pair_self_test():
    """Offline assertions for paired workspaces, monitor moves, focus warp and bookkeeping no-warp sync."""
    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.label = name
            self.screen = None
            self.windows = []

        def hide(self):
            self.screen = None

        def set_screen(self, screen, warp=True, *args, **kwargs):
            self.screen = screen

    class FakeWindow:
        def __init__(self, name, group):
            self.name = name
            self.group = group
            self.floating = False
            self.minimized = False
            self.hidden = False
            self.togroup_calls = []

        def togroup(self, name, switch_group=False):
            self.togroup_calls.append((name, switch_group))

    class FakeScreen:
        def __init__(self, index, x, group):
            self.index = index
            self.x = x
            self.y = 0
            self.width = 1920
            self.height = 1080
            self.group = group
            self.set_group_calls = []

        def set_group(self, group, save_prev=True, warp=True):
            old = self.group
            if group.screen is not None and group.screen is not self:
                # Same swap as libqtile Screen.set_group: the other screen
                # takes the group this screen was showing.
                other = group.screen
                other.group = old
                old.screen = other
            else:
                old.screen = None
            self.group = group
            self.set_group_calls.append((group.name, save_prev, warp))
            group.screen = self

        def focus(self, win, warp=True):
            pass

    names = [n for base in WORKSPACE_BASES for n in (base, base + "b")]
    groups_map = {name: FakeGroup(name) for name in names}
    groups_list = [groups_map[name] for name in names]
    g1, g1b, g2, g2b, g3, g3b = (
        groups_map[k] for k in ("1", "1b", "2", "2b", "3", "3b")
    )
    s0 = FakeScreen(0, 0, g1)
    s1 = FakeScreen(1, 1920, g1b)
    assert _screen_center(s0) == (960.0, 540.0), _screen_center(s0)
    assert _screen_center(s1) == (2880.0, 540.0), _screen_center(s1)
    g1.screen, g1b.screen = s0, s1
    s0.group, s1.group = g1, g1b

    class FakeQtile:
        def __init__(self):
            self.screens = [s0, s1]
            self.groups = groups_list
            self.groups_map = groups_map
            self.current_screen = s0
            self.current_window = None
            self.focus_screen_calls = []

        @property
        def current_group(self):
            return getattr(self.current_screen, "group", None)

        def focus_screen(self, index, warp=True):
            self.focus_screen_calls.append((index, warp))
            self.current_screen = self.screens[index]

    q = FakeQtile()
    _switch_workspace(q, "2")
    # Only the current screen switches; other monitors keep their workspace.
    assert s0.group is g2 and s1.group is g1b, (s0.group.name, s1.group.name)
    assert g2.screen is s0 and g1b.screen is s1
    assert g1.screen is None and g2b.screen is None
    calls_before = (len(s0.set_group_calls), len(s1.set_group_calls))
    _switch_workspace(q, "2")
    assert (len(s0.set_group_calls), len(s1.set_group_calls)) == calls_before
    assert all(entry[1] is False and entry[2] is False
               for entry in s0.set_group_calls + s1.set_group_calls)
    # The same base on another monitor resolves to its own "b" member.
    assert _pair_group_name("2", 0) == "2" and _pair_group_name("2", 1) == "2b"
    assert _pair_group_name("2b", 0) == "2"
    q.current_screen = s1
    _switch_workspace(q, "2")
    assert s0.group is g2 and s1.group is g2b, (s0.group.name, s1.group.name)
    assert s0.set_group_calls[-1] == ("2", False, False)
    assert s1.set_group_calls[-1] == ("2b", False, False)

    # A stranded pair member never re-syncs the screens: a switch on one
    # screen leaves the other screen's group untouched (T76 regression).
    s0.set_group(g2b, save_prev=False, warp=False)  # strand "2b" on screen 0
    assert s0.group is g2b and s1.group is g2, (s0.group.name, s1.group.name)
    stranded_calls = (len(s0.set_group_calls), len(s1.set_group_calls))
    _switch_workspace(q, "2")  # current screen is s1; its member "2b" is stranded
    assert s0.group is g2b and s1.group is g2, (s0.group.name, s1.group.name)
    assert (len(s0.set_group_calls), len(s1.set_group_calls)) == stranded_calls
    assert g2b.screen is s0 and g2.screen is s1
    s0.set_group(g2, save_prev=False, warp=False)  # unstrand for the next block
    assert s0.group is g2 and s1.group is g2b, (s0.group.name, s1.group.name)

    # Alt+Shift+N: move the focused window to the current screen's pair
    # member, then switch only that screen.
    win = FakeWindow("w", s1.group)
    q.current_window = win
    _win_togroup(q, "3")
    assert win.togroup_calls[-1] == ("3b", False), win.togroup_calls
    assert s0.group.name == "2" and s1.group.name == "3b", (
        s0.group.name, s1.group.name)
    win.group = s1.group

    # Win+Shift+Right moves the focused window to the neighbor screen group
    # and focuses it with warp=True.
    target_focus = []

    class FocusGroup(FakeGroup):
        def focus(self, w, warp=True):
            target_focus.append((w, warp))

    fg = FocusGroup("3b")
    fg.screen = s1
    s1.group = fg
    q.current_screen = s0
    win.group = s0.group
    win.togroup_calls.clear()
    _move_window_to_other_monitor(q, 1)
    assert win.togroup_calls[-1] == ("3b", False), win.togroup_calls
    assert target_focus and target_focus[-1][1] is True, target_focus
    assert q.focus_screen_calls and q.focus_screen_calls[-1] == (1, True), q.focus_screen_calls

    # CompactGroupBox collapses pair members into one logical dot each;
    # a click switches the workspace of its own bar's screen.
    cb = CompactGroupBox.__new__(CompactGroupBox)
    pair_groups = [groups_map[n] for n in ("1", "1b", "2", "2b")]
    cb.qtile = SimpleNamespace(groups=pair_groups)
    cb.hide_unused = False
    cb.visible_groups = None
    cb.DOT_WIDTH = CompactGroupBox.DOT_WIDTH
    cb.spacing = 2
    cb.margin_x = 2
    cb.margin_y = 1
    pairs = cb._workspace_pairs()
    assert [base for base, _members in pairs] == ["1", "2"], pairs
    assert cb.box_width(cb.groups) == 22, cb.box_width(cb.groups)
    assert cb.calculate_length() == 26, cb.calculate_length()
    q.groups = pair_groups
    cb.qtile = q
    cb.bar = SimpleNamespace(screen=s1)
    cb.click = 14.0
    q.current_screen = s0
    left_before = s0.group.name
    cb.select_group()
    assert s0.group.name == left_before, s0.group.name
    assert s1.group.name == "2b", s1.group.name
    assert q.current_screen is s1, q.current_screen.index

    # Startup/reload normalization repairs only the member suffix per screen
    # (e.g. screen1="2" -> "2b") and the active screen follows the cursor.
    n1, n1b, n2, n2b = (
        FakeGroup("1"), FakeGroup("1b"), FakeGroup("2"), FakeGroup("2b")
    )
    ns0 = FakeScreen(0, 1920, n1)
    ns1 = FakeScreen(1, 0, n2)
    n1.screen, n2.screen = ns0, ns1

    class NormQtile:
        def __init__(self):
            self.screens = [ns0, ns1]
            self.groups_map = {"1": n1, "1b": n1b, "2": n2, "2b": n2b}
            self.groups = [n1, n1b, n2, n2b]
            self.current_screen = ns1
            self.current_window = None
            self.focus_screen_calls = []

        @property
        def current_group(self):
            return getattr(self.current_screen, "group", None)

        def focus_screen(self, index, warp=True):
            self.focus_screen_calls.append((index, warp))
            self.current_screen = self.screens[index]

    nq = NormQtile()
    ws = getattr(switcher, "_workspaces", None) if switcher is not None else None
    orig_ptr = getattr(ws, "_pointer_root_xy", None)
    try:
        if ws is not None and hasattr(ws, "_pointer_root_xy"):
            ws._pointer_root_xy = lambda: (2500, 100)
        _normalize_workspace_pairs(nq)
        assert ns0.group is n1 and ns1.group is n2b, (
            ns0.group.name, ns1.group.name)
        assert n2b.screen is ns1 and n1.screen is ns0
        assert nq.current_screen is ns0, nq.current_screen.index
        assert nq.focus_screen_calls[-1] == (0, False), nq.focus_screen_calls

        # Directional focus crosses monitors with warp=True.
        class DirNode:
            def __init__(self, client):
                self.client = client

        class DirLayout:
            def __init__(self, left=None):
                self.left = left

            def find_left(self):
                return DirNode(self.left) if self.left is not None else None

            def find_right(self):
                return None

            def find_up(self):
                return None

            def find_down(self):
                return None

        class DirGroup(FakeGroup):
            def __init__(self, name):
                super().__init__(name)
                self.layout = DirLayout()
                self.current_window = None
                self.focus_calls = []

            def focus(self, w, warp=True):
                self.focus_calls.append((w, warp))
                self.current_window = w
                warp_focus = getattr(w, "focus", None)
                if callable(warp_focus):
                    warp_focus(warp)

        d_l, d_r = DirGroup("1"), DirGroup("1b")
        ds0 = FakeScreen(0, 0, d_l)
        ds1 = FakeScreen(1, 1920, d_r)
        d_l.screen, d_r.screen = ds0, ds1
        dw_l = FakeWindow("left", d_l)
        dw_l2 = FakeWindow("left2", d_l)
        dw_r = FakeWindow("right", d_r)
        d_l.windows = [dw_l, dw_l2]
        d_l.current_window = dw_l
        d_r.windows = [dw_r]
        d_r.current_window = dw_r

        class DirQtile:
            def __init__(self):
                self.screens = [ds0, ds1]
                self.groups_map = {"1": d_l, "1b": d_r}
                self.groups = [d_l, d_r]
                self.current_screen = ds0
                self.current_window = dw_l
                self.focus_screen_calls = []

            @property
            def current_group(self):
                return self.current_screen.group

            def focus_screen(self, index, warp=True):
                self.focus_screen_calls.append((index, warp))
                self.current_screen = self.screens[index]

        dq = DirQtile()
        _focus_direction(dq, "right")
        assert dq.current_screen is ds1, dq.current_screen.index
        assert d_r.focus_calls and d_r.focus_calls[-1] == (dw_r, True), d_r.focus_calls
        assert dq.focus_screen_calls[-1] == (1, True), dq.focus_screen_calls

        dq.current_screen = ds0
        dq.current_window = dw_l
        dq.focus_screen_calls.clear()
        d_l.layout.left = dw_l2
        _focus_direction(dq, "left")
        assert d_l.focus_calls and d_l.focus_calls[-1] == (dw_l2, True), d_l.focus_calls
        assert dq.current_screen is ds0

        # Warp coordinates: libqtile's X11 Window.focus warps the pointer to
        # the window center (width // 2, height // 2) when both warp and
        # cursor_warp are set (backend/x11/window.py). Simulate that contract.
        class WarpWindow:
            def __init__(self, width, height):
                self.width = width
                self.height = height
                self.warp_points = []

            def focus(self, warp=True):
                if warp and cursor_warp:
                    self.warp_points.append((self.width // 2, self.height // 2))

        warp_win = WarpWindow(800, 600)
        d_l.layout.left = warp_win
        d_l.focus_calls.clear()
        _focus_direction(dq, "left")
        assert d_l.focus_calls and d_l.focus_calls[-1] == (warp_win, True), d_l.focus_calls
        assert warp_win.warp_points == [(400, 300)], warp_win.warp_points

        # Alt+Shift+direction moves to the paired group on the neighbor
        # screen, focuses screen/window, and warps to the moved window.
        d_l.layout.left = None
        dw_l.group = d_l
        dw_l.togroup_calls.clear()
        dq.current_screen = ds0
        dq.current_window = dw_l
        dq.focus_screen_calls.clear()
        d_r.focus_calls.clear()
        _move_window_direction(dq, "right")
        assert dw_l.togroup_calls[-1] == ("1b", False), dw_l.togroup_calls
        assert dq.current_screen is ds1, dq.current_screen.index
        assert dq.focus_screen_calls[-1] == (1, True), dq.focus_screen_calls
        assert d_r.focus_calls and d_r.focus_calls[-1] == (dw_l, True), d_r.focus_calls

        dw_l.group = d_r
        d_r.current_window = dw_l
        dq.current_screen = ds1
        dq.current_window = dw_l
        d_l.focus_calls.clear()
        _move_window_direction(dq, "left")
        assert dw_l.togroup_calls[-1] == ("1", False), dw_l.togroup_calls
        assert dq.current_screen is ds0, dq.current_screen.index
        assert d_l.focus_calls and d_l.focus_calls[-1] == (dw_l, True), d_l.focus_calls

        # A sibling window on this monitor wins over the adjacent monitor:
        # a 2-window layout swaps in place instead of jumping screens.
        shuffle_calls = []
        d_l.layout.find_right = lambda: DirNode(dw_l2)
        d_l.layout.shuffle_right = lambda: shuffle_calls.append("right")
        dw_l.group = d_l
        dq.current_screen = ds0
        dq.current_window = dw_l
        dw_l.togroup_calls.clear()
        _move_window_direction(dq, "right")
        assert shuffle_calls == ["right"], shuffle_calls
        assert dw_l.togroup_calls == [], dw_l.togroup_calls
        # Floating windows stay out of the tiling tree: no in-group swap.
        floating = FakeWindow("float", d_l)
        floating.floating = True
        assert _directional_group_neighbor(d_l, floating, "right") is None
        # No sibling that way: the adjacent monitor is still the target.
        d_l.layout.find_right = lambda: None
        dw_l.togroup_calls.clear()
        _move_window_direction(dq, "right")
        assert dw_l.togroup_calls[-1] == ("1b", False), dw_l.togroup_calls
        # No sibling monitor either: native shuffle remains the fallback.
        d_l.layout.find_down = lambda: DirNode(dw_l2)
        d_l.layout.shuffle_down = lambda: shuffle_calls.append("down")
        dq.current_screen = ds0
        dq.current_window = dw_l
        _move_window_direction(dq, "down")
        assert shuffle_calls == ["right", "down"], shuffle_calls

        # Independent group names move to the neighbor screen's active group.
        class MoveQtile:
            def __init__(self, screens, groups, win):
                self.screens = screens
                self.groups_map = {g.name: g for g in groups}
                self.groups = groups
                self.current_screen = screens[0]
                self.current_window = win
                self.focus_screen_calls = []

            @property
            def current_group(self):
                return self.current_screen.group

            def focus_screen(self, index, warp=True):
                self.focus_screen_calls.append((index, warp))
                self.current_screen = self.screens[index]

        ig0, ig1 = DirGroup("scratch-a"), DirGroup("scratch-b")
        is0 = FakeScreen(0, 0, ig0)
        is1 = FakeScreen(1, 1920, ig1)
        ig0.screen, ig1.screen = is0, is1
        iw = FakeWindow("ind", ig0)
        ig0.windows, ig1.windows = [iw], []
        ig0.current_window = iw
        iq = MoveQtile([is0, is1], [ig0, ig1], iw)
        _move_window_direction(iq, "right")
        assert iw.togroup_calls[-1] == ("scratch-b", False), iw.togroup_calls
        assert iq.current_screen is is1 and iq.focus_screen_calls[-1] == (1, True)
        assert ig1.focus_calls and ig1.focus_calls[-1] == (iw, True), ig1.focus_calls

        # Vertical adjacency works down and up.
        vg0, vg1 = DirGroup("vtop"), DirGroup("vbottom")
        vs0 = FakeScreen(0, 0, vg0)
        vs1 = FakeScreen(1, 0, vg1)
        vs1.y = 1080
        vg0.screen, vg1.screen = vs0, vs1
        vw = FakeWindow("vert", vg0)
        vg0.windows, vg1.windows = [vw], []
        vg0.current_window = vw
        vq = MoveQtile([vs0, vs1], [vg0, vg1], vw)
        _move_window_direction(vq, "down")
        assert vw.togroup_calls[-1] == ("vbottom", False), vw.togroup_calls
        assert vq.current_screen is vs1 and vq.focus_screen_calls[-1] == (1, True)
        assert vg1.focus_calls and vg1.focus_calls[-1] == (vw, True), vg1.focus_calls
        vw.group = vg1
        vg1.current_window = vw
        vq.current_screen = vs1
        vq.current_window = vw
        _move_window_direction(vq, "up")
        assert vw.togroup_calls[-1] == ("vtop", False), vw.togroup_calls
        assert vq.current_screen is vs0 and vq.focus_screen_calls[-1] == (0, True)
        assert vg0.focus_calls and vg0.focus_calls[-1] == (vw, True), vg0.focus_calls

        # New windows route to the cursor screen before manage() adds them.
        if ws is not None and hasattr(ws, "_pointer_root_xy"):
            ws._pointer_root_xy = lambda: (2500, 400)
        dq.current_screen = ds0
        _on_client_new_route(SimpleNamespace(qtile=dq))
        assert dq.current_screen is ds1, dq.current_screen.index
        assert dq.focus_screen_calls[-1] == (1, False), dq.focus_screen_calls
    finally:
        if ws is not None and orig_ptr is not None:
            ws._pointer_root_xy = orig_ptr

    # The desktop wallpaper window is pinned mapped: hiding its group must
    # never unmap it (that exposes the black root window = wallpaper blink).
    class FakeDesktop:
        def __init__(self):
            self.window = SimpleNamespace(get_wm_type=lambda: "desktop")
            self.floating = True
            self.minimized = False
            self.hidden = False
            self.below = None
            self.bottom = None
            self.hide_calls = 0

        def hide(self):
            self.hide_calls += 1

        def keep_below(self, value):
            self.below = value

        def move_to_bottom(self):
            self.bottom = True

    fd = FakeDesktop()
    _setup_desktop_window(q, fd)
    try:
        assert fd in _desktops
        assert fd.below is True and fd.bottom is True
        assert getattr(fd, "_wallpaper_pinned", False) is True
        fd.hide()
        assert fd.hide_calls == 0, fd.hide_calls
    finally:
        _desktops.remove(fd)

    assert cursor_warp is True
    return True


def _show_desktop_self_test():
    global _show_desktop

    class FakeWindow:
        def __init__(self, name, group, floating=False, wm_type="normal",
                     kept_above=False, width=400, height=300, hidden=False,
                     wm_class=(), override_redirect=False, fullscreen=False):
            self.name = name
            self.group = group
            self.floating = floating
            self.fullscreen = fullscreen
            self.minimized = False
            self.hidden = hidden
            self.wm_type = wm_type
            self.kept_above = kept_above
            self.width = width
            self.height = height
            self.borderwidth = 1
            self.bordercolor = "#ffffff"
            self.place_calls = []
            self._wm_class = tuple(wm_class)
            self.override_redirect = override_redirect

        def get_wm_class(self):
            return self._wm_class or None

        def get_wm_type(self):
            return self.wm_type

        def info(self):
            return {"x": 10, "y": 20, "width": self.width, "height": self.height}

        def unhide(self):
            self.hidden = False

        def place(self, *args):
            self.place_calls.append(args)

    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.windows = []
            self.screen = None

    class FakeScreen:
        def __init__(self, index, x, width, group):
            self.index = index
            self.x = x
            self.y = 0
            self.width = width
            self.height = 1080
            self.group = group
            group.screen = self
            self.set_group_calls = []

        def set_group(self, group, save_prev=False, warp=False):
            prev = self.group
            if prev is not None:
                prev.screen = None
            self.group = group
            if group is not None:
                group.screen = self
            self.set_group_calls.append((group.name if group else None, save_prev, warp))

    class FakeQtile:
        def __init__(self, screens):
            self.screens = list(screens)
            self.current_screen = screens[0]
            self.core = SimpleNamespace(get_mouse_position=lambda: (0, 0))
            self.current_group = screens[0].group

    g_left = FakeGroup("1")
    g_left2 = FakeGroup("2")
    g_right = FakeGroup("1b")
    g_right2 = FakeGroup("2b")
    s_left = FakeScreen(0, 0, 1920, g_left)
    s_right = FakeScreen(1, 1920, 1440, g_right)
    wl = FakeWindow("left-win", g_left)
    g_left.windows.append(wl)
    wr = FakeWindow("right-win", g_right)
    g_right.windows.append(wr)
    wf = FakeWindow("right-float", g_right, floating=True)
    g_right.windows.append(wf)
    wd = FakeWindow("desktop", g_right, wm_type="desktop")
    g_right.windows.append(wd)
    wtop = FakeWindow("top", g_right, kept_above=True)
    g_right.windows.append(wtop)
    wsmall = FakeWindow("small-float", g_right, floating=True, width=40, height=40)
    g_right.windows.append(wsmall)
    wblank = FakeWindow("", g_right, floating=True)
    g_right.windows.append(wblank)
    wr2 = FakeWindow("right-win-2", g_right2)
    g_right2.windows.append(wr2)
    q = FakeQtile([s_left, s_right])
    ws = getattr(switcher, "_workspaces", None) if switcher is not None else None
    orig_query = getattr(ws, "_pointer_root_xy", None)

    def set_cursor(x, y):
        if ws is not None and hasattr(ws, "_pointer_root_xy"):
            ws._pointer_root_xy = lambda: (x, y)
        else:
            q.core = SimpleNamespace(get_mouse_position=lambda: (x, y))

    try:
        _show_desktop.clear()
        # Cursor on right screen overrides keyboard-focused left current_screen.
        q.current_screen = s_left
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert wr.minimized and wf.minimized, (wr.minimized, wf.minimized)
        assert not wl.minimized, wl.minimized
        assert not any(w.minimized for w in (wd, wtop, wsmall, wblank))
        _toggle_show_desktop(q)
        assert not wr.minimized and not wf.minimized
        assert wf.place_calls, wf.place_calls

        # Each screen toggles and restores independently.
        _show_desktop.clear()
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert wr.minimized and not wl.minimized
        set_cursor(100, 100)
        _toggle_show_desktop(q)
        assert wl.minimized and wr.minimized
        _toggle_show_desktop(q)
        assert not wl.minimized and wr.minimized
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert not wr.minimized and not wl.minimized

        # Second press restores the stored previous group on that screen.
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert wr.minimized and len(_show_desktop) == 1
        s_right.set_group(g_right2)
        _toggle_show_desktop(q)
        assert s_right.group is g_right, s_right.group.name
        assert not wr.minimized and not wr2.minimized
        assert s_right.set_group_calls[-1][0] == "1b"

        # 12px strip click toggles its own bar's screen regardless of cursor.
        _show_desktop.clear()
        set_cursor(100, 100)
        strip = _show_desktop_strip()
        assert strip.length == 12 == SHOW_DESKTOP_STRIP_WIDTH
        strip.qtile = q
        strip.bar = SimpleNamespace(screen=s_right, draw=lambda: None)
        strip.button_press(6, 18, 1)
        assert wr.minimized and not wl.minimized
        strip.button_press(6, 18, 1)
        assert not wr.minimized and not wl.minimized

        # T135 ignore rules: topmost/no-titlebar popups and ignored
        # classes/titles are skipped, a normal window hides and restores, and
        # a skipped window is never touched by either half of the toggle.
        _show_desktop.clear()
        g_ignore = FakeGroup("ignore")
        s_ignore = FakeScreen(2, 3840, 1920, g_ignore)
        q.screens.append(s_ignore)
        wnormal = FakeWindow("normal", g_ignore)
        wtopmost = FakeWindow("", g_ignore, kept_above=True)
        wpopup = FakeWindow("popup", g_ignore, wm_type="notification")
        wor = FakeWindow("or", g_ignore, override_redirect=True)
        wtitle = FakeWindow("qtile-mouse-spotlight", g_ignore)
        wpip = FakeWindow("Picture-in-Picture", g_ignore)
        wpip2 = FakeWindow("YouTube - Picture in picture", g_ignore)
        skipped = [wtopmost, wpopup, wor, wtitle, wpip, wpip2]
        g_ignore.windows.extend([wnormal] + skipped)
        set_cursor(3900, 500)
        _toggle_show_desktop(q)
        assert wnormal.minimized
        assert not any(w.minimized or w.place_calls for w in skipped)
        _toggle_show_desktop(q)
        assert not wnormal.minimized
        assert not any(w.minimized or w.place_calls for w in skipped)

        # A fullscreen window comes back fullscreen, not tiled or re-placed.
        g_fs = FakeGroup("fs")
        s_fs = FakeScreen(3, 5760, 1920, g_fs)
        q.screens.append(s_fs)
        wfs = FakeWindow("full", g_fs, fullscreen=True)
        g_fs.windows.append(wfs)
        set_cursor(5800, 500)
        _toggle_show_desktop(q)
        assert wfs.minimized
        _toggle_show_desktop(q)
        assert not wfs.minimized and wfs.fullscreen is True, wfs.fullscreen
        assert not wfs.place_calls, wfs.place_calls
        q.screens.remove(s_fs)
        q.screens.remove(s_ignore)

        # The record lives on the qtile object: a reload resets the module
        # dict but the second Win+D still restores the minimized windows.
        set_cursor(2500, 500)
        _toggle_show_desktop(q)
        assert wr.minimized
        assert q._show_desktop_record is _show_desktop
        _show_desktop = {}  # simulated reload: fresh module dict
        _toggle_show_desktop(q)
        assert not wr.minimized
        assert not q._show_desktop_record
    finally:
        _show_desktop.clear()
        if ws is not None and orig_query is not None:
            ws._pointer_root_xy = orig_query
    return True


def _volume_battery_popup_self_test():
    """Offline assertions for volume/battery popup helpers and builders."""
    import ui.volume as ui_volume

    assert parse_pactl_volume("Volume: front-left: 32768 /  50% / -18.06 dB") == 50
    assert parse_pactl_volume("Volume: mono: 65536 / 100% / 0.00 dB") == 100
    assert parse_pactl_volume("Volume: mono: 98304 / 150% / 0.00 dB") == 100
    assert parse_pactl_volume("garbage") is None
    assert parse_pactl_mute("Mute: yes\n") is True
    assert parse_pactl_mute("Mute: no\n") is False
    assert parse_pactl_mute("Mute: 1") is True
    assert parse_pactl_mute("Mute: 0") is False
    assert parse_pactl_mute("") is None
    assert clamp_percent(42.6) == 43
    assert clamp_percent(-5) == 0
    assert clamp_percent(140) == 100
    assert clamp_percent("bad") is None
    assert volume_popup_label(40, False) == "Volume 40%"
    assert volume_popup_label(40, True) == "Volume 40% (muted)"
    sinks_text = (
        "982\talsa_output.pci-0000_00_1f.3.hdmi-stereo\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
        "983\talsa_output.usb-headset.analog-stereo\tPipeWire\ts32le 2ch 48000Hz\tRUNNING\n"
    )
    assert parse_short_devices(sinks_text) == [
        {"index": 982, "name": "alsa_output.pci-0000_00_1f.3.hdmi-stereo"},
        {"index": 983, "name": "alsa_output.usb-headset.analog-stereo"},
    ]
    sources_text = (
        "982\talsa_output.pci-0000_00_1f.3.hdmi-stereo.monitor\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
        "990\talsa_input.pci-0000_00_1f.3.analog-stereo\tPipeWire\ts32le 2ch 48000Hz\tRUNNING\n"
    )
    assert parse_short_devices(sources_text) == [
        {"index": 990, "name": "alsa_input.pci-0000_00_1f.3.analog-stereo"}
    ]
    assert parse_short_devices("") == []
    assert parse_pactl_default(
        "Server Name: PulseAudio\n"
        "Default Sample Specification: float32le 2ch 48000Hz\n"
        "Default Sink: sink-a\n"
        "Default Source: source-b\n"
    ) == {"sink": "sink-a", "source": "source-b"}
    assert parse_pactl_default("") == {}
    inputs_text = (
        "Sink Input #42\n"
        "\tDriver: protocol-native.c\n"
        "\tMute: no\n"
        "\tVolume: front-left: 32768 /  50% / -18.06 dB,   front-right: 32768 /  50% / -18.06 dB\n"
        "\tProperties:\n"
        '\t\tapplication.name = "mpv"\n'
        '\t\tmedia.name = "movie.mkv"\n'
        "\n"
        "Sink Input #43\n"
        "\tDriver: protocol-native.c\n"
        "\tMute: yes\n"
        "\tVolume: mono: 26214 /  40% / -23.90 dB\n"
        "\tProperties:\n"
        '\t\tmedia.name = "YouTube"\n'
    )
    streams = parse_sink_inputs(inputs_text)
    assert [(s["index"], s["app"], s["volume"], s["muted"]) for s in streams] == [
        (42, "mpv", 50, False),
        (43, "YouTube", 40, True),
    ]
    assert parse_sink_inputs("") == []
    stream_rows = volume_stream_rows(streams)
    assert [r["value"] for r in stream_rows] == [50, 40]
    assert [r["label"] for r in stream_rows] == ["mpv", "YouTube"]
    state_a = {
        "default_sink": "sink-a",
        "default_source": None,
        "sinks": parse_short_devices(sinks_text),
        "sources": parse_short_devices(sources_text),
        "streams": streams,
    }
    state_b = dict(state_a, streams=streams[:1])
    assert volume_flyout_signature(state_a) == volume_flyout_signature(dict(state_a))
    assert volume_flyout_signature(state_a) != volume_flyout_signature(state_b)

    fake = {"volume": 40, "muted": False, "calls": []}

    def fake_pactl(*args):
        fake["calls"].append(args)
        command = args[0]
        if command == "get-sink-volume":
            return f"Volume: mono: 32768 / {fake['volume']}% / -20.00 dB"
        if command == "get-sink-mute":
            return "Mute: yes" if fake["muted"] else "Mute: no"
        if command == "set-sink-volume":
            fake["volume"] = int(str(args[2]).rstrip("%"))
            return ""
        if command == "set-sink-mute":
            fake["muted"] = args[2] == "1"
            return ""
        return None

    original_pactl = ui_volume.run_pactl
    ui_volume.run_pactl = fake_pactl
    try:
        holder = {"mute_memory": None}
        assert toggle_volume_icon(holder) == (0, True)
        assert holder["mute_memory"] == 40
        assert fake["volume"] == 0 and fake["muted"] is True
        assert toggle_volume_icon(holder) == (40, False)
        assert holder["mute_memory"] is None
        assert fake["volume"] == 40 and fake["muted"] is False
    finally:
        ui_volume.run_pactl = original_pactl

    if PopupGridLayout is not None and PopupSlider is not None and PopupText is not None:
        flyout_state = {
            "sink_volume": 40,
            "sink_muted": True,
            "source_volume": 60,
            "default_sink": "alsa_output.pci-0000_00_1f.3.hdmi-stereo",
            "default_source": "alsa_input.pci-0000_00_1f.3.analog-stereo",
            "sinks": parse_short_devices(sinks_text),
            "sources": parse_short_devices(sources_text),
            "streams": streams,
        }
        volume_flyout = VolumeFlyout(None)
        volume_flyout.holder["expanded"] = True
        volume_flyout.holder["state"] = flyout_state
        volume_popup = volume_flyout.build(None)
        assert volume_popup is not None
        controls = volume_flyout.holder["controls"]
        assert controls["volume_label"].text == "Volume 40% (muted)"
        assert controls["volume_slider"].value == 40
        assert controls["volume_icon"].text == MUTE_ICON
        assert controls["sink_mark_0"].text == CHECK_ICON
        assert controls["sink_mark_1"].text == ""
        assert controls["source_mark_0"].text == CHECK_ICON
        assert controls["source_slider"].value == 60
        assert controls["app_name_0"].text == "mpv"
        assert controls["app_slider_0"].value == 50
        assert controls["app_slider_1"].value == 40
        collapsed = VolumeFlyout(None)
        collapsed.holder["state"] = flyout_state
        collapsed.build(None)
        collapsed_names = set(collapsed.holder["controls"])
        assert "app_slider_0" not in collapsed_names
        assert "apps_toggle" in collapsed_names
    if DockWidget is not None:
        assert issubclass(VolumeDockWidget, DockWidget)
    return True


def _battery_flyout_self_test():
    """Offline assertions for multi-battery aggregation, flyout rows and auto-hide."""
    # progression math
    assert _battery_progress_cells(None) == 0
    assert _battery_progress_cells(0, 10) == 0
    assert _battery_progress_cells(5, 10) == 1
    assert _battery_progress_cells(42, 10) == 4
    assert _battery_progress_cells(50, 10) == 5
    assert _battery_progress_cells(99, 10) == 10
    assert _battery_progress_cells(100, 10) == 10
    assert _battery_progress_bar(50, 10) == "\u2588" * 5 + "\u2591" * 5
    assert len(_battery_progress_bar(42)) == BATTERY_PROGRESS_CELLS
    assert _battery_glyph(95) == "\uf240"
    assert _battery_glyph(10) == "\uf244"
    assert _format_battery_duration(3600) == "1h 00m"
    assert _format_battery_duration(3660) == "1h 01m"
    assert _format_battery_duration(59) == "0m"
    assert _format_battery_duration(None) is None

    # multi-battery sum: energy-weighted, not a plain average
    dev0 = {
        "name": "BAT0", "capacity": 50, "status": "discharging",
        "energy_now": 10_000_000, "energy_full": 20_000_000, "power_now": 1_000_000,
    }
    dev1 = {
        "name": "BAT1", "capacity": 75, "status": "discharging",
        "energy_now": 30_000_000, "energy_full": 40_000_000, "power_now": 3_000_000,
    }
    summary = _battery_summary([dev0, dev1], False)
    assert summary["percent"] == 67, summary["percent"]
    assert summary["status"] == "discharging"
    assert summary["seconds_left"] == 10 * 3600
    assert _battery_status_line(summary) == "Discharging \u00b7 10h 00m left"

    # charge fallback when energy is not reported
    charge_summary = _battery_summary([
        {"name": "BAT0", "charge_now": 500_000, "charge_full": 1_000_000},
        {"name": "BAT1", "charge_now": 1_500_000, "charge_full": 2_000_000},
    ])
    assert charge_summary["percent"] == 67

    # popup lines for charging / discharging / full
    charging = _battery_summary([{
        "name": "BAT0", "capacity": 50, "status": "charging",
        "energy_now": 30_000_000, "energy_full": 60_000_000, "power_now": 15_000_000,
    }], True)
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(
            charging, {"available": False, "reason": "no daemon"}
        )
    }
    assert rows["battery_big_percent"]["text"] == "50%"
    assert rows["battery_progress"]["text"] == _battery_progress_bar(50)
    assert rows["battery_status"]["text"] == "Charging \u00b7 2h 00m to full"
    assert rows["battery_ac"]["text"] == "AC online"
    assert rows["power_mode_hint"]["text"] == "no daemon"
    assert "battery_device_0" not in rows

    full = _battery_summary([{"name": "BAT0", "capacity": 100, "status": "full"}], True)
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(full, {"available": False})
    }
    assert rows["battery_status"]["text"] == "Full \u00b7 plugged in"

    discharging = _battery_summary([{
        "name": "BAT0", "capacity": 40, "status": "discharging",
        "energy_now": 20_000_000, "energy_full": 50_000_000, "power_now": 5_000_000,
    }], False)
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(discharging, {"available": False})
    }
    assert rows["battery_status"]["text"] == "Discharging \u00b7 4h 00m left"
    assert rows["battery_ac"]["text"] == "On battery"

    # one row per battery when there is more than one
    rows = {
        row["name"]: row
        for row in _battery_popup_lines(summary, {"available": False})
    }
    assert rows["battery_device_0"]["text"].startswith("BAT0")
    assert rows["battery_device_1"]["text"].startswith("BAT1")

    # power mode parsing + honest degradation
    assert _parse_powerprofiles_list(
        "  power-saver:\n    Driver: placeholder\n"
        "* balanced:\n    Driver: placeholder\n  performance:\n"
    ) == ["power-saver", "balanced", "performance"]
    assert _parse_platform_profile(
        "low-power balanced performance", "balanced"
    ) == ["low-power", "balanced", "performance"]

    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[1] == "get":
            return SimpleNamespace(stdout="balanced\n", returncode=0)
        return SimpleNamespace(
            stdout="* balanced:\n  power-saver:\n  performance:\n", returncode=0
        )

    pp = _power_mode_state(
        sysfs_root="/nonexistent",
        which=lambda name: "/usr/bin/powerprofilesctl",
        run=fake_run,
    )
    assert pp["available"] is True
    assert pp["source"] == "powerprofilesctl"
    assert pp["current"] == "balanced"
    assert pp["modes"] == ["balanced", "power-saver", "performance"]
    assert calls and calls[0][1] == "get"

    with tempfile.TemporaryDirectory() as td:
        missing = _power_mode_state(sysfs_root=td, which=lambda name: None)
        assert missing["available"] is False
        assert "No power daemon" in missing["reason"]

        # no-battery hide decision, then re-show when a battery appears
        assert _battery_present(td) is False
        widget = SysBattery(sysfs_root=td)
        assert widget._present() is False
        assert widget.calculate_length() == 0
        assert widget.poll() == ""
        os.makedirs(os.path.join(td, "BAT0"))
        for name, value in (
            ("type", "Battery"),
            ("present", "1"),
            ("status", "Discharging"),
            ("capacity", "42"),
            ("energy_now", "4200000"),
            ("energy_full", "10000000"),
            ("power_now", "1000000"),
        ):
            with open(os.path.join(td, "BAT0", name), "w", encoding="utf-8") as fh:
                fh.write(value)
        os.makedirs(os.path.join(td, "AC"))
        with open(os.path.join(td, "AC", "online"), "w", encoding="utf-8") as fh:
            fh.write("0")
        assert _battery_present(td) is True
        assert widget._present() is True
        assert widget.calculate_length() > 0
        assert widget.poll() == "BAT 42%"

        os.makedirs(os.path.join(td, "firmware", "acpi"))
        with open(
            os.path.join(td, "firmware", "acpi", "platform_profile"),
            "w", encoding="utf-8",
        ) as fh:
            fh.write("balanced")
        with open(
            os.path.join(td, "firmware", "acpi", "platform_profile_choices"),
            "w", encoding="utf-8",
        ) as fh:
            fh.write("low-power balanced performance")
        available = _power_mode_state(sysfs_root=td, which=lambda name: None)
        assert available["available"] is True
        assert available["source"] == "platform_profile"
        assert available["current"] == "balanced"
        assert available["modes"] == ["low-power", "balanced", "performance"]
        rows = {
            row["name"]: row
            for row in _battery_popup_lines(widget._summary(), available)
        }
        assert rows["power_mode_label_1"]["text"] == "Balanced"
        assert rows["power_mode_mark_1"]["text"] == CHECK_ICON
        assert _set_power_mode("performance", available) is True
        assert available["current"] == "performance"
        assert _set_power_mode("turbo", available) is False

        if PopupGridLayout is not None and PopupText is not None:
            battery_flyout = BatteryFlyout(None)
            unavailable = {
                "available": False,
                "reason": "No power daemon (powerprofilesctl or platform_profile)",
            }
            battery_flyout.holder["state"] = {
                "summary": summary,
                "power_mode": unavailable,
            }
            popup = battery_flyout.build(None)
            assert popup is not None
            controls = battery_flyout.holder["controls"]
            assert controls["battery_big_icon"].text == _battery_glyph(
                summary["percent"]
            )
            assert controls["battery_progress"].text == _battery_progress_bar(
                summary["percent"]
            )
            assert controls["power_mode_hint"].text == unavailable["reason"]
    return True


def _auto_hide_self_test():
    """Offline assertions for event-driven FloatingPillBar auto-hide + slide."""
    defaults = {name: value for name, value, _desc in FloatingPillBar.EXTRA_DEFAULTS}
    assert defaults["auto_hide"] is True
    for removed in ("poll_interval", "idle_poll_interval", "approach_zone"):
        assert removed not in defaults

    handles = []
    clock = [0.0]

    def call_later(delay, callback):
        handle = SimpleNamespace(
            delay=float(delay), callback=callback, cancelled=False, fired=False
        )
        handle.cancel = lambda: setattr(handle, "cancelled", True)
        handles.append(handle)
        return handle

    def frames():
        return [
            h for h in handles
            if not h.cancelled and not h.fired
            and h.delay == FloatingPillBar.SLIDE_FRAME_INTERVAL
        ]

    def fire(handle):
        handle.fired = True
        handle.callback()

    calls = []
    pill = object.__new__(FloatingPillBar)
    for name, value in defaults.items():
        setattr(pill, name, value)
    pill.height, pill.width = 44, 1920
    pill.x, pill.y = 0, 1042
    pill.horizontal, pill.size, pill.border_width = True, 44, [0, 0, 0, 0]
    pill.widgets, pill._has_cursor = [], None
    pill.qtile = SimpleNamespace(call_later=call_later)
    pill.window = SimpleNamespace(place=lambda *args: calls.append(("place",) + args))
    pill.drawer = SimpleNamespace(
        clear_rect=lambda *args: calls.append(("clear",) + args),
        draw=lambda *args: calls.append(("flush",) + args),
    )
    pill.set_layer = lambda: calls.append(("layer",))
    pill.draw = lambda: calls.append(("draw",))
    pill._refresh_poll_widgets = lambda: calls.append(("refresh",))
    pill._hidden, pill._hide_handle, pill._finalized = False, None, False

    def run_frames(limit=200):
        placed = []
        for _ in range(limit):
            pending = frames()
            if not pending:
                break
            clock[0] += FloatingPillBar.SLIDE_FRAME_INTERVAL * 1000.0
            before = len(calls)
            fire(pending[-1])
            placed.extend(entry[2] for entry in calls[before:] if entry[0] == "place")
        return placed

    height, hot = 44, defaults["hot_zone"]
    span = height - hot
    shown_y, hidden_y = pill.y, pill.y + span
    real_clock = ui_tween.monotonic_ms
    ui_tween.monotonic_ms = lambda: clock[0]
    try:
        pill.process_pointer_leave(0, 0)
        assert len(handles) == 1 and handles[0].delay == defaults["hide_delay"]
        pill.process_pointer_enter(0, 0)
        assert handles[0].cancelled and pill._hide_handle is None

        # Hide slides down; _hidden flips only when the tween ends exactly at
        # the hot-zone offset.
        pill.process_pointer_leave(0, 0)
        fire(handles[-1])
        assert pill._hidden is False
        ys = run_frames()
        assert ys == sorted(ys) and any(shown_y < y < hidden_y for y in ys)
        assert ys[-1] == hidden_y and pill._hidden is True
        assert ("place", 0, hidden_y, 1920, height, 0, None) in calls
        # The hidden offset leaves only the reveal strip on screen: the window
        # never extends above the bottom hot zone, and the strip is erased
        # (clear + flush) so no dock pixels leak while idle.
        assert hidden_y == pill.y + height - hot
        assert (pill.y + height) - hidden_y == hot
        assert ("clear", 0, 0, 1920, hot) in calls
        assert ("flush", 0, 0, 1920, hot) in calls
        handled = len(handles)
        pill.process_pointer_leave(0, 0)
        assert len(handles) == handled  # a hidden bar does not reschedule

        # Reveal slides up; a mid-flight hide request reverses the same tween
        # from its current value instead of jumping.
        calls.clear()
        pill.process_pointer_enter(0, 0)
        assert pill._hidden is False
        clock[0] += FloatingPillBar.SLIDE_FRAME_INTERVAL * 1000.0
        fire(frames()[-1])
        slide = pill._slide
        before_y = [entry[2] for entry in calls if entry[0] == "place"][-1]
        pill.process_pointer_leave(0, 0)
        fire(handles[-1])
        assert pill._slide is slide and pill._slide_target_hidden
        clock[0] += FloatingPillBar.SLIDE_FRAME_INTERVAL * 1000.0
        fire(frames()[-1])
        after_y = [entry[2] for entry in calls if entry[0] == "place"][-1]
        assert before_y <= after_y <= hidden_y
        run_frames()
        assert pill._hidden is True
        assert ("clear", 0, 0, 1920, hot) in calls

        # ANIMATION_SCALE=0 snaps in one step, exactly like the instant path.
        ui_tween.ANIMATION_SCALE = 0
        try:
            calls.clear()
            pill.process_pointer_enter(0, 0)
            assert pill._hidden is False
            placed = [entry[2] for entry in calls if entry[0] == "place"]
            assert placed == [shown_y]
            calls.clear()
            pill.process_pointer_leave(0, 0)
            fire(handles[-1])
            assert pill._hidden is True
            placed = [entry[2] for entry in calls if entry[0] == "place"]
            assert placed == [hidden_y]
            assert frames() == []
        finally:
            ui_tween.ANIMATION_SCALE = 1.0
    finally:
        ui_tween.monotonic_ms = real_clock

    reached = []
    del pill.draw  # drop the instance stub so the real override runs
    bar_draw, bar_finalize = bar.Bar.draw, bar.Bar.finalize
    bar.Bar.draw = lambda self: reached.append("draw")
    bar.Bar.finalize = lambda self: None
    try:
        pill._hidden = True
        pill.draw()
        assert reached == []
        pill._hidden = False
        pill.draw()
        assert reached == ["draw"]
        pill._hide_handle = handles[-1]
        pill.finalize()
    finally:
        bar.Bar.draw, bar.Bar.finalize = bar_draw, bar_finalize
    assert handles[-1].cancelled and pill._hide_handle is None and pill._finalized

    # T76: only the FOCUSED window drives the fullscreen hide; an unfocused
    # fullscreen window (behind the focused app) keeps the bar clickable.
    full_win = SimpleNamespace(fullscreen=True)
    other_win = SimpleNamespace(fullscreen=False)
    group = SimpleNamespace(windows=[full_win, other_win], current_window=other_win)
    pill.screen = SimpleNamespace(group=group)
    assert pill._fullscreen_active() is False
    group.current_window = full_win
    assert pill._fullscreen_active() is True
    actions = []
    pill._finalized = False
    pill._hidden = False
    pill._fullscreen_hidden = False
    pill._cancel_hide = lambda: actions.append("cancel")
    pill._hide_bar = lambda: (setattr(pill, "_hidden", True), actions.append("hide"))
    pill._reveal_bar = lambda: (setattr(pill, "_hidden", False), actions.append("reveal"))
    pill._sync_fullscreen()
    assert pill._hidden is True and pill._fullscreen_hidden is True, actions
    group.current_window = other_win
    pill._sync_fullscreen()
    assert pill._hidden is False and pill._fullscreen_hidden is False, actions
    return True


def _fullscreen_layout_self_test():
    """Offline assertions that a fullscreen window frees its tiling slot."""
    a, b, c = SimpleNamespace(name="a"), SimpleNamespace(name="b"), SimpleNamespace(name="c")

    class FakeLayout:
        def __init__(self, clients):
            self.clients = list(clients)
            self.removed = []

        def remove(self, win):
            self.removed.append(win)
            if win in self.clients:
                self.clients.remove(win)

    layout_obj = FakeLayout([a, b])
    group = SimpleNamespace(
        tiled_windows=[a, b],
        layouts=[layout_obj],
        layout_all_calls=0,
    )
    group.layout_all = lambda: setattr(group, "layout_all_calls", group.layout_all_calls + 1)
    a.group = group
    _detach_fullscreen_from_layout(a)
    assert group.tiled_windows == [b], group.tiled_windows
    assert layout_obj.clients == [b], layout_obj.clients
    assert group.layout_all_calls == 1
    # Idempotent: an already detached (or floating) window is left alone.
    _detach_fullscreen_from_layout(a)
    assert group.layout_all_calls == 1
    c.group = group
    _detach_fullscreen_from_layout(c)
    assert group.layout_all_calls == 1
    return True


def _desktop_layer_self_test():
    """Offline assertions that desktops end below normal windows in the X stack."""
    # QueryTree order is bottom -> top.
    assert _desktop_stack_plan([10, 20, 30], {20}) == [(20, 10)]
    assert _desktop_stack_plan([20, 10, 30], {20}) == []
    assert _desktop_stack_plan([10, 20, 30, 40], {20, 40}) == [(20, 10), (40, 10)]
    assert _desktop_stack_plan([7], {7}) == []
    assert _desktop_stack_plan([], {1}) == []

    import xcffib.xproto as xproto

    class _Group:
        name = "1"

    class _Screen:
        x = 0
        y = 0
        width = 1920
        height = 1080

    class _Root:
        def __init__(self, stack):
            self.stack = [int(wid) for wid in stack]

        def query_tree(self):
            return list(self.stack)

        def move_below(self, wid, sibling):
            self.stack.remove(wid)
            self.stack.insert(self.stack.index(sibling), wid)

    class _Core:
        def __init__(self, root):
            self._root = root

    class _XWindow:
        def __init__(self, wid, root):
            self.wid = wid
            self.root = root
            self.calls = []

        def configure(self, **kwargs):
            self.calls.append(kwargs)
            if kwargs.get("stackmode") == xproto.StackMode.Below:
                self.root.move_below(self.wid, kwargs["sibling"])

    class _Desktop:
        def __init__(self, wid, group, root):
            self.window = _XWindow(wid, root)
            self.group = group
            self.floating = True
            self.minimized = False
            self.hidden = False
            self.can_steal_focus = True
            self.borderwidth = 0
            self.bordercolor = "#000000"
            self.placed = []
            self.lowered = []

        def place(self, *args):
            self.placed.append(args)

        def keep_below(self, enable):
            self.lowered.append(("below", enable))

        def move_to_bottom(self):
            self.lowered.append(("bottom",))

    class _Qtile:
        def __init__(self, root, windows):
            self.screens = [screen]
            self.current_screen = screen
            self.core = _Core(root)
            self.windows_map = windows

    screen = _Screen()
    screen.group = _Group()
    desktop_wid, normal_wid = 0x1000008, 0x120000E
    root = _Root([normal_wid, desktop_wid])
    desktop = _Desktop(desktop_wid, screen.group, root)
    qtile = _Qtile(root, {desktop_wid: desktop})
    _desktops.append(desktop)
    try:
        _sync_desktops(qtile)
        assert desktop.placed, "desktop not placed on the virtual screen"
        assert desktop.lowered[-1] == ("bottom",)
        assert desktop.window.calls == [
            {"stackmode": xproto.StackMode.Below, "sibling": normal_wid}
        ], desktop.window.calls
        assert root.stack == [desktop_wid, normal_wid]
        desktop.window.calls.clear()
        _sync_desktops(qtile)
        assert desktop.window.calls == [], "desktop restacked while already below"
    finally:
        _desktops.remove(desktop)
    return True


def _taskbar_stack_plan_self_test():
    """Offline fake-layer assertions that taskbars stack over windows, under fullscreen."""
    # QueryTree order is bottom -> top; layers are EWMH booleans from
    # get_layering_information(), lowest layer first (libqtile's ordering).
    bar, bar_b = 0x2000001, 0x2000002
    normal, above, full, scratch = 0x3000001, 0x3000002, 0x3000003, 0x3000004
    normal_layer = (False, False, True, False, False, False)
    above_layer = (False, False, False, True, False, False)
    full_layer = (False, False, False, False, True, False)
    scratch_layer = (False, False, False, False, False, True)

    # Nothing to move without a stack, a mapped bar or managed window layers.
    assert _taskbar_stack_plan([], {bar}, {normal: normal_layer}) == []
    assert _taskbar_stack_plan([bar, normal], set(), {normal: normal_layer}) == []
    assert _taskbar_stack_plan([bar, normal], {bar}, None) == []
    assert _taskbar_stack_plan([bar, normal], {bar}, {normal: None}) == []
    # A bar not present in the X stack is ignored.
    assert _taskbar_stack_plan([normal], {bar}, {normal: normal_layer}) == []

    # Bar below normal/above windows moves above the topmost eligible one.
    assert _taskbar_stack_plan(
        [bar, normal, above], {bar}, {normal: normal_layer, above: above_layer}
    ) == [(bar, "above", above)]
    # Already above them: no action.
    assert _taskbar_stack_plan(
        [normal, above, bar], {bar}, {normal: normal_layer, above: above_layer}
    ) == []
    # Focused fullscreen/scratchpad are protected layers the bar stays below.
    assert _taskbar_stack_plan(
        [bar, normal, full], {bar}, {normal: normal_layer, full: full_layer}
    ) == [(bar, "above", normal)]
    assert _taskbar_stack_plan(
        [normal, full, bar], {bar}, {normal: normal_layer, full: full_layer}
    ) == [(bar, "above", normal)]
    assert _taskbar_stack_plan(
        [normal, bar, full], {bar}, {normal: normal_layer, full: full_layer}
    ) == []
    assert _taskbar_stack_plan(
        [scratch, bar], {bar}, {scratch: scratch_layer}
    ) == [(bar, "below", scratch)]
    assert _taskbar_stack_plan(
        [bar, scratch], {bar}, {scratch: scratch_layer}
    ) == []
    # Each mapped bar gets its own action; bars already high enough get none.
    assert _taskbar_stack_plan(
        [bar, bar_b, normal], {bar, bar_b}, {normal: normal_layer}
    ) == [(bar, "above", normal), (bar_b, "above", normal)]
    assert _taskbar_stack_plan(
        [bar, normal, bar_b], {bar, bar_b}, {normal: normal_layer}
    ) == [(bar, "above", normal)]

    # Restack requests coalesce into one deferred run per burst.
    global _restack_pending

    class _FakeQtile:
        def __init__(self):
            self.calls = []

        def call_later(self, delay, fn, *args):
            self.calls.append((delay, fn, args))

    _restack_pending = False
    qtile = _FakeQtile()
    _schedule_restack(qtile)
    _schedule_restack(qtile)
    assert len(qtile.calls) == 1 and qtile.calls[0][0] == 0, qtile.calls
    delay, run, args = qtile.calls[0]
    run(*args)  # _FakeQtile has no core, so the restack itself no-ops.
    assert not _restack_pending
    _schedule_restack(qtile)
    assert len(qtile.calls) == 2, qtile.calls
    qtile.calls[1][1]()
    assert not _restack_pending
    return True


def _task_menu_self_test():

    """Offline assertions for taskbar menus opening upward across monitors."""
    s0 = SimpleNamespace(x=0, y=0, width=1920, height=1080)
    s1 = SimpleNamespace(x=1920, y=0, width=1920, height=1080)
    bar = SimpleNamespace(x=1920, y=1042, width=1920, height=44, screen=s1)
    qtile = SimpleNamespace(current_screen=s1)
    assert _task_menu_position(bar, qtile, 3500, 240, 110) == (1460, 926)
    qtile.current_screen = s0
    assert _task_menu_position(bar, qtile, 3500, 240, 110) == (3380, 926)
    bar = SimpleNamespace(x=0, y=0, width=1920, height=44, screen=s0)
    qtile.current_screen = s1
    assert _task_menu_position(bar, qtile, 100, 240, 110) == (-1920, 50)
    bar = SimpleNamespace(x=0, y=1042, width=1920, height=44, screen=s0)
    qtile.current_screen = s0
    assert _task_menu_position(bar, qtile, 100, 240, 110) == (0, 926)
    return True


def _network_flyout_self_test():
    """Offline assertions for the nmcli network flyout parsers, rows and actions."""
    # nmcli -t escaping: only unescaped ':' splits fields
    assert _nmcli_split(r"wlan0:wifi:connected:My\:Net") == [
        "wlan0", "wifi", "connected", "My:Net",
    ]
    assert _nmcli_split(r"a:b\\c:d") == ["a", r"b\c", "d"]

    # device status: loopback rows dropped, fields kept
    devices = _parse_nmcli_device_status(
        "wlan0:wifi:connected:HomeNet\n"
        "lo:loopback:unmanaged:\n"
        "enp0s31f6:ethernet:connected:Wired connection 1\n"
    )
    assert [d["device"] for d in devices] == ["wlan0", "enp0s31f6"], devices
    assert devices[1]["connection"] == "Wired connection 1"
    assert _parse_nmcli_device_status("garbage") == []
    assert _device_connected({"state": "connected (site only)"}) is True
    assert _device_connected({"state": "disconnected"}) is False
    assert _device_connected(None) is False

    # primary device: a connected wifi wins, else ethernet, else first
    assert _network_primary_device(devices)["device"] == "wlan0"
    wired_only = _parse_nmcli_device_status(
        "enp0s31f6:ethernet:connected:Wired\nwlan0:wifi:disconnected:\n"
    )
    assert _network_primary_device(wired_only)["device"] == "enp0s31f6"
    assert _network_primary_device([]) is None

    # addresses and wifi list parsing
    addresses = _parse_nmcli_addresses(
        "IP4.ADDRESS[1]:192.168.1.5/24\n"
        "IP4.ADDRESS[2]:192.168.1.6/24\n"
        "IP6.ADDRESS[1]:fe80::1/64\n"
        "IP6.ADDRESS[2]:2001:db8::5/64\n"
    )
    assert addresses["ipv4"] == ["192.168.1.5/24", "192.168.1.6/24"]
    assert len(addresses["ipv6"]) == 2
    wifi_list = _parse_nmcli_wifi_list(" :OtherNet:40\n*:HomeNet:82\n")
    assert [n["in_use"] for n in wifi_list] == [False, True]
    assert wifi_list[1]["ssid"] == "HomeNet" and wifi_list[1]["signal"] == 82

    # full state query: wifi connected (link-local IPv6 filtered out)
    def wifi_run(*args):
        joined = " ".join(args)
        if "device status" in joined:
            return "wlan0:wifi:connected:HomeNet\nlo:loopback:unmanaged:\n"
        if "device show" in joined:
            return (
                "IP4.ADDRESS[1]:192.168.1.5/24\n"
                "IP6.ADDRESS[1]:fe80::1/64\n"
                "IP6.ADDRESS[2]:2001:db8::5/64\n"
            )
        if joined == "radio wifi":
            return "enabled\n"
        if "wifi list" in joined:
            return " :OtherNet:40\n*:HomeNet:82\n"
        return None

    wifi_state = _query_network_flyout_state(
        run=wifi_run, which=lambda name: f"/usr/bin/{name}"
    )
    assert wifi_state["available"] is True and wifi_state["editor"] is True
    assert wifi_state["primary"]["device"] == "wlan0"
    assert wifi_state["ipv4"] == ["192.168.1.5/24"]
    assert wifi_state["ipv6"] == ["2001:db8::5/64"]
    assert wifi_state["wifi_radio"] is True
    assert wifi_state["wifi_ssid"] == "HomeNet"
    assert wifi_state["wifi_signal"] == 82

    # wired only, editor missing: addresses read, no wifi SSID
    def wired_run(*args):
        joined = " ".join(args)
        if "device status" in joined:
            return "enp0s31f6:ethernet:connected:Wired connection 1\nwlan0:wifi:disconnected:\n"
        if "device show" in joined:
            return "IP4.ADDRESS[1]:192.168.0.30/24\nIP6.ADDRESS[1]:fe80::2/64\n"
        if joined == "radio wifi":
            return "enabled\n"
        return None

    wired_state = _query_network_flyout_state(
        run=wired_run,
        which=lambda name: "/usr/bin/nmcli" if name == "nmcli" else None,
    )
    assert wired_state["editor"] is False
    assert wired_state["primary"]["device"] == "enp0s31f6"
    assert wired_state["ipv4"] == ["192.168.0.30/24"]
    assert wired_state["ipv6"] == []
    assert wired_state["wifi_ssid"] is None

    # nothing installed: honest degradation, no crash
    empty_state = _query_network_flyout_state(
        run=lambda *args: None, which=lambda name: None
    )
    assert empty_state["available"] is False
    assert empty_state["devices"] == []
    empty_rows = {row["name"]: row for row in _network_popup_lines(empty_state)}
    assert empty_rows["network_header"]["text"] == "NetworkManager not found"
    assert "networkmanager" in empty_rows["network_hint"]["text"]

    # nmcli present but no devices: radio row still actionable
    def radio_only_run(*args):
        return "disabled\n" if args == ("radio", "wifi") else ""

    idle_state = _query_network_flyout_state(
        run=radio_only_run,
        which=lambda name: "/usr/bin/nmcli" if name == "nmcli" else None,
    )
    idle_rows = {row["name"]: row for row in _network_popup_lines(idle_state)}
    assert idle_rows["network_empty"]["text"] == "No network devices"
    assert idle_rows["network_ipv4"]["text"] == "IPv4: none"
    assert idle_rows["network_action_wifi"]["text"] == "Enable Wi-Fi"

    # popup rows: wifi case has wifi/editor actions, no wired row
    rows = {row["name"]: row for row in _network_popup_lines(wifi_state)}
    assert rows["network_header"]["text"] == "wlan0  connected"
    assert rows["network_device_0"]["text"] == "wlan0  connected  HomeNet"
    assert rows["network_ipv4"]["text"] == "IPv4: 192.168.1.5/24"
    assert rows["network_ipv6"]["text"] == "IPv6: 2001:db8::5/64"
    assert rows["network_wifi"]["text"] == "Wi-Fi: HomeNet  82%"
    assert rows["network_action_wifi"]["text"] == "Disable Wi-Fi"
    assert rows["network_action_wifi"]["action"] == "wifi"
    assert rows["network_action_editor"]["action"] == "editor"
    assert "network_action_wired" not in rows
    wired_rows = {row["name"]: row for row in _network_popup_lines(wired_state)}
    assert wired_rows["network_action_wired"]["text"] == "Disconnect enp0s31f6"
    assert wired_rows["network_action_wired"]["action"] == "wired"
    assert wired_rows["network_wifi"]["text"] == "Wi-Fi: on"
    for state in (wifi_state, wired_state, idle_state, empty_state):
        lines = _network_popup_lines(state)
        names = [row["name"] for row in lines]
        assert len(names) == len(set(names)), names
        assert all(0 <= row["col"] and row["col"] + row["span"] <= 4 for row in lines)
        assert [row["row"] for row in lines] == list(range(len(lines)))

    # label helpers
    assert _network_address_line("IPv4", []) == "IPv4: none"
    assert _network_address_line("IPv4", ["a", "b"]) == "IPv4: a  +1"
    assert _wifi_action_label(True) == "Disable Wi-Fi"
    assert _wifi_action_label(False) == "Enable Wi-Fi"
    assert _wifi_action_label(None) == "Toggle Wi-Fi"

    # structure signature changes with the structure, not with values
    assert _network_flyout_signature(wifi_state) == _network_flyout_signature(
        dict(wifi_state)
    )
    assert _network_flyout_signature(wifi_state) != _network_flyout_signature(
        wired_state
    )
    assert _network_flyout_signature(None) is None

    # actions shell out to nmcli (never sudo) and report failures honestly
    calls = []

    def action_run(*args):
        calls.append(args)
        return ""

    assert _set_wifi_radio(False, run=action_run) is True
    assert calls[-1] == ("radio", "wifi", "off")
    assert _set_wifi_radio(True, run=action_run) is True
    assert calls[-1] == ("radio", "wifi", "on")
    assert _set_device_connected("wlan0", False, run=action_run) is True
    assert calls[-1] == ("device", "disconnect", "wlan0")
    assert _set_device_connected("wlan0", True, run=action_run) is True
    assert calls[-1] == ("device", "connect", "wlan0")
    assert _set_device_connected(None, True, run=action_run) is False
    assert _set_wifi_radio(True, run=lambda *args: None) is False

    # editor launches only when installed
    launched = []
    assert (
        _open_connection_editor(
            which=lambda name: "/usr/bin/nm-connection-editor",
            popen=lambda argv, **kwargs: launched.append(argv),
        )
        is True
    )
    assert launched == [["/usr/bin/nm-connection-editor"]]
    assert _open_connection_editor(which=lambda name: None) is False

    # the bar widget exposes the click handler
    assert hasattr(SysNetwork, "button_press")
    return True


def _flyout_framework_self_test():
    """Offline assertions for the shared Flyout lifecycle (T156/T159)."""

    class _FakePopup:
        _killed = False

        def __init__(self):
            self.killed = False

        def kill(self):
            self.killed = True
            self._killed = True

    class _FakeQtile:
        def __init__(self):
            self.timers = []

        def call_later(self, delay, callback):
            self.timers.append((delay, callback))
            return len(self.timers)

    class _FakeFlyout(Flyout):
        KIND = "fake"
        POLL_INTERVAL = 1.0

        def __init__(self):
            super().__init__(None)
            self.popup = _FakePopup()
            self.holder["popup"] = self.popup
            self.queries = 0
            self.dragging_now = False
            self.rebuilds = 0
            self.applied = []

        def query_state(self):
            self.queries += 1
            return {"value": self.queries}

        def signature(self, state):
            return state["value"]

        def build(self, qtile):
            return self.popup

        def dragging(self):
            return self.dragging_now

        def apply_update(self, state):
            self.applied.append(state["value"])
            return True

        def rebuild(self):
            self.rebuilds += 1
            return True

    qtile = _FakeQtile()
    fake = _FakeFlyout()
    # poll scheduling never doubles a pending timer
    assert fake.schedule_poll(qtile) is True
    assert fake.schedule_poll(qtile) is False
    assert len(qtile.timers) == 1
    # a fired poll updates in place, then schedules exactly one next timer
    delay, callback = qtile.timers[-1]
    assert delay == 1.0
    fake.holder["signature"] = 1
    fake.qtile = qtile
    assert callback() is True
    assert len(qtile.timers) == 2 and fake.applied == [1]
    # close cancels the pending generation: the old callback is inert
    stale_callback = qtile.timers[-1][1]
    assert fake.close() is True
    assert stale_callback() is False
    assert len(qtile.timers) == 2
    assert fake.poll_tick() is False and fake.queries == 1
    # a structural change rebuilds, but never while a control is dragged
    fake.holder["popup"] = fake.popup
    fake.popup._killed = False
    fake.holder["signature"] = -1
    fake.dragging_now = True
    assert fake.poll_tick() is True and fake.rebuilds == 0
    fake.dragging_now = False
    assert fake.poll_tick() is True and fake.rebuilds == 1
    # one registry: _close_active_flyout closes and clears whoever is registered
    other = _FakeFlyout()
    ui_flyout._active_flyout = other
    assert _close_active_flyout() is True
    assert ui_flyout._active_flyout is None and other.popup.killed
    assert _close_active_flyout() is False
    # closing a stale flyout does not clear a newer registry entry
    newer = _FakeFlyout()
    ui_flyout._active_flyout = newer
    other.close()
    assert ui_flyout._active_flyout is newer
    ui_flyout._active_flyout = None
    return True


def main(namespace=None):
    if namespace is None:
        import config

        namespace = vars(config)
    _bind(namespace)
    _drag_tiled_self_test()
    _window_rules_self_test()
    _tasklist_fallback_self_test()
    _workspace_pair_self_test()
    _show_desktop_self_test()
    _desktop_layer_self_test()
    _taskbar_stack_plan_self_test()
    _task_menu_self_test()
    _volume_battery_popup_self_test()
    _battery_flyout_self_test()
    _network_flyout_self_test()
    _flyout_framework_self_test()
    _auto_hide_self_test()
    _fullscreen_layout_self_test()
    _mouse_spotlight_self_test()
    _screen_ruler_self_test()
    print("config self-test: OK")


if __name__ == "__main__":
    main()

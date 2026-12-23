"""Workspace grid, Alt+Tab pair and BSP layout checks."""
import ast
import re
from pathlib import Path

from .common import CONFIG_SELFTEST, REPO
from .helpers import _combined_source, _read_source, _read_ui_source, _source_function


BSP_LAYOUT_KWARGS = {
    "fair": False,
    "ratio": 1.0,
    "lower_right": True,
    "grow_amount": 2,
    "margin": 6,
    "border_width": 0,
}


def bsp_layout_problems(config_path=None):
    """T52: default alternating Bsp layout, Alt+v toggle_split and Bsp resize."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    problems = []
    try:
        tree = ast.parse(source)
    except Exception as exc:
        return [f"config.py parse error: {exc}"]
    layout_calls = None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "layouts" for t in node.targets):
            continue
        layout_calls = []
        if isinstance(node.value, (ast.List, ast.Tuple)):
            for elt in node.value.elts:
                if (
                    isinstance(elt, ast.Call)
                    and isinstance(elt.func, ast.Attribute)
                    and isinstance(elt.func.value, ast.Name)
                    and elt.func.value.id == "layout"
                ):
                    kwargs = {}
                    for kw in elt.keywords:
                        if kw.arg is None:
                            continue
                        try:
                            kwargs[kw.arg] = ast.literal_eval(kw.value)
                        except Exception:
                            kwargs[kw.arg] = "<non-literal>"
                    layout_calls.append((elt.func.attr, kwargs))
        break
    if layout_calls is None:
        problems.append("config.py missing layouts assignment")
    elif not layout_calls:
        problems.append("config.py layouts is empty")
    else:
        names = [name for name, _kw in layout_calls]
        if "Columns" in names:
            problems.append("config.py layouts still includes Columns layout")
        bsp = [kw for name, kw in layout_calls if name == "Bsp"]
        if not bsp:
            problems.append("config.py default layout is not layout.Bsp")
        else:
            if len(bsp) != 1 or len(layout_calls) != 1:
                problems.append(
                    f"config.py layouts must be Bsp-only, got {names}"
                )
            for key, expected in BSP_LAYOUT_KWARGS.items():
                if bsp[0].get(key, "<missing>") != expected:
                    problems.append(
                        f"layout.Bsp {key}={bsp[0].get(key)!r} != expected {expected!r}"
                    )
    if not re.search(
        r'Key\(\s*\[\s*(?:mod|["\']mod1["\'])\s*\]\s*,\s*["\']v["\']\s*,\s*'
        r"lazy\.layout\.toggle_split\(\s*\)\s*\)",
        source,
    ):
        problems.append("config.py missing Alt+v -> lazy.layout.toggle_split() binding")
    for fn_name in ("_resize_width", "_resize_height"):
        body = _source_function(source, fn_name)
        if body is None:
            problems.append(f"config.py missing {fn_name} handler")
        elif "layout.Bsp" not in body or "_bsp_adjust_split(" not in body:
            problems.append(f"{fn_name} lacks Bsp split resize handling")
    if _source_function(source, "_bsp_adjust_split") is None:
        problems.append("config.py missing _bsp_adjust_split handler")
    return problems


def workspace_alt_tab_problems(switcher_path=None, workspaces_path=None):
    """T53: Alt+Tab candidates are filtered to the active workspace/group."""
    path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    ws_path = (
        Path(workspaces_path) if workspaces_path else REPO / "workspaces.py"
    )
    source = _read_source(path)
    if source is None:
        return [f"cannot read switcher.py: {path}"]
    ws_source = _read_source(ws_path)
    problems = []
    if ws_source is None:
        problems.append(f"cannot read workspaces.py: {ws_path}")
        active = None
    else:
        active = _source_function(ws_source, "_active_group")
    if active is None:
        problems.append("workspaces.py missing _active_group()")
    else:
        for token, label in (
            ('"current_screen"', "current_screen.group"),
            ('"current_group"', "current_group fallback"),
            ("current", "current window group fallback"),
        ):
            if token not in active:
                problems.append(f"_active_group does not check {label}")
        if active.find('"current_screen"') > active.find('"current_group"'):
            problems.append("_active_group does not prefer current_screen.group")
    ordered = _source_function(source, "ordered_candidates")
    if ordered is None:
        problems.append("switcher.py missing ordered_candidates()")
    else:
        if not re.search(r"\bactive_group\s*=\s*_active_group\s*\(", ordered):
            problems.append("ordered_candidates does not resolve active group")
        if not re.search(
            r"getattr\(\s*win\s*,\s*[\"']group[\"']\s*,\s*None\s*\)\s+is\s+not\s+active_group",
            ordered,
        ):
            problems.append("ordered_candidates does not filter other-group windows")
        if not re.search(r"groups\.append\(\s*active_group\s*\)", ordered):
            problems.append(
                "ordered_candidates does not restrict group scan to active group"
            )
    return problems


def cursor_monitor_alt_tab_problems(
    config_path=None, switcher_path=None, workspaces_path=None
):
    """T75c: cursor-monitor Alt+Tab filter and Win+Alt+Tab all-monitor union."""
    problems = []
    sw_path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    ws_path = (
        Path(workspaces_path) if workspaces_path else REPO / "workspaces.py"
    )
    cfg_path = Path(config_path) if config_path else REPO / "config.py"
    sw = _read_source(sw_path)
    ws = _read_source(ws_path)
    cfg = _read_source(cfg_path)
    if ws is None:
        problems.append(f"cannot read workspaces.py: {ws_path}")
    else:
        if "XQueryPointer" not in ws or "XDefaultRootWindow" not in ws:
            problems.append(
                "workspaces.py missing XQueryPointer root-coordinate query"
            )
        for fn_name, label in (
            ("_pointer_root_xy", "pointer query helper"),
            ("_screen_at_xy", "screen geometry lookup"),
            ("_pointer_screen", "pointer screen resolver"),
            ("_all_monitor_groups", "all-monitor group union helper"),
        ):
            if _source_function(ws, fn_name) is None:
                problems.append(f"workspaces.py missing {fn_name}() ({label})")
        pointer_fn = _source_function(ws, "_pointer_root_xy") or ""
        if "QueryPointer" not in pointer_fn:
            problems.append(
                "_pointer_root_xy does not call XQueryPointer cursor query"
            )
        screen_fn = _source_function(ws, "_pointer_screen") or ""
        if "current_screen" not in screen_fn:
            problems.append(
                "_pointer_screen missing current_screen fallback"
            )
        active_body = _source_function(ws, "_active_group") or ""
        if "_pointer_screen(qtile)" not in active_body:
            problems.append(
                "_active_group does not prefer cursor monitor screen group"
            )
    if sw is None:
        problems.append(f"cannot read switcher.py: {sw_path}")
    else:
        ordered = _source_function(sw, "ordered_candidates") or ""
        if "all_monitors=False" not in ordered:
            problems.append(
                "ordered_candidates missing all_monitors option"
            )
        if "_all_monitor_groups(qtile, active_group)" not in ordered:
            problems.append(
                "ordered_candidates does not union all monitor groups"
            )
        if "include_pair=include_pair" not in sw:
            problems.append("switcher.py lost include_pair forwarding")
        if "_pair_group_members(qtile, active_group)" not in ordered:
            problems.append("ordered_candidates does not keep paired groups")
    if cfg is None:
        problems.append(f"cannot read config.py: {cfg_path}")
    else:
        pair_body = _source_function(cfg, "_alt_tab_next_pair")
        if pair_body is None:
            problems.append("config.py missing _alt_tab_next_pair handler")
        elif "all_monitors=True" not in pair_body:
            problems.append(
                "Win+Alt+Tab handler does not request all-monitor union"
            )
        if not re.search(
            r'Key\(\s*\[\s*["\']mod4["\']\s*,\s*mod\s*\]\s*,\s*["\']Tab["\']\s*,\s*'
            r"lazy\.function\(\s*_alt_tab_next_pair\s*\)\s*\)",
            cfg,
        ):
            problems.append(
                "config.py missing Win+Alt+Tab all-monitor binding"
            )
        for handler, call in (
            ("_alt_tab_next", "switcher.next("),
            ("_alt_tab_previous", "switcher.previous("),
        ):
            body = _source_function(cfg, handler)
            if body is None or call not in body:
                problems.append(
                    f"config.py {handler} does not keep cursor-monitor Alt+Tab call"
                )
    return problems


def workspace_pair_problems(
    config_path=None, switcher_path=None, workspaces_path=None, bar_path=None
):
    """T80: paired persistent workspace groups and safe switching/move bindings."""
    cfg = _read_source(Path(config_path) if config_path else REPO / "config.py")
    if cfg is None:
        return [f"cannot read config.py: {config_path or REPO / 'config.py'}"]
    cfg = _combined_source(cfg, _read_ui_source("bar.py", bar_path))
    problems = []
    for token, label in (
        ("WORKSPACE_BASES =", "WORKSPACE_BASES"),
        ("PAIR_SUFFIXES =", "PAIR_SUFFIXES"),
        (
            'groups = [Group(name) for base in WORKSPACE_BASES '
            'for name in (base, base + "b")]',
            "paired Group list",
        ),
        ("def _switch_workspace(qtile, name):", "_switch_workspace"),
        ("def _win_togroup(qtile, name):", "_win_togroup"),
        (
            "def _move_window_to_other_monitor(qtile, direction):",
            "_move_window_to_other_monitor",
        ),
        (
            "def _move_window_direction(qtile, direction):",
            "_move_window_direction",
        ),
        ("def _alt_tab_next_pair(qtile):", "_alt_tab_next_pair"),
        ("cursor_warp = True", "cursor_warp = True"),
        (
            'Key(["mod4", "shift"], "Left", '
            "lazy.function(_move_window_to_other_monitor, -1))",
            "Win+Shift+Left move binding",
        ),
        (
            'Key(["mod4", "shift"], "Right", '
            "lazy.function(_move_window_to_other_monitor, 1))",
            "Win+Shift+Right move binding",
        ),
        (
            'Key([mod, "shift"], "Left", '
            'lazy.function(_move_window_direction, "left"))',
            "Alt+Shift+Left directional move binding",
        ),
        (
            'Key([mod, "shift"], "Right", '
            'lazy.function(_move_window_direction, "right"))',
            "Alt+Shift+Right directional move binding",
        ),
        (
            'Key([mod, "shift"], "Up", '
            'lazy.function(_move_window_direction, "up"))',
            "Alt+Shift+Up directional move binding",
        ),
        (
            'Key([mod, "shift"], "Down", '
            'lazy.function(_move_window_direction, "down"))',
            "Alt+Shift+Down directional move binding",
        ),
        (
            'Key(["mod4", mod], "Tab", lazy.function(_alt_tab_next_pair))',
            "Win+Alt+Tab pair switcher binding",
        ),
        ("class CompactGroupBox", "CompactGroupBox"),
        ("def _workspace_pairs(self):", "CompactGroupBox._workspace_pairs"),
        (
            "_switch_workspace(qtile, base)",
            "CompactGroupBox click switches workspace",
        ),
    ):
        if token not in cfg:
            problems.append(f"config.py missing {label}")
    switch_fn = _source_function(cfg, "_switch_workspace")
    if switch_fn is None:
        problems.append("config.py missing _switch_workspace()")
    else:
        if "screen.set_group(group, save_prev=False, warp=False)" not in switch_fn:
            problems.append("_switch_workspace does not bind both screens with warp=False")
        if "save_prev=False" not in switch_fn:
            problems.append("_switch_workspace does not pass save_prev=False")
        if "toscreen(" in switch_fn:
            problems.append("_switch_workspace still uses group.toscreen()")
    move_fn = _source_function(cfg, "_move_window_to_other_monitor")
    if move_fn is None:
        problems.append("config.py missing _move_window_to_other_monitor()")
    else:
        if "win.togroup(target_group.name, switch_group=False)" not in move_fn:
            problems.append("move-to-monitor does not move window without switching")
        if "focus_screen(screen_index, warp=True)" not in move_fn:
            problems.append("move-to-monitor does not focus neighbor screen with warp=True")
        if "target_group.focus(win, warp=True)" not in move_fn:
            problems.append("move-to-monitor does not focus moved window with warp=True")
        if "_neighbor_screen(qtile, current_screen, direction.lower())" not in move_fn:
            problems.append("move-to-monitor does not use directional neighbor screen")
        if "_pair_group_name(base, _screen_index(qtile, target_screen))" not in move_fn:
            problems.append("move-to-monitor does not map paired target group")
    dir_fn = _source_function(cfg, "_move_window_direction")
    if dir_fn is None:
        problems.append("config.py missing _move_window_direction()")
    else:
        cross = "_move_window_to_other_monitor(qtile, direction)"
        if "_directional_group_neighbor(group, win, direction)" not in dir_fn:
            problems.append("directional move does not check the same-group neighbor")
        elif cross not in dir_fn:
            problems.append("directional move does not call move-to-monitor")
        elif dir_fn.index("_directional_group_neighbor") > dir_fn.index(cross):
            problems.append("directional move crosses monitors before same-group swap")
    sync_fn = _source_function(cfg, "_sync_desktops")
    if sync_fn is None:
        problems.append("config.py missing _sync_desktops()")
    else:
        if "win.togroup(target_group.name, switch_group=False)" not in sync_fn:
            problems.append("_sync_desktops still uses default window togroup")
        if "_lower_desktops(qtile)" not in sync_fn:
            problems.append("_sync_desktops does not lower desktops below other windows")
    restack_fn = _source_function(cfg, "_restack_taskbars")
    if restack_fn is None:
        problems.append("config.py missing _restack_taskbars()")
    elif "_lower_desktops(qtile" not in restack_fn:
        problems.append("_restack_taskbars does not lower desktops on restack")
    selftest = _read_source(CONFIG_SELFTEST) or ""
    if "def _desktop_layer_self_test(" not in selftest:
        problems.append("config self-test missing desktop-layer coverage")
    if "lxqt-config-monitor" in cfg:
        problems.append("config.py still spawns lxqt-config-monitor")
    if "def select_group(self):" not in cfg:
        problems.append("CompactGroupBox missing select_group override")
    sw = _read_source(
        Path(switcher_path) if switcher_path else REPO / "switcher.py"
    )
    ws = _read_source(
        Path(workspaces_path) if workspaces_path else REPO / "workspaces.py"
    )
    if sw is None:
        problems.append("cannot read switcher.py")
    else:
        for token, label in (
            ("include_pair=False", "include_pair option"),
            ("include_pair=include_pair", "include_pair forwarding"),
        ):
            if token not in sw:
                problems.append(f"switcher.py missing {label}")
        ordered = _source_function(sw, "ordered_candidates")
        if ordered is not None and "_pair_group_members(qtile, active_group)" not in ordered:
            problems.append("ordered_candidates does not union paired groups")
    if ws is None:
        problems.append("cannot read workspaces.py")
    elif "def _pair_group_members(" not in ws:
        problems.append("workspaces.py missing _pair_group_members")
    return problems


def workspace_switch_independence_problems(config_path=None):
    """T76: switching a workspace never moves another screen's group."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    switch = _source_function(source, "_switch_workspace")
    if not switch:
        return ["config.py missing _switch_workspace()"]
    problems = []
    if "owner.set_group" in switch:
        problems.append("_switch_workspace() moves the other screen's group")
    if "screen.set_group" not in switch:
        problems.append("_switch_workspace() never switches its own screen")
    return problems

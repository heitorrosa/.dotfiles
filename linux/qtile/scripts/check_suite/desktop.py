"""Desktop window, pointer warp, display session and ruler checks."""
import importlib.util
import re
from pathlib import Path

from .common import CONFIG_SELFTEST, REPO
from .helpers import (
    _class_method_source,
    _combined_source,
    _read_source,
    _read_ui_source,
    _source_function,
)
from .logic import active_monitor_union


def desktop_geometry_problems(probe):
    problems = []
    monitors = (probe.get("randr") or {}).get("monitors") or []
    union = active_monitor_union(monitors)
    if union is None:
        return ["no active RandR monitors to check desktop union coverage"]
    windows = (probe.get("qtile") or {}).get("windows") or []
    desktops = [w for w in windows if w.get("wm_type") == "desktop"]
    if not desktops:
        return ["no desktop-type window found"]
    rects = []
    for w in desktops:
        geom = w.get("geometry") or {}
        try:
            x = int(geom.get("x"))
            y = int(geom.get("y"))
            width = int(geom.get("width"))
            height = int(geom.get("height"))
        except (TypeError, ValueError, AttributeError):
            problems.append(
                f"desktop window {w.get('id')}: missing/invalid geometry {geom!r}"
            )
            continue
        if width <= 0 or height <= 0:
            problems.append(
                f"desktop window {w.get('id')}: non-positive geometry {width}x{height}"
            )
            continue
        rects.append((x, y, x + width, y + height))
    if rects:
        du = (
            min(r[0] for r in rects),
            min(r[1] for r in rects),
            max(r[2] for r in rects),
            max(r[3] for r in rects),
        )
        if du[0] > union[0] or du[1] > union[1] or du[2] < union[2] or du[3] < union[3]:
            problems.append(
                f"desktop union {du[0]},{du[1]}..{du[2]},{du[3]} does not cover "
                f"active monitor union {union[0]},{union[1]}..{union[2]},{union[3]}"
            )
    return problems


def screen_ruler_problems(ruler_path=None):
    """T131b: offline screen-ruler geometry, damage tracking and paint checks."""
    problems = []
    path = Path(ruler_path) if ruler_path else REPO / "screen_ruler.py"
    try:
        spec = importlib.util.spec_from_file_location("checks_screen_ruler", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, "_self_test", None)
        if not callable(fn):
            problems.append("screen_ruler.py missing _self_test()")
        elif fn() is not True:
            problems.append("_self_test() did not return True")
    except Exception as exc:
        problems.append(f"screen ruler self-test raised: {exc}")
    return problems


def visual_smoke_preview_problems(script_path=None):
    problems = []
    path = Path(script_path) if script_path else REPO / "scripts/visual-smoke.sh"
    source = _read_source(path)
    if source is None:
        return [f"cannot read visual-smoke.sh: {path}"]
    fn_match = re.search(r"(?m)^capture_hover_preview\s*\(\)\s*\{", source)
    if not fn_match:
        problems.append("visual-smoke.sh missing capture_hover_preview()")
    if not re.search(r"(?m)^\s*capture_hover_preview\s*$", source):
        problems.append(
            "visual-smoke.sh does not call capture_hover_preview hook in main flow"
        )
    if fn_match:
        match = re.search(
            r"(?ms)^capture_hover_preview\s*\(\)\s*\{.*?"
            r"(?=^[A-Za-z_][A-Za-z0-9_]*\s*\(\)\s*\{|\Z)",
            source[fn_match.start():],
        )
        body = match.group(0) if match else source[fn_match.start():]
        for label, pattern in (
            ("hover-preview id", r'id="hover-preview"'),
            ("preview.png output", r"\$OUTDIR/preview\.png|preview\.png"),
            ("DockWidget preview target probe", r"\bdock_preview_target\b"),
            (
                "wait > 0.5s preview_delay",
                r"sleep\s+(?:0\.[6-9]\d*|[1-9]\d*(?:\.\d+)?)",
            ),
            (
                "pointer restore",
                r'input_move\s+"\$ORIG_PTR_X"\s+"\$ORIG_PTR_Y"',
            ),
        ):
            if not re.search(pattern, body):
                problems.append(f"visual-smoke.sh hover-preview hook missing {label}")
    return problems


def show_desktop_problems(config_path=None, bar_path=None):
    """T76d: per-monitor Win+D restore and 12px screen-edge show-desktop strip."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(source, _read_ui_source("bar.py", bar_path))
    problems = []
    toggle = _source_function(source, "_toggle_show_desktop")
    if not toggle:
        problems.append("config.py missing _toggle_show_desktop()")
    else:
        if not re.search(
            r"def\s+_toggle_show_desktop\s*\([^)]*screen\s*=\s*None",
            toggle,
        ):
            problems.append("Win+D missing optional screen parameter")
        if "_cursor_screen(qtile)" not in toggle:
            problems.append("Win+D missing cursor monitor screen resolution")
        if re.search(r"(?m)^\s*group\s*=\s*qtile\.current_group\s*$", toggle):
            problems.append("Win+D still acts only on current_group")
        if "_show_desktop_key(qtile, screen)" not in toggle:
            problems.append("Win+D missing per-screen state key")
        if "prev_group, saved = record" not in toggle:
            problems.append("Win+D missing previous group restore per screen")
        if 'getattr(screen, "set_group", None)' not in toggle:
            problems.append("Win+D missing previous group restore onto screen")
    cursor = _source_function(source, "_cursor_screen")
    if not cursor:
        problems.append("config.py missing _cursor_screen()")
    elif not re.search(
        r"_pointer_screen|get_mouse_position|_drag_pointer_screen", cursor
    ):
        problems.append("_cursor_screen does not query pointer monitor")
    if not re.search(r"(?m)^SHOW_DESKTOP_STRIP_WIDTH\s*=\s*12\s*$", source):
        problems.append("Win+D missing 12px show-desktop strip width constant")
    strip = _source_function(source, "_show_desktop_strip") or ""
    if not strip:
        problems.append("Win+D missing 12px show-desktop strip widget")
    else:
        if "widget.TextBox(" not in strip:
            problems.append("show-desktop strip is not a bar TextBox")
        if "SHOW_DESKTOP_STRIP_WIDTH" not in strip:
            problems.append("show-desktop strip does not use 12px width")
        if '"Button1"' not in strip or "_toggle_show_desktop" not in strip:
            problems.append("show-desktop strip missing click handler")
    bar_fn = _source_function(source, "_make_bar") or ""
    if "_show_desktop_strip()" not in bar_fn:
        problems.append("Win+D missing 12px show-desktop strip in _make_bar")
    elif not re.search(r"trail\s*,\s*_show_desktop_strip\s*\(\s*\)", bar_fn):
        problems.append("show-desktop strip not placed after trail at screen edge")
    resize = _class_method_source(source, "FloatingPillBar", "_resize") or ""
    if not re.search(r"widgets\[\s*i_trail\s*\+\s*1\s*:\s*\]", resize):
        problems.append("show-desktop strip missing screen-edge placement in _resize")
    elif "edge_x" not in resize:
        problems.append("show-desktop strip edge placement does not reserve screen edge")
    if 'Key(["mod4"], "d", lazy.function(_toggle_show_desktop))' not in source:
        problems.append("Win+D key binding missing")
    if 'Key(["mod4", "control"], "d", lazy.function(_toggle_show_desktop))' not in source:
        problems.append("Win+Ctrl+D key binding missing")
    if "was_fullscreen" not in toggle:
        problems.append("Win+D does not save/restore fullscreen state")
    selftest = _read_source(CONFIG_SELFTEST) or ""
    if "def _show_desktop_self_test(" not in selftest:
        problems.append("config self-test missing show-desktop coverage")
    skip = _source_function(source, "_skip_show_desktop")
    if not skip:
        problems.append("config.py missing _skip_show_desktop()")
    else:
        if "_show_desktop_ignored(" not in skip:
            problems.append("Win+D missing class/title ignore list")
        if "_show_desktop_popup(" not in skip:
            problems.append("Win+D missing topmost/no-titlebar popup skip")
    for constant in (
        "SHOW_DESKTOP_IGNORE_CLASSES",
        "SHOW_DESKTOP_IGNORE_TITLES",
        "SHOW_DESKTOP_POPUP_TYPES",
    ):
        if not re.search(rf"(?m)^{constant}\s*=", source):
            problems.append(f"Win+D missing {constant}")
    show_desktop_test = _source_function(selftest, "_show_desktop_self_test") or ""
    for marker in ("wm_class=", "kept_above=True", "override_redirect=True"):
        if marker not in show_desktop_test:
            problems.append(f"Win+D self-test missing {marker} coverage")
    return problems


def pointer_warp_problems(
    config_path=None, dock_path=None, switcher_path=None
):
    """T113: warp on user-visible focus, never on mouse or bookkeeping paths."""
    cfg = _read_source(Path(config_path) if config_path else REPO / "config.py")
    dock = _read_source(Path(dock_path) if dock_path else REPO / "dock.py")
    sw = _read_source(
        Path(switcher_path) if switcher_path else REPO / "switcher.py"
    )
    problems = []
    if cfg is None:
        problems.append("cannot read config.py")
    else:
        if "cursor_warp = True" not in cfg:
            problems.append("config.py cursor_warp is not True")
        if "def _focus_screen_by_obj(qtile, screen, warp=False):" not in cfg:
            problems.append("config.py focus helper does not default to warp=False")
        move_fn = _source_function(cfg, "_move_window_to_other_monitor")
        if move_fn is None or move_fn.count("warp=True") < 2:
            problems.append("move-to-monitor does not warp to the moved window")
        focus_fn = _source_function(cfg, "_focus_direction")
        if focus_fn is None or focus_fn.count("warp=True") < 2:
            problems.append("directional focus does not warp to the focused window")
        group_fn = _source_function(cfg, "_normalize_workspace_pairs")
        if group_fn is None or "warp=False" not in group_fn:
            problems.append("workspace normalization warps the pointer")
        switch_fn = _source_function(cfg, "_switch_workspace")
        if switch_fn is None or "warp=False" not in switch_fn:
            problems.append("workspace switching warps the pointer")
        sync_fn = _source_function(cfg, "_sync_desktops")
        if sync_fn is None or re.search(
            r"win\.togroup\(target_group\.name\)", sync_fn
        ):
            problems.append("_sync_desktops still calls default togroup")
    if dock is None:
        problems.append("cannot read dock.py")
    else:
        fn = _class_method_source(dock, "DockWidget", "_focus_window")
        if fn is None:
            problems.append("dock.py missing _focus_window()")
        else:
            if "focus_func(win, warp=False)" not in fn:
                problems.append("dock _focus_window does not focus with warp=False")
            if "focus_func(win, True)" in fn:
                problems.append("dock _focus_window still warps pointer")
    if sw is None:
        problems.append("cannot read switcher.py")
    else:
        fn = _source_function(sw, "focus_window")
        if fn is None:
            problems.append("switcher.py missing focus_window()")
        else:
            if "group.focus(win, warp=True)" not in fn:
                problems.append("switcher focus_window does not warp to the focused window")
            if "focus_screen(screens.index(group_screen), warp=False)" not in fn:
                problems.append("switcher focus_window warps on cross-monitor restore")
    return problems


def display_session_problems(xprofile_path=None):
    """T80: configs/xprofile owns the dual monitor layout with one plain xrandr line."""
    xprofile = Path(xprofile_path) if xprofile_path else REPO / "configs/xprofile"
    xtext = _read_source(xprofile)
    problems = []
    if xtext is None:
        problems.append("cannot read configs/xprofile")
    elif "xrandr --output eDP-1 --mode 1920x1080 --rate 60 --pos 0x0 --output HDMI-2 --mode 1920x1080 --rate 120 --pos 1920x0" not in xtext:
        problems.append("configs/xprofile missing the plain xrandr dual-monitor layout line")
    elif ("session" + "-" + "xrandr") in xtext:
        problems.append("configs/xprofile still references the old helper script")
    return problems

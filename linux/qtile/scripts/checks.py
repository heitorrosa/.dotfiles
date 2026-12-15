#!/usr/bin/env python3
"""Automated read-only acceptance checks for the Qtile rice.

Default checks are non-mutating: syntax, IPC, processes, screens/bars, groups,
battery widget, font, and desktop-window properties. Behavior checks (Alt+Tab,
Win+D, Alt+m, workspace switch, AltSnap desktop/tiled drag) are opt-in with
--behavior and snapshot/restore user-session state where possible.

No xdotool/wmctrl/jq/PIL: uses Python libqtile/xcffib/dbus, xfce4-screenshooter,
xprop, pgrep and standard utilities only.
"""
import argparse
import ast
import datetime
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO = SCRIPT_DIR.parent

PROCESS_NAMES = ("qtile", "picom", "dunst", "pcmanfm-qt", "xsettingsd")
WORKSPACE_BASES = tuple(str(i) for i in range(1, 10)) + ("parsec",)
EXPECTED_GROUPS = {
    name for base in WORKSPACE_BASES for name in (base, base + "b")
}
BEHAVIOR_CHECKS = (
    "behavior.alt_tab_popup",
    "behavior.win_d",
    "behavior.alt_m_minimize",
    "behavior.workspace_switch",
    "behavior.altsnap_desktop_drag",
    "behavior.altsnap_tiled_drag",
)


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Pure helpers (also exercised by --self-test without a live X11 session)
# ---------------------------------------------------------------------------

def active_monitor_union(monitors):
    rects = []
    for m in monitors or []:
        if m.get("active") is False:
            continue
        try:
            x = int(m.get("x", 0))
            y = int(m.get("y", 0))
            width = int(m.get("width", 0))
            height = int(m.get("height", 0))
        except (TypeError, ValueError):
            continue
        if width <= 0 or height <= 0:
            continue
        rects.append((x, y, x + width, y + height))
    if not rects:
        return None
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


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


def config_battery_widget_names(config_path=None):
    path = Path(config_path) if config_path else REPO / "config.py"
    try:
        tree = ast.parse(path.read_text())
    except Exception:
        return []
    names = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and "battery" in node.name.lower():
            names.append(node.name.lower())
    return sorted(set(names))


UPOWER_PLACEHOLDER_RE = re.compile(
    r"(?i)(upower\s*error|upowererror|dbus\s*error|placeholder)"
)
BATTERY_TEXT_PLACEHOLDER_RE = re.compile(
    r"(?i)(upower\s*error|upowererror|dbus\s*error|placeholder|\berror\b|\bn/a\b|^\s*--\s*$)"
)
BAT0_STATE_VALUES = {
    "charging",
    "discharging",
    "fully-charged",
    "not charging",
    "pending-charge",
    "pending-discharge",
    "full",
    "empty",
}


def battery_problems(probe, upower_text, upower_rc=None, expected_widgets=None):
    problems = []
    text = upower_text or ""
    if upower_rc is not None and upower_rc != 0:
        problems.append(f"upower -d exit {upower_rc}")
    if UPOWER_PLACEHOLDER_RE.search(text):
        problems.append("upower -d returned placeholder/error text")
    blocks = re.split(r"(?m)^(?=Device:)", text)
    bat_blocks = []
    for block in blocks:
        if re.search(r"(?m)^\s*native-path:\s*BAT0\s*$", block) or "battery_BAT0" in block:
            bat_blocks.append(block)
    if not bat_blocks:
        problems.append("BAT0 not listed by upower -d")
    elif len(bat_blocks) > 1:
        problems.append(f"duplicate BAT0 entries in upower -d: {len(bat_blocks)}")
    else:
        block = bat_blocks[0]
        pct = re.search(r"(?m)^\s*percentage:\s*(.+?)\s*$", block)
        if not pct:
            problems.append("BAT0 missing percentage")
        else:
            raw_pct = pct.group(1).strip()
            match = re.fullmatch(r"(\d+(?:\.\d+)?)%", raw_pct)
            if not match:
                problems.append(f"BAT0 percentage placeholder/invalid: {raw_pct!r}")
            else:
                value = float(match.group(1))
                if not 0 <= value <= 100:
                    problems.append(f"BAT0 percentage out of range: {raw_pct!r}")
        state = re.search(r"(?m)^\s*state:\s*(.+?)\s*$", block)
        if not state:
            problems.append("BAT0 missing state/charging field")
        else:
            state_value = state.group(1).strip().lower()
            if state_value not in BAT0_STATE_VALUES:
                problems.append(f"BAT0 state invalid/placeholder: {state_value!r}")

    expected = expected_widgets
    if expected is None:
        expected = config_battery_widget_names()
    expected = [str(name).lower() for name in expected] or ["sysbattery"]
    qt = probe.get("qtile") or {}
    screens = qt.get("screens") or []
    expected_per_screen = len(screens) if screens else 1

    def base_name(name):
        low = str(name).lower()
        for base in expected:
            if low == base or re.fullmatch(re.escape(base) + r"_\d+", low):
                return base
        return None

    widgets = qt.get("widgets") or []
    widget_names = [str(w) for w in widgets]
    if any(BATTERY_TEXT_PLACEHOLDER_RE.search(w.lower()) for w in widget_names):
        bad = [w for w in widget_names if BATTERY_TEXT_PLACEHOLDER_RE.search(w.lower())]
        problems.append(f"placeholder/error battery widget name present: {bad}")
    counts = {name: 0 for name in expected}
    for name in widget_names:
        base = base_name(name)
        if base is not None:
            counts[base] += 1
    total = sum(counts.values())
    if total == 0:
        problems.append(f"battery widget {expected} not in list_widgets: {widget_names}")
    for name, count in counts.items():
        if count > expected_per_screen:
            problems.append(
                f"duplicate {name} widgets: {count} > expected {expected_per_screen} (one per bar/screen)"
            )
        elif 0 < count < expected_per_screen:
            problems.append(
                f"expected {expected_per_screen} {name} widget(s) (one per bar/screen), found {count}"
            )
    unexpected = [
        w
        for w in widget_names
        if ("battery" in w.lower() or "upower" in w.lower())
        and base_name(w) is None
    ]
    if unexpected:
        problems.append(f"unexpected/legacy battery widgets present: {unexpected}")

    battery_widgets = qt.get("battery_widgets")
    if isinstance(battery_widgets, list) and battery_widgets:
        if len(battery_widgets) != expected_per_screen:
            problems.append(
                f"battery_widgets count {len(battery_widgets)} != expected "
                f"{expected_per_screen} (one per bar/screen)"
            )
        per_screen = {}
        for idx, item in enumerate(battery_widgets):
            if not isinstance(item, dict):
                continue
            cls = str(item.get("class") or item.get("name") or "")
            text_value = item.get("text")
            base = base_name(cls)
            screen = item.get("screen")
            if base is not None:
                key = (base, str(screen) if screen is not None else None)
                per_screen[key] = per_screen.get(key, 0) + 1
            if BATTERY_TEXT_PLACEHOLDER_RE.search(cls):
                problems.append(f"battery widget {idx} placeholder class/name: {cls!r}")
            if text_value is None:
                problems.append(f"battery widget {idx} missing polled text")
                continue
            text_str = str(text_value).strip()
            if BATTERY_TEXT_PLACEHOLDER_RE.search(text_str) or "BAT --" in text_str:
                problems.append(
                    f"battery widget {idx} placeholder/error text: {text_str!r}"
                )
                continue
            match = re.fullmatch(r"BAT\s+(\d{1,3})%(?:\s+(CHG|AC))?", text_str)
            if not match:
                problems.append(
                    f"battery widget {idx} text lacks percentage/charging state: {text_str!r}"
                )
                continue
            if int(match.group(1)) > 100:
                problems.append(f"battery widget {idx} percentage out of range: {text_str!r}")

        screen_indices = [
            str(s.get("index"))
            for s in screens
            if isinstance(s, dict) and s.get("index") is not None
        ]
        for base in expected:
            entries = sorted(
                ((scr, cnt) for (b, scr), cnt in per_screen.items() if b == base),
                key=lambda pair: str(pair[0]),
            )
            if screen_indices:
                for scr in screen_indices:
                    count = per_screen.get((base, scr), 0)
                    if count > 1:
                        problems.append(
                            f"duplicate {base} widgets on screen {scr}: "
                            f"{count} > 1 (one per bar/screen)"
                        )
                    elif count == 0:
                        problems.append(
                            f"expected 1 {base} widget on screen {scr}, found 0"
                        )
                for scr, _count in entries:
                    if scr not in screen_indices:
                        problems.append(
                            f"{base} widget on screen {scr} not in active screens {screen_indices}"
                        )
            else:
                for scr, count in entries:
                    if count > 1:
                        problems.append(
                            f"duplicate {base} widgets on screen {scr}: "
                            f"{count} > 1 (one per bar/screen)"
                        )
    return problems

SWITCHER_GRID_SPEC = {
    "COLS": 4,
    "MAX_ROWS": 3,
    "THUMB_WIDTH": 220,
    "THUMB_HEIGHT": 132,
    "LABEL_HEIGHT": 44,
    "MARGIN": 12,
}


def parse_switcher_constants(switcher_path=None):
    path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    wanted = set(SWITCHER_GRID_SPEC) | {"MAX_ITEMS", "ITEM_HEIGHT"}
    try:
        tree = ast.parse(path.read_text())
    except Exception:
        return {}
    env = {}

    def eval_node(node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in env:
                return env[node.id]
            raise ValueError(node.id)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -eval_node(node.operand)
        if isinstance(node, ast.BinOp):
            left = eval_node(node.left)
            right = eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Div):
                return left / right
        raise ValueError("unsupported expression")

    values = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            name = node.targets[0].id
            try:
                value = eval_node(node.value)
            except Exception:
                continue
            env[name] = value
            if name in wanted:
                values[name] = value
    return values

def switcher_config_problems(switcher_path=None, config_path=None):
    problems = []
    constants = parse_switcher_constants(switcher_path)
    for key, expected in SWITCHER_GRID_SPEC.items():
        if constants.get(key) != expected:
            problems.append(
                f"switcher {key}={constants.get(key)!r} != expected {expected}"
            )
    if not constants:
        problems.append("cannot parse switcher.py grid constants")
        cols = SWITCHER_GRID_SPEC["COLS"]
        max_rows = SWITCHER_GRID_SPEC["MAX_ROWS"]
        thumb_w = SWITCHER_GRID_SPEC["THUMB_WIDTH"]
        thumb_h = SWITCHER_GRID_SPEC["THUMB_HEIGHT"]
        label_h = SWITCHER_GRID_SPEC["LABEL_HEIGHT"]
        margin = SWITCHER_GRID_SPEC["MARGIN"]
    else:
        cols = constants.get("COLS", 0)
        max_rows = constants.get("MAX_ROWS", 0)
        thumb_w = constants.get("THUMB_WIDTH", 0)
        thumb_h = constants.get("THUMB_HEIGHT", 0)
        label_h = constants.get("LABEL_HEIGHT", 0)
        margin = constants.get("MARGIN", 0)
    if constants.get("MAX_ITEMS") != cols * max_rows:
        problems.append(
            f"switcher MAX_ITEMS={constants.get('MAX_ITEMS')!r} != COLS*MAX_ROWS={cols * max_rows}"
        )
    if constants.get("ITEM_HEIGHT") != thumb_h + label_h:
        problems.append(
            f"switcher ITEM_HEIGHT={constants.get('ITEM_HEIGHT')!r} != THUMB_HEIGHT+LABEL_HEIGHT={thumb_h + label_h}"
        )
    sw_path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    cfg_path = Path(config_path) if config_path else REPO / "config.py"
    try:
        sw_src = sw_path.read_text()
    except Exception as exc:
        sw_src = ""
        problems.append(f"cannot read switcher.py: {exc}")
    if "PopupGridLayout(" not in sw_src:
        problems.append("Alt+Tab popup is not PopupGridLayout")
    if re.search(r"\bPopupMenu\s*\(", sw_src):
        problems.append("Alt+Tab popup references PopupMenu (expected grid popup, not text menu)")
    try:
        cfg_src = cfg_path.read_text()
    except Exception as exc:
        cfg_src = ""
        problems.append(f"cannot read config.py: {exc}")
    if not re.search(r"(?m)^\s*(import\s+switcher|from\s+switcher\s+import\b)", cfg_src):
        problems.append("config.py does not import switcher")
    if not re.search(r"switcher\.next\s*\(", cfg_src):
        problems.append("config.py Alt+Tab handler does not call switcher.next")
    if not re.search(r"switcher\.previous\s*\(", cfg_src):
        problems.append("config.py Alt+Tab handler does not call switcher.previous")
    if not re.search(r'(?m)^mod\s*=\s*["\']mod1["\']\s*(?:#.*)?$', cfg_src):
        problems.append("config.py mod != mod1 (Alt+Tab behavior simulates mod1)")
    if not re.search(r"(?m)^_mru\s*=\s*\[\s*\]", cfg_src):
        problems.append("config.py missing _mru MRU list")
    reset_body = _source_function(cfg_src, "_alt_tab_reset")
    if reset_body is None or "switcher.reset(" not in reset_body:
        problems.append("config.py _alt_tab_reset does not call switcher.reset()")
    for key, handler, call in (
        (r"""Key\(\[mod\],\s*["']Tab["']""", "_alt_tab_next", "switcher.next"),
        (r"""Key\(\[mod,\s*["']shift["']\],\s*["']Tab["']""", "_alt_tab_previous", "switcher.previous"),
    ):
        if not re.search(key + r"[^\n]*" + re.escape(handler), cfg_src):
            problems.append(f"config.py missing Alt+Tab binding to {handler}")
        m = re.search(
            r"(?ms)^def\s+" + re.escape(handler) + r"\b.*?(?=^def\s|\Z)", cfg_src
        )
        if not m:
            problems.append(f"config.py missing {handler} handler")
        else:
            body = m.group(0)
            if call + "(" not in body:
                problems.append(f"{handler} does not call {call}")
            if "mru=_mru" not in body:
                problems.append(f"{handler} does not pass mru=_mru")
            if re.search(r"\bPopupMenu\b", body):
                problems.append(f"{handler} references PopupMenu (menu assertion)")
    if margin != SWITCHER_GRID_SPEC["MARGIN"] or thumb_w != SWITCHER_GRID_SPEC["THUMB_WIDTH"]:
        pass  # already reported by constants comparison
    return problems


def switcher_geometry_problems(width=None, height=None, n_items=None, switcher_path=None):
    problems = []
    constants = parse_switcher_constants(switcher_path)
    cols_max = constants.get("COLS", SWITCHER_GRID_SPEC["COLS"])
    rows_max = constants.get("MAX_ROWS", SWITCHER_GRID_SPEC["MAX_ROWS"])
    max_items = constants.get("MAX_ITEMS", cols_max * rows_max)
    thumb_w = constants.get("THUMB_WIDTH", SWITCHER_GRID_SPEC["THUMB_WIDTH"])
    item_h = constants.get(
        "ITEM_HEIGHT",
        constants.get("THUMB_HEIGHT", SWITCHER_GRID_SPEC["THUMB_HEIGHT"])
        + constants.get("LABEL_HEIGHT", SWITCHER_GRID_SPEC["LABEL_HEIGHT"]),
    )
    margin = constants.get("MARGIN", SWITCHER_GRID_SPEC["MARGIN"])
    def as_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    parsed_w = as_int(width) if width is not None else None
    parsed_h = as_int(height) if height is not None else None
    if width is not None and parsed_w is None:
        problems.append(f"popup width invalid: {width!r}")
    if height is not None and parsed_h is None:
        problems.append(f"popup height invalid: {height!r}")
    if parsed_w is not None:
        inner = parsed_w - margin * 2
        if inner <= 0 or thumb_w <= 0 or inner % thumb_w != 0:
            problems.append(
                f"popup width {parsed_w} != margin*2 + cols*{thumb_w} (cols<= {cols_max})"
            )
        else:
            cols = inner // thumb_w
            if not 1 <= cols <= cols_max:
                problems.append(f"popup grid cols {cols} outside 1..{cols_max}")
    if parsed_h is not None:
        inner = parsed_h - margin * 2
        if inner <= 0 or item_h <= 0 or inner % item_h != 0:
            problems.append(
                f"popup height {parsed_h} != margin*2 + rows*{item_h} (rows<= {rows_max})"
            )
        else:
            rows = inner // item_h
            if not 1 <= rows <= rows_max:
                problems.append(f"popup grid rows {rows} outside 1..{rows_max}")
    if n_items is not None:
        try:
            n = int(n_items)
        except (TypeError, ValueError):
            problems.append(f"candidate count invalid: {n_items!r}")
            n = None
        if n is not None:
            if n < 1:
                problems.append(f"candidate count {n} < 1")
            elif n > max_items:
                problems.append(f"candidate count {n} > grid capacity {max_items}")
            else:
                cols = max(1, min(cols_max, n))
                rows = math.ceil(n / cols)
                expected_w = margin * 2 + cols * thumb_w
                expected_h = margin * 2 + rows * item_h
                if parsed_w is not None and parsed_w != expected_w:
                    problems.append(
                        f"popup width {parsed_w} != expected {expected_w} for {n} item(s) ({cols} cols)"
                    )
                if parsed_h is not None and parsed_h != expected_h:
                    problems.append(
                        f"popup height {parsed_h} != expected {expected_h} for {n} item(s) ({rows} rows)"
                    )
    return problems


PARITY_GTK_TOKENS = {
    "bg_base": "#1a1714",
    "surface_window": "#1c1916",
    "text": "#f2eee8",
    "accent": "#d2b48c",
    "border_strong": "#4a4035",
}
PARITY_GTK_SELECTORS = (
    "window",
    "dialog",
    "messagedialog",
    "headerbar",
    "menu",
    "entry",
    "button",
    "selection",
    "tooltip",
)
DOCK_PREVIEW_DEFAULTS = {
    "preview_enabled": True,
    "preview_delay": 0.5,
    "preview_width": 200,
    "preview_height": 120,
}
TASK_VIEW_KEYS = (
    ("XF86AudioRaiseVolume", "_osd_volume"),
    ("XF86AudioLowerVolume", "_osd_volume"),
    ("XF86AudioMute", "_osd_mute"),
    ("XF86MonBrightnessUp", "_osd_brightness"),
    ("XF86MonBrightnessDown", "_osd_brightness"),
)
QUICK_ACTIONS_MARKERS = (
    ("calc() helper", r"(?m)^calc\(\)\s*\{"),
    ("'=' prefix dispatch", r"'='\*\)"),
    ("handle_query() dispatcher", r"(?m)^handle_query\(\)\s*\{"),
    ("ast.parse safe calculator", r"ast\.parse\("),
    ("is_web_prefix() handler", r"is_web_prefix\(\)"),
    ("DuckDuckGo web search", r"duckduckgo\.com"),
    ("xdg-open launcher", r"xdg-open"),
    ("files.sh passthrough", r"files_script|files\.sh"),
    ("is_url() handler", r"is_url\(\)"),
    ("combi empty-query guard", r"ROFI_POWERTOYS_COMBI"),
)


def _read_source(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except Exception:
        return None


def _source_function(source, name):
    try:
        tree = ast.parse(source)
    except Exception:
        tree = None
    if tree is not None:
        lines = source.splitlines()
        for node in tree.body:
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == name
            ):
                return "\n".join(lines[node.lineno - 1:node.end_lineno])
    match = re.search(
        r"(?ms)^def\s+" + re.escape(name) + r"\b.*?(?=^def\s|^class\s|\Z)",
        source,
    )
    return match.group(0) if match else None


def _source_class(source, name):
    try:
        tree = ast.parse(source)
    except Exception:
        tree = None
    if tree is not None:
        lines = source.splitlines()
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == name:
                return "\n".join(lines[node.lineno - 1:node.end_lineno])
    match = re.search(
        r"(?ms)^class\s+" + re.escape(name) + r"\b.*?(?=^class\s|^def\s|\Z)",
        source,
    )
    return match.group(0) if match else None


def _class_method_source(source, class_name, method_name):
    try:
        tree = ast.parse(source)
    except Exception:
        return None
    lines = source.splitlines()
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and node.name == class_name):
            continue
        for item in node.body:
            if (
                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == method_name
            ):
                return "\n".join(lines[item.lineno - 1:item.end_lineno])
    return None


def _class_defaults(source, class_name, attr_name="defaults"):
    try:
        tree = ast.parse(source)
    except Exception:
        return {}
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and node.name == class_name):
            continue
        for stmt in node.body:
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and stmt.targets[0].id == attr_name
            ):
                values = {}
                for item in getattr(stmt.value, "elts", []):
                    try:
                        key, value, _desc = ast.literal_eval(item)
                    except Exception:
                        continue
                    values[key] = value
                return values
    return {}


def config_bar_auto_hide(config_path=None):
    """Return (enabled, problems) for T15 FloatingPillBar auto-hide + hover reveal."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return False, [f"cannot read config.py: {path}"]
    defaults = _class_defaults(source, "FloatingPillBar", attr_name="EXTRA_DEFAULTS")
    enabled = defaults.get("auto_hide") is True
    problems = []
    if not defaults:
        problems.append("FloatingPillBar missing EXTRA_DEFAULTS auto_hide")
    elif not enabled:
        problems.append(f"FloatingPillBar auto_hide={defaults.get('auto_hide')!r} != True")
    cls = _source_class(source, "FloatingPillBar") or ""
    for method in ("_update_auto_hide", "_hide_bar", "_reveal_bar"):
        if not re.search(r"(?m)^\s+def\s+" + method + r"\s*\(", cls):
            problems.append(f"FloatingPillBar missing {method} hover reveal method")
    for token, label in (
        ("get_mouse_position", "pointer polling"),
        ("self.hot_zone", "bottom hot zone"),
        ("self._update_auto_hide()", "auto-hide poll hook"),
        ("self._reveal_bar()", "hover reveal call"),
        ("self._hide_bar()", "hide call"),
    ):
        if token not in cls:
            problems.append(f"FloatingPillBar missing {label} ({token})")
    if not re.search(r"window\.unhide\s*\(", cls):
        problems.append("FloatingPillBar _reveal_bar does not call window.unhide()")
    return enabled, problems


def _bash_array_values(source, name):
    match = re.search(r"(?ms)^" + re.escape(name) + r"=\((.*?)^\)", source)
    if not match:
        return None
    return re.findall(r'"([^"]+)"', match.group(1))


def bar_layout_problems(config_path=None):
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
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
        "PillSpacer",
        "FloatingPillBar(",
        "_groupbox()",
        "TaskList(",
        "_status_notifier()",
        "_network()",
        "_volume_widget()",
        "_battery()",
    ):
        if token not in body:
            problems.append(f"_make_bar missing {token}")
    if body:
        if not re.search(r"FloatingPillBar\([^)]*\bbackground\s*=\s*TRANSPARENT", body):
            problems.append("_make_bar floating pill bar is not transparent")
        if not re.search(r"FloatingPillBar\([^)]*\breserve\s*=\s*False", body):
            problems.append("_make_bar floating pill bar must set reserve=False")
        if not re.search(r"FloatingPillBar\(\s*widgets\s*,\s*38\b", body):
            problems.append("_make_bar floating pill bar height must be 38")
        for role in ("lead", "gap1", "gap2", "trail"):
            if f'_pill_role = "{role}"' not in body:
                problems.append(f"_make_bar missing pill spacer role {role}")
        positions = {}
        for token in (
            "_groupbox()",
            "TaskList(",
            "_status_notifier()",
            "_network()",
            "_volume_widget()",
            "_battery()",
            "widget.Clock(",
        ):
            if token in body:
                positions[token] = body.index(token)
        if (
            "_groupbox()" in positions
            and "TaskList(" in positions
            and positions["_groupbox()"] > positions["TaskList("]
        ):
            problems.append("workspaces/groupbox must be left of centered tasklist")
        right_cluster = (
            "_status_notifier()",
            "_network()",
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
                    "right cluster order must be StatusNotifier, network, volume, battery"
                )
            if positions["widget.Clock("] < max(positions[token] for token in right_cluster):
                problems.append(
                    "Clock must be last after StatusNotifier/network/volume/battery"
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


def task_view_binding_problems(config_path=None, switcher_path=None):
    problems = []
    cfg_path = Path(config_path) if config_path else REPO / "config.py"
    sw_path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    cfg = _read_source(cfg_path)
    if cfg is None:
        return [f"cannot read config.py: {cfg_path}"]
    sw = _read_source(sw_path)
    if sw is None:
        problems.append(f"cannot read switcher.py: {sw_path}")
    else:
        if not re.search(r"(?m)^def\s+task_view\s*\(", sw):
            problems.append("switcher.py missing task_view() entry point")
        if not re.search(r"(?m)^class\s+TaskView\s*\(\s*Switcher\s*\)\s*:", sw):
            problems.append("switcher.py missing TaskView(Switcher) static grid class")
        task_cls = _source_class(sw, "TaskView") or ""
        if task_cls:
            if "all_candidates(" not in task_cls:
                problems.append("TaskView does not enumerate static all_candidates()")
            if "[:MAX_ITEMS]" not in task_cls:
                problems.append("TaskView does not cap candidates at MAX_ITEMS")
            if not re.search(r"_auto_commit_on_alt_release\s*=\s*False", task_cls):
                problems.append("TaskView must disable auto-commit-on-Alt-release")
        if not re.search(r"(?m)^_TASK_VIEW\s*=\s*TaskView\s*\(\s*\)\s*$", sw):
            problems.append("switcher.py missing separate _TASK_VIEW TaskView instance")
        task_fn = _source_function(sw, "task_view")
        if task_fn is None or "_TASK_VIEW.show(" not in task_fn:
            problems.append("switcher.task_view does not call _TASK_VIEW.show")
        constants = parse_switcher_constants(sw_path)
        if (
            constants.get("COLS") != 4
            or constants.get("MAX_ROWS") != 3
            or constants.get("MAX_ITEMS") != 12
        ):
            problems.append(
                "TaskView grid cap must be 4x3/12 "
                f"(COLS={constants.get('COLS')!r}, MAX_ROWS={constants.get('MAX_ROWS')!r}, "
                f"MAX_ITEMS={constants.get('MAX_ITEMS')!r})"
            )
    task_body = _source_function(cfg, "_task_view")
    if task_body is None:
        problems.append("config.py missing _task_view handler")
    elif "switcher.task_view(" not in task_body:
        problems.append("_task_view handler does not call switcher.task_view")
    if not re.search(
        r'Key\(\s*\[\s*["\']mod4["\']\s*\]\s*,\s*["\']Tab["\']\s*,\s*lazy\.function\(\s*_task_view\s*\)\s*\)',
        cfg,
    ):
        problems.append("config.py missing Super(mod4)+Tab binding to _task_view")
    for key, handler in TASK_VIEW_KEYS:
        pattern = (
            r'Key\(\s*\[\s*\]\s*,\s*["\']' + re.escape(key) + r'["\']\s*,\s*'
            r"lazy\.function\(\s*" + re.escape(handler) + r"\b"
        )
        if not re.search(pattern, cfg):
            problems.append(f"config.py missing {key} -> {handler} binding")
    for handler, call in (
        ("_osd_volume", "osd.show_volume("),
        ("_osd_brightness", "osd.show_brightness("),
        ("_osd_mute", "pactl"),
    ):
        body = _source_function(cfg, handler)
        if body is None:
            problems.append(f"config.py missing {handler} handler")
        elif call not in body:
            problems.append(f"{handler} does not call {call.rstrip('(')}")
    return problems


def hover_preview_problems(dock_path=None, config_path=None):
    problems = []
    dpath = Path(dock_path) if dock_path else REPO / "dock.py"
    cpath = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(dpath)
    if source is None:
        return [f"cannot read dock.py: {dpath}"]
    defaults = _class_defaults(source, "DockWidget")
    if not defaults:
        problems.append("dock.py missing DockWidget defaults list")
    for key, expected in DOCK_PREVIEW_DEFAULTS.items():
        if defaults.get(key) != expected:
            problems.append(
                f"DockWidget default {key}={defaults.get(key)!r} != expected {expected!r}"
            )
    for method in ("_update_preview", "_show_preview", "_hide_preview"):
        if not re.search(r"(?m)^\s*def\s+" + method + r"\s*\(", source):
            problems.append(f"dock.py missing {method} hover preview method")
    if "self.preview_delay" not in source:
        problems.append("dock.py hover preview does not use preview_delay")
    if "self.preview_width" not in source or "self.preview_height" not in source:
        problems.append("dock.py hover preview does not use preview_width/preview_height")
    if "_resolve_thumbnail" not in source:
        problems.append("dock.py hover preview does not reuse switcher._resolve_thumbnail")
    cfg = _read_source(cpath)
    if cfg is None:
        problems.append(f"cannot read config.py: {cpath}")
    elif re.search(r"preview_enabled\s*=\s*False", cfg):
        problems.append("config.py disables dock preview_enabled")
    return problems


def gtk_theme_problems(css_path=None, settings_path=None, lxqt_path=None):
    problems = []
    cpath = Path(css_path) if css_path else REPO / "configs/gtk-3.0/gtk.css"
    spath = Path(settings_path) if settings_path else REPO / "configs/gtk-3.0/settings.ini"
    lpath = Path(lxqt_path) if lxqt_path else REPO / "configs/lxqt/lxqt.conf"
    css = _read_source(cpath)
    if css is None or not css.strip():
        return [f"missing/empty gtk.css: {cpath}"]
    for token, value in PARITY_GTK_TOKENS.items():
        if not re.search(
            r"@define-color\s+" + re.escape(token) + r"\s+" + re.escape(value) + r"\s*;",
            css,
        ):
            problems.append(f"gtk.css missing warm token @define-color {token} {value}")
    for selector in PARITY_GTK_SELECTORS:
        if not re.search(r"(?m)^\s*" + re.escape(selector) + r"\b", css):
            problems.append(f"gtk.css missing selector {selector}")
    if css.count("{") == 0 or css.count("{") != css.count("}"):
        problems.append("gtk.css has unbalanced braces")
    settings = _read_source(spath)
    if settings is None:
        problems.append(f"cannot read gtk settings.ini: {spath}")
    else:
        if not re.search(r"(?m)^\s*gtk-theme-name\s*=\s*Adwaita-dark\s*$", settings):
            problems.append("gtk settings.ini must select Adwaita-dark")
        if not re.search(r"(?m)^\s*gtk-application-prefer-dark-theme\s*=\s*1\s*$", settings):
            problems.append("gtk settings.ini must prefer dark theme")
    lxqt = _read_source(lpath)
    if lxqt is None:
        problems.append(f"cannot read lxqt.conf: {lpath}")
    else:
        for line in (
            "theme=dark",
            "palette_override=true",
            "window_color=#1c1916",
            "highlight_color=#d2b48c",
        ):
            if not re.search(r"(?m)^\s*" + re.escape(line) + r"\s*$", lxqt):
                problems.append(f"lxqt.conf missing {line}")
    return problems


def quick_actions_problems(rofi_config_path=None, script_path=None):
    problems = []
    rcpath = Path(rofi_config_path) if rofi_config_path else REPO / "configs/rofi/config.rasi"
    spath = Path(script_path) if script_path else REPO / "configs/rofi/scripts/quick-actions.sh"
    rconf = _read_source(rcpath)
    if rconf is None:
        problems.append(f"cannot read rofi config: {rcpath}")
    else:
        match = re.search(r'(?m)^\s*modes\s*:\s*"([^"]*)"', rconf)
        modes = [m.strip() for m in (match.group(1).split(",") if match else [])]
        if "quick-actions" not in modes:
            problems.append("rofi config modes missing quick-actions")
    script = _read_source(spath)
    if script is None:
        problems.append(f"cannot read quick-actions script: {spath}")
    else:
        if not script.startswith("#!/usr/bin/env bash"):
            problems.append("quick-actions.sh missing bash shebang")
        if not os.access(spath, os.X_OK):
            problems.append("quick-actions.sh is not executable")
        for label, pattern in QUICK_ACTIONS_MARKERS:
            if not re.search(pattern, script):
                problems.append(f"quick-actions.sh missing {label}")
        files_path = spath.parent / "files.sh"
        files = _read_source(files_path)
        if files is None:
            problems.append(f"missing files.sh peer script: {files_path}")
        elif "#!/usr/bin/env bash" not in files:
            problems.append("files.sh missing bash shebang")
    return problems


def unified_launcher_problems(
    rofi_config_path=None, script_dir=None, config_path=None
):
    """T74: one combi query merges apps/windows/quick-actions/files."""
    problems = []
    rcpath = (
        Path(rofi_config_path)
        if rofi_config_path
        else REPO / "configs/rofi/config.rasi"
    )
    sdir = (
        Path(script_dir)
        if script_dir
        else rcpath.parent / "scripts"
    )
    cpath = Path(config_path) if config_path else REPO / "config.py"
    rconf = _read_source(rcpath)
    if rconf is None:
        problems.append(f"cannot read rofi config: {rcpath}")
    else:
        match = re.search(r'(?m)^\s*modes\s*:\s*"([^"]*)"', rconf)
        modes = [m.strip() for m in (match.group(1).split(",") if match else [])]
        if "combi" not in modes:
            problems.append("rofi config modes missing combi")
        match = re.search(r'(?m)^\s*combi-modes\s*:\s*"([^"]*)"', rconf)
        combi = [m.strip() for m in (match.group(1).split(",") if match else [])]
        for mode in ("powertoys-run", "drun", "window", "files"):
            if mode not in combi:
                problems.append(f"rofi combi-modes missing {mode}")
        if not re.search(
            r"(?m)^\s*combi-hide-mode-prefix\s*:\s*true\s*;", rconf
        ):
            problems.append("rofi combi-hide-mode-prefix not true")
    wrapper_path = sdir / "powertoys-run.sh"
    wrapper = _read_source(wrapper_path)
    if wrapper is None:
        problems.append(f"cannot read powertoys-run script: {wrapper_path}")
    else:
        if not wrapper.startswith("#!/usr/bin/env bash"):
            problems.append("powertoys-run.sh missing bash shebang")
        if not os.access(wrapper_path, os.X_OK):
            problems.append("powertoys-run.sh is not executable")
        if "quick-actions.sh" not in wrapper:
            problems.append("powertoys-run.sh does not delegate to quick-actions.sh")
        if "ROFI_POWERTOYS_COMBI=1" not in wrapper:
            problems.append("powertoys-run.sh missing ROFI_POWERTOYS_COMBI=1")
    source = _read_source(cpath)
    if source is None:
        problems.append(f"cannot read config.py: {cpath}")
    else:
        for label, pattern in (
            (
                "Alt+Space",
                r'Key\(\s*\[\s*mod\s*\]\s*,\s*["\']space["\']\s*,\s*'
                r'lazy\.spawn\(\s*["\']rofi -show combi["\']\s*\)\s*\)',
            ),
            (
                "Win+R",
                r'Key\(\s*\[\s*["\']mod4["\']\s*\]\s*,\s*["\']r["\']\s*,\s*'
                r'lazy\.spawn\(\s*["\']rofi -show combi["\']\s*\)\s*\)',
            ),
        ):
            if not re.search(pattern, source):
                problems.append(
                    f'config.py missing {label} -> lazy.spawn("rofi -show combi") unified launcher binding'
                )
    return problems


def osd_deploy_problems(deploy_path=None, osd_path=None):
    problems = []
    dpath = Path(deploy_path) if deploy_path else REPO / "scripts/deploy.sh"
    opath = Path(osd_path) if osd_path else REPO / "osd.py"
    source = _read_source(dpath)
    if source is None:
        return [f"cannot read deploy.sh: {dpath}"]
    sources = _bash_array_values(source, "SOURCES")
    targets = _bash_array_values(source, "TARGETS")
    if sources is None:
        problems.append("deploy.sh missing SOURCES array")
    if targets is None:
        problems.append("deploy.sh missing TARGETS array")
    if sources is not None and targets is not None:
        if len(sources) != len(targets):
            problems.append(
                f"deploy.sh SOURCES/TARGETS length mismatch: {len(sources)} != {len(targets)}"
            )
        mapping = dict(zip(sources, targets))
        if "osd.py" not in sources:
            problems.append("deploy.sh SOURCES missing osd.py")
        if mapping.get("osd.py") != ".config/qtile/osd.py":
            problems.append(
                f"deploy.sh osd.py target={mapping.get('osd.py')!r} != '.config/qtile/osd.py'"
            )
        if ".config/qtile/osd.py" not in targets:
            problems.append("deploy.sh TARGETS missing .config/qtile/osd.py")
    osd = _read_source(opath)
    if osd is None:
        problems.append(f"cannot read osd.py: {opath}")
    else:
        for fn in ("show_volume", "show_brightness"):
            if not re.search(r"(?m)^def\s+" + fn + r"\s*\(", osd):
                problems.append(f"osd.py missing {fn}()")
    return problems


PILL_MIN_PADDING = 14


def effective_hover_scale(scale, animation_ms=200.0):
    try:
        value = float(scale)
    except (TypeError, ValueError):
        value = 1.45
    if value <= 0.0:
        value = 1.0
    try:
        duration = float(animation_ms)
    except (TypeError, ValueError):
        duration = 200.0
    if duration > 0.0 and value < 1.45:
        value = 1.45
    return value


def pill_layout(
    length, left_w, center_w, right_w, padding=14, gap=22, inset_x=12,
    height=38, inset_y=4,
):
    length = int(length)
    left_w = int(left_w)
    center_w = int(center_w)
    right_w = int(right_w)
    pad = max(0, int(round(float(padding))))
    gap_min = max(0, int(round(float(gap))))
    inset_x = max(0, int(round(float(inset_x))))
    inset_y = max(0, int(round(float(inset_y))))
    content_w = left_w + center_w + right_w
    max_w = max(1, length - 2 * inset_x)
    imbalance = abs(right_w - left_w)
    desired = max(1, content_w + 2 * pad + 2 * gap_min + imbalance)
    pill_w = min(max_w, desired)
    if content_w + 2 * pad > pill_w:
        pad = max(0, (pill_w - content_w) // 2)
    gap_w = max(0, (pill_w - 2 * pad - content_w) // 2)
    x0 = int(round((float(length) - float(pill_w)) / 2.0))
    x0 = max(inset_x, min(x0, max(0, length - inset_x - pill_w)))
    pill_y = inset_y
    pill_h = max(1, int(height) - 2 * inset_y)
    left_x = x0 + pad
    left_end = left_x + left_w
    center_x = (length - center_w) // 2
    right_x = x0 + pill_w - pad - right_w
    if center_x < left_end + 2 or right_x < center_x + center_w + 2:
        center_x = left_end + gap_w
        right_x = max(center_x + center_w + gap_w, x0 + pill_w - pad - right_w)
    center_end = center_x + center_w
    right_end = right_x + right_w
    if right_end > length:
        right_x = max(center_end, length - right_w)
        right_end = right_x + right_w
    return {
        "length": length,
        "pill_x": x0,
        "pill_y": pill_y,
        "pill_w": pill_w,
        "pill_h": pill_h,
        "inset_x": inset_x,
        "pad": pad,
        "gap": gap_w,
        "left_x": left_x,
        "left_w": left_w,
        "left_end": left_end,
        "center_x": center_x,
        "center_w": center_w,
        "center_end": center_end,
        "right_x": right_x,
        "right_w": right_w,
        "right_end": right_end,
    }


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


def pill_geometry_config_problems(config_path=None):
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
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
    resize = _class_method_source(source, "FloatingPillBar", "_resize")
    if not resize:
        problems.append("FloatingPillBar missing _resize geometry method")
    else:
        checks = (
            ("left padding application", r"left_x\s*=\s*x0\s*\+\s*pad\b"),
            (
                "right padding application",
                r"right_x\s*=\s*x0\s*\+\s*pill_w\s*-\s*pad\s*-\s*right_w\b",
            ),
            (
                "centered pill x0",
                r"x0\s*=\s*int\(\s*round\(\s*\(float\(length\)\s*-\s*float\(pill_w\)\)\s*/\s*2\.0\s*\)\s*\)",
            ),
            (
                "pill inset clamp",
                r"x0\s*=\s*max\(\s*inset_x\s*,\s*min\(\s*x0\s*,",
            ),
            (
                "max width rule",
                r"max_w\s*=\s*max\(\s*1\s*,\s*length\s*-\s*2\s*\*\s*inset_x\s*\)",
            ),
            ("width cap rule", r"pill_w\s*=\s*min\(\s*max_w\s*,\s*desired\s*\)"),
            (
                "padding shrink rule",
                r"if\s+content_w\s*\+\s*2\s*\*\s*pad\s*>\s*pill_w\s*:",
            ),
            ("overlap fallback left/center", r"center_x\s*<\s*left_end"),
            (
                "overlap fallback center/right",
                r"right_x\s*<\s*center_x\s*\+\s*center_w",
            ),
        )
        for label, pattern in checks:
            if not re.search(pattern, resize):
                problems.append(f"FloatingPillBar _resize missing {label}")
    return problems


def config_hover_scale_problems(config_path=None, dock_path=None):
    problems = []
    cpath = Path(config_path) if config_path else REPO / "config.py"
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
        eff = (
            _class_method_source(dock_src, "DockWidget", "_effective_hover_scale") or ""
        )
        if eff and not re.search(
            r"duration\s*>\s*0(?:\.0)?\s+and\s+scale\s*<\s*1\.45", eff
        ):
            problems.append(
                "DockWidget _effective_hover_scale missing 1.45 clamp for animation_ms > 0"
            )
        norm = (
            _class_method_source(dock_src, "DockWidget", "_normalize_motion_config")
            or ""
        )
        if norm and "self.hover_scale = 1.45" not in norm:
            problems.append(
                "DockWidget _normalize_motion_config missing 1.45 normalization"
            )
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
    if hover_scale is None:
        if not any("hover_scale" in p for p in problems):
            problems.append("config _dock_widget missing hover_scale")
    else:
        if animation_ms is None:
            animation_ms = defaults.get("animation_ms", 200.0)
        try:
            effective = effective_hover_scale(hover_scale, animation_ms)
            if abs(float(effective) - 1.45) > 1e-9:
                problems.append(
                    f"config _dock_widget hover_scale={hover_scale!r} "
                    f"animation_ms={animation_ms!r} effective={effective!r} != 1.45"
                )
        except (TypeError, ValueError) as exc:
            problems.append(f"config _dock_widget hover_scale invalid: {exc}")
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


def _literal_assignment(source, name):
    try:
        tree = ast.parse(source)
    except Exception:
        return None
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
        ):
            try:
                return ast.literal_eval(node.value)
            except Exception:
                return None
    return None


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


def workspace_alt_tab_problems(switcher_path=None):
    """T53: Alt+Tab candidates are filtered to the active workspace/group."""
    path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read switcher.py: {path}"]
    problems = []
    active = _source_function(source, "_active_group")
    if active is None:
        problems.append("switcher.py missing _active_group()")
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


def cursor_monitor_alt_tab_problems(config_path=None, switcher_path=None):
    """T75c: cursor-monitor Alt+Tab filter and Win+Alt+Tab all-monitor union."""
    problems = []
    sw_path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    cfg_path = Path(config_path) if config_path else REPO / "config.py"
    sw = _read_source(sw_path)
    cfg = _read_source(cfg_path)
    if sw is None:
        problems.append(f"cannot read switcher.py: {sw_path}")
    else:
        if "XQueryPointer" not in sw or "XDefaultRootWindow" not in sw:
            problems.append(
                "switcher.py missing XQueryPointer root-coordinate query"
            )
        for fn_name, label in (
            ("_pointer_root_xy", "pointer query helper"),
            ("_screen_at_xy", "screen geometry lookup"),
            ("_pointer_screen", "pointer screen resolver"),
            ("_all_monitor_groups", "all-monitor group union helper"),
        ):
            if _source_function(sw, fn_name) is None:
                problems.append(f"switcher.py missing {fn_name}() ({label})")
        pointer_fn = _source_function(sw, "_pointer_root_xy") or ""
        if "QueryPointer" not in pointer_fn:
            problems.append(
                "_pointer_root_xy does not call XQueryPointer cursor query"
            )
        screen_fn = _source_function(sw, "_pointer_screen") or ""
        if "current_screen" not in screen_fn:
            problems.append(
                "_pointer_screen missing current_screen fallback"
            )
        active_body = _source_function(sw, "_active_group") or ""
        if "_pointer_screen(qtile)" not in active_body:
            problems.append(
                "_active_group does not prefer cursor monitor screen group"
            )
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


def workspace_pair_problems(config_path=None, switcher_path=None):
    """T80: paired persistent workspace groups and safe switching/move bindings."""
    cfg = _read_source(Path(config_path) if config_path else REPO / "config.py")
    if cfg is None:
        return [f"cannot read config.py: {config_path or REPO / 'config.py'}"]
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
        ("cursor_warp = False", "cursor_warp = False"),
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
            'Key([mod, "shift"], "a", '
            'lazy.function(_move_window_direction, "left"))',
            "Alt+Shift+a directional move binding",
        ),
        (
            'Key([mod, "shift"], "d", '
            'lazy.function(_move_window_direction, "right"))',
            "Alt+Shift+d directional move binding",
        ),
        (
            'Key([mod, "shift"], "w", '
            'lazy.function(_move_window_direction, "up"))',
            "Alt+Shift+w directional move binding",
        ),
        (
            'Key([mod, "shift"], "s", '
            'lazy.function(_move_window_direction, "down"))',
            "Alt+Shift+s directional move binding",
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
        if "focus_screen(screen_index, warp=False)" not in move_fn:
            problems.append("move-to-monitor does not focus neighbor screen with warp=False")
        if "target_group.focus(win, warp=False)" not in move_fn:
            problems.append("move-to-monitor does not focus moved window with warp=False")
        if "_neighbor_screen(qtile, current_screen, direction.lower())" not in move_fn:
            problems.append("move-to-monitor does not use directional neighbor screen")
        if "_pair_group_name(base, _screen_index(qtile, target_screen))" not in move_fn:
            problems.append("move-to-monitor does not map paired target group")
    dir_fn = _source_function(cfg, "_move_window_direction")
    if dir_fn is None:
        problems.append("config.py missing _move_window_direction()")
    elif "_move_window_to_other_monitor(qtile, direction)" not in dir_fn:
        problems.append("directional move does not call move-to-monitor")
    sync_fn = _source_function(cfg, "_sync_desktops")
    if sync_fn is None:
        problems.append("config.py missing _sync_desktops()")
    elif "win.togroup(target_group.name, switch_group=False)" not in sync_fn:
        problems.append("_sync_desktops still uses default window togroup")
    if "lxqt-config-monitor" in cfg:
        problems.append("config.py still spawns lxqt-config-monitor")
    if "def select_group(self):" not in cfg:
        problems.append("CompactGroupBox missing select_group override")
    sw = _read_source(
        Path(switcher_path) if switcher_path else REPO / "switcher.py"
    )
    if sw is None:
        problems.append("cannot read switcher.py")
    else:
        for token, label in (
            ("def _pair_group_members(", "_pair_group_members"),
            ("include_pair=False", "include_pair option"),
            ("include_pair=include_pair", "include_pair forwarding"),
        ):
            if token not in sw:
                problems.append(f"switcher.py missing {label}")
        ordered = _source_function(sw, "ordered_candidates")
        if ordered is not None and "_pair_group_members(qtile, active_group)" not in ordered:
            problems.append("ordered_candidates does not union paired groups")
    return problems


def show_desktop_problems(config_path=None):
    """T76d: per-monitor Win+D restore and 12px screen-edge show-desktop strip."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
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
    strip = _source_class(source, "ShowDesktopStrip") or ""
    if not strip:
        problems.append("Win+D missing 12px show-desktop strip widget")
    else:
        if "widget_base._Widget" not in strip:
            problems.append("show-desktop strip is not a bar widget")
        if "SHOW_DESKTOP_STRIP_WIDTH" not in strip:
            problems.append("show-desktop strip does not use 12px width")
        if "def button_press(" not in strip or "_toggle_show_desktop" not in strip:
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
    if "def _show_desktop_self_test(" not in source:
        problems.append("config self-test missing show-desktop coverage")
    return problems


def pointer_warp_problems(
    config_path=None, dock_path=None, switcher_path=None
):
    """T80: in-config focus paths never pass warp=True / teleport the pointer."""
    cfg = _read_source(Path(config_path) if config_path else REPO / "config.py")
    dock = _read_source(Path(dock_path) if dock_path else REPO / "dock.py")
    sw = _read_source(
        Path(switcher_path) if switcher_path else REPO / "switcher.py"
    )
    problems = []
    if cfg is None:
        problems.append("cannot read config.py")
    else:
        if "cursor_warp = False" not in cfg:
            problems.append("config.py cursor_warp is not False")
        move_fn = _source_function(cfg, "_move_window_to_other_monitor")
        if move_fn is None or "warp=True" in move_fn:
            problems.append("move-to-monitor still warps")
        sync_fn = _source_function(cfg, "_sync_desktops")
        if sync_fn is None or re.search(
            r"win\.togroup\(target_group\.name\)", sync_fn
        ):
            problems.append("_sync_desktops still calls default togroup")
        if any(
            "focus_screen(" in line
            and "warp=True" in line
            and not line.lstrip().startswith("def ")
            for line in cfg.splitlines()
        ):
            problems.append("config.py focus_screen still uses warp=True")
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
            if "group.focus(win, warp=False)" not in fn:
                problems.append("switcher focus_window does not focus with warp=False")
            if "group.focus(win, True)" in fn:
                problems.append("switcher focus_window still warps pointer")
    return problems


def display_session_problems(
    config_path=None, script_path=None, xprofile_path=None
):
    """T80: deterministic session xrandr layout, no lxqt-config-monitor reset."""
    cfg = _read_source(Path(config_path) if config_path else REPO / "config.py")
    script = Path(script_path) if script_path else REPO / "scripts/session-xrandr.sh"
    xprofile = Path(xprofile_path) if xprofile_path else REPO / "configs/xprofile"
    problems = []
    if cfg is None:
        problems.append("cannot read config.py")
    elif "lxqt-config-monitor" in cfg:
        problems.append("config.py still spawns lxqt-config-monitor")
    stext = _read_source(script)
    if stext is None:
        problems.append(f"missing session display script: {script}")
    else:
        for token, label in (
            ("eDP-1", "eDP-1 output"),
            ("--off", "eDP-1 off"),
            ("HDMI-2", "HDMI-2 output"),
            ("--primary", "HDMI-2 primary"),
            ("--pos 0x0", "HDMI-2 position"),
        ):
            if token not in stext:
                problems.append(f"session-xrandr.sh missing {label}")
        if not os.access(script, os.X_OK):
            problems.append("session-xrandr.sh is not executable")
    xtext = _read_source(xprofile)
    if xtext is None:
        problems.append("cannot read configs/xprofile")
    elif "session-xrandr.sh" not in xtext:
        problems.append("configs/xprofile does not run session-xrandr.sh before Qtile")
    return problems


def per_screen_taskbar_problems(dock_path=None):
    """T54: dock taskbar filters independently to each bar screen's group."""
    path = Path(dock_path) if dock_path else REPO / "dock.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read dock.py: {path}"]
    problems = []
    active = _class_method_source(source, "DockWidget", "_active_group")
    if active is None:
        problems.append("DockWidget missing _active_group()")
    else:
        if 'screen = _safe_getattr(bar, "screen", None)' not in active:
            problems.append("_active_group does not resolve bar.screen")
        if 'group = _safe_getattr(screen, "group", None)' not in active:
            problems.append("_active_group does not use bar.screen.group")
        for token, label in (
            ('"current_screen"', "current_screen fallback"),
            ('"current_group"', "current_group fallback"),
        ):
            if token not in active:
                problems.append(f"_active_group missing {label}")
    collect = _class_method_source(source, "DockWidget", "_collect_windows")
    if collect is None:
        problems.append("DockWidget missing _collect_windows()")
    else:
        if "active_group = self._active_group()" not in collect:
            problems.append("_collect_windows does not resolve per-bar active group")
        if (
            "source_groups = [active_group] if active_group is not None else groups"
            not in collect
        ):
            problems.append(
                "_collect_windows does not filter groups to active group"
            )
        if "current_window" not in collect:
            problems.append(
                "_collect_windows does not include active group's focused window"
            )
    ensure = _class_method_source(source, "DockWidget", "_ensure_items")
    if ensure is None:
        problems.append("DockWidget missing _ensure_items()")
    else:
        if (
            "_collected_group" not in ensure
            or 'active_group is not getattr(self, "_collected_group", None)'
            not in ensure
        ):
            problems.append("_ensure_items does not invalidate on active group change")
    subscribe = _class_method_source(source, "DockWidget", "_subscribe_hooks")
    if subscribe is None:
        problems.append("DockWidget missing _subscribe_hooks()")
    else:
        for event in ("setgroup", "changegroup", "current_screen_change"):
            if f'"{event}"' not in subscribe:
                problems.append(f"_subscribe_hooks missing {event} subscription")
    return problems


def preview_clamp_problems(dock_path=None):
    """T57: preview position clamps to bar.screen and converts via current_screen."""
    path = Path(dock_path) if dock_path else REPO / "dock.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read dock.py: {path}"]
    body = _class_method_source(source, "DockWidget", "_preview_position")
    if body is None:
        return ["DockWidget missing _preview_position()"]
    problems = []
    if not re.search(
        r'bar_screen\s*=\s*_safe_getattr\(\s*bar\s*,\s*["\']screen["\']\s*,\s*None\s*\)',
        body,
    ):
        problems.append("_preview_position does not read bar.screen")
    if not re.search(
        r"(?m)^\s*screen\s*=\s*bar_screen\s+if\s+bar_screen\s+is\s+not\s+None\s+else\s+current_screen",
        body,
    ):
        problems.append(
            "_preview_position clamps against current_screen instead of bar.screen"
        )
    if not re.search(
        r"(?m)^\s*origin\s*=\s*current_screen\s+if\s+current_screen\s+is\s+not\s+None\s+else\s+screen",
        body,
    ):
        problems.append(
            "_preview_position does not convert coordinates from current_screen origin"
        )
    if not re.search(r"abs_x\s*-\s*origin_x", body) or not re.search(
        r"abs_y\s*-\s*origin_y", body
    ):
        problems.append("_preview_position does not subtract current_screen origin")
    return problems


def preview_key_order_problems(dock_path=None):
    """T57: _preview_key is latched only after _show_preview reports success."""
    path = Path(dock_path) if dock_path else REPO / "dock.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read dock.py: {path}"]
    problems = []
    update = _class_method_source(source, "DockWidget", "_update_preview")
    show = _class_method_source(source, "DockWidget", "_show_preview")
    if update is None:
        problems.append("DockWidget missing _update_preview()")
    else:
        show_call = re.search(
            r"shown\s*=\s*self\._show_preview\(\s*key\s*\)", update
        )
        assign_matches = list(
            re.finditer(
                r"self\._preview_key\s*=\s*key\s+if\s+shown\s+else\s+None",
                update,
            )
        )
        if show_call is None:
            problems.append("_update_preview does not capture _show_preview(key) result")
        if len(assign_matches) != 1:
            problems.append(
                "_update_preview does not set _preview_key = key if shown else None"
            )
        elif show_call is not None and assign_matches[0].start() < show_call.start():
            problems.append("_update_preview sets _preview_key before _show_preview result")
        if re.search(r"(?m)^\s*self\._preview_key\s*=\s*key\s*$", update):
            problems.append("_update_preview latches _preview_key before show")
    if show is None:
        problems.append("DockWidget missing _show_preview()")
    else:
        if not re.search(r"return True\s*$", show):
            problems.append("_show_preview does not return True on success")
        if "return False" not in show:
            problems.append("_show_preview does not return False on failure")
    return problems


def tasklist_fallback_problems(config_path=None):
    """T57: TaskList fallback is per-bar dock presence, not global state."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    problems = []
    if "_DOCK_ACTIVE" in source:
        problems.append("config.py still uses global _DOCK_ACTIVE fallback state")
    helper = _source_function(source, "_bar_has_dock")
    if helper is None:
        problems.append("config.py missing _bar_has_dock()")
    else:
        if "isinstance(child, DockWidget)" not in helper:
            problems.append("_bar_has_dock missing DockWidget type check")
        if 'getattr(child, "name", None) == "dock"' not in helper:
            problems.append("_bar_has_dock missing dock widget name check")
    calc = _class_method_source(source, "TaskList", "calc_box_widths")
    if calc is None:
        problems.append("config.py TaskList missing calc_box_widths()")
    elif not re.search(
        r"if\s+_bar_has_dock\(\s*getattr\(\s*self\s*,\s*[\"']bar[\"']\s*,\s*None\s*\)\s*\)\s*:",
        calc,
    ):
        problems.append(
            "TaskList.calc_box_widths does not use per-bar _bar_has_dock(bar)"
        )
    return problems


def taskbar_stacking_problems(config_path=None):
    """T78b: taskbar/dock windows restack above normal/floating windows."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    problems = []
    plan = _source_function(source, "_taskbar_stack_plan")
    if plan is None:
        problems.append("config.py missing _taskbar_stack_plan()")
    else:
        if "protected_layer = tuple(layer) < tuple(bar_layer)" not in plan:
            problems.append("_taskbar_stack_plan does not classify higher EWMH layers")
        if '"above"' not in plan or '"below"' not in plan:
            problems.append("_taskbar_stack_plan missing above/below actions")
    windows = _source_function(source, "_taskbar_windows")
    if windows is None:
        problems.append("config.py missing _taskbar_windows()")
    else:
        if "isinstance(gap, bar.Bar)" not in windows:
            problems.append("_taskbar_windows does not collect bar windows")
        if (
            'getattr(gap, "_hidden", False)' not in windows
            or 'getattr(internal, "hidden", False)' not in windows
        ):
            problems.append("_taskbar_windows includes auto-hidden/unmapped bars")
    restack = _source_function(source, "_restack_taskbars")
    if restack is None:
        problems.append("config.py missing _restack_taskbars()")
    else:
        for token in (
            "query_tree",
            "get_layering_information",
            "StackMode.Above",
            "StackMode.Below",
            "sibling=sibling",
        ):
            if token not in restack:
                problems.append(f"_restack_taskbars missing {token}")
    installer = _source_function(source, "_install_taskbar_restack_hooks")
    if installer is None:
        problems.append("config.py missing _install_taskbar_restack_hooks()")
    else:
        for token in (
            "_taskbar_restack_wrapped",
            "change_layer",
            "bring_to_front",
            "_taskbar_restack_hook",
        ):
            if token not in installer:
                problems.append(f"_install_taskbar_restack_hooks missing {token}")
    set_layer = _class_method_source(source, "FloatingPillBar", "set_layer")
    if set_layer is None:
        problems.append("FloatingPillBar missing set_layer()")
    elif "_restack_taskbars" not in set_layer:
        problems.append("FloatingPillBar.set_layer does not restack taskbars")
    if not re.search(r"(?m)^_install_taskbar_restack_hooks\(\)", source):
        problems.append("config.py does not install taskbar restack hooks")
    return problems


def taskbar_stack_behavior_problems(config_path=None):
    """T78b: offline fake stack checks for fullscreen/desktop/multi-bar rules."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    plan_src = _source_function(source, "_taskbar_stack_plan")
    if plan_src is None:
        return ["config.py missing _taskbar_stack_plan()"]
    layer = _literal_assignment(source, "_TASKBAR_LAYER")
    if not isinstance(layer, (tuple, list)) or len(layer) != 6:
        return ["config.py missing six-level _TASKBAR_LAYER tuple"]
    ns = {"_TASKBAR_LAYER": tuple(bool(v) for v in layer)}
    try:
        exec(compile(plan_src, "<config._taskbar_stack_plan>", "exec"), ns)
        plan = ns["_taskbar_stack_plan"]
    except Exception as exc:
        return [f"cannot load _taskbar_stack_plan: {exc}"]
    desktop = (True, True, True, True, True, True)
    normal = (False, False, True, False, False, False)
    above = tuple(ns["_TASKBAR_LAYER"])
    fullscreen = (False, False, False, False, True, False)
    scratchpad = (False, False, False, False, False, True)
    problems = []
    cases = (
        (
            "bar below normal raises above normal",
            [10, 20],
            {10},
            {20: normal},
            [(10, "above", 20)],
        ),
        (
            "bar below floating raises above floating on both screens",
            [1, 101, 2, 102, 3],
            {101, 102},
            {1: desktop, 2: normal, 3: normal},
            [(101, "above", 3), (102, "above", 3)],
        ),
        (
            "bar stays below focused fullscreen",
            [1, 2, 101, 3],
            {101},
            {1: normal, 2: normal, 3: fullscreen},
            [],
        ),
        (
            "bar race above fullscreen returns below it",
            [1, 101, 2, 3],
            {101},
            {1: normal, 2: normal, 3: fullscreen},
            [(101, "above", 2)],
        ),
        (
            "fullscreen-only stack lowers bar raced above fullscreen",
            [3, 101],
            {101},
            {3: fullscreen},
            [(101, "below", 3)],
        ),
        (
            "bar stays above desktop and below scratchpad",
            [1, 101, 2, 102, 9],
            {101, 102},
            {1: desktop, 2: above, 9: scratchpad},
            [(101, "above", 2)],
        ),
    )
    for name, stack, bars, managed, expected in cases:
        try:
            got = plan(stack, bars, managed)
        except Exception as exc:
            problems.append(f"{name}: raised {exc}")
            continue
        if got != expected:
            problems.append(f"{name}: got {got}, expected {expected}")
    return problems


def glazewm_rules_pause_problems(config_path=None):
    """T60: GlazeWM ignore float rules, pause toggle and Win+R launcher."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    problems = []
    titles = _literal_assignment(source, "_GLAZEWM_IGNORE_TITLES")
    required_titles = {
        "Minecraft",
        "Roblox",
        "Task Manager",
        "Calculator",
        "LocalSend",
        "WhatsApp",
    }
    if not isinstance(titles, (tuple, list, set)):
        problems.append("config.py missing _GLAZEWM_IGNORE_TITLES tuple")
    else:
        missing = sorted(required_titles - set(titles))
        if missing:
            problems.append(f"_GLAZEWM_IGNORE_TITLES missing {missing}")
    processes = _literal_assignment(source, "_GLAZEWM_IGNORE_PROCESSES")
    required_processes = {"zebar", "cs2", "Spotify", "VirtualBox", "WhatsApp"}
    if not isinstance(processes, (tuple, list, set)):
        problems.append("config.py missing _GLAZEWM_IGNORE_PROCESSES tuple")
    else:
        missing = sorted(required_processes - set(processes))
        if missing:
            problems.append(f"_GLAZEWM_IGNORE_PROCESSES missing {missing}")
    for fn_name in (
        "_process_key",
        "_window_process_names",
        "_glazewm_process_predicate",
        "_wm_class_matches",
        "_title_matches",
        "_glazewm_powertoys_accent",
        "_glazewm_powertoys_peek",
        "_glazewm_lively",
        "_glazewm_ignore_float_rules",
        "_wm_toggle_pause",
    ):
        if _source_function(source, fn_name) is None:
            problems.append(f"config.py missing {fn_name}()")
    rules = _source_function(source, "_glazewm_ignore_float_rules")
    if rules is not None:
        for needle, label in (
            ("_GLAZEWM_IGNORE_TITLES", "ignore titles"),
            ("_GLAZEWM_PROCESS_MATCH", "process predicate"),
            ("_GLAZEWM_PIP_TITLE", "PiP title rule"),
            ("_GLAZEWM_PIP_CLASS", "PiP class rule"),
            ("_glazewm_powertoys_accent", "PowerToys accent rule"),
            ("_glazewm_powertoys_peek", "PowerToys peek rule"),
            ("_glazewm_lively", "Lively rule"),
        ):
            if needle not in rules:
                problems.append(f"_glazewm_ignore_float_rules missing {label}")
    if "*_glazewm_ignore_float_rules()" not in source:
        problems.append("floating_layout float_rules do not include GlazeWM ignore rules")
    if not re.search(r"(?m)^_WM_PAUSED\s*=\s*False\s*$", source):
        problems.append("config.py missing _WM_PAUSED state")
    if not re.search(
        r'_WM_PAUSE_KEY\s*=\s*Key\(\s*\[\s*mod\s*,\s*["\']shift["\']\s*\]\s*,\s*'
        r'["\']p["\']\s*,\s*lazy\.function\(\s*_wm_toggle_pause\s*\)',
        source,
    ):
        problems.append("config.py missing Alt+Shift+p pause key definition")
    if not re.search(r"(?m)^\s*_WM_PAUSE_KEY,\s*$", source):
        problems.append("config.py keys list does not include _WM_PAUSE_KEY")
    pause = _source_function(source, "_wm_toggle_pause")
    if pause is not None:
        for needle, label in (
            ("ungrab_keys()", "ungrab_keys"),
            ("grab_key(_WM_PAUSE_KEY)", "pause-key grab"),
            ("grab_key(key)", "full keymap restore"),
            ("return _WM_PAUSED", "paused state return"),
        ):
            if needle not in pause:
                problems.append(f"_wm_toggle_pause missing {label}")
    if not re.search(
        r'Key\(\s*\[\s*["\']mod4["\']\s*\]\s*,\s*["\']r["\']\s*,\s*'
        r'lazy\.spawn\(\s*["\']rofi -show combi["\']\s*\)\s*\)',
        source,
    ):
        problems.append('config.py missing Win+R -> lazy.spawn("rofi -show combi") unified launcher binding')
    return problems


def dock_close_all_problems(dock_path=None):
    """T61: dock Ctrl+left/middle close-all taskbar semantics."""
    path = Path(dock_path) if dock_path else REPO / "dock.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read dock.py: {path}"]
    problems = []
    if "_X11_CONTROL_MASK = 0x0004" not in source:
        problems.append("dock.py _X11_CONTROL_MASK missing/wrong (expected 0x0004)")
    ctrl = _class_method_source(source, "DockWidget", "_ctrl_pressed")
    if ctrl is None:
        problems.append("DockWidget missing _ctrl_pressed()")
    else:
        for needle, label in (
            ('"QueryPointer"', "QueryPointer query"),
            ("_X11_CONTROL_MASK", "Control mask check"),
            ("return False", "graceful False fallback"),
        ):
            if needle not in ctrl:
                problems.append(f"_ctrl_pressed missing {label}")
    close_all = _class_method_source(source, "DockWidget", "_close_all_taskbar_windows")
    if close_all is None:
        problems.append("DockWidget missing _close_all_taskbar_windows()")
    else:
        if "_collect_windows()" not in close_all:
            problems.append(
                "_close_all_taskbar_windows does not use per-bar _collect_windows()"
            )
        if "_close_window(" not in close_all:
            problems.append(
                "_close_all_taskbar_windows does not close collected windows"
            )
    cancel = _class_method_source(source, "DockWidget", "_cancel_item_windows")
    if cancel is None:
        problems.append("DockWidget missing _cancel_item_windows()")
    else:
        if not re.search(
            r'item\.kind\s+in\s*\(\s*["\']window["\']\s*,\s*["\']app["\']\s*\)',
            cancel,
        ):
            problems.append(
                "_cancel_item_windows does not route window/app clicks to closeAll"
            )
        if "_close_all_taskbar_windows()" not in cancel:
            problems.append(
                "_cancel_item_windows does not call _close_all_taskbar_windows()"
            )
        if not re.search(r'item\.kind\s*==\s*["\']volume["\']', cancel):
            problems.append("_cancel_item_windows lost volume mute handling")
    press = _class_method_source(source, "DockWidget", "button_press")
    if press is None:
        problems.append("DockWidget missing button_press()")
    else:
        ctrl_match = re.search(
            r'if\s+item\.kind\s*!=\s*["\']volume["\']\s+and\s+self\._ctrl_pressed\(\s*\)\s*:'
            r"\s*\n\s*self\._cancel_item_windows\(\s*item\s*\)",
            press,
        )
        hover_match = re.search(
            r'if\s+item\.kind\s*!=\s*["\']volume["\']\s+and\s+self\._hovered_key\s*==\s*item\.key\s*:',
            press,
        )
        if ctrl_match is None:
            problems.append(
                "button_press missing Ctrl+left click closeAll branch (non-volume)"
            )
        elif hover_match is not None and ctrl_match.start() > hover_match.start():
            problems.append(
                "button_press Ctrl+left click branch must precede hover control actions"
            )
        if not re.search(
            r'if\s+button\s*==\s*2\s*:\s*\n\s*self\._cancel_item_windows\(\s*item\s*\)',
            press,
        ):
            problems.append(
                "button_press middle click does not call _cancel_item_windows (closeAll)"
            )
    return problems


def run_cmd(args, timeout=30, cwd=None, text=True):
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if text else subprocess.PIPE,
        text=text,
        timeout=timeout,
    )


class Report:
    def __init__(self, evidence_dir):
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.checks = []
        self.sequence = 0

    def evidence_path(self, name):
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
        self.sequence += 1
        path = self.evidence_dir / f"{self.sequence:02d}-{safe}"
        return path

    def write_evidence(self, name, content):
        path = self.evidence_path(name)
        if isinstance(content, (dict, list)):
            content = json.dumps(content, indent=2, sort_keys=True, default=str) + "\n"
        elif isinstance(content, bytes):
            content = content.decode("utf-8", "replace")
        path.write_text(str(content))
        return str(path)

    def add(self, name, status, detail, evidence=None, data=None):
        entry = {
            "name": name,
            "status": status,
            "detail": detail,
        }
        if evidence:
            entry["evidence"] = list(evidence)
        if data is not None:
            entry["data"] = data
        self.checks.append(entry)
        print(f"{status}: {name}: {detail}")
        return entry

    def counts(self):
        c = {"pass": 0, "fail": 0, "skip": 0}
        for item in self.checks:
            key = item["status"].lower()
            if key in c:
                c[key] += 1
        return c


def check_syntax(report):
    proc = run_cmd([str(SCRIPT_DIR / "verify-config.sh")], timeout=60, cwd=REPO)
    ev = report.write_evidence("verify-config.txt", proc.stdout or "")
    if proc.returncode == 0:
        report.add("syntax", "PASS", "verify-config.sh passed", [ev])
    else:
        report.add(
            "syntax",
            "FAIL",
            f"verify-config.sh exit {proc.returncode}",
            [ev],
        )


def run_probe(report):
    try:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "qtile-probe.py")],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
    except Exception as exc:
        ev = report.write_evidence("probe-error.txt", f"{type(exc).__name__}: {exc}\n")
        return None, ev
    if proc.returncode != 0:
        ev = report.write_evidence(
            "probe-error.txt",
            f"exit={proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}\n",
        )
        return None, ev
    try:
        data = json.loads(proc.stdout)
    except Exception as exc:
        ev = report.write_evidence(
            "probe-error.txt",
            f"invalid JSON: {exc}\nstdout:\n{proc.stdout}\n",
        )
        return None, ev
    ev = report.write_evidence("qtile-probe.json", data)
    return data, ev


def check_ipc(report, attempts, delay):
    evidence = []
    ok = False
    last_output = ""
    for idx in range(max(1, attempts)):
        try:
            proc = run_cmd(
                ["qtile", "cmd-obj", "-o", "root", "-f", "status"], timeout=5
            )
            raw = proc.stdout or ""
            val = raw.strip()
            try:
                parsed = json.loads(val)
            except Exception:
                parsed = val.strip('"').strip("'")
            last_output = f"attempt {idx + 1} rc={proc.returncode} output={raw!r}\n"
            if proc.returncode == 0 and str(parsed).strip() == "OK":
                ok = True
                evidence.append(report.write_evidence(f"ipc-status-{idx + 1}.txt", last_output))
                break
        except Exception as exc:
            last_output = f"attempt {idx + 1} error={type(exc).__name__}: {exc}\n"
        evidence.append(report.write_evidence(f"ipc-status-{idx + 1}.txt", last_output))
        if idx + 1 < max(1, attempts):
            time.sleep(delay)
    if ok:
        report.add("ipc", "PASS", "qtile cmd-obj root status == OK", evidence)
    else:
        report.add(
            "ipc",
            "FAIL",
            f"qtile IPC status not OK after {max(1, attempts)} attempt(s)",
            evidence,
        )
    return ok


def check_processes(report):
    evidence = []
    lines = []
    bad = []
    counts = {}
    for name in PROCESS_NAMES:
        proc = run_cmd(["pgrep", "-x", name], timeout=5)
        pids = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
        counts[name] = pids
        lines.append(f"{name}: {len(pids)} pid(s) {', '.join(pids)}")
        if len(pids) != 1:
            bad.append(f"{name}={len(pids)}")
    evidence.append(report.write_evidence("processes.txt", "\n".join(lines) + "\n"))
    detail = ", ".join(f"{k}={len(v)}" for k, v in counts.items())
    if bad:
        report.add("processes", "FAIL", f"expected exactly 1 each; bad: {', '.join(bad)}", evidence, {"pids": counts})
    else:
        report.add("processes", "PASS", f"exactly one each: {detail}", evidence, {"pids": counts})


def check_screens(report, probe, probe_ev, config_path=None):
    qt = probe["qtile"]
    screens = qt.get("screens") or []
    randr = probe.get("randr") or {}
    monitors = randr.get("monitors") or []
    bars = qt.get("bars") or []
    auto_hide_enabled, auto_hide_problems = config_bar_auto_hide(config_path)
    auto_hidden = []
    ev = report.write_evidence(
        "screens.json",
        {
            "screens": screens,
            "randr_monitors": monitors,
            "bars": bars,
            "screen_count": len(screens),
            "monitor_count": len(monitors),
            "bar_auto_hide": {
                "enabled": auto_hide_enabled,
                "hover_reveal_problems": auto_hide_problems,
                "unmapped_accepted_screens": auto_hidden,
            },
        },
    )
    evidence = [ev, probe_ev] if probe_ev else [ev]
    problems = []
    if len(screens) == 0:
        problems.append("no Qtile screens")
    if len(screens) != len(monitors):
        problems.append(f"screen count {len(screens)} != randr monitor count {len(monitors)}")
    screen_indices = {s.get("index") for s in screens}
    by_screen = {}
    for bar in bars:
        by_screen.setdefault(bar.get("screen"), []).append(bar)
    for s in screens:
        idx = s.get("index")
        s_bars = by_screen.get(idx, [])
        bottoms = [b for b in s_bars if b.get("edge") == "bottom"]
        if len(bottoms) != 1:
            problems.append(f"screen {idx}: expected 1 bottom bar, found {len(bottoms)}")
        else:
            b = bottoms[0]
            if int(b.get("height", -1)) != 38:
                problems.append(f"screen {idx}: bottom bar height {b.get('height')} != 38")
            if int(b.get("width", -1)) != int(s.get("width", -2)):
                problems.append(
                    f"screen {idx}: bottom bar width {b.get('width')} != screen width {s.get('width')}"
                )
            if not b.get("internal_window"):
                problems.append(f"screen {idx}: bottom bar has no matched internal window")
            if b.get("mapped") is not True or b.get("map_state") != 2:
                mapped_detail = (
                    f"screen {idx}: bottom bar not mapped/Viewable "
                    f"(mapped={b.get('mapped')}, map_state={b.get('map_state')})"
                )
                if auto_hide_enabled and not auto_hide_problems:
                    auto_hidden.append(idx)
                else:
                    if auto_hide_enabled:
                        mapped_detail += (
                            "; T15 auto-hide hover reveal verification failed: "
                            + "; ".join(auto_hide_problems)
                        )
                    elif auto_hide_problems:
                        mapped_detail += (
                            "; T15 auto-hide disabled/failed: "
                            + "; ".join(auto_hide_problems)
                        )
                    problems.append(mapped_detail)
        extra_edges = [b.get("edge") for b in s_bars if b.get("edge") != "bottom"]
        if extra_edges:
            problems.append(f"screen {idx}: unexpected non-bottom bars: {extra_edges}")
    for idx in by_screen:
        if idx not in screen_indices:
            problems.append(f"bar refers to unknown screen {idx}")
    if auto_hidden:
        # Keep evidence accurate after acceptance.
        report.write_evidence(
            "screens-auto-hide.json",
            {
                "enabled": auto_hide_enabled,
                "hover_reveal_problems": auto_hide_problems,
                "unmapped_accepted_screens": auto_hidden,
            },
        )
    if problems:
        report.add("screens", "FAIL", "; ".join(problems), evidence)
    else:
        detail = (
            f"{len(screens)} screens match {len(monitors)} RandR monitors; "
            "38px bottom bar per screen"
        )
        if auto_hidden:
            detail += (
                f"; auto-hidden bar(s) on screen(s) {auto_hidden} accepted "
                "(T15 auto_hide + hover reveal verified)"
            )
        report.add("screens", "PASS", detail, evidence)

def check_groups(report, probe, probe_ev):
    groups = (probe.get("qtile") or {}).get("groups") or {}
    names = set(groups.keys()) if isinstance(groups, dict) else set()
    ev = report.write_evidence("groups.json", {"keys": sorted(names), "groups": groups})
    evidence = [ev, probe_ev] if probe_ev else [ev]
    missing = sorted(EXPECTED_GROUPS - names)
    extra = sorted(names - EXPECTED_GROUPS)
    if missing or extra:
        report.add(
            "groups",
            "FAIL",
            f"missing={missing} extra={extra}",
            evidence,
        )
    else:
        report.add(
            "groups",
            "PASS",
            "paired groups 1..9/1b..9b + parsec/parsecb present",
            evidence,
        )


def check_battery(report, probe, probe_ev):
    evidence = []
    expected = config_battery_widget_names()
    qt = probe.get("qtile") or {}
    widgets = qt.get("widgets") or []
    uproc = run_cmd(["upower", "-d"], timeout=10)
    upower_text = uproc.stdout or ""
    ev_up = report.write_evidence("upower.txt", upower_text)
    evidence.append(ev_up)
    problems = battery_problems(
        probe, upower_text, uproc.returncode, expected_widgets=expected
    )
    ev_w = report.write_evidence(
        "battery-widgets.json",
        {
            "widgets": [str(w) for w in widgets],
            "battery_widgets": qt.get("battery_widgets"),
            "upower_rc": uproc.returncode,
            "expected_widgets": expected,
        },
    )
    evidence.append(ev_w)
    if probe_ev:
        evidence.append(probe_ev)
    if problems:
        report.add("battery", "FAIL", "; ".join(problems), evidence)
    else:
        report.add(
            "battery",
            "PASS",
            f"one {'/'.join(expected)} per screen; single BAT0 with percentage/state",
            evidence,
        )

def check_font(report):
    proc = run_cmd(["fc-match", "JetBrainsMono Nerd Font"], timeout=10)
    out = proc.stdout or ""
    ev = report.write_evidence("font.txt", f"rc={proc.returncode}\n{out}")
    normalized = re.sub(r"\s+", "", out).lower()
    if proc.returncode == 0 and "jetbrainsmono" in normalized:
        report.add("font", "PASS", "fc-match resolves JetBrainsMono Nerd Font", [ev])
    else:
        report.add(
            "font",
            "FAIL",
            f"fc-match did not resolve JetBrainsMono (rc={proc.returncode}): {out.strip()}",
            [ev],
        )


def check_desktop(report, probe, probe_ev):
    windows = (probe.get("qtile") or {}).get("windows") or []
    desktops = [w for w in windows if w.get("wm_type") == "desktop"]
    ev = report.write_evidence("desktop-windows.json", {"desktops": desktops, "windows": windows})
    evidence = [ev, probe_ev] if probe_ev else [ev]
    if not desktops:
        report.add("desktop", "FAIL", "no desktop-type window found", evidence)
        return
    problems = desktop_geometry_problems(probe)
    for w in desktops:
        states = [str(s).upper() for s in (w.get("net_wm_state") or [])]
        if not any("_NET_WM_STATE_BELOW" in s or "BELOW" in s for s in states):
            problems.append(f"window {w.get('id')}: missing _NET_WM_STATE_BELOW")
        if w.get("can_steal_focus") is not False:
            problems.append(f"window {w.get('id')}: can_steal_focus={w.get('can_steal_focus')} != False")
    for w in desktops:
        wid = w.get("id")
        if wid is None:
            continue
        proc = run_cmd(
            [
                "xprop",
                "-id",
                str(wid),
                "_NET_WM_WINDOW_TYPE",
                "_NET_WM_STATE",
                "WM_CLASS",
            ],
            timeout=5,
        )
        ev_x = report.write_evidence(
            f"xprop-desktop-{wid}.txt", f"rc={proc.returncode}\n{proc.stdout or ''}"
        )
        evidence.append(ev_x)
    if problems:
        report.add("desktop", "FAIL", "; ".join(problems), evidence)
    else:
        report.add(
            "desktop",
            "PASS",
            f"{len(desktops)} desktop window(s): wm_type=desktop, below, cannot steal focus, cover monitor union",
            evidence,
        )


# ---------------------------------------------------------------------------
# Behavior checks (opt-in; use libqtile CommandClient + xcffib XTEST)
# ---------------------------------------------------------------------------

def eval_python(client, expr):
    raw = client.call("eval", expr)
    if isinstance(raw, str):
        try:
            return ast.literal_eval(raw)
        except Exception:
            return raw
    return raw


def current_group(client):
    val = eval_python(client, "self.current_group.name if self.current_group else None")
    return None if val is None else str(val)


def cursor_group(client):
    val = eval_python(
        client,
        "(lambda p: next((s.group.name for s in self.screens "
        "if s.group is not None and p is not None "
        "and s.x <= p[0] < s.x + s.width and s.y <= p[1] < s.y + s.height), "
        "self.current_group.name if self.current_group else None))"
        "(self.core.get_mouse_position())",
    )
    if val is None:
        return current_group(client)
    return str(val)


def current_window(client):
    return eval_python(client, "self.current_window.window.wid if self.current_window else None")


def desktop_ids(client):
    val = eval_python(
        client,
        "[w.window.wid for w in self.windows_map.values() "
        "if type(w).__name__ == 'Window' and w.window.get_wm_type() == 'desktop']",
    )
    if not isinstance(val, (list, tuple)):
        return set()
    out = set()
    for item in val:
        try:
            out.add(int(item))
        except Exception:
            pass
    return out


def windows_map(client):
    return {int(w["id"]): w for w in client.call("windows")}


def internal_ids(client):
    return {int(iw["id"]) for iw in client.call("internal_windows")}


def wait_until(fn, timeout=2.0, interval=0.05):
    deadline = time.monotonic() + timeout
    last = fn()
    while not last and time.monotonic() < deadline:
        time.sleep(interval)
        last = fn()
    return last


def group_key(name):
    if name in ("parsec", "parsecb"):
        return "0"
    if name.endswith("b") and name[:-1] in WORKSPACE_BASES:
        return name[:-1]
    return str(name)


def focus_window_by_id(client, wid):
    try:
        client.navigate("window", str(wid)).call("focus")
        return True
    except Exception:
        return False


def restore_group(client, group):
    if not group:
        return
    if current_group(client) == group:
        return
    try:
        client.call("simulate_keypress", ["mod1"], group_key(group))
    except Exception:
        pass
    if wait_until(lambda: current_group(client) == group, timeout=1.0):
        return
    code = (
        "scr = next((s for s in self.screens if s.group and s.group.name == %r), None)\n"
        "if scr is not None:\n"
        "    self.focus_screen(self.screens.index(scr), warp=False)\n" % (group,)
    )
    try:
        eval_python(client, code)
    except Exception:
        pass


def restore_minimized(client, baseline):
    """Best-effort restore of minimized flags to baseline (wid -> bool)."""
    try:
        cur = windows_map(client)
    except Exception:
        return
    for wid, was_min in baseline.items():
        w = cur.get(wid)
        if w is not None and bool(w.get("minimized")) != bool(was_min):
            try:
                client.navigate("window", str(wid)).call("toggle_minimize")
            except Exception:
                pass


def restore_window_state(client, orig_group, orig_wid, min_baseline):
    restore_minimized(client, min_baseline)
    restore_group(client, orig_group)
    if orig_wid is not None:
        focus_window_by_id(client, orig_wid)


def make_behavior_report(report, name, status, detail, data, evidence):
    ev = report.write_evidence(f"{name}.json", data)
    report.add(name, status, detail, list(evidence) + [ev], data)


def behavior_alt_tab(report, client, evidence_dir):
    evidence = []
    orig_group = current_group(client)
    orig_wid = current_window(client)
    baselines = {wid: bool(w.get("minimized")) for wid, w in windows_map(client).items()}
    desktops = desktop_ids(client)
    real = [wid for wid in windows_map(client) if wid not in desktops]
    data = {"before": {"group": orig_group, "window": orig_wid, "real_windows": real}}
    if orig_wid is None or orig_wid in desktops or len(real) < 2:
        make_behavior_report(
            report,
            "behavior.alt_tab_popup",
            "SKIP",
            f"needs >=2 real windows and a real focused window (found {len(real)})",
            data,
            evidence,
        )
        return
    try:
        base_internal = internal_ids(client)
        press_time = time.monotonic()
        client.call("simulate_keypress", ["mod1"], "Tab")
        deadline = press_time + 0.5
        popup_ids = set()
        while time.monotonic() < deadline:
            new_ids = internal_ids(client) - base_internal
            if new_ids:
                popup_ids = new_ids
                break
            time.sleep(0.02)
        if not popup_ids:
            data["after"] = {"internal_windows": sorted(internal_ids(client))}
            make_behavior_report(
                report,
                "behavior.alt_tab_popup",
                "FAIL",
                "Alt+Tab did not create a popup internal window within 0.5s",
                data,
                evidence,
            )
            restore_window_state(client, orig_group, orig_wid, baselines)
            return
        popup_detail = [
            iw for iw in client.call("internal_windows") if int(iw["id"]) in popup_ids
        ]
        data["popup"] = popup_detail
        grid_problems = switcher_config_problems()
        popup_geom = {}
        if popup_detail:
            try:
                popup_geom = {
                    "width": int(popup_detail[0].get("width")),
                    "height": int(popup_detail[0].get("height")),
                }
            except (TypeError, ValueError):
                popup_geom = {}
        if popup_geom:
            grid_problems.extend(
                switcher_geometry_problems(
                    width=popup_geom.get("width"),
                    height=popup_geom.get("height"),
                )
            )
        data["grid_assertion"] = {
            "popup_geometry": popup_geom,
            "problems": list(grid_problems),
        }
        shot = str(Path(evidence_dir) / "alt-tab-popup.png")
        proc = subprocess.Popen(
            ["xfce4-screenshooter", "-f", "-s", shot],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        evidence.append(shot)
        gone_at = None
        while time.monotonic() < press_time + 2.0:
            if not (internal_ids(client) & popup_ids):
                gone_at = time.monotonic()
                break
            time.sleep(0.02)
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        if gone_at is None:
            data["after"] = {"internal_windows": sorted(internal_ids(client))}
            make_behavior_report(
                report,
                "behavior.alt_tab_popup",
                "FAIL",
                "popup remained open >2s (commit timer did not fire)",
                data,
                evidence,
            )
            restore_window_state(client, orig_group, orig_wid, baselines)
            return
        delay = gone_at - press_time
        time.sleep(0.1)
        after_focus = current_window(client)
        after_group = current_group(client)
        data["commit"] = {
            "delay_s": round(delay, 3),
            "after_group": after_group,
            "after_window": after_focus,
            "screenshot": shot,
        }
        problems = list(grid_problems)
        if delay < 0.4:
            problems.append(f"commit too early ({delay:.2f}s < 0.4s; expected ~0.6s)")
        if delay > 1.5:
            problems.append(f"commit too late ({delay:.2f}s > 1.5s)")
        if after_focus == orig_wid:
            problems.append("focus did not move to another window on commit")
        if not Path(shot).is_file() or Path(shot).stat().st_size == 0:
            problems.append("popup screenshot missing/empty")
        restore_window_state(client, orig_group, orig_wid, baselines)
        data["restored"] = {
            "group": current_group(client),
            "window": current_window(client),
        }
        if problems:
            make_behavior_report(
                report,
                "behavior.alt_tab_popup",
                "FAIL",
                "; ".join(problems),
                data,
                evidence,
            )
        else:
            make_behavior_report(
                report,
                "behavior.alt_tab_popup",
                "PASS",
                f"popup internal_window={sorted(popup_ids)} + screenshot; grid/menu assertion ok; commit after {delay:.2f}s",
                data,
                evidence,
            )
    except Exception as exc:
        data["error"] = traceback.format_exc()
        restore_window_state(client, orig_group, orig_wid, baselines)
        make_behavior_report(
            report,
            "behavior.alt_tab_popup",
            "FAIL",
            f"{type(exc).__name__}: {exc}",
            data,
            evidence,
        )


def behavior_win_d(report, client):
    evidence = []
    orig_group = cursor_group(client)
    orig_wid = current_window(client)
    before_wins = windows_map(client)
    baselines = {wid: bool(w.get("minimized")) for wid, w in before_wins.items()}
    desktops = desktop_ids(client)
    group_wins = [
        wid
        for wid, w in before_wins.items()
        if w.get("group") == orig_group
    ]
    other_wins = [
        wid
        for wid, w in before_wins.items()
        if w.get("group") != orig_group and wid not in desktops
    ]
    eligible = [
        wid
        for wid in group_wins
        if wid not in desktops and not baselines.get(wid)
    ]
    data = {
        "before": {
            "cursor_group": orig_group,
            "group": orig_group,
            "window": orig_wid,
            "eligible": eligible,
            "other_group_windows": other_wins,
        },
    }
    if not eligible:
        make_behavior_report(
            report,
            "behavior.win_d",
            "SKIP",
            "no unminimized non-desktop windows on current group",
            data,
            evidence,
        )
        return
    try:
        client.call("simulate_keypress", ["mod4"], "d")
        hid = wait_until(
            lambda: all(windows_map(client).get(w, {}).get("minimized") for w in eligible),
            timeout=1.5,
        )
        after1 = {wid: bool(w.get("minimized")) for wid, w in windows_map(client).items()}
        data["after_first_press"] = after1
        problems = []
        if not hid:
            problems.append("Win+D did not minimize all eligible cursor-screen windows")
        for d in desktops:
            if d in after1 and after1[d] != baselines.get(d):
                problems.append(f"desktop window {d} minimized state changed")
        for wid in other_wins:
            if after1.get(wid) != baselines.get(wid):
                problems.append(f"Win+D affected other-screen window {wid}")
        client.call("simulate_keypress", ["mod4"], "d")
        restored = wait_until(
            lambda: all(
                bool(windows_map(client).get(w, {}).get("minimized"))
                == bool(baselines.get(w))
                for w in baselines
            ),
            timeout=1.5,
        )
        after2 = {wid: bool(w.get("minimized")) for wid, w in windows_map(client).items()}
        data["after_second_press"] = after2
        if not restored:
            problems.append("Win+D did not restore windows to baseline minimized state")
        restore_window_state(client, orig_group, orig_wid, baselines)
        if problems:
            make_behavior_report(
                report, "behavior.win_d", "FAIL", "; ".join(problems), data, evidence
            )
        else:
            make_behavior_report(
                report,
                "behavior.win_d",
                "PASS",
                f"minimized {len(eligible)} window(s) and restored desktop unchanged",
                data,
                evidence,
            )
    except Exception as exc:
        data["error"] = traceback.format_exc()
        try:
            client.call("simulate_keypress", ["mod4"], "d")
        except Exception:
            pass
        restore_window_state(client, orig_group, orig_wid, baselines)
        make_behavior_report(
            report,
            "behavior.win_d",
            "FAIL",
            f"{type(exc).__name__}: {exc}",
            data,
            evidence,
        )


def behavior_alt_m(report, client):
    evidence = []
    orig_group = current_group(client)
    orig_wid = current_window(client)
    baselines = {wid: bool(w.get("minimized")) for wid, w in windows_map(client).items()}
    desktops = desktop_ids(client)
    data = {"before": {"group": orig_group, "window": orig_wid}}
    if orig_wid is None or orig_wid in desktops:
        make_behavior_report(
            report,
            "behavior.alt_m_minimize",
            "SKIP",
            "no real current window to minimize",
            data,
            evidence,
        )
        return
    try:
        baseline = bool(windows_map(client).get(orig_wid, {}).get("minimized"))
        client.call("simulate_keypress", ["mod1"], "m")
        flipped = wait_until(
            lambda: bool(windows_map(client).get(orig_wid, {}).get("minimized"))
            != baseline,
            timeout=1.5,
        )
        after1 = bool(windows_map(client).get(orig_wid, {}).get("minimized"))
        data["after_press"] = {
            "target_minimized": after1,
            "current_window": current_window(client),
            "current_group": current_group(client),
        }
        problems = []
        if not flipped:
            problems.append("Alt+m did not toggle current window minimized state")
        elif current_window(client) == orig_wid:
            # Same window still current: exercise the reverse toggle via Alt+m.
            client.call("simulate_keypress", ["mod1"], "m")
            back = wait_until(
                lambda: bool(windows_map(client).get(orig_wid, {}).get("minimized"))
                == baseline,
                timeout=1.5,
            )
            data["after_second_press"] = {
                "target_minimized": bool(
                    windows_map(client).get(orig_wid, {}).get("minimized")
                )
            }
            if not back:
                problems.append("second Alt+m did not restore minimized state")
        restore_window_state(client, orig_group, orig_wid, baselines)
        data["restored"] = {
            "target_minimized": bool(
                windows_map(client).get(orig_wid, {}).get("minimized")
            ),
            "current_window": current_window(client),
        }
        if problems:
            make_behavior_report(
                report,
                "behavior.alt_m_minimize",
                "FAIL",
                "; ".join(problems),
                data,
                evidence,
            )
        else:
            make_behavior_report(
                report,
                "behavior.alt_m_minimize",
                "PASS",
                f"Alt+m toggled window {orig_wid} minimized {baseline}->{after1}",
                data,
                evidence,
            )
    except Exception as exc:
        data["error"] = traceback.format_exc()
        restore_window_state(client, orig_group, orig_wid, baselines)
        make_behavior_report(
            report,
            "behavior.alt_m_minimize",
            "FAIL",
            f"{type(exc).__name__}: {exc}",
            data,
            evidence,
        )


def behavior_workspace_switch(report, client, probe):
    evidence = []
    orig_group = current_group(client)
    orig_wid = current_window(client)
    baselines = {
        wid: bool(w.get("minimized"))
        for wid, w in windows_map(client).items()
    }
    groups_before = client.call("get_groups")
    screens_before = client.call("get_screens")
    group_screens_before = {
        name: info.get("screen") for name, info in groups_before.items()
    }
    screen_groups_before = {
        s.get("index"): s.get("group") for s in screens_before
    }

    def pair_base(name):
        if not name:
            return None
        for base in WORKSPACE_BASES:
            if name in (base, base + "b"):
                return base
        return name

    def window_screen_map():
        try:
            extra = eval_python(
                client,
                "{w.window.wid: (w.group.screen.index if w.group and w.group.screen else None) "
                "for w in self.windows_map.values() if type(w).__name__ == 'Window'}",
            )
            return (
                {int(k): v for k, v in extra.items()}
                if isinstance(extra, dict)
                else {}
            )
        except Exception:
            return {}

    def window_group_map():
        try:
            extra = eval_python(
                client,
                "{w.window.wid: (w.group.name if w.group else None) "
                "for w in self.windows_map.values() if type(w).__name__ == 'Window'}",
            )
            return (
                {int(k): v for k, v in extra.items()}
                if isinstance(extra, dict)
                else {}
            )
        except Exception:
            return {}

    real_screens_before = window_screen_map()
    orig_base = pair_base(orig_group)
    data = {
        "before": {
            "current_group": orig_group,
            "current_window": orig_wid,
            "group_screens": group_screens_before,
            "screen_groups": screen_groups_before,
            "window_screens": real_screens_before,
        }
    }
    candidates = [
        base for base in WORKSPACE_BASES if base != orig_base
    ]
    if not orig_base or not candidates:
        make_behavior_report(
            report,
            "behavior.workspace_switch",
            "SKIP",
            "no alternate workspace pair available",
            data,
            evidence,
        )
        return
    target = candidates[0]
    target_groups = (target, target + "b")
    old_groups = (orig_base, orig_base + "b")
    screen_keys = sorted(
        k for k in screen_groups_before if isinstance(k, int)
    )
    if not screen_keys:
        screen_keys = list(range(len(screens_before)))
    expected_screen_groups = {
        screen_key: target + ("" if pos == 0 else "b")
        for pos, screen_key in enumerate(screen_keys)
    }
    orig_screen = group_screens_before.get(orig_group)
    if orig_screen is None and orig_group:
        orig_screen = next(
            (
                k
                for k, v in screen_groups_before.items()
                if v == orig_group
            ),
            None,
        )
    expected_current = expected_screen_groups.get(orig_screen, target)
    data["target_group"] = target
    data["expected_screen_groups"] = expected_screen_groups
    try:
        client.call("simulate_keypress", ["mod1"], group_key(target))

        def switched_ok():
            try:
                current_screens = client.call("get_screens")
                return {
                    s.get("index"): s.get("group") for s in current_screens
                } == expected_screen_groups
            except Exception:
                return current_group(client) == expected_current

        switched = wait_until(switched_ok, timeout=1.5)
        groups_after = client.call("get_groups")
        screens_after = client.call("get_screens")
        group_screens_after = {
            name: info.get("screen") for name, info in groups_after.items()
        }
        screen_groups_after = {
            s.get("index"): s.get("group") for s in screens_after
        }
        real_screens_after = window_screen_map()
        window_groups_after = window_group_map()
        data["after"] = {
            "current_group": current_group(client),
            "group_screens": group_screens_after,
            "screen_groups": screen_groups_after,
            "window_screens": real_screens_after,
            "window_groups": window_groups_after,
        }
        problems = []
        if not switched:
            problems.append(
                f"Alt+{group_key(target)} did not bind paired screens "
                f"to {expected_screen_groups}"
            )
        if screen_groups_after != expected_screen_groups:
            problems.append(
                f"screen->group mapping {screen_groups_after} != "
                f"{expected_screen_groups}"
            )
        for screen_key, wanted in expected_screen_groups.items():
            if group_screens_after.get(wanted) != screen_key:
                problems.append(
                    f"pair group {wanted} not mapped to screen {screen_key}"
                )
        for old in old_groups:
            if old in group_screens_after and group_screens_after.get(old) is not None:
                problems.append(f"old workspace group {old} still mapped")
        for wid, gname in window_groups_after.items():
            screen_idx = real_screens_after.get(wid)
            if gname in target_groups:
                want = group_screens_after.get(gname)
                if want is not None and screen_idx != want:
                    problems.append(
                        f"window {wid} in {gname} is on screen "
                        f"{screen_idx}, expected {want}"
                    )
            elif gname in old_groups and screen_idx is not None:
                problems.append(
                    f"hidden old-workspace window {wid} still on screen "
                    f"{screen_idx}"
                )
        try:
            client.call("simulate_keypress", ["mod1"], group_key(orig_base))
            wait_until(lambda: current_group(client) == orig_group, timeout=1.5)
        except Exception:
            pass
        restore_window_state(client, orig_group, orig_wid, baselines)
        data["restored"] = {
            "current_group": current_group(client),
            "current_window": current_window(client),
        }
        if current_group(client) != orig_group:
            data["restore_warning"] = "current group not restored to baseline"
        if problems:
            make_behavior_report(
                report,
                "behavior.workspace_switch",
                "FAIL",
                "; ".join(problems),
                data,
                evidence,
            )
        else:
            make_behavior_report(
                report,
                "behavior.workspace_switch",
                "PASS",
                f"paired workspace {orig_base}->{target} bound screens "
                f"{expected_screen_groups} and restored",
                data,
                evidence,
            )
    except Exception as exc:
        data["error"] = traceback.format_exc()
        restore_window_state(client, orig_group, orig_wid, baselines)
        make_behavior_report(
            report,
            "behavior.workspace_switch",
            "FAIL",
            f"{type(exc).__name__}: {exc}",
            data,
            evidence,
        )


def behavior_altsnap_drag(report, client, probe, evidence_dir):
    evidence = []
    orig_group = current_group(client)
    orig_wid = current_window(client)
    baselines = {wid: bool(w.get("minimized")) for wid, w in windows_map(client).items()}
    desktops = desktop_ids(client)
    data = {}
    if not desktops:
        make_behavior_report(
            report,
            "behavior.altsnap_desktop_drag",
            "FAIL",
            "no desktop window found",
            data,
            evidence,
        )
        return
    try:
        import xcffib
        import xcffib.xproto  # noqa: F401
        import xcffib.xtest

        wins_before = windows_map(client)
        desktop_wid = sorted(desktops)[0]
        d_win = wins_before[desktop_wid]
        geom_before = {
            "x": int(d_win["x"]),
            "y": int(d_win["y"]),
            "width": int(d_win["width"]),
            "height": int(d_win["height"]),
        }
        randr = probe.get("randr") or {}
        root_w = int(randr.get("width") or 0)
        root_h = int(randr.get("height") or 0)
        exclude = []
        for s in (probe.get("qtile") or {}).get("screens") or []:
            for gap in (s.get("gaps") or {}).values():
                if isinstance(gap, (list, tuple)) and len(gap) >= 4:
                    exclude.append((gap[0], gap[1], gap[2], gap[3]))
        for bar in (probe.get("qtile") or {}).get("bars") or []:
            exclude.append((bar.get("x"), bar.get("y"), bar.get("width"), bar.get("height")))
        other_wins = [
            w for wid, w in wins_before.items() if wid != desktop_wid
        ]
        point = _find_desktop_point(
            root_w,
            root_h,
            (
                geom_before["x"],
                geom_before["y"],
                geom_before["width"],
                geom_before["height"],
            ),
            other_wins,
            exclude,
        )
        data["before"] = {
            "desktop_wid": desktop_wid,
            "desktop_geometry": geom_before,
            "root": [root_w, root_h],
            "drag_point": point,
            "desktop_ids": sorted(desktops),
        }
        if point is None:
            make_behavior_report(
                report,
                "behavior.altsnap_desktop_drag",
                "SKIP",
                "no uncovered desktop point available for drag",
                data,
                evidence,
            )
            return
        conn = xcffib.Connection()
        try:
            ext = conn(xcffib.xtest.key)
            try:
                ext.GetVersion(2, 2).reply()
            except Exception as exc:
                raise RuntimeError(f"XTEST unavailable: {exc}")
            root = conn.setup.roots[0].root
            pointer = conn.core.QueryPointer(root).reply()
            orig_px, orig_py = int(pointer.root_x), int(pointer.root_y)
            min_kc = int(conn.setup.min_keycode)
            max_kc = int(conn.setup.max_keycode)
            kb = conn.core.GetKeyboardMapping(
                min_kc, max_kc - min_kc + 1
            ).reply()
            per = int(kb.keysyms_per_keycode)
            alt_kc = None
            syms = list(kb.keysyms)
            for i in range(max_kc - min_kc + 1):
                row = syms[i * per : (i + 1) * per]
                if 0xFFE9 in row or 0xFFEA in row:  # Alt_L / Alt_R
                    alt_kc = min_kc + i
                    break
            if alt_kc is None:
                raise RuntimeError("cannot find Alt keycode in keymap")

            def fake(itype, detail=0, x=0, y=0):
                ext.FakeInput(itype, detail, 0, xcffib.XCB_NONE, x, y, 0)
                conn.flush()

            sx, sy = point
            ex, ey = sx + 180, sy + 120
            ex = max(1, min(root_w - 2, ex))
            ey = max(1, min(root_h - 2, ey))
            data["drag"] = {
                "start": [sx, sy],
                "end": [ex, ey],
                "alt_keycode": alt_kc,
                "pointer_before": [orig_px, orig_py],
            }
            try:
                # Move pointer onto uncovered desktop, then Alt+Button1 drag.
                fake(6, 0, sx, sy)
                time.sleep(0.05)
                fake(2, alt_kc)  # KeyPress Alt
                conn.flush()
                time.sleep(0.05)
                fake(4, 1)  # ButtonPress Button1
                conn.flush()
                time.sleep(0.05)
                steps = 5
                for step in range(1, steps + 1):
                    mx = sx + (ex - sx) * step // steps
                    my = sy + (ey - sy) * step // steps
                    fake(6, 0, mx, my)
                    time.sleep(0.03)
                fake(5, 1)  # ButtonRelease Button1
                conn.flush()
                time.sleep(0.03)
                fake(3, alt_kc)  # KeyRelease Alt
                conn.flush()
                time.sleep(0.15)
            finally:
                try:
                    # Restore pointer position even on failure.
                    fake(6, 0, orig_px, orig_py)
                    conn.flush()
                except Exception:
                    pass
        finally:
            try:
                conn.disconnect()
            except Exception:
                pass
        wins_after = windows_map(client)
        d_after = wins_after.get(desktop_wid)
        geom_after = (
            {
                "x": int(d_after["x"]),
                "y": int(d_after["y"]),
                "width": int(d_after["width"]),
                "height": int(d_after["height"]),
            }
            if d_after is not None
            else None
        )
        other_after = {}
        for wid, w in wins_after.items():
            if wid == desktop_wid:
                continue
            wb = wins_before.get(wid)
            if wb:
                other_after[wid] = {
                    "x": int(w["x"]),
                    "y": int(w["y"]),
                    "width": int(w["width"]),
                    "height": int(w["height"]),
                }
        data["after"] = {
            "desktop_geometry": geom_after,
            "desktop_unchanged": geom_after == geom_before,
        }
        problems = []
        if geom_after != geom_before:
            problems.append(f"desktop geometry changed {geom_before} -> {geom_after}")
            # Restore desktop position/size if it moved.
            try:
                wc = client.navigate("window", str(desktop_wid))
                if geom_after is None or (geom_after["x"], geom_after["y"]) != (
                    geom_before["x"],
                    geom_before["y"],
                ):
                    wc.call("set_position_floating", geom_before["x"], geom_before["y"])
                if geom_after is None or (
                    geom_after["width"],
                    geom_after["height"],
                ) != (geom_before["width"], geom_before["height"]):
                    wc.call("set_size_floating", geom_before["width"], geom_before["height"])
                time.sleep(0.1)
                data["restored_desktop_geometry"] = {
                    k: int(v)
                    for k, v in windows_map(client)
                    .get(desktop_wid, {})
                    .items()
                    if k in ("x", "y", "width", "height")
                }
            except Exception as exc:
                data["restore_error"] = f"{type(exc).__name__}: {exc}"
        restore_window_state(client, orig_group, orig_wid, baselines)
        if problems:
            make_behavior_report(
                report,
                "behavior.altsnap_desktop_drag",
                "FAIL",
                "; ".join(problems),
                data,
                evidence,
            )
        else:
            make_behavior_report(
                report,
                "behavior.altsnap_desktop_drag",
                "PASS",
                f"Alt+drag at {point} left desktop geometry {geom_before} unchanged",
                data,
                evidence,
            )
    except Exception as exc:
        data["error"] = traceback.format_exc()
        restore_window_state(client, orig_group, orig_wid, baselines)
        make_behavior_report(
            report,
            "behavior.altsnap_desktop_drag",
            "FAIL",
            f"{type(exc).__name__}: {exc}",
            data,
            evidence,
        )


def _win_geom(win):
    if win is None:
        return None
    try:
        return {
            "x": int(win["x"]),
            "y": int(win["y"]),
            "width": int(win["width"]),
            "height": int(win["height"]),
        }
    except Exception:
        return None


def _probe_screen_rects(probe):
    rects = []
    for s in (probe or {}).get("qtile", {}).get("screens") or []:
        try:
            rects.append(
                (
                    int(s["x"]),
                    int(s["y"]),
                    int(s["width"]),
                    int(s["height"]),
                )
            )
        except Exception:
            continue
    return rects


def _screen_rect_for(rects, root_rect, x, y):
    for rect in rects:
        rx, ry, rw, rh = rect
        if rx <= x < rx + rw and ry <= y < ry + rh:
            return rect
    if rects:
        return rects[0]
    return root_rect


def _xtest_open():
    import xcffib
    import xcffib.xproto  # noqa: F401
    import xcffib.xtest

    conn = xcffib.Connection()
    try:
        ext = conn(xcffib.xtest.key)
        ext.GetVersion(2, 2).reply()
        root = conn.setup.roots[0].root
        geom = conn.core.GetGeometry(root).reply()
        pointer = conn.core.QueryPointer(root).reply()
        min_kc = int(conn.setup.min_keycode)
        max_kc = int(conn.setup.max_keycode)
        kb = conn.core.GetKeyboardMapping(min_kc, max_kc - min_kc + 1).reply()
        per = int(kb.keysyms_per_keycode)
        syms = list(kb.keysyms)
        alt_kc = None
        for i in range(max_kc - min_kc + 1):
            row = syms[i * per : (i + 1) * per]
            if 0xFFE9 in row or 0xFFEA in row:  # Alt_L / Alt_R
                alt_kc = min_kc + i
                break
        if alt_kc is None:
            raise RuntimeError("cannot find Alt keycode in keymap")
    except Exception:
        try:
            conn.disconnect()
        except Exception:
            pass
        raise
    return (
        conn,
        ext,
        alt_kc,
        root,
        (int(geom.width), int(geom.height)),
        (int(pointer.root_x), int(pointer.root_y)),
    )


def _xtest_fake(conn, ext, itype, detail=0, x=0, y=0):
    import xcffib

    ext.FakeInput(itype, detail, 0, xcffib.XCB_NONE, x, y, 0)
    conn.flush()


def _xtest_alt_drag(conn, ext, alt_kc, button, start, end, steps=5):
    sx, sy = start
    ex, ey = end
    _xtest_fake(conn, ext, 6, 0, sx, sy)  # MotionNotify
    time.sleep(0.05)
    _xtest_fake(conn, ext, 2, alt_kc)  # KeyPress Alt
    time.sleep(0.05)
    _xtest_fake(conn, ext, 4, button)  # ButtonPress
    time.sleep(0.05)
    for step in range(1, steps + 1):
        mx = sx + (ex - sx) * step // steps
        my = sy + (ey - sy) * step // steps
        _xtest_fake(conn, ext, 6, 0, mx, my)
        time.sleep(0.03)
    _xtest_fake(conn, ext, 5, button)  # ButtonRelease
    time.sleep(0.03)
    _xtest_fake(conn, ext, 3, alt_kc)  # KeyRelease Alt
    time.sleep(0.15)


def _focus_window_quiet(client, wid):
    try:
        client.navigate("window", str(wid)).call("focus", False)
        return True
    except Exception:
        return focus_window_by_id(client, wid)


def _bsp_layout_leaf_order(client):
    raw = eval_python(
        client,
        "[getattr(getattr(n, 'client', None), 'wid', None) "
        "for n in self.current_group.layout.root "
        "if getattr(n, 'client', None) is not None]",
    )
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for item in raw:
        try:
            out.append(int(item))
        except Exception:
            pass
    return out


def _bsp_split_state(client):
    raw = eval_python(
        client,
        "(lambda l: (lambda n: None if n is None "
        "or getattr(n, 'parent', None) is None "
        "or n not in getattr(n.parent, 'children', ()) else ("
        "bool(getattr(n.parent, 'split_horizontal', False)), "
        "float(getattr(n.parent, 'split_ratio', 0.0)), "
        "list(n.parent.children).index(n), "
        "getattr(getattr(n, 'client', None), 'wid', None)))"
        "(getattr(l, 'current', None)))(self.current_group.layout)",
    )
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        return {
            "horizontal": bool(raw[0]),
            "ratio": float(raw[1]),
            "child_index": int(raw[2]),
            "focused_wid": None if raw[3] is None else int(raw[3]),
        }
    except Exception:
        return None


def _bsp_set_ratio(client, ratio):
    raw = eval_python(
        client,
        "(lambda l: (lambda n: False if n is None "
        "or getattr(n, 'parent', None) is None else "
        "(setattr(n.parent, 'split_ratio', %r) or True))"
        "(getattr(l, 'current', None)))(self.current_group.layout)"
        % (float(ratio),),
    )
    if raw is not True:
        return False
    try:
        eval_python(client, "self.current_group.layout_all()")
    except Exception:
        pass
    return True


def behavior_altsnap_tiled_drag(report, client, probe, evidence_dir):
    evidence = []
    orig_group = current_group(client)
    orig_wid = current_window(client)
    wins_before = windows_map(client)
    baselines = {wid: bool(w.get("minimized")) for wid, w in wins_before.items()}
    desktops = desktop_ids(client)
    layout_name = eval_python(
        client,
        "getattr(self.current_group.layout, 'name', None) if self.current_group else None",
    )
    tiled = []
    floats = []
    for wid, w in wins_before.items():
        if wid in desktops or w.get("group") != orig_group:
            continue
        geom = _win_geom(w)
        if (
            geom is None
            or geom["width"] <= 2
            or geom["height"] <= 2
            or bool(w.get("minimized"))
            or bool(w.get("fullscreen"))
            or bool(w.get("maximized"))
        ):
            continue
        if bool(w.get("floating")):
            floats.append(wid)
        else:
            tiled.append(wid)
    data = {
        "before": {
            "group": orig_group,
            "window": orig_wid,
            "layout": layout_name,
            "tiled_wids": tiled,
            "floating_wids": floats,
            "desktop_ids": sorted(desktops),
        }
    }
    if layout_name != "bsp":
        make_behavior_report(
            report,
            "behavior.altsnap_tiled_drag",
            "SKIP",
            f"current layout {layout_name!r} is not bsp",
            data,
            evidence,
        )
        return
    if len(tiled) < 2 or not floats:
        make_behavior_report(
            report,
            "behavior.altsnap_tiled_drag",
            "SKIP",
            "needs >=2 tiled Bsp windows and a floating window on current group "
            f"(tiled={len(tiled)}, floating={len(floats)})",
            data,
            evidence,
        )
        return

    a = orig_wid if orig_wid in tiled else tiled[0]
    b = next((wid for wid in tiled if wid != a), None)
    fid = floats[0]
    desktop_before = {
        wid: _win_geom(wins_before.get(wid)) for wid in sorted(desktops)
    }
    initial_split = _bsp_split_state(client)
    data["before"]["split"] = initial_split
    problems = []
    states = {
        "baseline_ratio": None,
        "swap_order": None,
        "float_before": None,
        "float_wid": fid,
        "initial_split_focus": initial_split.get("focused_wid")
        if isinstance(initial_split, dict)
        else None,
    }
    conn = ext = alt_kc = root = orig_pointer = None
    root_rect = (0, 0, 0, 0)

    def desktop_unchanged(stage):
        now = {
            wid: _win_geom(windows_map(client).get(wid))
            for wid in desktop_before
        }
        ok = now == desktop_before
        data.setdefault("desktop", {})[stage] = {
            "before": desktop_before,
            "after": now,
            "unchanged": ok,
        }
        if not ok:
            problems.append(f"desktop geometry changed at {stage}: {desktop_before} -> {now}")
        return ok

    try:
        (
            conn,
            ext,
            alt_kc,
            root,
            root_wh,
            orig_pointer,
        ) = _xtest_open()
        root_rect = (0, 0, root_wh[0], root_wh[1])
        screen_rects = _probe_screen_rects(probe)

        # 1. Alt+Button1 swaps two tiled windows and keeps both tiled.
        _focus_window_quiet(client, a)
        if not wait_until(lambda: current_window(client) == a, timeout=1.5):
            problems.append(f"could not focus tiled window {a}")
        time.sleep(0.1)
        wins_start = windows_map(client)
        geom_a = _win_geom(wins_start.get(a))
        geom_b = _win_geom(wins_start.get(b))
        leaf_before = _bsp_layout_leaf_order(client)
        states["swap_order"] = leaf_before
        data["swap"] = {
            "a": a,
            "b": b,
            "leaf_order_before": leaf_before,
            "a_before": geom_a,
            "b_before": geom_b,
        }
        if geom_a is None or geom_b is None:
            problems.append("missing tiled geometry before swap")
        else:
            ax = geom_a["x"] + geom_a["width"] // 2
            ay = geom_a["y"] + geom_a["height"] // 2
            bx = geom_b["x"] + geom_b["width"] // 2
            by = geom_b["y"] + geom_b["height"] // 2
            data["swap"]["from"] = [ax, ay]
            data["swap"]["to"] = [bx, by]
            if (ax, ay) == (bx, by):
                problems.append("tiled windows have identical centers")
            else:
                _xtest_alt_drag(conn, ext, alt_kc, 1, (ax, ay), (bx, by))
                time.sleep(0.1)
                wins_after_swap = windows_map(client)
                leaf_after = _bsp_layout_leaf_order(client)
                a_after = wins_after_swap.get(a)
                b_after = wins_after_swap.get(b)
                both_tiled = bool(
                    a_after
                    and b_after
                    and not a_after.get("floating")
                    and not b_after.get("floating")
                )
                expected = list(leaf_before)
                if a in expected and b in expected:
                    ia = expected.index(a)
                    ib = expected.index(b)
                    expected[ia], expected[ib] = expected[ib], expected[ia]
                order_swapped = bool(
                    leaf_before and leaf_after != leaf_before and leaf_after == expected
                )
                data["swap"].update(
                    {
                        "leaf_order_after": leaf_after,
                        "a_after": _win_geom(a_after),
                        "b_after": _win_geom(b_after),
                        "a_floating": bool(a_after.get("floating")) if a_after else None,
                        "b_floating": bool(b_after.get("floating")) if b_after else None,
                        "stays_tiled": both_tiled,
                        "order_swapped": order_swapped,
                    }
                )
                if not both_tiled:
                    problems.append(
                        "Alt+Button1 tiled drag changed floating state or lost a window"
                    )
                if not order_swapped:
                    problems.append(
                        f"Alt+Button1 did not swap tiled leaf order {leaf_before} -> {leaf_after}"
                    )
                desktop_unchanged("swap")
                if leaf_after != leaf_before and a in leaf_after and b in leaf_after:
                    try:
                        eval_python(
                            client,
                            "self.current_group.layout.swap("
                            "self.windows_map[%d], self.windows_map[%d])" % (a, b),
                        )
                        time.sleep(0.1)
                        restored_order = _bsp_layout_leaf_order(client)
                        data["swap"]["restored_order"] = restored_order
                        if restored_order != leaf_before:
                            problems.append(
                                f"swap restore mismatch {restored_order} != {leaf_before}"
                            )
                    except Exception as exc:
                        problems.append(f"swap restore failed: {type(exc).__name__}: {exc}")

        # 2. Alt+Button3 changes the focused Bsp split ratio, clamped to 5..95.
        _focus_window_quiet(client, a)
        if not wait_until(lambda: current_window(client) == a, timeout=1.5):
            problems.append(f"could not refocus tiled window {a} for resize")
        time.sleep(0.1)
        split_before = _bsp_split_state(client)
        data["resize"] = {"baseline": split_before}
        if split_before is None:
            problems.append("focused tiled window has no Bsp split parent")
        else:
            baseline_ratio = split_before["ratio"]
            states["baseline_ratio"] = baseline_ratio
            geom_r = _win_geom(windows_map(client).get(a)) or geom_a
            cx = geom_r["x"] + geom_r["width"] // 2
            cy = geom_r["y"] + geom_r["height"] // 2
            scr = _screen_rect_for(screen_rects, root_rect, cx, cy)
            sx0, sy0, sw, sh = scr
            pad_x = max(2, min(10, geom_r["width"] // 4))
            pad_y = max(2, min(10, geom_r["height"] // 4))
            if split_before["horizontal"]:
                py = max(sy0 + 2, min(sy0 + sh - 3, cy))
                pos_x = max(
                    sx0 + 2,
                    min(sx0 + sw - 3, geom_r["x"] + pad_x),
                )
                neg_x = max(
                    sx0 + 2,
                    min(sx0 + sw - 3, geom_r["x"] + geom_r["width"] - 1 - pad_x),
                )
                pos_drag = ((pos_x, py), (sx0 + sw - 2, py))
                neg_drag = ((neg_x, py), (sx0 + 2, py))
            else:
                px = max(sx0 + 2, min(sx0 + sw - 3, cx))
                pos_y = max(
                    sy0 + 2,
                    min(sy0 + sh - 3, geom_r["y"] + pad_y),
                )
                neg_y = max(
                    sy0 + 2,
                    min(sy0 + sh - 3, geom_r["y"] + geom_r["height"] - 1 - pad_y),
                )
                pos_drag = ((px, pos_y), (px, sy0 + sh - 2))
                neg_drag = ((px, neg_y), (px, sy0 + 2))
            data["resize"]["drag_positive"] = [list(pos_drag[0]), list(pos_drag[1])]
            _xtest_alt_drag(conn, ext, alt_kc, 3, pos_drag[0], pos_drag[1], steps=20)
            time.sleep(0.1)
            split_pos = _bsp_split_state(client)
            data["resize"]["after_positive"] = split_pos
            ratios = []
            if split_pos is None:
                problems.append("no Bsp split state after positive resize drag")
            else:
                rp = split_pos["ratio"]
                ratios.append(rp)
                if rp < 5.0 - 1e-6 or rp > 95.0 + 1e-6:
                    problems.append(f"positive resize ratio {rp} outside 5..95")
                expected_pos = 95.0 if split_before["child_index"] == 0 else 5.0
                if abs(rp - expected_pos) > 0.05:
                    problems.append(
                        f"positive resize expected clamp {expected_pos}, got {rp}"
                    )
            data["resize"]["drag_negative"] = [list(neg_drag[0]), list(neg_drag[1])]
            _xtest_alt_drag(conn, ext, alt_kc, 3, neg_drag[0], neg_drag[1], steps=20)
            time.sleep(0.1)
            split_neg = _bsp_split_state(client)
            data["resize"]["after_negative"] = split_neg
            if split_neg is None:
                problems.append("no Bsp split state after negative resize drag")
            else:
                rn = split_neg["ratio"]
                ratios.append(rn)
                if rn < 5.0 - 1e-6 or rn > 95.0 + 1e-6:
                    problems.append(f"negative resize ratio {rn} outside 5..95")
                expected_neg = 5.0 if split_before["child_index"] == 0 else 95.0
                if abs(rn - expected_neg) > 0.05:
                    problems.append(
                        f"negative resize expected clamp {expected_neg}, got {rn}"
                    )
            if ratios:
                data["resize"]["bounds_seen"] = sorted(ratios)
                data["resize"]["within_5_95"] = all(
                    5.0 - 1e-6 <= r <= 95.0 + 1e-6 for r in ratios
                )
                data["resize"]["changed_from_baseline"] = any(
                    abs(r - baseline_ratio) > 0.05 for r in ratios
                )
                if not data["resize"]["changed_from_baseline"]:
                    problems.append(
                        f"Alt+Button3 did not change split ratio from {baseline_ratio}"
                    )
                if not data["resize"]["within_5_95"]:
                    problems.append("Bsp split ratio left 5..95 range")
            desktop_unchanged("resize")

        # 3. Floating move and resize still use Alt+Button1 / Alt+Button3.
        wins_f = windows_map(client)
        float_before = _win_geom(wins_f.get(fid))
        states["float_before"] = float_before
        data["floating"] = {"wid": fid, "before": float_before}
        if float_before is None:
            problems.append("missing floating geometry before drag")
        else:
            _focus_window_quiet(client, fid)
            if not wait_until(lambda: current_window(client) == fid, timeout=1.5):
                problems.append(f"could not focus floating window {fid}")
            time.sleep(0.1)
            fgeom = _win_geom(windows_map(client).get(fid))
            if fgeom is None:
                problems.append("missing floating geometry before move")
            else:
                fcx = fgeom["x"] + fgeom["width"] // 2
                fcy = fgeom["y"] + fgeom["height"] // 2
                fx0, fy0, fw, fh = _screen_rect_for(
                    screen_rects, root_rect, fcx, fcy
                )
                move_dx = 50 if fcx + 50 <= fx0 + fw - 2 else -50
                move_dy = 30 if fcy + 30 <= fy0 + fh - 2 else -30
                _xtest_alt_drag(
                    conn,
                    ext,
                    alt_kc,
                    1,
                    (fcx, fcy),
                    (fcx + move_dx, fcy + move_dy),
                )
                time.sleep(0.1)
                fwin = windows_map(client).get(fid)
                f_after = _win_geom(fwin)
                data["floating"]["move"] = {
                    "drag": [move_dx, move_dy],
                    "before": fgeom,
                    "after": f_after,
                    "floating": bool(fwin.get("floating")) if fwin else None,
                }
                if fwin is None or not fwin.get("floating"):
                    problems.append("floating move did not stay floating")
                elif f_after is None:
                    problems.append("floating window geometry missing after move")
                elif (
                    abs((f_after["x"] - fgeom["x"]) - move_dx) > 2
                    or abs((f_after["y"] - fgeom["y"]) - move_dy) > 2
                ):
                    problems.append(
                        f"floating move delta {f_after} expected {move_dx},{move_dy}"
                    )
                _focus_window_quiet(client, fid)
                wait_until(lambda: current_window(client) == fid, timeout=1.0)
                time.sleep(0.05)
                rgeom = _win_geom(windows_map(client).get(fid)) or f_after
                if rgeom is None:
                    problems.append("missing floating geometry before resize")
                else:
                    rcx = rgeom["x"] + rgeom["width"] // 2
                    rcy = rgeom["y"] + rgeom["height"] // 2
                    rx0, ry0, rw, rh = _screen_rect_for(
                        screen_rects, root_rect, rcx, rcy
                    )
                    resize_dx = 40 if rcx + 40 <= rx0 + rw - 2 else -40
                    resize_dy = 25 if rcy + 25 <= ry0 + rh - 2 else -25
                    _xtest_alt_drag(
                        conn,
                        ext,
                        alt_kc,
                        3,
                        (rcx, rcy),
                        (rcx + resize_dx, rcy + resize_dy),
                    )
                    time.sleep(0.1)
                    rwin = windows_map(client).get(fid)
                    r_after = _win_geom(rwin)
                    data["floating"]["resize"] = {
                        "drag": [resize_dx, resize_dy],
                        "before": rgeom,
                        "after": r_after,
                        "floating": bool(rwin.get("floating")) if rwin else None,
                    }
                    if rwin is None or not rwin.get("floating"):
                        problems.append("floating resize did not stay floating")
                    elif r_after is None:
                        problems.append("floating window geometry missing after resize")
                    elif (
                        abs((r_after["width"] - rgeom["width"]) - resize_dx) > 2
                        or abs((r_after["height"] - rgeom["height"]) - resize_dy) > 2
                    ):
                        problems.append(
                            f"floating resize delta {r_after} expected {resize_dx},{resize_dy}"
                        )
                desktop_unchanged("floating")
    except Exception as exc:
        data["error"] = traceback.format_exc()
        problems.append(f"{type(exc).__name__}: {exc}")
    finally:
        # Restore desktop geometry first (if any check moved it).
        try:
            cur = windows_map(client)
            for wid, geom in desktop_before.items():
                if geom is not None and _win_geom(cur.get(wid)) != geom:
                    wc = client.navigate("window", str(wid))
                    wc.call("set_position_floating", geom["x"], geom["y"])
                    wc.call("set_size_floating", geom["width"], geom["height"])
            if desktop_before:
                time.sleep(0.1)
                data["desktop_restored"] = {
                    wid: _win_geom(windows_map(client).get(wid))
                    for wid in desktop_before
                } == desktop_before
        except Exception as exc:
            data["desktop_restore_error"] = f"{type(exc).__name__}: {exc}"

        # Restore tiled leaf order.
        try:
            if states.get("swap_order") is not None:
                cur_order = _bsp_layout_leaf_order(client)
                if cur_order != states["swap_order"]:
                    if a in cur_order and b in cur_order:
                        eval_python(
                            client,
                            "self.current_group.layout.swap("
                            "self.windows_map[%d], self.windows_map[%d])" % (a, b),
                        )
                        time.sleep(0.1)
                    final_order = _bsp_layout_leaf_order(client)
                    data.setdefault("swap", {})["final_order"] = final_order
                    if final_order != states["swap_order"]:
                        problems.append(
                            f"final leaf order {final_order} != baseline {states['swap_order']}"
                        )
        except Exception as exc:
            problems.append(f"final swap restore failed: {type(exc).__name__}: {exc}")

        # Restore Bsp split ratio.
        try:
            if states.get("baseline_ratio") is not None:
                _focus_window_quiet(client, a)
                wait_until(lambda: current_window(client) == a, timeout=1.0)
                time.sleep(0.05)
                if _bsp_set_ratio(client, states["baseline_ratio"]):
                    now_split = _bsp_split_state(client)
                    data.setdefault("resize", {})["restored"] = now_split
                    if now_split is None or abs(
                        now_split["ratio"] - states["baseline_ratio"]
                    ) > 0.05:
                        problems.append("Bsp split ratio restore mismatch")
                else:
                    problems.append("Bsp split ratio restore unavailable")
        except Exception as exc:
            problems.append(f"ratio restore failed: {type(exc).__name__}: {exc}")

        # Restore floating geometry.
        try:
            if states.get("float_before") is not None:
                wc = client.navigate("window", str(states["float_wid"]))
                wc.call(
                    "set_size_floating",
                    states["float_before"]["width"],
                    states["float_before"]["height"],
                )
                wc.call(
                    "set_position_floating",
                    states["float_before"]["x"],
                    states["float_before"]["y"],
                )
                time.sleep(0.1)
                restored_float = _win_geom(
                    windows_map(client).get(states["float_wid"])
                )
                data.setdefault("floating", {})["restored"] = restored_float
                if restored_float != states["float_before"]:
                    problems.append(
                        f"floating geometry restore mismatch {restored_float} != "
                        f"{states['float_before']}"
                    )
        except Exception as exc:
            problems.append(
                f"floating restore failed: {type(exc).__name__}: {exc}"
            )

        # Restore minimized flags, group, focus and pointer position.
        try:
            restore_minimized(client, baselines)
            restore_group(client, orig_group)
            if states.get("initial_split_focus") is not None:
                _focus_window_quiet(client, states["initial_split_focus"])
                wait_until(
                    lambda: current_window(client) == states["initial_split_focus"],
                    timeout=1.0,
                )
            if orig_wid is not None:
                _focus_window_quiet(client, orig_wid)
        except Exception:
            pass
        try:
            if conn is not None and ext is not None and orig_pointer is not None:
                _xtest_fake(conn, ext, 6, 0, orig_pointer[0], orig_pointer[1])
        except Exception:
            pass
        try:
            if conn is not None:
                conn.disconnect()
        except Exception:
            pass

    if problems:
        make_behavior_report(
            report,
            "behavior.altsnap_tiled_drag",
            "FAIL",
            "; ".join(problems),
            data,
            evidence,
        )
    else:
        make_behavior_report(
            report,
            "behavior.altsnap_tiled_drag",
            "PASS",
            "Alt+Button1 tiled swap stayed tiled; Alt+Button3 Bsp split ratio "
            f"clamped {data.get('resize', {}).get('bounds_seen')}; desktop unchanged; "
            "floating move/resize worked",
            data,
            evidence,
        )


def run_behavior_checks(report, probe, evidence_dir):
    try:
        from libqtile.command.client import CommandClient

        client = CommandClient()
        client.call("status")
    except Exception as exc:
        for name in BEHAVIOR_CHECKS:
            report.add(name, "FAIL", f"cannot connect to Qtile IPC: {exc}")
        return
    behavior_alt_tab(report, client, evidence_dir)
    behavior_win_d(report, client)
    behavior_alt_m(report, client)
    behavior_workspace_switch(report, client, probe)
    behavior_altsnap_drag(report, client, probe, evidence_dir)
    behavior_altsnap_tiled_drag(report, client, probe, evidence_dir)


# ---------------------------------------------------------------------------
# Report output / CLI
# ---------------------------------------------------------------------------

def write_markdown(path, report_doc):
    lines = [
        "# Qtile checks report",
        "",
        f"- Generated: {report_doc['generated_at']}",
        f"- Display: {report_doc['display']}",
        f"- Overall: **{report_doc['overall']}** "
        f"(pass={report_doc['counts']['pass']}, fail={report_doc['counts']['fail']}, "
        f"skip={report_doc['counts']['skip']})",
        f"- Behavior checks enabled: {report_doc['behavior_enabled']}",
        f"- Evidence dir: `{report_doc['evidence_dir']}`",
        "",
        "| Check | Status | Detail | Evidence |",
        "|---|---|---|---|",
    ]
    for item in report_doc["checks"]:
        detail = str(item.get("detail", "")).replace("|", "\\|").replace("\n", " ")
        evs = "<br>".join(str(e).replace("|", "\\|") for e in item.get("evidence", []))
        lines.append(f"| {item['name']} | {item['status']} | {detail} | {evs} |")
    lines.extend(
        [
            "",
            "Behavior checks are opt-in (`--behavior`). They simulate key/drag input and restore focus/minimized state on a best-effort basis.",
            "",
        ]
    )
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines))



def run_self_test():
    results = []

    def expect(name, condition, detail=""):
        ok = bool(condition)
        results.append(ok)
        print(("PASS" if ok else "FAIL") + f": self-test {name}" + (f" ({detail})" if detail else ""))

    monitors = [
        {"name": "eDP-1", "x": 0, "y": 0, "width": 1920, "height": 1080, "active": True},
        {"name": "HDMI-1", "x": 1920, "y": 0, "width": 1440, "height": 900, "active": True},
    ]
    screens = [
        {"index": 0, "width": 1920, "height": 1080},
        {"index": 1, "width": 1440, "height": 900},
    ]

    def make_bar(screen, width, mapped=True):
        return {
            "screen": screen,
            "edge": "bottom",
            "x": 0,
            "y": 1042,
            "width": width,
            "height": 38,
            "internal_window": {"id": 900 + screen, "width": width, "height": 38},
            "map_state": 2 if mapped else 0,
            "mapped": mapped,
        }

    def make_probe(desktop_geom=None, mapped=(True, True)):
        if desktop_geom is None:
            desktop_geom = {"x": 0, "y": 0, "width": 3360, "height": 1080}
        win = {
            "id": 500,
            "wm_type": "desktop",
            "net_wm_state": ["_NET_WM_STATE_BELOW"],
            "can_steal_focus": False,
            "geometry": desktop_geom,
        }
        return {
            "qtile": {
                "screens": screens,
                "widgets": ["sysbattery", "sysbattery"],
                "battery_widgets": [
                    {"class": "SysBattery", "screen": 0, "text": "BAT 85% CHG"},
                    {"class": "SysBattery", "screen": 1, "text": "BAT 85% CHG"},
                ],
                "bars": [
                    make_bar(0, 1920, mapped[0]),
                    make_bar(1, 1440, mapped[1]),
                ],
                "windows": [win],
            },
            "randr": {"monitors": monitors},
        }

    # desktop union coverage
    expect(
        "desktop union covers active monitor union",
        desktop_geometry_problems(make_probe()) == [],
    )
    partial = make_probe({"x": 0, "y": 0, "width": 1920, "height": 1080})
    expect(
        "partial desktop geometry fails union coverage",
        any("does not cover" in p for p in desktop_geometry_problems(partial)),
    )
    expect(
        "missing desktop geometry fails",
        any(
            "missing/invalid geometry" in p
            for p in desktop_geometry_problems(
                {
                    "qtile": {"windows": [{"id": 1, "wm_type": "desktop", "geometry": {}}]},
                    "randr": {"monitors": monitors},
                }
            )
        ),
    )

    # bar mapped state via check_screens (T15 auto-hide aware)
    with tempfile.TemporaryDirectory() as td:
        r = Report(Path(td) / "ev-pass")
        check_screens(r, make_probe(), None)
        expect("mapped bottom bars pass screens check", r.checks[-1]["status"] == "PASS")
        r_hidden = Report(Path(td) / "ev-hidden")
        check_screens(r_hidden, make_probe(mapped=(True, False)), None)
        expect(
            "auto-hide configured unmapped bar passes with hover reveal verified",
            r_hidden.checks[-1]["status"] == "PASS"
            and "auto-hidden bar" in r_hidden.checks[-1]["detail"],
        )
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        disabled_cfg = Path(td) / "config-no-autohide.py"
        disabled_cfg.write_text(
            cfg_src.replace('("auto_hide", True,', '("auto_hide", False,'),
            encoding="utf-8",
        )
        r2 = Report(Path(td) / "ev-fail")
        check_screens(r2, make_probe(mapped=(True, False)), None, disabled_cfg)
        expect(
            "unmapped bottom bar fails screens check when auto-hide disabled",
            r2.checks[-1]["status"] == "FAIL"
            and "not mapped/Viewable" in r2.checks[-1]["detail"],
        )
        broken_cfg = Path(td) / "config-broken-reveal.py"
        broken_cfg.write_text(
            cfg_src.replace("window.unhide()", "window.hide()"),
            encoding="utf-8",
        )
        r3 = Report(Path(td) / "ev-broken")
        check_screens(r3, make_probe(mapped=(True, False)), None, broken_cfg)
        expect(
            "auto-hide without reveal mechanism fails screens check",
            r3.checks[-1]["status"] == "FAIL"
            and "hover reveal verification failed" in r3.checks[-1]["detail"],
        )

    # battery checks (offline)
    upower_valid = """Device: /org/freedesktop/UPower/devices/battery_BAT0
  native-path:          BAT0
  power supply:         yes
  percentage:           85%
  state:                charging

Device: /org/freedesktop/UPower/devices/battery_BAT1
  native-path:          BAT1
  power supply:         yes
  percentage:           50%
  state:                discharging
"""
    expect("config defines SysBattery", "sysbattery" in config_battery_widget_names())
    expect(
        "valid single SysBattery + single BAT0 passes",
        battery_problems(make_probe(), upower_valid, 0, ["sysbattery"]) == [],
    )
    suffixed_probe = make_probe()
    suffixed_probe["qtile"]["widgets"] = ["sysbattery", "sysbattery_1"]
    expect(
        "suffixed SysBattery widgets one per screen pass",
        battery_problems(suffixed_probe, upower_valid, 0, ["sysbattery"]) == [],
    )
    dup_bar_probe = make_probe()
    dup_bar_probe["qtile"]["widgets"] = ["sysbattery", "sysbattery_1"]
    dup_bar_probe["qtile"]["battery_widgets"] = [
        {"class": "SysBattery", "screen": 0, "text": "BAT 85% CHG"},
        {"class": "SysBattery", "screen": 0, "text": "BAT 85% CHG"},
    ]
    expect(
        "duplicate SysBattery within one bar/screen fails",
        any(
            "duplicate sysbattery widgets on screen 0" in p
            for p in battery_problems(dup_bar_probe, upower_valid, 0, ["sysbattery"])
        ),
    )
    dup_upower = upower_valid + """
Device: /org/freedesktop/UPower/devices/battery_BAT0
  native-path:          BAT0
  percentage:           85%
  state:                charging
"""
    expect(
        "duplicate BAT0 fails",
        any(
            "duplicate BAT0" in p
            for p in battery_problems(make_probe(), dup_upower, 0, ["sysbattery"])
        ),
    )
    expect(
        "missing BAT0 fails",
        any(
            "BAT0 not listed" in p
            for p in battery_problems(
                make_probe(),
                "Device: /org/freedesktop/UPower/devices/battery_BAT1\n  native-path: BAT1\n",
                0,
                ["sysbattery"],
            )
        ),
    )
    missing_pct = upower_valid.replace("  percentage:           85%\n", "")
    expect(
        "missing BAT0 percentage fails",
        any(
            "missing percentage" in p
            for p in battery_problems(make_probe(), missing_pct, 0, ["sysbattery"])
        ),
    )
    missing_state = upower_valid.replace("  state:                charging\n", "", 1)
    expect(
        "missing BAT0 charging state fails",
        any(
            "missing state/charging" in p
            for p in battery_problems(make_probe(), missing_state, 0, ["sysbattery"])
        ),
    )
    bad_probe = make_probe()
    bad_probe["qtile"]["battery_widgets"][0]["text"] = "BAT --"
    expect(
        "BAT -- placeholder text fails",
        any(
            "placeholder/error text" in p
            for p in battery_problems(bad_probe, upower_valid, 0, ["sysbattery"])
        ),
    )
    expect(
        "UPowerError placeholder upower text fails",
        any(
            "placeholder/error text" in p
            for p in battery_problems(
                make_probe(), upower_valid + "\nUPowerError: dbus failed\n", 0, ["sysbattery"]
            )
        ),
    )
    dup_widget_probe = make_probe()
    dup_widget_probe["qtile"]["widgets"].append("sysbattery")
    dup_widget_probe["qtile"]["battery_widgets"].append(
        {"class": "SysBattery", "screen": 2, "text": "BAT 85% CHG"}
    )
    expect(
        "duplicate SysBattery widgets fail",
        any(
            "duplicate sysbattery" in p
            for p in battery_problems(dup_widget_probe, upower_valid, 0, ["sysbattery"])
        ),
    )
    old_probe = make_probe()
    old_probe["qtile"]["widgets"] = ["upowerwidget", "upowerwidget"]
    old_probe["qtile"]["battery_widgets"] = [
        {"class": "UPowerWidget", "screen": 0, "text": "UPowerError"},
        {"class": "UPowerWidget", "screen": 1, "text": "UPowerError"},
    ]
    expect(
        "old UPowerWidget placeholders fail",
        any(
            "not in list_widgets" in p
            for p in battery_problems(old_probe, upower_valid, 0, ["sysbattery"])
        ),
    )

    # Alt+Tab grid-size/menu assertions + skip when only one window
    expect("current switcher config passes grid/menu assertion", switcher_config_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        bad_sw = Path(td) / "switcher.py"
        bad_sw.write_text(
            "COLS = 5\nMAX_ROWS = 4\nMAX_ITEMS = 20\nTHUMB_WIDTH = 200\n"
            "THUMB_HEIGHT = 100\nLABEL_HEIGHT = 40\nITEM_HEIGHT = 140\nMARGIN = 8\n"
            "def x():\n    return PopupMenu()\n"
        )
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(
            "import switcher\n"
            "def _alt_tab_next(qtile):\n    switcher.next(qtile)\n"
            "def _alt_tab_previous(qtile):\n    switcher.previous(qtile)\n"
            "keys = [Key([mod], \"Tab\", lazy.function(_alt_tab_next)), "
            "Key([mod, \"shift\"], \"Tab\", lazy.function(_alt_tab_previous))]\n"
        )
        prob = switcher_config_problems(switcher_path=bad_sw, config_path=bad_cfg)
        expect(
            "bad grid constants/popup menu fail assertion",
            any("COLS" in p for p in prob) and any("PopupMenu" in p for p in prob),
        )
    expect(
        "valid 5-item grid geometry passes",
        switcher_geometry_problems(width=904, height=376, n_items=5) == [],
    )
    expect(
        "wrong popup width/height fails grid geometry",
        bool(switcher_geometry_problems(width=500, height=300, n_items=5)),
    )
    expect(
        "candidate count above MAX_ITEMS fails",
        any(
            "grid capacity" in p
            for p in switcher_geometry_problems(width=904, height=376, n_items=13)
        ),
    )

    class FakeClient:
        def call(self, name, *args):
            if name == "windows":
                return [{"id": 101, "minimized": False}]
            if name == "eval":
                expr = args[0] if args else ""
                if "current_group" in expr:
                    return "'1'"
                if "current_window" in expr:
                    return "101"
                if "get_wm_type" in expr:
                    return "[]"
                return "None"
            if name == "internal_windows":
                return []
            raise RuntimeError(f"unexpected call {name}")

    with tempfile.TemporaryDirectory() as td:
        r = Report(Path(td) / "ev-alt")
        behavior_alt_tab(r, FakeClient(), Path(td) / "ev-alt")
        expect(
            "alt-tab skips cleanly with one window",
            r.checks[-1]["status"] == "SKIP"
            and "needs >=2 real windows" in r.checks[-1]["detail"],
        )

    # Parity feature static coverage (T15/T23/T25/T30/T31/T21)
    expect("current floating pill bar layout passes", bar_layout_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            "class FloatingPillBar(bar.Bar):",
            "class FloatingPillBar(object):",
        ).replace(
            "        _groupbox(),\n        gap1,\n        _dock_widget(),\n        TaskList(**TASKLIST),",
            "        TaskList(**TASKLIST),\n        gap1,\n        _dock_widget(),\n        _groupbox(),",
        )
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = bar_layout_problems(bad_cfg)
        expect(
            "bad bar pill/workspaces-left layout fails",
            any("FloatingPillBar" in p for p in prob)
            and any("workspaces/groupbox" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            "        _status_notifier(),\n        _network(),\n        _volume_widget(),\n        _battery(),\n        widget.Clock(",
            "        widget.Clock(\n"
            "            format=\"%I:%M %p\\n%m/%d/%Y\",\n"
            "            font=FONT,\n"
            "            fontsize=9,\n"
            "            background=TRANSPARENT,\n"
            "            foreground=FG,\n"
            "            padding=6,\n"
            "            update_interval=1,\n"
            "        ),\n"
            "        _status_notifier(),\n"
            "        _network(),\n"
            "        _volume_widget(),\n"
            "        _battery(),",
        )
        assert mutated != cfg_src, "network/clock mutation did not apply"
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = bar_layout_problems(bad_cfg)
        expect(
            "clock not-last network layout fails",
            any("Clock must be last" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        mutated = cfg_src.replace("        _network(),\n", "", 1).replace(
            "class SysNetwork(", "class SysNetworkDisabled(", 1
        )
        assert mutated != cfg_src, "network removal mutation did not apply"
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = bar_layout_problems(bad_cfg)
        expect(
            "missing network widget fails",
            any("_network()" in p for p in prob)
            and any("SysNetwork" in p for p in prob),
        )

    expect(
        "current pill geometry config passes",
        pill_geometry_config_problems() == [],
    )
    pill_defaults = _class_defaults(
        (REPO / "config.py").read_text(encoding="utf-8"),
        "FloatingPillBar",
        attr_name="EXTRA_DEFAULTS",
    )
    base_pill = pill_layout(
        1920, 100, 200, 120,
        padding=pill_defaults.get("pill_padding_x", 14),
        gap=pill_defaults.get("pill_gap", 22),
        inset_x=pill_defaults.get("pill_inset_x", 12),
    )
    expect(
        "valid pill geometry fixture passes",
        pill_geometry_problems(base_pill) == [],
    )
    bad_left = dict(base_pill)
    bad_left["left_x"] = base_pill["pill_x"] + 8
    bad_right = dict(base_pill)
    bad_right["right_x"] = (
        base_pill["pill_x"] + base_pill["pill_w"] - 8 - base_pill["right_w"]
    )
    expect(
        "pill left/right padding <14 fails",
        any("left padding" in p for p in pill_geometry_problems(bad_left))
        and any("right padding" in p for p in pill_geometry_problems(bad_right)),
    )
    off_center = dict(base_pill)
    for key in ("pill_x", "left_x", "center_x", "right_x"):
        off_center[key] += 8
    expect(
        "off-center pill fails",
        any("not centered" in p for p in pill_geometry_problems(off_center)),
    )
    overlap_pill = dict(base_pill)
    overlap_pill["center_x"] = overlap_pill["left_x"] + overlap_pill["left_w"] - 10
    expect(
        "overlapping pill clusters fail",
        any("overlap" in p for p in pill_geometry_problems(overlap_pill)),
    )
    too_wide = dict(base_pill)
    too_wide["pill_w"] = too_wide["length"] - 2 * too_wide["inset_x"] + 10
    expect(
        "pill width beyond inset bounds fails",
        any("width rule" in p for p in pill_geometry_problems(too_wide)),
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        bad_pad = Path(td) / "config.py"
        bad_pad.write_text(
            cfg_src.replace('("pill_padding_x", 14,', '("pill_padding_x", 10,'),
            encoding="utf-8",
        )
        prob = pill_geometry_config_problems(bad_pad)
        expect(
            "bad pill_padding_x<14 config fixture fails",
            any("pill_padding_x" in p for p in prob),
        )

    expect("current Super+Tab + XF86 OSD bindings pass", task_view_binding_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            '    Key(["mod4"], "Tab", lazy.function(_task_view)),\n', ""
        ).replace(
            '    Key([], "XF86MonBrightnessUp", lazy.function(_osd_brightness, 5)),\n', ""
        )
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = task_view_binding_problems(bad_cfg)
        expect(
            "missing Super+Tab or OSD XF86 binding fails",
            any("mod4" in p for p in prob)
            and any("XF86MonBrightnessUp" in p for p in prob),
        )

    expect("current dock hover preview defaults pass", hover_preview_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        mutated = dock_src.replace(
            '("preview_delay", 0.5, "Hover delay before showing a window preview, seconds."),',
            '("preview_delay", 1.5, "Hover delay before showing a window preview, seconds."),',
        ).replace(
            '        ("preview_height", 120, "Window preview popup height in pixels."),\n', ""
        )
        bad_dock = Path(td) / "dock.py"
        bad_dock.write_text(mutated, encoding="utf-8")
        prob = hover_preview_problems(bad_dock)
        expect(
            "bad hover preview defaults fail",
            any("preview_delay" in p for p in prob)
            and any("preview_height" in p for p in prob),
        )

    expect(
        "current config effective hover_scale=1.45 passes",
        config_hover_scale_problems() == [],
    )
    expect(
        "effective hover scale clamp fixture",
        abs(effective_hover_scale(1.30, 200.0) - 1.45) < 1e-9
        and abs(effective_hover_scale(1.0, 0.0) - 1.0) < 1e-9
        and abs(effective_hover_scale(1.30, 0.0) - 1.30) < 1e-9,
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        bad_hover_cfg = Path(td) / "config.py"
        bad_hover_cfg.write_text(
            cfg_src.replace(
                "            hover_scale=1.30,\n",
                "            hover_scale=1.0,\n            animation_ms=0,\n",
                1,
            ),
            encoding="utf-8",
        )
        prob = config_hover_scale_problems(bad_hover_cfg)
        expect(
            "bad config hover_scale with animation disabled fails effective 1.45",
            any("effective" in p and "1.45" in p for p in prob),
        )
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        bad_hover_dock = Path(td) / "dock.py"
        bad_hover_dock.write_text(
            dock_src.replace(
                "if duration > 0.0 and scale < 1.45:",
                "if False:",
            ),
            encoding="utf-8",
        )
        prob = config_hover_scale_problems(dock_path=bad_hover_dock)
        expect(
            "bad dock hover 1.45 clamp fixture fails",
            any("1.45 clamp" in p for p in prob),
        )

    expect("current gtk.css warm dark theme passes", gtk_theme_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        css_src = (REPO / "configs/gtk-3.0/gtk.css").read_text(encoding="utf-8")
        mutated = css_src.replace("@define-color bg_base #1a1714;\n", "")
        mutated = mutated.replace("messagedialog", "msgdlg")
        bad_css = Path(td) / "gtk.css"
        bad_css.write_text(mutated, encoding="utf-8")
        prob = gtk_theme_problems(bad_css)
        expect(
            "gtk.css missing warm token/dialog selector fails",
            any("bg_base" in p for p in prob)
            and any("messagedialog" in p for p in prob),
        )

    expect("current rofi quick-actions mode passes", quick_actions_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        rconf_src = (REPO / "configs/rofi/config.rasi").read_text(encoding="utf-8")
        bad_rconf = Path(td) / "config.rasi"
        bad_rconf.write_text(
            rconf_src.replace(",quick-actions", ""),
            encoding="utf-8",
        )
        qa_src = (REPO / "configs/rofi/scripts/quick-actions.sh").read_text(encoding="utf-8")
        bad_script = Path(td) / "quick-actions.sh"
        bad_script.write_text(qa_src.replace("ast.parse(", "compile("), encoding="utf-8")
        bad_script.chmod(0o755)
        prob = quick_actions_problems(bad_rconf, bad_script)
        expect(
            "quick-actions missing mode/safe calc fails",
            any("quick-actions" in p for p in prob)
            and any("ast.parse" in p for p in prob),
        )

    expect(
        "current unified PowerToys Run launcher passes",
        unified_launcher_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        rconf_src = (REPO / "configs/rofi/config.rasi").read_text(encoding="utf-8")
        bad_rconf = Path(td) / "config.rasi"
        bad_rconf.write_text(
            rconf_src.replace(
                "powertoys-run,drun,window,files",
                "drun,window,files",
            ),
            encoding="utf-8",
        )
        prob = unified_launcher_problems(
            bad_rconf, script_dir=REPO / "configs/rofi/scripts"
        )
        expect(
            "unified combi-modes missing powertoys-run fails",
            any("combi-modes" in p for p in prob),
        )
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        no_alt = Path(td) / "config-no-alt-space.py"
        no_alt.write_text(
            cfg_src.replace(
                '    Key([mod], "space", lazy.spawn("rofi -show combi")),\n', ""
            ),
            encoding="utf-8",
        )
        prob = unified_launcher_problems(config_path=no_alt)
        expect(
            "missing Alt+Space unified launcher fails",
            any("Alt+Space" in p for p in prob),
        )

    expect("deploy.sh maps osd.py", osd_deploy_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        dep_src = (REPO / "scripts/deploy.sh").read_text(encoding="utf-8")
        mutated = dep_src.replace('  "osd.py"\n', "").replace(
            '  ".config/qtile/osd.py"\n', ""
        )
        bad_dep = Path(td) / "deploy.sh"
        bad_dep.write_text(mutated, encoding="utf-8")
        prob = osd_deploy_problems(bad_dep)
        expect(
            "deploy.sh missing osd.py mapping fails",
            any("osd.py" in p for p in prob)
            and any("TARGETS" in p for p in prob),
        )

    expect(
        "current visual-smoke hover-preview hook passes",
        visual_smoke_preview_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        sm_src = (REPO / "scripts/visual-smoke.sh").read_text(encoding="utf-8")
        bad_sm = Path(td) / "visual-smoke.sh"
        bad_sm.write_text(
            sm_src.replace("\ncapture_hover_preview\n", "\n").replace(
                "sleep 0.65", "sleep 0.1"
            ),
            encoding="utf-8",
        )
        prob = visual_smoke_preview_problems(bad_sm)
        expect(
            "bad visual-smoke missing hover-preview call/wait fails",
            any("does not call capture_hover_preview" in p for p in prob)
            and any("preview_delay" in p for p in prob),
        )

    # PL8 regressions: T52/T53/T54/T57/T60/T61.
    expect("current Bsp default layout and Alt+v toggle pass", bsp_layout_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        bad_bsp = Path(td) / "config-columns.py"
        bad_bsp.write_text(
            cfg_src.replace("layout.Bsp(", "layout.Columns(", 1), encoding="utf-8"
        )
        expect(
            "non-Bsp default layout fails",
            any("layout.Bsp" in p for p in bsp_layout_problems(bad_bsp)),
        )
        no_v = Path(td) / "config-no-v.py"
        no_v.write_text(
            cfg_src.replace('    Key([mod], "v", lazy.layout.toggle_split()),\n', ""),
            encoding="utf-8",
        )
        expect(
            "missing Alt+v toggle_split binding fails",
            any("Alt+v" in p for p in bsp_layout_problems(no_v)),
        )

    expect("current workspace-filtered Alt+Tab passes", workspace_alt_tab_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        sw_src = (REPO / "switcher.py").read_text(encoding="utf-8")
        bad_sw = Path(td) / "switcher-no-filter.py"
        bad_sw.write_text(
            sw_src.replace(
                'getattr(win, "group", None) is not active_group',
                "True",
            ),
            encoding="utf-8",
        )
        expect(
            "Alt+Tab missing workspace filter fails",
            any("other-group" in p for p in workspace_alt_tab_problems(bad_sw)),
        )

    expect("current per-screen taskbar filter passes", per_screen_taskbar_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        bad_dock = Path(td) / "dock-all-groups.py"
        bad_dock.write_text(
            dock_src.replace(
                "source_groups = [active_group] if active_group is not None else groups",
                "source_groups = groups",
            ),
            encoding="utf-8",
        )
        expect(
            "taskbar missing per-screen active-group filter fails",
            any("active group" in p for p in per_screen_taskbar_problems(bad_dock)),
        )
        bad_hooks = Path(td) / "dock-no-setgroup.py"
        bad_hooks.write_text(
            dock_src.replace('            "setgroup",\n', ""),
            encoding="utf-8",
        )
        expect(
            "taskbar missing setgroup hook fails",
            any("setgroup" in p for p in per_screen_taskbar_problems(bad_hooks)),
        )

    expect("current paired workspace model passes", workspace_pair_problems() == [])
    expect(
        "current per-monitor Win+D and 12px strip pass",
        show_desktop_problems() == [],
        show_desktop_problems(),
    )
    expect(
        "current in-config pointer warp removal passes",
        pointer_warp_problems() == [],
    )
    expect(
        "current deterministic session display layout passes",
        display_session_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        no_pair = Path(td) / "config-no-pair.py"
        no_pair.write_text(
            cfg_src.replace(
                'for name in (base, base + "b")]',
                "for name in (base,)]",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "unpaired workspace groups fail",
            any(
                "paired Group list" in p
                for p in workspace_pair_problems(no_pair)
            ),
        )
        no_move = Path(td) / "config-no-move-monitor.py"
        no_move.write_text(
            cfg_src.replace(
                '    Key(["mod4", "shift"], "Left", '
                "lazy.function(_move_window_to_other_monitor, -1)),\n",
                "",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "missing Win+Shift+Left move-to-monitor binding fails",
            any(
                "Win+Shift+Left" in p
                for p in workspace_pair_problems(no_move)
            ),
        )
        no_pair_tab = Path(td) / "config-no-pair-tab.py"
        no_pair_tab.write_text(
            cfg_src.replace(
                '    Key(["mod4", mod], "Tab", lazy.function(_alt_tab_next_pair)),\n',
                "",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "missing Win+Alt+Tab pair switcher binding fails",
            any(
                "Win+Alt+Tab" in p
                for p in workspace_pair_problems(no_pair_tab)
            ),
        )
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        bad_dock = Path(td) / "dock-warp.py"
        bad_dock.write_text(
            dock_src.replace(
                "focus_func(win, warp=False)", "focus_func(win, True)", 1
            ),
            encoding="utf-8",
        )
        expect(
            "dock focus warp=True regression fails",
            any(
                "warp" in p
                for p in pointer_warp_problems(dock_path=bad_dock)
            ),
        )
        sw_src = (REPO / "switcher.py").read_text(encoding="utf-8")
        bad_sw = Path(td) / "switcher-warp.py"
        bad_sw.write_text(
            sw_src.replace(
                "group.focus(win, warp=False)", "group.focus(win, True)", 1
            ),
            encoding="utf-8",
        )
        expect(
            "switcher focus warp=True regression fails",
            any(
                "warp" in p
                for p in pointer_warp_problems(switcher_path=bad_sw)
            ),
        )
        bad_xprofile = Path(td) / "xprofile"
        bad_xprofile.write_text("# no display setup\n", encoding="utf-8")
        expect(
            "xprofile missing session-xrandr call fails",
            any(
                "xprofile" in p
                for p in display_session_problems(xprofile_path=bad_xprofile)
            ),
        )
        bad_script = Path(td) / "session-xrandr.sh"
        bad_script.write_text("#!/bin/sh\nxrandr --output eDP-1 --off\n", encoding="utf-8")
        bad_script.chmod(0o755)
        expect(
            "session-xrandr missing HDMI-2 primary/pos fails",
            any(
                "HDMI-2" in p
                for p in display_session_problems(script_path=bad_script)
            ),
        )
        bad_win_d = Path(td) / "config-win-d-current-group.py"
        bad_win_d.write_text(
            cfg_src.replace(
                "screen = _cursor_screen(qtile)",
                'screen = getattr(qtile, "current_screen", None)',
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "Win+D missing cursor monitor resolution fails",
            any(
                "cursor monitor" in p
                for p in show_desktop_problems(bad_win_d)
            ),
        )
        bad_width = Path(td) / "config-strip-width.py"
        bad_width.write_text(
            cfg_src.replace(
                "SHOW_DESKTOP_STRIP_WIDTH = 12",
                "SHOW_DESKTOP_STRIP_WIDTH = 24",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "show-desktop strip width 24 fails 12px parity",
            any(
                "12px" in p
                for p in show_desktop_problems(bad_width)
            ),
        )
        bad_prev = Path(td) / "config-win-d-no-prev-group.py"
        bad_prev.write_text(
            cfg_src.replace("prev_group, saved = record", "group, saved = record[0], record[1]", 1),
            encoding="utf-8",
        )
        expect(
            "Win+D missing previous group restore fails",
            any(
                "previous group" in p
                for p in show_desktop_problems(bad_prev)
            ),
        )
        bad_strip = Path(td) / "config-no-strip-in-bar.py"
        bad_strip.write_text(
            cfg_src.replace("        _show_desktop_strip(),\n", "", 1),
            encoding="utf-8",
        )
        expect(
            "show-desktop strip missing from _make_bar fails",
            any(
                "12px" in p
                for p in show_desktop_problems(bad_strip)
            ),
        )
        bad_edge = Path(td) / "config-strip-no-edge.py"
        bad_edge.write_text(
            cfg_src.replace(
                "edge_widgets = widgets[i_trail + 1:]",
                "edge_widgets = []",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "show-desktop strip missing screen-edge placement fails",
            any(
                "screen-edge" in p
                for p in show_desktop_problems(bad_edge)
            ),
        )

    expect(
        "current cursor-monitor Alt+Tab and all-monitor Win+Alt+Tab pass",
        cursor_monitor_alt_tab_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        bad_scope = Path(td) / "config-no-all-monitors.py"
        bad_scope.write_text(
            cfg_src.replace(
                "switcher.next(qtile, mru=_mru, all_monitors=True)",
                "switcher.next(qtile, mru=_mru, include_pair=True)",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "Win+Alt+Tab missing all-monitor scope fails",
            any(
                "all-monitor" in p
                for p in cursor_monitor_alt_tab_problems(config_path=bad_scope)
            ),
        )
        sw_src = (REPO / "switcher.py").read_text(encoding="utf-8")
        bad_ptr = Path(td) / "switcher-no-querypointer.py"
        bad_ptr.write_text(
            sw_src.replace("XQueryPointer", "XDisabledPointer"),
            encoding="utf-8",
        )
        expect(
            "missing QueryPointer cursor query fails",
            any(
                "QueryPointer" in p
                for p in cursor_monitor_alt_tab_problems(switcher_path=bad_ptr)
            ),
        )
        bad_union = Path(td) / "switcher-no-monitor-union.py"
        bad_union.write_text(
            sw_src.replace(
                "_all_monitor_groups(qtile, active_group)",
                "_pair_group_members(qtile, active_group)",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "missing all-monitor group union fails",
            any(
                "union" in p.lower()
                for p in cursor_monitor_alt_tab_problems(switcher_path=bad_union)
            ),
        )

    # Offline fake-screen runtime checks for the T75c pointer filter.
    try:
        spec = importlib.util.spec_from_file_location(
            "checks_switcher_offline", REPO / "switcher.py"
        )
        sw_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sw_mod)

        class FGroup:
            def __init__(self, name):
                self.name = name
                self.windows = []
                self.focus_history = []
                self.screen = None

        class FWindow:
            def __init__(self, name, group):
                self.name = name
                self.group = group
                self.wm_type = "normal"
                self.wid = 0
                self.floating = False
                self.minimized = False
                self.hidden = False
                group.windows.append(self)

            def get_wm_class(self):
                return ("fake", self.name)

            def get_wm_icon_name(self):
                return None

            def get_wm_type(self):
                return self.wm_type

        class FScreen:
            def __init__(self, x, width, group):
                self.x = x
                self.y = 0
                self.width = width
                self.height = 1080
                self.group = group

        class FQtile:
            def __init__(self):
                self.screens = [left_screen, right_screen]
                self.current_screen = left_screen
                self.current_group = left_group
                self.current_window = left_win
                self.groups = [left_group, right_group, other_group]
                self.groups_map = {
                    "left": left_group,
                    "right": right_group,
                    "other": other_group,
                }
                self.windows_map = {
                    id(left_win): left_win,
                    id(right_win): right_win,
                    id(other_win): other_win,
                }

        left_group = FGroup("left")
        right_group = FGroup("right")
        other_group = FGroup("other")
        left_win = FWindow("left-win", left_group)
        right_win = FWindow("right-win", right_group)
        other_win = FWindow("other-win", other_group)
        left_screen = FScreen(0, 1920, left_group)
        right_screen = FScreen(1920, 1440, right_group)
        left_group.screen = left_screen
        right_group.screen = right_screen
        q = FQtile()
        orig_query = sw_mod._pointer_root_xy
        try:
            sw_mod._pointer_root_xy = lambda: (2500, 500)
            right_got = sw_mod.ordered_candidates(
                q, current=left_win,
                mru=[left_win, right_win, other_win],
            )
            expect(
                "offline fake-screen cursor monitor selects right window",
                sw_mod._pointer_screen(q) is right_screen
                and right_got == [right_win],
                [w.name for w in right_got],
            )
            union_got = sw_mod.ordered_candidates(
                q, current=left_win,
                mru=[left_win, right_win, other_win], all_monitors=True,
            )
            expect(
                "offline fake-screen Win+Alt+Tab unions all monitor groups",
                union_got == [left_win, right_win]
                and other_win not in union_got,
                [w.name for w in union_got],
            )
            sw_mod._pointer_root_xy = lambda: (100, 100)
            left_got = sw_mod.ordered_candidates(
                q, current=left_win,
                mru=[left_win, right_win, other_win],
            )
            expect(
                "offline fake-screen cursor monitor selects left window",
                left_got == [left_win],
                [w.name for w in left_got],
            )
            sw_mod._pointer_root_xy = lambda: None
            q.current_screen = left_screen
            fallback_got = sw_mod.ordered_candidates(
                q, current=left_win,
                mru=[left_win, right_win, other_win],
            )
            expect(
                "offline fake-screen pointer query failure falls back",
                fallback_got == [left_win],
                [w.name for w in fallback_got],
            )
        finally:
            sw_mod._pointer_root_xy = orig_query
    except Exception as exc:
        expect("offline fake-screen switcher tests load", False, str(exc))

    expect("current taskbar stacking config passes", taskbar_stacking_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        no_restack = Path(td) / "config-no-taskbar-restack.py"
        no_restack.write_text(
            cfg_src.replace(
                "def _restack_taskbars(qtile):",
                "def _disabled_restack(qtile):",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "missing taskbar restack helper fails",
            any(
                "_restack_taskbars" in p
                for p in taskbar_stacking_problems(no_restack)
            ),
        )
    expect(
        "current taskbar stack plan behavior passes",
        taskbar_stack_behavior_problems() == [],
    )

    expect("current preview bar.screen clamp passes", preview_clamp_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        bad_clamp = Path(td) / "dock-clamp.py"
        bad_clamp.write_text(
            dock_src.replace(
                "screen = bar_screen if bar_screen is not None else current_screen",
                "screen = current_screen if current_screen is not None else bar_screen",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "preview clamping against current_screen instead of bar.screen fails",
            any(
                "bar.screen" in p
                for p in preview_clamp_problems(bad_clamp)
            ),
        )

    expect("current preview _preview_key order passes", preview_key_order_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        bad_key = Path(td) / "dock-key-order.py"
        bad_key.write_text(
            dock_src.replace(
                "            shown = self._show_preview(key)\n",
                "            self._preview_key = key\n"
                "            shown = self._show_preview(key)\n",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "preview latching _preview_key before show result fails",
            any(
                "_preview_key" in p
                for p in preview_key_order_problems(bad_key)
            ),
        )

    expect("current per-bar TaskList fallback passes", tasklist_fallback_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        bad_fallback = Path(td) / "config-dock-active.py"
        bad_fallback.write_text(
            cfg_src.replace(
                'if _bar_has_dock(getattr(self, "bar", None)):',
                "if _DOCK_ACTIVE:",
            ),
            encoding="utf-8",
        )
        expect(
            "global _DOCK_ACTIVE TaskList fallback fails",
            any("_DOCK_ACTIVE" in p for p in tasklist_fallback_problems(bad_fallback)),
        )

    expect("current GlazeWM rules/pause/Win+R pass", glazewm_rules_pause_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        no_winr = Path(td) / "config-no-winr.py"
        no_winr.write_text(
            cfg_src.replace('    Key(["mod4"], "r", lazy.spawn("rofi -show combi")),\n', ""),
            encoding="utf-8",
        )
        expect(
            "missing Win+R rofi spawn binding fails",
            any("Win+R" in p for p in glazewm_rules_pause_problems(no_winr)),
        )
        no_pause = Path(td) / "config-no-pause.py"
        no_pause.write_text(
            cfg_src.replace("    _WM_PAUSE_KEY,\n", "", 1),
            encoding="utf-8",
        )
        expect(
            "pause key missing from keys list fails",
            any("keys list" in p for p in glazewm_rules_pause_problems(no_pause)),
        )
        no_rules = Path(td) / "config-no-floats.py"
        no_rules.write_text(
            cfg_src.replace("        *_glazewm_ignore_float_rules(),\n", "", 1),
            encoding="utf-8",
        )
        expect(
            "missing GlazeWM ignore float_rules hook fails",
            any("float_rules" in p for p in glazewm_rules_pause_problems(no_rules)),
        )

    expect("current dock closeAll semantics pass", dock_close_all_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        no_ctrl = Path(td) / "dock-no-ctrl.py"
        no_ctrl.write_text(
            dock_src.replace(
                '        if item.kind != "volume" and self._ctrl_pressed():\n'
                "            self._cancel_item_windows(item)\n"
                "            return\n",
                "",
            ),
            encoding="utf-8",
        )
        expect(
            "missing Ctrl+left closeAll branch fails",
            any("Ctrl+left" in p for p in dock_close_all_problems(no_ctrl)),
        )
        one_window = Path(td) / "dock-one-window.py"
        one_window.write_text(
            dock_src.replace(
                '        elif item.kind in ("window", "app"):\n'
                "            self._close_all_taskbar_windows()\n",
                '        elif item.kind == "window":\n'
                "            if item.windows:\n"
                "                self._close_window(item.windows[0])\n"
                '        elif item.kind == "app":\n'
                "            for win in list(item.windows):\n"
                "                self._close_window(win)\n",
            ),
            encoding="utf-8",
        )
        expect(
            "middle click closing only one/first window fails",
            any("closeAll" in p for p in dock_close_all_problems(one_window)),
        )

    failed = results.count(False)
    print(f"self-test: {len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


def main():
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    state_base = Path(
        os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state"))
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        metavar="PATH",
        help="report.json path (default OUTDIR/report.json); report.md defaults next to it",
    )
    parser.add_argument("--md", metavar="PATH", help="report.md path")
    parser.add_argument(
        "--out-dir",
        metavar="DIR",
        help=f"output/evidence directory (default {state_base}/qtile-checks/{stamp})",
    )
    parser.add_argument(
        "--behavior",
        action="store_true",
        help="also run opt-in behavior checks (sends key/drag input, restores state)",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="run offline fake-data tests for desktop union, bar mapped state, battery and Alt+Tab grid assertions",
    )
    parser.add_argument("--ipc-retries", type=int, default=3, help="IPC status attempts (default 3)")
    parser.add_argument(
        "--ipc-retry-delay",
        type=float,
        default=5.0,
        help="seconds between IPC attempts (default 5)",
    )
    args = parser.parse_args()
    if args.self_test:
        return run_self_test()

    out_dir = Path(args.out_dir) if args.out_dir else state_base / "qtile-checks" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir = out_dir / "evidence"
    json_path = Path(args.json) if args.json else out_dir / "report.json"
    md_path = (
        Path(args.md)
        if args.md
        else (json_path.parent / "report.md" if args.json else out_dir / "report.md")
    )
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)

    report = Report(evidence_dir)
    display = os.environ.get("DISPLAY")
    live = bool(display)
    probe = None
    probe_ev = None

    check_syntax(report)
    if not live:
        report.add(
            "ipc",
            "SKIP",
            "DISPLAY is not set; cannot run qtile cmd-obj/status",
        )
        report.add("processes", "SKIP", "DISPLAY is not set; no live session")
        for name in ("screens", "groups", "battery", "font", "desktop"):
            report.add(name, "SKIP", "DISPLAY is not set; live-session check skipped")
        if args.behavior:
            for name in BEHAVIOR_CHECKS:
                report.add(name, "SKIP", "DISPLAY is not set; behavior check skipped")
        else:
            for name in BEHAVIOR_CHECKS:
                report.add(
                    name,
                    "SKIP",
                    "opt-in: pass --behavior to run mutating behavior checks",
                )
    else:
        check_processes(report)
        ipc_ok = check_ipc(report, args.ipc_retries, args.ipc_retry_delay)
        probe, probe_ev = run_probe(report)
        if probe is not None:
            check_screens(report, probe, probe_ev)
            check_groups(report, probe, probe_ev)
            check_battery(report, probe, probe_ev)
            check_desktop(report, probe, probe_ev)
        else:
            detail = (
                "qtile-probe.py failed; see evidence probe-error.txt"
                if probe_ev
                else "qtile-probe.py failed"
            )
            for name in ("screens", "groups", "battery", "desktop"):
                report.add(name, "FAIL", detail, [probe_ev] if probe_ev else None)
        check_font(report)
        if args.behavior:
            if probe is None:
                for name in BEHAVIOR_CHECKS:
                    report.add(
                        name,
                        "SKIP",
                        "qtile probe unavailable; behavior check skipped",
                    )
            else:
                run_behavior_checks(report, probe, evidence_dir)
        else:
            for name in BEHAVIOR_CHECKS:
                report.add(
                    name,
                    "SKIP",
                    "opt-in: pass --behavior to run mutating behavior checks",
                )
        if not ipc_ok and probe is not None:
            pass  # IPC verdict already recorded as FAIL

    counts = report.counts()
    overall = "FAIL" if counts["fail"] > 0 else "PASS"
    report_doc = {
        "generated_at": utc_now(),
        "display": display,
        "behavior_enabled": bool(args.behavior),
        "overall": overall,
        "counts": counts,
        "evidence_dir": str(evidence_dir),
        "json_path": str(json_path),
        "markdown_path": str(md_path),
        "checks": report.checks,
    }
    json_path.write_text(json.dumps(report_doc, indent=2, sort_keys=True, default=str) + "\n")
    write_markdown(md_path, report_doc)
    print(f"overall: {overall} (pass={counts['pass']} fail={counts['fail']} skip={counts['skip']})")
    print(f"report: {json_path}")
    print(f"markdown: {md_path}")
    print(f"evidence: {evidence_dir}")
    return 1 if counts["fail"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())

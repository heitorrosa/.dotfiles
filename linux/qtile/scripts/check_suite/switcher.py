"""Alt+Tab switcher config, geometry, layout and animation checks."""
import ast
import importlib.util
import math
import re
import sys
from pathlib import Path
from types import SimpleNamespace

from .common import REPO
from .helpers import _config_module, _source_function


SWITCHER_GRID_SPEC = {
    "COLS": 4,
    "MAX_ROWS": 3,
    "CARD_WIDTH": 320,
    "CARD_HEIGHT": 220,
    "CARD_GAP": 16,
    "CARD_PAD": 8,
    "CARD_RADIUS": 14,
    "LABEL_HEIGHT": 40,
    "MARGIN": 16,
}


def parse_switcher_constants(switcher_path=None):
    path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    wanted = set(SWITCHER_GRID_SPEC) | {"MAX_ITEMS", "THUMB_WIDTH", "THUMB_HEIGHT"}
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
    defaults = dict(SWITCHER_GRID_SPEC)
    cols = constants.get("COLS", defaults["COLS"])
    max_rows = constants.get("MAX_ROWS", defaults["MAX_ROWS"])
    card_w = constants.get("CARD_WIDTH", defaults["CARD_WIDTH"])
    card_h = constants.get("CARD_HEIGHT", defaults["CARD_HEIGHT"])
    card_pad = constants.get("CARD_PAD", defaults["CARD_PAD"])
    label_h = constants.get("LABEL_HEIGHT", defaults["LABEL_HEIGHT"])
    if constants.get("MAX_ITEMS") != cols * max_rows:
        problems.append(
            f"switcher MAX_ITEMS={constants.get('MAX_ITEMS')!r} != COLS*MAX_ROWS={cols * max_rows}"
        )
    if constants.get("THUMB_WIDTH") != card_w - 2 * card_pad:
        problems.append(
            f"switcher THUMB_WIDTH={constants.get('THUMB_WIDTH')!r} != CARD_WIDTH-2*CARD_PAD={card_w - 2 * card_pad}"
        )
    if constants.get("THUMB_HEIGHT") != card_h - label_h - 2 * card_pad:
        problems.append(
            f"switcher THUMB_HEIGHT={constants.get('THUMB_HEIGHT')!r} != CARD_HEIGHT-LABEL_HEIGHT-2*CARD_PAD={card_h - label_h - 2 * card_pad}"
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
    for token, label in (
        ("def layout_geometry(", "card layout geometry function"),
        ("def card_rects(", "card rect layout function"),
        ("def hit_test(", "card hit-test function"),
        ("def hover_at(", "mouse hover selection"),
        ("def mouse_press(", "mouse button press handling"),
        ("def mouse_release(", "mouse button release handling"),
        ("def process_button_click(", "popup button-press routing"),
        ("def process_pointer_motion(", "popup pointer-motion routing"),
    ):
        if token not in sw_src:
            problems.append(f"switcher.py missing {label} ({token})")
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
    return problems


def switcher_geometry_problems(width=None, height=None, n_items=None, switcher_path=None):
    problems = []
    constants = parse_switcher_constants(switcher_path)
    defaults = SWITCHER_GRID_SPEC
    cols_max = constants.get("COLS", defaults["COLS"])
    rows_max = constants.get("MAX_ROWS", defaults["MAX_ROWS"])
    max_items = constants.get("MAX_ITEMS", cols_max * rows_max)
    card_w = constants.get("CARD_WIDTH", defaults["CARD_WIDTH"])
    card_h = constants.get("CARD_HEIGHT", defaults["CARD_HEIGHT"])
    gap = constants.get("CARD_GAP", defaults["CARD_GAP"])
    margin = constants.get("MARGIN", defaults["MARGIN"])

    def as_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def span(count, unit):
        return count * unit + (count - 1) * gap if count else 0

    def fit(inner, unit, limit):
        if unit <= 0 or gap < 0 or limit < 1 or unit + gap <= 0:
            return None
        count = (inner + gap) // (unit + gap)
        if count < 1 or count > limit or span(count, unit) != inner:
            return None
        return count

    parsed_w = as_int(width) if width is not None else None
    parsed_h = as_int(height) if height is not None else None
    if width is not None and parsed_w is None:
        problems.append(f"popup width invalid: {width!r}")
    if height is not None and parsed_h is None:
        problems.append(f"popup height invalid: {height!r}")
    if parsed_w is not None:
        if fit(parsed_w - margin * 2, card_w, cols_max) is None:
            problems.append(
                f"popup width {parsed_w} != margin*2 + cols*{card_w} + (cols-1)*{gap} (cols<= {cols_max})"
            )
    if parsed_h is not None:
        if fit(parsed_h - margin * 2, card_h, rows_max) is None:
            problems.append(
                f"popup height {parsed_h} != margin*2 + rows*{card_h} + (rows-1)*{gap} (rows<= {rows_max})"
            )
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
                expected_w = margin * 2 + span(cols, card_w)
                expected_h = margin * 2 + span(rows, card_h)
                if parsed_w is not None and parsed_w != expected_w:
                    problems.append(
                        f"popup width {parsed_w} != expected {expected_w} for {n} item(s) ({cols} cols)"
                    )
                if parsed_h is not None and parsed_h != expected_h:
                    problems.append(
                        f"popup height {parsed_h} != expected {expected_h} for {n} item(s) ({rows} rows)"
                    )
    return problems


def switcher_layout_problems(switcher_path=None):
    """Exercise the pure card layout, hit-test and mouse selection in switcher.py."""
    problems = []
    path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    try:
        spec = importlib.util.spec_from_file_location(
            "checks_switcher_layout", path
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:
        return [f"cannot import switcher.py: {exc}"]
    try:
        geo = mod.layout_geometry(5)
        want_cols = min(mod.COLS, 5)
        want_rows = (5 + want_cols - 1) // want_cols
        if (geo["cols"], geo["rows"]) != (want_cols, want_rows):
            problems.append(
                f"layout_geometry(5) grid {geo['cols']}x{geo['rows']} "
                f"!= {want_cols}x{want_rows}"
            )
        expected_w = (
            mod.MARGIN * 2
            + want_cols * mod.CARD_WIDTH
            + (want_cols - 1) * mod.CARD_GAP
        )
        expected_h = (
            mod.MARGIN * 2
            + want_rows * mod.CARD_HEIGHT
            + (want_rows - 1) * mod.CARD_GAP
        )
        if (geo["width"], geo["height"]) != (expected_w, expected_h):
            problems.append(
                f"layout_geometry(5) size {geo['width']}x{geo['height']} "
                f"!= {expected_w}x{expected_h}"
            )
        if mod.layout_geometry(5, max_width=1000)["cols"] != 2:
            problems.append(
                "layout_geometry does not shrink columns on a narrow screen"
            )
        rects = mod.card_rects(5, geo)
        if len(rects) != 5:
            problems.append(f"card_rects(5) returned {len(rects)} rects")
        if rects[0] != (
            mod.MARGIN,
            mod.MARGIN,
            mod.CARD_WIDTH,
            mod.CARD_HEIGHT,
        ):
            problems.append(f"first card rect {rects[0]!r} wrong")
        if mod.hit_test(rects, mod.MARGIN + 1, mod.MARGIN + 1) != 0:
            problems.append("hit_test misses a point inside card 0")
        if (
            mod.hit_test(
                rects,
                mod.MARGIN + mod.CARD_WIDTH + mod.CARD_GAP // 2,
                mod.MARGIN + 1,
            )
            is not None
        ):
            problems.append("hit_test hits the gap between cards")
        if mod.hit_test(rects, -5, -5) is not None:
            problems.append("hit_test hits a point outside the popup")
    except Exception as exc:
        problems.append(f"layout check raised: {exc}")

    # Wrap-around cycling, hover selection and click routing on a bare object.
    try:
        class _Pop:
            finalized = False
            _killed = False

            def draw(self):
                pass

        class _Ctl:
            pass

        probe = object.__new__(mod.Switcher)
        probe.candidates = [object(), object(), object()]
        probe.index = 0
        probe._geometry = mod.layout_geometry(3)
        probe._items = [
            {"controls": [_Ctl()], "surface": _Ctl()} for _ in range(3)
        ]
        probe.popup = _Pop()
        probe._pressed_index = None
        probe._fallback_active = False
        committed = []
        probe.commit = lambda qtile=None: committed.append(probe.index) or True
        probe._advance(1)
        if probe.index != 1:
            problems.append("_advance(1) did not move to card 1")
        probe._advance(-2)
        if probe.index != 2:
            problems.append("_advance(-2) did not wrap to card 2")
        # Card order must be row-major by y, not whatever order a layout dict
        # happens to iterate in, or the hover assertion silently flips.
        rects = sorted(
            mod.card_rects(3, probe._geometry), key=lambda rect: (rect[1], rect[0])
        )
        if probe.hover_at(rects[0][0] + 2, rects[0][1] + 2) is not True:
            problems.append("hover_at did not select card 0")
        if probe.index != 0 or not probe._items[0]["surface"]._highlight:
            problems.append("hover selection not applied")
        if probe.hover_at(rects[0][0] + 2, rects[0][1] + 2) is not False:
            problems.append("hover_at re-selected the same card")
        if probe.mouse_press(rects[1][0] + 2, rects[1][1] + 2, 1) is not True:
            problems.append("mouse_press did not consume a left click on a card")
        if probe.mouse_release(rects[1][0] + 2, rects[1][1] + 2, 1) is not True:
            problems.append("mouse_release did not consume the matching release")
        if committed != [1]:
            problems.append(f"click committed {committed!r} != [1]")
        probe.mouse_press(rects[1][0] + 2, rects[1][1] + 2, 1)
        probe.mouse_release(rects[2][0] + 2, rects[2][1] + 2, 1)
        if committed != [1]:
            problems.append("release off the pressed card still committed")
        if probe.mouse_press(0, 0, 5) is not True or probe.index != 2:
            problems.append("wheel down did not advance the selection")
        if probe.mouse_press(0, 0, 4) is not True or probe.index != 1:
            problems.append("wheel up did not reverse the selection")
    except Exception as exc:
        problems.append(f"mouse check raised: {exc}")

    # Real SwitcherPopup routing into a real Switcher, widget layer faked.
    if mod.SwitcherPopup is not None and mod.PopupGridLayout is not None:
        base = mod.PopupGridLayout
        originals = (
            base.process_button_click,
            base.process_button_release,
            base.process_pointer_motion,
        )
        base_calls = []

        def _fake_click(self, x, y, button):
            base_calls.append(("click", x, y, button))

        def _fake_release(self, x, y, button):
            base_calls.append(("release", x, y, button))

        def _fake_motion(self, x, y):
            base_calls.append(("motion", x, y))

        orig_focus = mod.focus_window
        focused = []
        try:
            base.process_button_click = _fake_click
            base.process_button_release = _fake_release
            base.process_pointer_motion = _fake_motion
            mod.focus_window = lambda qtile, win: focused.append(win) or True

            class _Popup(mod.SwitcherPopup):
                finalized = False
                _killed = False

                def __init__(self):
                    self._switcher = None

            s = mod.Switcher()
            s.qtile = object()
            s.candidates = [object(), object(), object()]
            s._geometry = mod.layout_geometry(3)
            s.index = 0
            popup = _Popup()
            popup._switcher = s
            popup.draw = lambda: None
            s.popup = popup

            def _cleanup():
                popup._killed = True

            s._cleanup = _cleanup
            rects = mod.card_rects(3, s._geometry)
            c0 = (rects[0][0] + 2, rects[0][1] + 2)
            c1 = (rects[1][0] + 2, rects[1][1] + 2)
            c2 = (rects[2][0] + 2, rects[2][1] + 2)
            popup.process_button_click(*c1, 1)
            if s._pressed_index != 1 or s.index != 1:
                problems.append("popup press did not select card 1")
            popup.process_pointer_motion(*c2)
            if s.index != 2 or not base_calls or base_calls[-1][0] != "motion":
                problems.append("popup motion did not hover card 2")
            popup.process_button_release(*c1, 1)
            if focused != [s.candidates[1]]:
                problems.append(
                    f"release committed {focused!r} instead of the pressed card"
                )
            focused[:] = []
            popup._killed = False
            popup.process_button_click(*c1, 1)
            popup.process_button_release(*c2, 1)
            if focused:
                problems.append("release off the pressed card still committed")
            popup._killed = False
            popup.process_button_release(*c0, 1)
            if focused != [s.candidates[0]]:
                problems.append("release without press did not commit the card")
            if not base_calls or base_calls[-1][0] != "release":
                problems.append("release without press was not passed to the widget")
            popup._killed = False
            s.index = 0
            popup.process_button_click(*c1, 4)
            if s.index != 2:
                problems.append("popup wheel down did not advance")
            popup.process_button_click(*c1, 5)
            if s.index != 0:
                problems.append("popup wheel up did not reverse")
        except Exception as exc:
            problems.append(f"popup mouse routing check raised: {exc}")
        finally:
            mod.focus_window = orig_focus
            (
                base.process_button_click,
                base.process_button_release,
                base.process_pointer_motion,
            ) = originals

    # focus_window: cross-screen/group restore, raise, hidden group.
    try:

        class _Group:
            def __init__(self, name, screen=None):
                self.name = name
                self.screen = screen
                self.focused = []

            def focus(self, win, warp=True):
                self.focused.append((win, warp))

        class _Screen:
            def __init__(self, index):
                self.index = index
                self.shown = []

            def set_group(self, group, save_prev=True, warp=True):
                self.shown.append(group)
                group.screen = self

        class _Win:
            def __init__(self, group, minimized=False, hidden=False, floating=False):
                self.group = group
                self.minimized = minimized
                self.hidden = hidden
                self.floating = floating
                self.raised = 0
                self.unhidden = 0

            def unhide(self):
                self.unhidden += 1

            def bring_to_front(self):
                self.raised += 1

        class _Qtile:
            def __init__(self, screens):
                self.screens = screens
                self.current_screen = screens[0]
                self.focused_screens = []

            def focus_screen(self, index, warp=True):
                self.focused_screens.append((index, warp))
                self.current_screen = self.screens[index]

        s0, s1 = _Screen(0), _Screen(1)
        qt = _Qtile([s0, s1])
        g1 = _Group("1", s1)
        win = _Win(g1, minimized=True, hidden=True, floating=True)
        if not mod.focus_window(qt, win):
            problems.append("focus_window failed")
        if qt.focused_screens != [(1, False)]:
            problems.append("focus_window did not switch to the window's screen")
        if win.minimized or win.unhidden != 1 or win.raised != 1:
            problems.append("focus_window did not restore/raise the window")
        if g1.focused != [(win, True)]:
            problems.append("focus_window did not focus the window")
        g2 = _Group("2")
        win2 = _Win(g2)
        qt2 = _Qtile([s0, s1])
        if not mod.focus_window(qt2, win2) or s0.shown != [g2]:
            problems.append("focus_window did not show a hidden group")
        g3 = _Group("3", s0)
        win3 = _Win(g3)
        if not mod.focus_window(qt2, win3) or qt2.focused_screens:
            problems.append("focus_window switched screens for a same-screen group")
        if mod.focus_window(qt2, None):
            problems.append("focus_window(None) succeeded")
    except Exception as exc:
        problems.append(f"focus_window check raised: {exc}")
    return problems


def switcher_animation_problems(switcher_path=None):
    """Exercise S4 enter/exit/highlight tweens on fake frames and a fake clock."""
    problems = []
    path = Path(switcher_path) if switcher_path else REPO / "switcher.py"
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    try:
        spec = importlib.util.spec_from_file_location(
            "checks_switcher_animation", path
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as exc:
        return [f"cannot import switcher.py: {exc}"]

    class _Ctl:
        def __init__(self):
            self.offsetx = self.offsety = 0
            self.width = self.height = 0
            self.placed = False
            self._highlight = False

    class _PopupWin:
        opacity = 1.0

    class _Popup:
        finalized = False
        _killed = False

        def __init__(self):
            self.popup = type("Base", (), {"win": _PopupWin()})()
            self.draws = 0

        def draw(self):
            self.draws += 1

        def kill(self):
            self._killed = True

    class _Handle:
        def __init__(self, delay, callback):
            self.delay = delay
            self.callback = callback
            self.cancelled = False
            self.fired = False

        def cancel(self):
            self.cancelled = True

    class _Qtile:
        def __init__(self):
            self.timers = []

        def call_later(self, delay, callback):
            handle = _Handle(delay, callback)
            self.timers.append(handle)
            return handle

    clock = [0.0]
    real_ms = mod.ui_tween.monotonic_ms
    real_scale = mod.ui_tween.ANIMATION_SCALE
    mod.ui_tween.monotonic_ms = lambda: clock[0]
    try:
        def make():
            qtile = _Qtile()
            popup = _Popup()
            s = mod.Switcher()
            s.qtile = qtile
            s.popup = popup
            s.candidates = [object(), object(), object()]
            s._geometry = mod.layout_geometry(3)
            s._items = []
            for _ in range(3):
                controls = [_Ctl(), _Ctl(), _Ctl(), _Ctl()]
                s._items.append(
                    {
                        "win": object(),
                        "surface": controls[0],
                        "thumb": controls[1],
                        "icon": controls[2],
                        "title": controls[3],
                        "controls": controls,
                    }
                )
            return s, qtile, popup

        def fire(qtile):
            pending = [t for t in qtile.timers if not t.cancelled and not t.fired]
            if not pending:
                return False
            handle = pending[-1]
            handle.fired = True
            clock[0] += handle.delay * 1000.0
            handle.callback()
            return True

        # Enter: 150 ms fade+scale from 0.96/0 to 1/1, monotonic, then at rest.
        s, qtile, popup = make()
        s._start_enter()
        s._apply_selection()
        enter = [(s._anim_scale, s._anim_opacity)]
        while fire(qtile):
            enter.append((s._anim_scale, s._anim_opacity))
        scales = [frame[0] for frame in enter]
        opacities = [frame[1] for frame in enter]
        if not (
            len(enter) > 2
            and enter[0] == (mod.SWITCHER_ENTER_SCALE, 0.0)
            and scales == sorted(scales)
            and opacities == sorted(opacities)
            and enter[-1] == (1.0, 1.0)
        ):
            problems.append(f"enter not monotonic 0.96/0 -> 1/1: {enter}")
        rects = mod.card_rects(3, s._geometry)
        if s.card_rects() != rects:
            problems.append("at rest card_rects differs from layout_geometry")
        for i, rect in enumerate(rects):
            if mod.hit_test(s.card_rects(), rect[0] + 2, rect[1] + 2) != i:
                problems.append(f"hit_test misses final card {i}")
            surface = s._items[i]["surface"]
            if (surface.offsetx, surface.offsety) != (
                int(round(rect[0])),
                int(round(rect[1])),
            ):
                problems.append(f"surface {i} not placed on its hit rect")

        # Mid-enter: hit_test must agree with the scaled frame that is drawn.
        s, qtile, popup = make()
        s._start_enter()
        s._apply_selection()
        fire(qtile)
        drawn = s.card_rects()
        if drawn == rects:
            problems.append("enter frame did not scale the card rects")
        for i, rect in enumerate(drawn):
            cx, cy = rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0
            if mod.hit_test(drawn, cx, cy) != i:
                problems.append(f"hit_test disagrees with enter frame for card {i}")
            surface = s._items[i]["surface"]
            if (surface.offsetx, surface.offsety) != (
                int(round(rect[0])),
                int(round(rect[1])),
            ):
                problems.append(f"surface {i} not placed on the scaled frame")

        # Highlight: 80 ms tween of the border rect from card 0 to card 2.
        s, qtile, popup = make()
        s._apply_selection()
        s.index = 2
        s._apply_selection()
        highlight = [tuple(s._highlight_rect)]
        while fire(qtile):
            highlight.append(tuple(s._highlight_rect))
        if not (
            len(highlight) > 2
            and highlight[0] == tuple(rects[0])
            and highlight[-1] == tuple(rects[2])
            and all(a[0] <= b[0] for a, b in zip(highlight, highlight[1:]))
            and s._items[2]["surface"]._highlight is True
            and s._items[0]["surface"]._highlight is False
        ):
            problems.append(
                f"highlight tween 0->2 not monotonic: {highlight[:2]}..{highlight[-1]}"
            )

        # Exit: 90 ms fade out, popup stays mapped until the last frame.
        s, qtile, popup = make()
        s._apply_selection()
        s._begin_exit()
        if popup._killed or s.is_open:
            problems.append("exit did not start as a still-mapped, closing popup")
        exit_frames = []
        mapped = []
        while fire(qtile):
            mapped.append(not popup._killed)
            if not popup._killed:
                exit_frames.append((s._anim_scale, s._anim_opacity))
        if not exit_frames or not all(mapped[:-1]) or mapped[-1]:
            problems.append("exit did not keep the popup mapped until the end")
        if not popup._killed or s.popup is not None:
            problems.append("exit did not unmap the popup at the end")
        if [f[0] for f in exit_frames] != sorted(
            [f[0] for f in exit_frames], reverse=True
        ) or [f[1] for f in exit_frames] != sorted(
            [f[1] for f in exit_frames], reverse=True
        ):
            problems.append(f"exit not monotonic: {exit_frames}")

        # ANIMATION_SCALE=0: enter and exit snap in one step, no timers.
        mod.ui_tween.ANIMATION_SCALE = 0
        s, qtile, popup = make()
        s._apply_selection()
        s._start_enter()
        if (s._anim_scale, s._anim_opacity) != (1.0, 1.0) or qtile.timers:
            problems.append("scale 0 enter did not snap in one step")
        s._begin_exit()
        if not popup._killed or s.popup is not None:
            problems.append("scale 0 exit did not snap to unmapped")
    except Exception as exc:
        problems.append(f"animation check raised: {exc}")
    finally:
        mod.ui_tween.monotonic_ms = real_ms
        mod.ui_tween.ANIMATION_SCALE = real_scale
    return problems


def switcher_grab_release_problems(config_path=None):
    """T73: the popup never swallows the release of an active Qtile drag grab."""
    try:
        cfg = _config_module(config_path)
    except Exception as exc:
        return [f"cannot import config.py offline: {exc}"]
    sw_mod = getattr(cfg, "switcher", None)
    if sw_mod is None or not hasattr(sw_mod, "Switcher"):
        return ["config.py has no switcher module"]
    problems = []
    sw = sw_mod.Switcher()
    sw.popup = SimpleNamespace(finalized=False, _killed=False)
    sw.candidates = ["a", "b"]
    sw.index = 0
    sw._pressed_index = 0
    sw.qtile = SimpleNamespace(_drag=(0, 0, 0, 0, []))
    if sw.mouse_release(5, 5, 1) is not False:
        problems.append("mouse_release consumed a Button1 release during a drag")
    if sw._pressed_index is not None:
        problems.append("mouse_release kept the pressed card during a drag")
    sw.qtile = SimpleNamespace(_drag=None)
    if sw.mouse_release(5, 5, 2) is not False:
        problems.append("mouse_release consumed a non-left button")
    return problems

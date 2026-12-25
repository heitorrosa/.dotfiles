"""Offline --self-test suite."""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .bar import (
    bar_autohide_behavior_problems,
    bar_layout_problems,
    bar_poll_problems,
    config_hover_scale_problems,
    fullscreen_bar_problems,
    fullscreen_layout_problems,
    hover_falloff_problems,
    pill_geometry_config_problems,
    pill_geometry_problems,
    pill_hidden_draw_problems,
    pill_shape_cover_problems,
)
from .behavior import behavior_alt_tab
from .common import BAR_CONFIG, REPO, Report
from .desktop import (
    desktop_geometry_problems,
    display_session_problems,
    pointer_warp_problems,
    screen_ruler_problems,
    show_desktop_problems,
    visual_smoke_preview_problems,
)
from .dock import (
    dock_close_all_problems,
    hover_preview_problems,
    per_screen_taskbar_problems,
    preview_clamp_problems,
    preview_key_order_problems,
    preview_strip_behavior_problems,
    preview_strip_problems,
    task_view_binding_problems,
    taskbar_stack_behavior_problems,
    taskbar_stacking_problems,
    tasklist_fallback_problems,
    thumbnail_reuse_behavior_problems,
    thumbnail_reuse_problems,
    widget_popup_problems,
)
from .flyouts import (
    battery_flyout_problems,
    flyout_framework_problems,
    network_flyout_problems,
    volume_flyout_problems,
)
from .grid import (
    bsp_layout_problems,
    cursor_monitor_alt_tab_problems,
    workspace_alt_tab_problems,
    workspace_pair_problems,
    workspace_switch_independence_problems,
)
from .helpers import _class_defaults, _config_module, _source_function
from .live import check_screens
from .logic import effective_hover_scale, pill_layout
from .source_guards import (
    ACP_MIC_SRC,
    ICON_THEME_CONSUMERS,
    WIREPLUMBER_NAMES_SRC,
    battery_problems,
    browser_dark_mode_problems,
    config_battery_widget_names,
    glazewm_keybind_parity_problems,
    glazewm_rules_pause_problems,
    gtk_theme_problems,
    icon_theme_consistency_problems,
    osd_deploy_problems,
    quick_actions_problems,
    unified_launcher_problems,
    wallpaper_theme_problems,
    wireplumber_deploy_problems,
)
from .switcher import (
    switcher_animation_problems,
    switcher_config_problems,
    switcher_geometry_problems,
    switcher_grab_release_problems,
    switcher_layout_problems,
)
from .tray import (
    tray_click_problems,
    tray_filter_behavior_problems,
    tray_filter_problems,
    tray_focus_problems,
    tray_overflow_problems,
)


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
            "height": 44,
            "internal_window": {"id": 900 + screen, "width": width, "height": 44},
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
            "auto-hide configured unmapped bar passes screens check",
            r_hidden.checks[-1]["status"] == "PASS"
            and "auto-hidden bar" in r_hidden.checks[-1]["detail"],
        )
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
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
            cfg_src.replace('("auto_hide", True,', '("auto_hide", "yes",'),
            encoding="utf-8",
        )
        r3 = Report(Path(td) / "ev-broken")
        check_screens(r3, make_probe(mapped=(True, False)), None, broken_cfg)
        expect(
            "invalid auto-hide default fails screens check",
            r3.checks[-1]["status"] == "FAIL"
            and "T15 auto-hide disabled/failed" in r3.checks[-1]["detail"],
        )
        # T127b: a stale config snapshot is a distinct problem, while a fresh
        # config keeps the strict auto_hide/reveal assertions.
        r4 = Report(Path(td) / "ev-fresh-strict")
        check_screens(
            r4, make_probe(mapped=(True, False)), None, disabled_cfg, disabled_cfg
        )
        expect(
            "fresh config keeps strict auto_hide assertion",
            r4.checks[-1]["status"] == "FAIL"
            and "auto_hide=False != True" in r4.checks[-1]["detail"]
            and "stale config snapshot" not in r4.checks[-1]["detail"],
        )
        stale_cfg = Path(td) / "config-stale.py"
        stale_cfg.write_text(
            cfg_src.replace('("auto_hide", True,', '("auto_hide", False,').replace(
                "window.unhide()", "window.hide()"
            ),
            encoding="utf-8",
        )
        old = (REPO / "config.py").stat().st_mtime - 3600
        os.utime(stale_cfg, (old, old))
        r5 = Report(Path(td) / "ev-stale")
        check_screens(
            r5, make_probe(mapped=(True, False)), None, stale_cfg, REPO / "config.py"
        )
        stale_detail = r5.checks[-1]["detail"]
        expect(
            "stale config snapshot is a distinct problem",
            r5.checks[-1]["status"] == "FAIL"
            and "stale config snapshot" in stale_detail
            and "auto_hide=False != True" not in stale_detail,
        )
        stale_evidence = json.loads(Path(r5.checks[-1]["evidence"][0]).read_text())
        recorded = stale_evidence["bar_auto_hide"]["config_snapshot"]["checked"]
        expect(
            "screens evidence records config path and mtime/hash",
            recorded["path"] == str(stale_cfg)
            and bool(recorded["mtime"])
            and recorded["sha256"] == hashlib.sha256(stale_cfg.read_bytes()).hexdigest(),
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
            "COLS = 5\nMAX_ROWS = 4\nMAX_ITEMS = 20\nCARD_WIDTH = 300\n"
            "CARD_HEIGHT = 200\nCARD_GAP = 10\nCARD_PAD = 6\nCARD_RADIUS = 12\n"
            "LABEL_HEIGHT = 40\nTHUMB_WIDTH = 200\nTHUMB_HEIGHT = 100\n"
            "MARGIN = 8\n"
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
        switcher_geometry_problems(width=1360, height=488, n_items=5) == [],
    )
    expect(
        "wrong popup width/height fails grid geometry",
        bool(switcher_geometry_problems(width=500, height=300, n_items=5)),
    )
    expect(
        "candidate count above MAX_ITEMS fails",
        any(
            "grid capacity" in p
            for p in switcher_geometry_problems(width=1360, height=488, n_items=13)
        ),
    )
    expect(
        "switcher card layout/hit-test/mouse selection passes",
        switcher_layout_problems() == [],
    )
    expect(
        "switcher enter/exit/highlight animation passes",
        switcher_animation_problems() == [],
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

    # battery full state: 100% counts as full even when AC is offline
    import ui.battery as ui_battery
    full_offline = ui_battery._battery_summary(
        [{"name": "BAT0", "capacity": 100, "status": "full"}], False
    )
    expect(
        "battery at 100% with AC offline is full, not discharging",
        full_offline["status"] == "full"
        and ui_battery._battery_status_line(full_offline) == "Full",
        (full_offline["status"], ui_battery._battery_status_line(full_offline)),
    )

    # Parity feature static coverage (T15/T23/T25/T30/T31/T21)
    expect("current floating pill bar layout passes", bar_layout_problems() == [])
    expect("current volume flyout v2 source passes", volume_flyout_problems() == [])
    expect("current battery flyout v2 source passes", battery_flyout_problems() == [])
    expect("current network flyout source passes", network_flyout_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        volume_src = (REPO / "ui/volume.py").read_text(encoding="utf-8")
        bad_cfg = Path(td) / "config.py"
        bad_volume = Path(td) / "volume.py"
        bad_cfg.write_text(cfg_src, encoding="utf-8")
        bad_volume.write_text(
            volume_src.replace("set-sink-input-volume", "set-sink-volume"),
            encoding="utf-8",
        )
        prob = volume_flyout_problems(bad_cfg, bad_volume)
        expect(
            "volume flyout without per-app mixer fails",
            any("set-sink-input-volume" in p for p in prob),
        )
        battery_src = (REPO / "ui/battery.py").read_text(encoding="utf-8")
        bad_battery = Path(td) / "battery.py"
        bad_battery.write_text(
            battery_src.replace(
                "    def calculate_length(self):\n"
                "        if not self._present():\n"
                "            return 0\n",
                "    def calculate_length(self):\n",
                1,
            ),
            encoding="utf-8",
        )
        prob = battery_flyout_problems(battery_path=bad_battery)
        expect(
            "battery flyout without no-battery hide fails",
            any("calculate_length" in p for p in prob),
        )
        bad_battery.write_text(
            battery_src.replace("energy_now", "energy_gone"),
            encoding="utf-8",
        )
        prob = battery_flyout_problems(battery_path=bad_battery)
        expect(
            "battery flyout without multi-battery energy sum fails",
            any("energy_now" in p for p in prob),
        )
        network_src = (REPO / "ui/network.py").read_text(encoding="utf-8")
        bad_network = Path(td) / "network.py"
        bad_network.write_text(
            network_src.replace(
                "class SysNetwork(widget_base.InLoopPollText):",
                "class SysNetwork(widget_base.InLoopPollText):\n"
                "    def button_press(self, x, y, button):\n"
                "        return _show_network_popup(self)\n",
                1,
            ),
            encoding="utf-8",
        )
        prob = network_flyout_problems(network_path=bad_network)
        expect(
            "network flyout reopened from the bar button fails",
            any("button_press" in p for p in prob),
        )
        bad_network.write_text(
            network_src.replace("fe80", "fe00"),
            encoding="utf-8",
        )
        prob = network_flyout_problems(network_path=bad_network)
        expect(
            "network flyout without link-local IPv6 filter fails",
            any("link-local" in p for p in prob),
        )
        # wifi action: an unknown radio state refreshes, it never toggles
        ok, detail = False, ""
        try:
            sys.path.insert(0, str(REPO))
            import ui.network as ui_network

            ok = ui_network._network_action_self_test() is True
            detail = "self-test returned False"
        except Exception as exc:  # pragma: no cover - import/self-test failure
            detail = str(exc)
        finally:
            try:
                sys.path.remove(str(REPO))
            except ValueError:
                pass
        expect(
            "wifi toggle from unknown radio is refresh-only",
            ok,
            "" if ok else detail,
        )
        ui_flyout_src = (REPO / "ui/flyout.py").read_text(encoding="utf-8")
        ui_geometry_src = (REPO / "ui/geometry.py").read_text(encoding="utf-8")
        bad_ui = {"flyout": ui_flyout_src, "geometry": ui_geometry_src}
        bad_ui["flyout"] = ui_flyout_src.replace("_active_flyout = self", "pass", 1)
        prob = flyout_framework_problems(cfg_src, bad_ui)
        expect(
            "flyout not registered in _active_flyout fails",
            any("register" in p for p in prob),
        )
        bad_ui["flyout"] = ui_flyout_src.replace(
            "    def poll_tick(self):\n"
            "        if not self.is_open():\n"
            "            return False\n",
            "    def poll_tick(self):\n",
            1,
        )
        prob = flyout_framework_problems(cfg_src, bad_ui)
        expect(
            "flyout still polling after close fails",
            any("closed" in p for p in prob),
        )
        bad_ui["flyout"] = ui_flyout_src
        bad_cfg.write_text(
            cfg_src.replace(
                "    if active is not None:\n"
                "        _close_active_flyout()\n",
                "",
                1,
            ),
            encoding="utf-8",
        )
        prob = volume_flyout_problems(bad_cfg)
        expect(
            "flyout bypassing the shared cross-close fails",
            any("cross-close" in p for p in prob),
        )
    expect(
        "battery bar widget heuristic ignores flyout classes",
        config_battery_widget_names() == ["sysbattery"],
    )
    expect("current event-driven bar auto-hide passes", bar_poll_problems() == [])
    expect("bar auto-hide behavior passes", bar_autohide_behavior_problems() == [])
    expect("fullscreen bar hide passes", fullscreen_bar_problems() == [])
    expect(
        "switcher drag release invariant passes",
        switcher_grab_release_problems() == [],
    )
    expect("pill hidden draw wrap passes", pill_hidden_draw_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        bad_clock = Path(td) / "config-clock-fast.py"
        bad_clock.write_text(
            cfg_src.replace(
                "        padding=6,\n        update_interval=60,\n    )",
                "        padding=6,\n        update_interval=1,\n    )",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "1s clock polling fails T107 check",
            any(
                "Clock update_interval" in p
                for p in bar_poll_problems(bad_clock)
            ),
        )
        bad_pointer = Path(td) / "config-pointer-poll.py"
        bad_pointer.write_text(
            cfg_src.replace(
                "    def process_pointer_leave(self, x, y):",
                "    def _update_auto_hide(self):\n"
                "        self.qtile.core.get_mouse_position()\n\n"
                "    def process_pointer_leave(self, x, y):",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "pointer polling in FloatingPillBar fails",
            any(
                "polls the pointer" in p
                for p in bar_poll_problems(bad_pointer)
            ),
        )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            "class FloatingPillBar(bar.Bar):",
            "class FloatingPillBar(object):",
        ).replace(
            "        _groupbox(),\n        gap1,\n        _dock_widget(),\n        TaskList(**TASKLIST),",
            "        TaskList(**TASKLIST),\n        gap1,\n        _dock_widget(),\n        _groupbox(),",
        )
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = bar_layout_problems(bar_path=bad_cfg)
        expect(
            "bad bar pill/workspaces-left layout fails",
            any("FloatingPillBar" in p for p in prob)
            and any("workspaces/groupbox" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            "        _status_notifier(),\n        _volume_widget(),\n        _battery(),\n        clock,\n",
            "        clock,\n        _status_notifier(),\n        _volume_widget(),\n        _battery(),\n",
            1,
        )
        expect("clock/right-cluster mutation applied", mutated != cfg_src)
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = bar_layout_problems(bad_cfg)
        expect(
            "clock not-last right-cluster layout fails",
            any("Clock must be last" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        # nm-tray owns the network applet now; re-adding the built-in widget
        # must be the mutation that fails.
        mutated = cfg_src.replace(
            "        _volume_widget(),\n",
            "        _network(),\n        _volume_widget(),\n",
            1,
        )
        expect("network reintroduction mutation applied", mutated != cfg_src)
        bad_cfg = Path(td) / "config.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = bar_layout_problems(bad_cfg)
        expect(
            "reintroduced network widget fails",
            any("_network()" in p for p in prob),
        )

    expect(
        "current widget popup removal passes",
        widget_popup_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            "        padding=6,\n        update_interval=60,\n    )",
            "        padding=6,\n        update_interval=60,\n"
            "        mouse_callbacks={\"Button1\": lambda: _toggle_gsimplecal(clock)},\n"
            "    )",
            1,
        )
        expect("clock popup mutation applied", mutated != cfg_src)
        bad_cfg = Path(td) / "config-clock-popup.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = widget_popup_problems(bad_cfg)
        expect(
            "clock popup callback fails",
            any("Clock" in p for p in prob),
        )
    expect(
        "current tray mic filter checks pass",
        tray_filter_problems() == [],
    )
    expect(
        "current tray filter behavior passes",
        tray_filter_behavior_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        tray_src = (REPO / "ui/tray.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            'TRAY_HIDE_PATTERNS = ("mic", "microphone", "audio-input", "audioinput")',
            "TRAY_HIDE_PATTERNS = ()",
            1,
        )
        expect("tray hide pattern mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-no-filter.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_filter_problems(tray_path=bad_tray)
        expect(
            "empty tray hide patterns fail",
            any("TRAY_HIDE_PATTERNS" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            "return TrayStatusNotifier(",
            "return extra.StatusNotifier(",
            1,
        )
        expect("tray notifier mutation applied", mutated != cfg_src)
        bad_cfg = Path(td) / "config-unfiltered-tray.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = tray_filter_problems(bad_cfg)
        expect(
            "unfiltered tray statusnotifier wiring fails",
            any("TrayStatusNotifier" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            'TRAY_HIDE_PATTERNS = ("mic", "microphone", "audio-input", "audioinput")',
            'TRAY_HIDE_PATTERNS = ("no-such-tray-icon",)',
            1,
        )
        expect("tray behavior pattern mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-wrong-pattern.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_filter_behavior_problems(tray_path=bad_tray)
        expect(
            "mic tray behavior without mic pattern fails",
            any("hide filter" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            "    def calculate_length(self):",
            "    def _show_overflow_menu(self):\n        pass\n\n"
            "    def calculate_length(self):",
            1,
        )
        expect("tray overflow mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-overflow.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_filter_problems(tray_path=bad_tray)
        expect(
            "leftover tray overflow menu fails",
            any("_show_overflow_menu" in p for p in prob),
        )

    expect(
        "current tray click forwarding passes",
        tray_click_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        tray_src = (REPO / "ui/tray.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            '3: ("context_menu", ("call_context_menu", "call_secondary_activate")),',
            '3: ("activate", ("call_activate",)),',
            1,
        )
        expect("tray click route mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-no-context.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_click_problems(tray_path=bad_tray)
        expect(
            "right click without ContextMenu fails",
            any("ContextMenu" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        tray_src = (REPO / "ui/tray.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            "_tray_forward_click",
            "_forward_click_disabled",
            -1,
        )
        expect("tray button press mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-no-click.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_filter_problems(tray_path=bad_tray)
        expect(
            "tray without click forwarding fails",
            any("forward" in p for p in prob),
        )

    focus_problems = tray_focus_problems()
    expect(
        "current tray app focus follow passes",
        focus_problems == [],
        "; ".join(focus_problems[:2]),
    )
    with tempfile.TemporaryDirectory() as td:
        tray_src = (REPO / "ui/tray.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            "                _tray_focus_app(self, icon)",
            "                pass",
            -1,
        )
        expect("tray focus mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-no-focus.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_focus_problems(tray_path=bad_tray)
        expect(
            "tray click without focus follow fails",
            any("focus" in p for p in prob),
        )

    overflow = tray_overflow_problems()
    expect(
        "current tray overflow and reorder checks pass",
        overflow == [],
        "; ".join(overflow[:2]),
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        mutated = cfg_src.replace(
            "max_visible=TRAY_MAX_VISIBLE,",
            "",
            1,
        )
        expect("tray cap wiring mutation applied", mutated != cfg_src)
        bad_cfg = Path(td) / "config-tray-uncapped.py"
        bad_cfg.write_text(mutated, encoding="utf-8")
        prob = tray_overflow_problems(bad_cfg)
        expect(
            "tray without the visible cap fails",
            any("max_visible" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        tray_src = (REPO / "ui/tray.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            "    return shown[: cap - 1], shown[cap - 1 :]",
            "    return shown, []",
            1,
        )
        expect("tray cap mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-uncapped.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_overflow_problems(tray_path=bad_tray)
        expect(
            "tray cap that keeps every icon fails",
            any("chevron slot" in p for p in prob),
        )

    with tempfile.TemporaryDirectory() as td:
        tray_src = (REPO / "ui/tray.py").read_text(encoding="utf-8")
        mutated = tray_src.replace(
            "_tray_save_order(self.order_path, self._tray_order)",
            "pass",
            1,
        )
        expect("tray order save mutation applied", mutated != tray_src)
        bad_tray = Path(td) / "tray-no-order-save.py"
        bad_tray.write_text(mutated, encoding="utf-8")
        prob = tray_overflow_problems(tray_path=bad_tray)
        expect(
            "tray reorder without persistence fails",
            any("persist" in p for p in prob),
        )

    expect(
        "current pill geometry config passes",
        pill_geometry_config_problems() == [],
    )
    shape_problems = pill_shape_cover_problems()
    expect(
        "pill shape rows cover the drawn rounded rect",
        shape_problems == [],
        "; ".join(shape_problems[:2]),
    )
    pill_defaults = _class_defaults(
        BAR_CONFIG.read_text(encoding="utf-8"),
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
        "current config hover_scale honored passes",
        config_hover_scale_problems() == [],
    )
    expect(
        "effective hover scale honors configured value",
        abs(effective_hover_scale(1.30, 200.0) - 1.30) < 1e-9
        and abs(effective_hover_scale(1.45, 200.0) - 1.45) < 1e-9
        and abs(effective_hover_scale(1.0, 0.0) - 1.0) < 1e-9,
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
        bad_hover_cfg = Path(td) / "config.py"
        bad_hover_cfg.write_text(
            cfg_src.replace(
                "            hover_scale=1.45,\n",
                "            hover_scale=0.0,\n",
                1,
            ),
            encoding="utf-8",
        )
        prob = config_hover_scale_problems(bad_hover_cfg)
        expect(
            "bad config hover_scale=0 fails configured-scale check",
            any("does not honor" in p for p in prob),
        )
        bad_size_cfg = Path(td) / "config_size.py"
        bad_size_cfg.write_text(
            cfg_src.replace("            icon_size=20,\n", "            icon_size=30,\n", 1),
            encoding="utf-8",
        )
        prob = config_hover_scale_problems(bad_size_cfg)
        expect(
            "bad config dock icon_size=30 fails pinned-metrics check",
            any("icon_size" in p for p in prob),
        )
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        bad_hover_dock = Path(td) / "dock.py"
        bad_hover_dock.write_text(
            dock_src.replace(
                "    def _effective_hover_scale(self):\n",
                "    def _effective_hover_scale(self):\n        return 1.45\n",
                1,
            ),
            encoding="utf-8",
        )
        prob = config_hover_scale_problems(dock_path=bad_hover_dock)
        expect(
            "bad dock forced 1.45 hover fixture fails",
            any("does not honor" in p for p in prob),
        )

    expect("current dock cosine hover falloff passes", hover_falloff_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        bad_falloff_dock = Path(td) / "dock.py"
        bad_falloff_dock.write_text(
            "def _hover_falloff_self_test():\n    return False\n", encoding="utf-8"
        )
        prob = hover_falloff_problems(bad_falloff_dock)
        expect(
            "bad dock hover falloff fixture fails",
            any("did not return True" in p for p in prob),
        )

    expect("current screen ruler passes", screen_ruler_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        bad_ruler = Path(td) / "screen_ruler.py"
        bad_ruler.write_text(
            "def _self_test():\n    return False\n", encoding="utf-8"
        )
        prob = screen_ruler_problems(bad_ruler)
        expect(
            "bad screen ruler fixture fails",
            any("did not return True" in p for p in prob),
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
        settings_src = (REPO / "configs/gtk-3.0/settings.ini").read_text(encoding="utf-8")
        bad_settings = Path(td) / "settings.ini"
        bad_settings.write_text(
            settings_src.replace(
                "gtk-icon-theme-name=Adwaita", "gtk-icon-theme-name=Papirus-Dark", 1
            ),
            encoding="utf-8",
        )
        prob = gtk_theme_problems(settings_path=bad_settings)
        expect(
            "gtk settings.ini with uninstalled Papirus-Dark icons fails",
            any("Adwaita" in p for p in prob),
        )

    expect(
        "current icon theme consumers all select Adwaita",
        icon_theme_consistency_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel, _pattern in ICON_THEME_CONSUMERS:
            src = (REPO / rel).read_text(encoding="utf-8")
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(src, encoding="utf-8")
        rofi = root / "configs/rofi/config.rasi"
        rofi.write_text(
            rofi.read_text(encoding="utf-8").replace(
                'icon-theme: "Adwaita"', 'icon-theme: "Papirus-Dark"', 1
            ),
            encoding="utf-8",
        )
        prob = icon_theme_consistency_problems(root)
        expect(
            "rofi back on Papirus-Dark icons fails the all-consumers check",
            any("rofi/config.rasi" in p for p in prob),
        )
        xset = root / "configs/xsettingsd/xsettingsd.conf"
        xset.write_text(
            xset.read_text(encoding="utf-8").replace(
                'Net/IconThemeName "Adwaita"', 'Net/IconThemeName "elementary"', 1
            ),
            encoding="utf-8",
        )
        prob = icon_theme_consistency_problems(root)
        expect(
            "xsettingsd back on elementary icons fails the all-consumers check",
            any("elementary" in p for p in prob),
        )

    expect(
        "T88 Thorium browser + dark mode wiring passes",
        browser_dark_mode_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        dock_src = (REPO / "dock.py").read_text(encoding="utf-8")
        bad_dock = Path(td) / "dock.py"
        bad_dock.write_text(
            dock_src.replace(
                '"launch": ["thorium-browser-avx2"]', '"launch": ["firefox"]'
            ),
            encoding="utf-8",
        )
        prob = browser_dark_mode_problems(dock_path=bad_dock)
        expect(
            "T88 browser pin back on firefox fails",
            any("thorium-browser-avx2" in p for p in prob)
            and any("launches firefox" in p for p in prob),
        )
        gtk4_src = (REPO / "configs/gtk-4.0/settings.ini").read_text(encoding="utf-8")
        bad_gtk4 = Path(td) / "settings.ini"
        bad_gtk4.write_text(
            gtk4_src.replace(
                "gtk-application-prefer-dark-theme=1",
                "gtk-application-prefer-dark-theme=0",
            ),
            encoding="utf-8",
        )
        prob = browser_dark_mode_problems(gtk4_path=bad_gtk4)
        expect(
            "T88 gtk-4.0 light preference fails",
            any("prefer dark" in p for p in prob),
        )
        xprofile_src = (REPO / "configs/xprofile").read_text(encoding="utf-8")
        bad_xprofile = Path(td) / "xprofile"
        bad_xprofile.write_text(
            xprofile_src.replace("GTK_THEME=adw-gtk3-dark", "GTK_THEME=Adwaita-dark"),
            encoding="utf-8",
        )
        prob = browser_dark_mode_problems(xprofile_path=bad_xprofile)
        expect(
            "T88 xprofile back on Adwaita-dark fails",
            any("GTK_THEME=adw-gtk3-dark" in p for p in prob),
        )
        deploy_src = (REPO / "scripts/deploy.sh").read_text(encoding="utf-8")
        bad_deploy = Path(td) / "deploy.sh"
        bad_deploy.write_text(
            deploy_src.replace("thunar.desktop", "pcmanfm-qt.desktop"),
            encoding="utf-8",
        )
        prob = browser_dark_mode_problems(deploy_path=bad_deploy)
        expect(
            "T88 deploy without thunar directory handler fails",
            any("thunar.desktop" in p for p in prob),
        )

    expect(
        "T57 wallpaper theme state and accent wiring passes",
        wallpaper_theme_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        cfg = _config_module()
        image = base / "chosen image.png"
        image.write_bytes(b"png")
        state = base / "current"
        state.write_text(str(image) + "\n", encoding="utf-8")
        expect(
            "wallpaper state file selects the chosen readable image",
            cfg._resolve_wallpaper(state) == str(image),
        )
        for label, content in (
            ("missing image", str(base / "gone.png") + "\n"),
            ("empty state", "\n"),
            ("directory image", str(base) + "\n"),
        ):
            state.write_text(content, encoding="utf-8")
            expect(
                f"wallpaper falls back when state has {label}",
                cfg._resolve_wallpaper(state) == cfg.WALLPAPER,
            )
        expect(
            "wallpaper falls back when state file is missing",
            cfg._resolve_wallpaper(base / "absent-state") == cfg.WALLPAPER,
        )
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        bad_cfg = base / "config.py"
        bad_cfg.write_text(
            cfg_src.replace(
                "_spawn([\"feh\", \"--no-fehbg\", \"--bg-fill\", _resolve_wallpaper()])",
                "_spawn([\"feh\", \"--no-fehbg\", \"--bg-fill\", WALLPAPER])",
                1,
            ),
            encoding="utf-8",
        )
        prob = wallpaper_theme_problems(config_path=bad_cfg)
        expect(
            "repaint ignoring the theme state fails",
            any("resolve" in p for p in prob),
        )
        xprofile_src = (REPO / "configs/xprofile").read_text(encoding="utf-8")
        bad_xprofile = base / "xprofile"
        bad_xprofile.write_text(
            xprofile_src.replace("wallpaper-theme/current", "wallpaper-theme/old"),
            encoding="utf-8",
        )
        prob = wallpaper_theme_problems(xprofile_path=bad_xprofile)
        expect(
            "xprofile ignoring the theme state fails",
            any("wallpaper-theme/current" in p for p in prob),
        )
        colors = base / "qtile_colors.py"
        colors.write_text('ACCENT_WALLPAPER = "#907797"\n', encoding="utf-8")
        expect(
            "valid generated ACCENT_WALLPAPER is parsed",
            cfg._load_wallpaper_accent(colors) == "#907797",
        )
        for bad in ("907797", "#12345", "#1234567", "#12g456", "#123456; x"):
            colors.write_text(f'ACCENT_WALLPAPER = "{bad}"\n', encoding="utf-8")
            expect(
                f"invalid ACCENT_WALLPAPER rejected: {bad}",
                cfg._load_wallpaper_accent(colors) == cfg.ACCENT_DEFAULT,
            )
        expect(
            "missing generated accent uses warm default",
            cfg._load_wallpaper_accent(base / "absent-colors.py") == "#d2b48c",
        )
        fixture_roles = {
            "BG": "#112233",
            "FG": "#223344",
            "FG_DIM": "#334455",
            "FG_MUTED": "#445566",
            "ACCENT": "#556677",
            "SEL": "#667788",
            "HOVER": "#778899",
            "HAIR": "#8899aa",
            "BORDER": "#99aabb",
            "CURSOR": "#aabbcc",
        }
        fixture_colors = [
            f'WALLPAPER_{role} = "{value}"\n'
            for role, value in fixture_roles.items()
        ]
        fixture_colors.append('ACCENT_WALLPAPER = "#556677"\n')
        fixture_colors.extend(
            f'WALLPAPER_COLOR{i} = "#{i:02x}{(i + 1):02x}{(i + 2):02x}"\n'
            for i in range(16)
        )
        fixture_home = base / "fixture-home"
        fixture_file = fixture_home / ".cache/wallpaper-theme/qtile_colors.py"
        fixture_file.parent.mkdir(parents=True)
        fixture_file.write_text("".join(fixture_colors), encoding="utf-8")
        loaded = cfg._load_wallpaper_palette(fixture_file)
        expect(
            "fixture wallpaper theme loads every WALLPAPER_* role",
            all(loaded[role] == value for role, value in fixture_roles.items())
            and loaded["COLOR15"] == "#0f1011",
        )
        probe = """import config
expected = {
    "BAR_BG": "#112233", "FG": "#223344", "FG_DIM": "#334455",
    "FG_MUTED": "#445566", "ACCENT": "#556677", "SEL": "#667788",
    "HOVER": "#778899", "HAIR": "#8899aa", "BORDER": "#99aabb",
    "CURSOR": "#aabbcc",
}
assert config.WALLPAPER_THEME_LOADED is True
for name, value in expected.items():
    assert getattr(config, name) == value, (name, getattr(config, name), value)
assert config.PILL_BG == "#112233ee"
assert config.DANGER == "#d25a4e"
assert config.ANSI_COLORS[1] == "#010203"
assert config.WALLPAPER_PALETTE["COLOR15"] == "#0f1011"
ui_bar = config.ui_bar
assert ui_bar.BAR_BG == "#112233" and ui_bar.PILL_BG == "#112233ee"
assert ui_bar.GROUPBOX_CORE["this_current_screen_border"] == "#556677"
assert ui_bar.GROUPBOX_CORE["foreground"] == "#334455"
assert ui_bar.TASKLIST["border"] == "#667788"
ui_bar.build_screens()
widgets = list(config.screens[0].bottom.widgets)
groupbox = next(w for w in widgets if isinstance(w, ui_bar.CompactGroupBox))
tasklist = next(w for w in widgets if isinstance(w, ui_bar.TaskList))
dock = next(w for w in widgets if isinstance(w, ui_bar.DockWidget))
assert groupbox.this_current_screen_border == "#556677"
assert groupbox.urgent_border == "#d25a4e"
assert groupbox.foreground == "#334455"
assert tasklist.border == "#667788"
assert tasklist.urgent_border == "#556677"
assert dock.pill_background == "#112233ee"
rebuilt = [item for item in ui_bar.FloatingPillBar.EXTRA_DEFAULTS
           if item[0] == "pill_background"][0][1]
assert rebuilt == "#112233ee", rebuilt
import dock as dock_module
import osd as osd_module
import mouse_spotlight as spotlight_module
import screen_ruler as ruler_module
import switcher as switcher_module
import ui.dock_draw as dock_draw
import ui.previews as previews
dock_defaults = {name: value for name, value, _desc in dock_module.DockWidget.defaults}
assert dock_defaults["foreground"] == "#223344"
assert dock_defaults["foreground_dim"] == "#334455"
assert dock_defaults["accent"] == "#556677"
assert dock_defaults["danger"] == "#d25a4e"
assert dock_defaults["pill_background"] == dock_defaults["controls_background"] == "#112233ee"
assert dock_defaults["pill_border"] == "#8899aa"
assert dock_defaults["hover_background"] == "#778899b0"
assert dock_defaults["active_background"] == dock_defaults["menu_highlight"] == "#667788"
assert dock_defaults["menu_background"] == "#112233f2"
assert dock_module.PALETTE["ACCENT"] == "#556677"
assert switcher_module.BG == "#112233"
assert switcher_module.BORDER == "#99aabb"
assert switcher_module.ACCENT == "#556677"
assert switcher_module.FG == "#223344"
assert switcher_module.THUMB_BG == "#778899"
assert switcher_module.CARD_BG_SELECTED == "#667788"
assert osd_module.BG == "#112233"
assert osd_module.BORDER == "#99aabb"
assert osd_module.ACCENT == "#556677"
assert osd_module.FG == "#223344"
assert osd_module.TRACK == "#778899"
assert spotlight_module.SPOTLIGHT_BG == "#112233"
assert spotlight_module.SPOTLIGHT_RING == "#556677"
assert ruler_module.BOX_COLOR == "#556677"
assert ruler_module.FILL_COLOR == "#55667722"
assert ruler_module.LABEL_BG == "#112233dd"
assert ruler_module.LABEL_FG == "#223344"
assert previews.PALETTE["THUMB_BG"] == "#778899"
assert dock_draw.PALETTE["CONTROLS_BG"] == "#112233ee"
for module in (config.ui_tray, config.ui_battery, config.ui_network):
    assert module.PALETTE["FG"] == "#223344"
    assert module.PALETTE["ACCENT"] == "#556677"
    assert module.PALETTE["BAR_BG"] == "#112233"
    assert module.PALETTE["DANGER"] == "#d25a4e"
    assert module.PALETTE["ANSI_COLORS"][1] == "#010203"
assert config.ui_volume.PALETTE["fg"] == "#223344"
assert config.ui_volume.PALETTE["accent"] == "#556677"
print("ok fixture palette")
"""
        env = os.environ.copy()
        env["HOME"] = str(fixture_home)
        env["PYTHONPATH"] = str(REPO) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        probe_result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(REPO),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        expect(
            "fixture palette lands in config constants and bar widgets",
            probe_result.returncode == 0
            and probe_result.stdout.strip() == "ok fixture palette",
            probe_result.stderr.strip()[-300:],
        )

        ui_bar = cfg.ui_bar
        old_palette = {name: getattr(ui_bar, name) for name in ui_bar._PALETTE}
        screens_list = ui_bar.screens
        old_screens = list(screens_list)
        try:
            ui_bar.configure(palette=dict(ACCENT="#123456"))
            dicts_updated = (
                ui_bar.GROUPBOX_CORE["this_current_screen_border"] == "#123456"
                and ui_bar.TASKLIST["urgent_border"] == "#123456"
            )
            ui_bar.build_screens()
            rebuilt = list(screens_list)
            widgets = list(rebuilt[0].bottom.widgets)
            groupbox = next(
                (w for w in widgets if isinstance(w, ui_bar.CompactGroupBox)), None
            )
            tasklist = next(
                (w for w in widgets if isinstance(w, ui_bar.TaskList)), None
            )
            expect(
                "bar configure(palette) refreshes accent dicts and rebuilds screens",
                dicts_updated
                and ui_bar.screens is screens_list
                and cfg.screens is screens_list
                and len(rebuilt) == len(old_screens)
                and all(new is not old for new, old in zip(rebuilt, old_screens))
                and groupbox is not None
                and groupbox.this_current_screen_border == "#123456"
                and tasklist is not None
                and tasklist.urgent_border == "#123456"
                and all(
                    getattr(w, "accent", "#123456") == "#123456"
                    for w in widgets
                    if hasattr(w, "accent")
                ),
            )
        finally:
            screens_list[:] = old_screens
            ui_bar.configure(palette=old_palette)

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
        stale_script = Path(td) / "quick-actions-stale.sh"
        stale_script.write_text(
            qa_src + "\nunit_or_date() {\n  :\n}\n", encoding="utf-8"
        )
        stale_script.chmod(0o755)
        prob = quick_actions_problems(script_path=stale_script)
        expect(
            "quick-actions reintroduced unit/date helper fails",
            any("unit/date" in p for p in prob),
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
        no_mode_rconf = Path(td) / "config-no-powertoys-mode.rasi"
        no_mode_rconf.write_text(
            rconf_src.replace(",powertoys-run", ""), encoding="utf-8"
        )
        prob = unified_launcher_problems(
            no_mode_rconf, script_dir=REPO / "configs/rofi/scripts"
        )
        expect(
            "powertoys-run combi submode missing from modes fails",
            any("modes missing powertoys-run" in p for p in prob),
        )

    # T89/D3: headless self-tests for the trimmed quick-actions modes.
    qa_script = REPO / "configs/rofi/scripts/quick-actions.sh"
    with tempfile.TemporaryDirectory() as td:
        qa_root = Path(td)
        qa_bin = qa_root / "bin"
        qa_home = qa_root / "home"
        qa_bin.mkdir(parents=True)
        stub_src = """#!/usr/bin/env bash
name="${0##*/}"
printf '%s %s\\n' "$name" "$*" >> "$QA_LOG"
case "$name" in
  systemctl)
    case "$1" in
      list-unit-files) printf 'ssh.service enabled\\nsshguard.service disabled\\nnginx.service enabled\\n' ;;
      show) printf 'Id=ssh.service\\nDescription=OpenSSH\\nActiveState=active\\nSubState=running\\nUnitFileState=enabled\\n' ;;
    esac ;;
  xclip) cat >> "${QA_LOG}.clip" ;;
esac
exit 0
"""
        stub = qa_bin / "stub"
        stub.write_text(stub_src, encoding="utf-8")
        stub.chmod(0o755)
        for name in ("systemctl", "xclip"):
            (qa_bin / name).symlink_to(stub)
        qa_log = qa_root / "qa.log"
        qa_log.write_text("", encoding="utf-8")

        def qa_run(retv, text, arg=None, combi=False):
            env = dict(os.environ)
            env.update({
                "HOME": str(qa_home),
                "PATH": str(qa_bin) + os.pathsep + env.get("PATH", "/usr/bin:/bin"),
                "ROFI_RETV": str(retv),
                "ROFI_INPUT": text,
                "QA_LOG": str(qa_log),
                "ROFI_POWERTOYS_COMBI": "1" if combi else "0",
            })
            cmd = ["bash", str(qa_script)]
            if arg is not None:
                cmd.append(arg)
            proc = subprocess.run(
                cmd, env=env, capture_output=True, text=True, timeout=15
            )
            return proc.stdout + proc.stderr

        def qa_wait(predicate, timeout=2.0):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if predicate():
                    return True
                time.sleep(0.05)
            return predicate()

        out = qa_run(0, "=2*21")
        expect("quick-actions calc still evaluates", "= 42" in out)
        out = qa_run(0, "", combi=True)
        expect(
            "quick-actions combi empty-query guard preserved",
            "\0prompt\x1f" in out and out.count("\n") == 1,
        )

        shell_ran = qa_root / "shell-ran"
        out = qa_run(0, f"> touch {shell_ran}")
        expect(
            "shell > mode shows confirmation without executing",
            "CONFIRM-SHELL:" in out
            and "Cancel:" in out
            and not shell_ran.exists(),
        )
        qa_run(2, f"> touch {shell_ran}")
        expect("shell > typing never executes", not shell_ran.exists())
        qa_run(1, f"> touch {shell_ran}")
        expect("shell > raw query selection ignored", not shell_ran.exists())
        qa_run(1, "", arg=f"CONFIRM-SHELL: touch {shell_ran}")
        expect("shell > confirm row executes", qa_wait(shell_ran.exists))

        out = qa_run(0, "uuid")
        expect(
            "value generator uuid",
            bool(re.search(
                r"= [0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                out,
            )),
        )
        out = qa_run(0, "sha256 abc")
        expect(
            "value generator sha256 hash",
            "= ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            in out,
        )
        out = qa_run(0, "hash md5 abc")
        expect(
            "value generator hash md5",
            "= 900150983cd24fb0d6963f7d28e17f72" in out,
        )
        out = qa_run(0, "base64 hello")
        expect("value generator base64 encode", "= aGVsbG8=" in out)
        out = qa_run(0, "base64d aGVsbG8=")
        expect("value generator base64 decode", "= hello" in out)
        clip = qa_root / "qa.log.clip"
        if clip.exists():
            clip.unlink()
        qa_run(1, "= aGVsbG8=")
        expect(
            "value row selection copies clipboard",
            clip.exists() and "aGVsbG8=" in clip.read_text(encoding="utf-8"),
        )

        qa_log.write_text("", encoding="utf-8")
        out = qa_run(0, "service ssh")
        log = qa_log.read_text(encoding="utf-8")
        expect(
            "service lookup filters units",
            "service: ssh.service (enabled)" in out
            and "service: sshguard.service (disabled)" in out
            and "nginx.service" not in out
            and "systemctl list-unit-files" in log,
        )
        out = qa_run(0, "service start nginx.service")
        log = qa_log.read_text(encoding="utf-8")
        expect(
            "service start requires confirmation",
            "CONFIRM-SYSTEMCTL: start nginx.service" in out
            and "systemctl start" not in log,
        )
        qa_run(1, "service start nginx.service")
        expect(
            "service raw query never starts",
            "systemctl start" not in qa_log.read_text(encoding="utf-8"),
        )
        qa_run(1, "", arg="CONFIRM-SYSTEMCTL: start nginx.service")
        expect(
            "service confirm row runs systemctl start",
            "systemctl start nginx.service" in qa_log.read_text(encoding="utf-8"),
        )
        qa_log.write_text("", encoding="utf-8")
        out = qa_run(0, "service status ssh.service")
        log = qa_log.read_text(encoding="utf-8")
        expect(
            "service status is read-only lookup",
            "ActiveState=active" in out
            and "systemctl show" in log
            and "systemctl start" not in log
            and "systemctl stop" not in log,
        )
        qa_log.write_text("", encoding="utf-8")
        out = qa_run(0, "service start bad;unit")
        expect(
            "service invalid unit rejected",
            "invalid unit name" in out
            and "systemctl start" not in qa_log.read_text(encoding="utf-8"),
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
        osd_src = (REPO / "osd.py").read_text(encoding="utf-8")
        bad_osd = Path(td) / "osd.py"
        bad_osd.write_text(osd_src + "\nimport ctypes\n", encoding="utf-8")
        prob = osd_deploy_problems(osd_path=bad_osd)
        expect(
            "osd.py with X11 fallback fails",
            any("ctypes" in p for p in prob),
        )

    expect(
        "deploy.sh maps wireplumber naming drop-in and ACP override",
        wireplumber_deploy_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        dep_src = (REPO / "scripts/deploy.sh").read_text(encoding="utf-8")
        mutated = dep_src.replace(
            '  "configs/wireplumber/60-device-names.conf"\n', ""
        ).replace(
            '  ".config/wireplumber/wireplumber.conf.d/60-device-names.conf"\n', ""
        )
        bad_dep = Path(td) / "deploy.sh"
        bad_dep.write_text(mutated, encoding="utf-8")
        prob = wireplumber_deploy_problems(bad_dep)
        expect(
            "deploy.sh missing wireplumber mapping fails",
            any("60-device-names" in p for p in prob),
        )
        mutated_acp = dep_src.replace(
            '  "configs/alsa-card-profile/mixer/paths/analog-input-mic.conf"\n', ""
        ).replace(
            '  ".config/alsa-card-profile/mixer/paths/analog-input-mic.conf"\n', ""
        )
        bad_acp_dep = Path(td) / "deploy-no-acp.sh"
        bad_acp_dep.write_text(mutated_acp, encoding="utf-8")
        prob = wireplumber_deploy_problems(bad_acp_dep)
        expect(
            "deploy.sh missing ACP override mapping fails",
            any("analog-input-mic.conf" in p for p in prob),
        )
        bad_conf = Path(td) / "60-device-names.conf"
        bad_conf.write_text(
            (REPO / WIREPLUMBER_NAMES_SRC)
            .read_text(encoding="utf-8")
            .replace('"~alsa_input', '"alsa_input', 1),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(conf_path=bad_conf)
        expect(
            "non-wildcard wireplumber match fails",
            any("not a wildcard" in p for p in prob),
        )
        conf_src = (REPO / WIREPLUMBER_NAMES_SRC).read_text(encoding="utf-8")
        bad_conf.write_text(
            conf_src.replace(
                '"output:hdmi-stereo+input:analog-stereo", '
                '"output:analog-stereo+input:analog-stereo"',
                '"output:analog-stereo+input:analog-stereo", '
                '"output:hdmi-stereo+input:analog-stereo"',
                1,
            ),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(conf_path=bad_conf)
        expect(
            "analog-first wireplumber priorities fail",
            any("priorities" in p for p in prob),
        )
        bad_conf.write_text(
            conf_src.replace(
                'node.description = "HDMI Out 0" priority.session = 3000',
                'node.description = "HDMI Out 0"',
                1,
            ),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(conf_path=bad_conf)
        expect(
            "HDMI output missing priority.session fails",
            any("priority.session" in p for p in prob),
        )
        bad_conf.write_text(
            conf_src.replace(
                'node.description = "ALC298 Microphones" priority.session = 3000',
                'node.description = "ALC298 Microphones"',
                1,
            ),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(conf_path=bad_conf)
        expect(
            "analog input missing priority.session fails",
            any("priority.session" in p for p in prob),
        )
        acp_src = (REPO / ACP_MIC_SRC).read_text(encoding="utf-8")
        bad_acp = Path(td) / "analog-input-mic.conf"
        bad_acp.write_text(
            acp_src.replace(
                ".include /usr/share/alsa-card-profile/mixer/paths/"
                "analog-input-mic.conf.common",
                ".include analog-input-mic.conf.common",
                1,
            ),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(acp_path=bad_acp)
        expect(
            "relative ACP include fails",
            any("absolute include" in p for p in prob),
        )
        bad_acp.write_text(
            acp_src.replace(
                "state.plugged = yes\nstate.unplugged = unknown\n",
                "state.plugged = yes\n",
                1,
            ),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(acp_path=bad_acp)
        expect(
            "ACP [Jack Mic] missing state.unplugged fails",
            any("state.unplugged" in p for p in prob),
        )
        bad_acp.write_text(
            acp_src.replace(
                "state.plugged = yes\nstate.unplugged = unknown\n",
                "state.unplugged = unknown\n",
                1,
            ),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(acp_path=bad_acp)
        expect(
            "ACP [Jack Mic] missing state.plugged fails",
            any("state.plugged" in p for p in prob),
        )
        bad_acp.write_text(
            acp_src.replace("description = External Microphone\n", "", 1),
            encoding="utf-8",
        )
        prob = wireplumber_deploy_problems(acp_path=bad_acp)
        expect(
            "ACP missing External Microphone description fails",
            any("External Microphone" in p for p in prob),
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
        "current focus warp policy passes",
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
        bad_cfg = Path(td) / "config-cursor-warp.py"
        bad_cfg.write_text(
            cfg_src.replace("cursor_warp = True", "cursor_warp = False", 1),
            encoding="utf-8",
        )
        expect(
            "cursor_warp = False regression fails",
            any(
                "cursor_warp" in p
                for p in pointer_warp_problems(config_path=bad_cfg)
            ),
        )
        sw_src = (REPO / "switcher.py").read_text(encoding="utf-8")
        bad_sw = Path(td) / "switcher-warp.py"
        bad_sw.write_text(
            sw_src.replace(
                "qtile.focus_screen(screens.index(group_screen), warp=False)",
                "qtile.focus_screen(screens.index(group_screen), warp=True)",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "switcher cross-monitor restore warp=True regression fails",
            any(
                "warp" in p
                for p in pointer_warp_problems(switcher_path=bad_sw)
            ),
        )
        bad_xprofile = Path(td) / "xprofile"
        bad_xprofile.write_text("# no display setup\n", encoding="utf-8")
        expect(
            "xprofile missing plain xrandr dual-monitor layout fails",
            any(
                "xprofile" in p
                for p in display_session_problems(xprofile_path=bad_xprofile)
            ),
        )
        bad_win_d = Path(td) / "config-win-d-current-group.py"
        bad_win_d.write_text(
            cfg_src.replace(
                '    if screen is None:\n        screen = _cursor_screen(qtile)\n    group = getattr(screen, "group"',
                '    if screen is None:\n        screen = getattr(qtile, "current_screen", None)\n    group = getattr(screen, "group"',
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
            BAR_CONFIG.read_text(encoding="utf-8").replace(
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
                for p in show_desktop_problems(bar_path=bad_width)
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
            BAR_CONFIG.read_text(encoding="utf-8").replace("        _show_desktop_strip(),\n", "", 1),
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
            BAR_CONFIG.read_text(encoding="utf-8").replace(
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
        bad_ignore = Path(td) / "config-win-d-no-ignore.py"
        bad_ignore.write_text(
            cfg_src.replace(
                "    if _show_desktop_ignored(win) or _show_desktop_popup(win):\n"
                "        return True\n",
                "",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "Win+D missing ignore rules fails",
            any(
                "ignore" in p or "popup" in p
                for p in show_desktop_problems(bad_ignore)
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
        ws_src = (REPO / "workspaces.py").read_text(encoding="utf-8")
        bad_ptr = Path(td) / "workspaces-no-querypointer.py"
        bad_ptr.write_text(
            ws_src.replace("XQueryPointer", "XDisabledPointer"),
            encoding="utf-8",
        )
        expect(
            "missing QueryPointer cursor query fails",
            any(
                "QueryPointer" in p
                for p in cursor_monitor_alt_tab_problems(workspaces_path=bad_ptr)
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
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        spec = importlib.util.spec_from_file_location(
            "checks_switcher_offline", REPO / "switcher.py"
        )
        sw_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sw_mod)
        ws_mod = sw_mod._workspaces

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
        orig_query = ws_mod._pointer_root_xy
        try:
            ws_mod._pointer_root_xy = lambda: (2500, 500)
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
            ws_mod._pointer_root_xy = lambda: (100, 100)
            left_got = sw_mod.ordered_candidates(
                q, current=left_win,
                mru=[left_win, right_win, other_win],
            )
            expect(
                "offline fake-screen cursor monitor selects left window",
                left_got == [left_win],
                [w.name for w in left_got],
            )
            ws_mod._pointer_root_xy = lambda: None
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
            ws_mod._pointer_root_xy = orig_query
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

    expect("current grouped preview strip passes", preview_strip_problems() == [])
    expect(
        "current grouped preview strip behavior passes",
        preview_strip_behavior_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        previews_src = (REPO / "ui" / "previews.py").read_text(encoding="utf-8")
        bad_cols = Path(td) / "previews-one-col.py"
        bad_cols.write_text(
            previews_src.replace("                cols=count,\n", "                cols=1,\n", 1),
            encoding="utf-8",
        )
        expect(
            "grouped preview with one column fails",
            any(
                "columns" in p
                for p in preview_strip_problems(previews_path=bad_cols)
            ),
        )

    expect("current thumbnail reuse/cache source passes", thumbnail_reuse_problems() == [])
    expect(
        "current thumbnail reuse/cache behavior passes",
        thumbnail_reuse_behavior_problems() == [],
    )
    with tempfile.TemporaryDirectory() as td:
        thumb_src = (REPO / "thumbnails.py").read_text(encoding="utf-8")
        bad_fresh = Path(td) / "thumbnails-unbounded-fresh.py"
        bad_fresh.write_text(
            thumb_src.replace(
                "_THUMB_CACHE_FRESH_SECONDS = 2.0",
                "_THUMB_CACHE_FRESH_SECONDS = 99999.0",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "unbounded thumbnail freshness fails",
            any(
                "freshness" in p
                for p in thumbnail_reuse_problems(thumbnails_path=bad_fresh)
            ),
        )

    expect("current preview bar.screen clamp passes", preview_clamp_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        previews_src = (REPO / "ui" / "previews.py").read_text(encoding="utf-8")
        bad_clamp = Path(td) / "previews-clamp.py"
        bad_clamp.write_text(
            previews_src.replace(
                '        bar_screen = _safe_getattr(bar, "screen", None)\n        screen = bar_screen if bar_screen is not None else current_screen',
                '        bar_screen = _safe_getattr(bar, "screen", None)\n        screen = current_screen if current_screen is not None else bar_screen',
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "preview clamping against current_screen instead of bar.screen fails",
            any(
                "bar.screen" in p
                for p in preview_clamp_problems(previews_path=bad_clamp)
            ),
        )

    expect("current preview _preview_key order passes", preview_key_order_problems() == [])
    with tempfile.TemporaryDirectory() as td:
        previews_src = (REPO / "ui" / "previews.py").read_text(encoding="utf-8")
        bad_key = Path(td) / "previews-key-order.py"
        bad_key.write_text(
            previews_src.replace(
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
        cfg_src = BAR_CONFIG.read_text(encoding="utf-8")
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
            cfg_src.replace("        *_window_rule_ignore_float_rules(),\n", "", 1),
            encoding="utf-8",
        )
        expect(
            "missing window ignore float_rules hook fails",
            any("float_rules" in p for p in glazewm_rules_pause_problems(no_rules)),
        )
        no_pip = Path(td) / "config-no-pip.py"
        no_pip.write_text(
            cfg_src.replace("        Match(func=_window_rule_pip),\n", "", 1),
            encoding="utf-8",
        )
        expect(
            "missing PiP float rule fails",
            any("PiP" in p for p in glazewm_rules_pause_problems(no_pip)),
        )
        no_pip_keep = Path(td) / "config-no-pip-keep.py"
        no_pip_keep.write_text(
            cfg_src.replace("        win.keep_above()\n", "        pass\n", 1),
            encoding="utf-8",
        )
        expect(
            "missing PiP keep-above fails",
            any("keep-above" in p for p in glazewm_rules_pause_problems(no_pip_keep)),
        )

    expect(
        "current GlazeWM keybind parity passes",
        glazewm_keybind_parity_problems() == [],
        glazewm_keybind_parity_problems(),
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        no_focus_alias = Path(td) / "config-no-wasd-focus.py"
        no_focus_alias.write_text(
            cfg_src.replace(
                '    Key([mod], "a", lazy.function(_focus_direction, "left")),\n',
                "",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "missing Alt+a focus-left alias fails",
            any(
                "focus left (a)" in p
                for p in glazewm_keybind_parity_problems(no_focus_alias)
            ),
        )
        no_resize_alias = Path(td) / "config-no-wasd-resize.py"
        no_resize_alias.write_text(
            cfg_src.replace(
                '        Key([], "d", lazy.function(_resize_width, 2)),\n',
                "",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "missing resize-mode d alias fails",
            any(
                "resize _resize_width 2 (d)" in p
                for p in glazewm_keybind_parity_problems(no_resize_alias)
            ),
        )
        duplicate_close = Path(td) / "config-duplicate-close.py"
        duplicate_close.write_text(
            cfg_src.replace(
                '    Key([mod], "q", lazy.function(_win_close)),\n',
                '    Key([mod], "q", lazy.function(_win_close)),\n'
                '    Key([mod], "q", lazy.function(_win_close)),\n',
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "duplicate Alt+q close binding fails",
            any(
                "duplicate Alt+q close" in p
                for p in glazewm_keybind_parity_problems(duplicate_close)
            ),
        )
        stale_mod4_w = Path(td) / "config-mod4-w-close.py"
        stale_mod4_w.write_text(
            cfg_src.replace(
                '    Key(["mod4"], "w", lazy.function(_focus_direction, "up")),\n',
                '    Key(["mod4"], "w", lazy.function(_win_close)),\n',
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "Super+w reverted to close fails parity",
            any("Super+w" in p for p in glazewm_keybind_parity_problems(stale_mod4_w)),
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

    # T41: floating geometry memory helpers (store/restore/idealize/clamp)
    try:
        cfg = _config_module()
    except Exception as exc:
        expect("config.py imports for floating geometry helpers", False, str(exc))
    else:
        screen = (1920, 0, 1920, 1080)
        store = {}
        cfg._float_store(store, 11, (2020, 200, 640, 480))
        expect(
            "float store keeps a rect per window id",
            store.get(11) == (2020, 200, 640, 480)
            and cfg._float_restore(store, 11, screen) == (2020, 200, 640, 480),
        )
        cfg._float_store(store, 11, (0, 0, 0, 480))
        expect(
            "float store ignores a degenerate rect",
            store.get(11) == (2020, 200, 640, 480),
        )
        cfg._float_forget(store, 11)
        expect("float forget prunes the window id", 11 not in store)
        expect(
            "float restore without memory idealizes to 70% centered",
            cfg._float_restore(store, 11, screen) == (2208, 162, 1344, 756),
        )
        expect(
            "float idealize centers on a second monitor",
            cfg._float_idealize((1920, 0, 1440, 900)) == (2136, 135, 1008, 630),
        )
        cfg._float_store(store, 12, (5000, 3000, 900, 700))
        expect(
            "float clamp pulls a stale rect from another monitor on screen",
            cfg._float_restore(store, 12, screen) == (2940, 380, 900, 700),
        )
        cfg._float_store(store, 13, (0, 0, 5000, 4000))
        expect(
            "float clamp shrinks an oversized rect to the screen",
            cfg._float_restore(store, 13, screen) == (1920, 0, 1920, 1080),
        )
        cfg._float_store(store, 14, (10, 10, 1, 1))
        expect(
            "float clamp grows a tiny saved rect to a grabbable size",
            cfg._float_restore(store, 14, screen) == (1920, 10, 120, 80),
        )
        source = (REPO / "config.py").read_text(encoding="utf-8")
        toggle = _source_function(source, "_win_toggle_float") or ""
        expect(
            "float toggle stores before unfloating and restores after floating",
            -1 < toggle.find("_float_store") < toggle.find("toggle_floating")
            and toggle.find("_float_restore") > toggle.find("toggle_floating"),
        )
        expect(
            "float toggle binding and close pruning are wired",
            'Key([mod], "t", lazy.function(_win_toggle_float))' in source
            and "@hook.subscribe.client_killed" in source,
        )

    expect(
        "current workspace switch independence passes",
        workspace_switch_independence_problems() == [],
        workspace_switch_independence_problems(),
    )
    expect(
        "current fullscreen layout/bar policy passes",
        fullscreen_layout_problems() == [],
        fullscreen_layout_problems(),
    )
    with tempfile.TemporaryDirectory() as td:
        cfg_src = (REPO / "config.py").read_text(encoding="utf-8")
        synced = Path(td) / "config-sync-pairs.py"
        synced.write_text(
            cfg_src.replace(
                '    owner = getattr(group, "screen", None)\n'
                "    if owner is not None:\n",
                '    owner = getattr(group, "screen", None)\n'
                "    if owner is not None:\n"
                "        owner.set_group(group)\n",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "workspace switch moving the other screen's group fails",
            any(
                "other screen" in p
                for p in workspace_switch_independence_problems(synced)
            ),
        )
        no_free = Path(td) / "config-no-fullscreen-free.py"
        no_free.write_text(
            cfg_src.replace(
                '            if getattr(win, "fullscreen", False):\n'
                "                _detach_fullscreen_from_layout(win)\n",
                "",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "float_change hook without layout free fails",
            any("float_change" in p for p in fullscreen_layout_problems(no_free)),
        )
        any_win = Path(td) / "config-bar-any-fullscreen.py"
        any_win.write_text(
            BAR_CONFIG.read_text(encoding="utf-8").replace(
                '        win = getattr(group, "current_window", None)\n'
                '        return bool(getattr(win, "fullscreen", False))',
                "        return any(\n"
                '            getattr(w, "fullscreen", False)\n'
                '            for w in getattr(group, "windows", ()) or ()\n'
                "        )",
                1,
            ),
            encoding="utf-8",
        )
        expect(
            "bar hiding for any fullscreen window fails",
            any("focused" in p for p in fullscreen_layout_problems(any_win)),
        )
        dup_hook = Path(td) / "config-duplicate-hook.py"
        dup_hook.write_text(
            cfg_src
            + "\n\n@hook.subscribe.focus_change\ndef _on_duplicate_focus():\n    pass\n",
            encoding="utf-8",
        )
        expect(
            "duplicate hook registration fails",
            any(
                "focus_change registered 2 times" in p
                for p in fullscreen_layout_problems(dup_hook)
            ),
        )

    # ui/tween.py: easing math and the frame-driven Tween state machine
    tween_path = REPO / "ui" / "tween.py"
    if not tween_path.is_file():
        expect("ui/tween.py exists", False, str(tween_path))
    else:
        spec = importlib.util.spec_from_file_location("checks_ui_tween", tween_path)
        tween = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tween)

        def linear(t):
            return t

        def new_tween(duration, delay=0.0, easing=linear):
            frames, done = [], []
            tw = tween.Tween(
                duration, frames.append, lambda: done.append(1),
                delay_ms=delay, easing=easing,
            )
            return tw, frames, done

        out = [tween.ease_out_cubic(i / 20.0) for i in range(21)]
        quad = [tween.ease_in_quad(i / 20.0) for i in range(21)]
        expect(
            "tween easing endpoints 0->0 and 1->1",
            out[0] == 0 and out[-1] == 1 and quad[0] == 0 and quad[-1] == 1,
        )
        expect(
            "tween easing is monotonic, ease_out above linear at midpoint",
            all(a <= b for a, b in zip(out, out[1:]))
            and all(a <= b for a, b in zip(quad, quad[1:]))
            and out[10] > 0.5 > quad[10],
        )
        expect(
            "tween easing clamps outside 0..1",
            tween.ease_out_cubic(-1) == 0 and tween.ease_out_cubic(2) == 1
            and tween.ease_in_quad(-0.5) == 0 and tween.ease_in_quad(1.5) == 1,
        )

        tw, frames, done = new_tween(100, delay=50)
        tw.start(1000)
        expect(
            "tween delay is honored on the monotonic clock",
            tw.step(1025) is True and frames[-1] == 0.0
            and tw.step(1075) is True and abs(frames[-1] - 0.25) < 1e-9
            and tw.step(1150) is False and frames[-1] == 1.0,
        )

        tw, frames, done = new_tween(100)
        tw.start(0)
        lifecycle = (
            tw.running is True
            and tw.step(0) is True and frames[-1] == 0.0
            and tw.step(50) is True and abs(frames[-1] - 0.5) < 1e-9
            and tw.step(99) is True
            and tw.step(100) is False and frames[-1] == 1.0
            and len(done) == 1 and tw.running is False
            and tw.step(150) is False and len(done) == 1 and len(frames) == 4
        )
        expect("tween step returns True until the end, on_done exactly once", lifecycle)

        tw, frames, done = new_tween(100)
        tw.start(0)
        tw.step(30)
        tw.cancel()
        expect(
            "tween cancel runs no on_done",
            tw.running is False and tw.step(60) is False
            and done == [] and len(frames) == 1,
        )

        tw, frames, done = new_tween(100)
        tw.start(0)
        tw.step(50)
        reversed_at_half = tw.reverse()
        tw.step(75)
        tw.step(100)
        expect(
            "tween reverse retraces from t=0.5 without a jump",
            reversed_at_half is True
            and abs(frames[0] - 0.5) < 1e-9
            and abs(frames[1] - 0.25) < 1e-9
            and frames[2] == 0.0 and len(done) == 1 and tw.running is False,
        )

        scale = tween.ANIMATION_SCALE
        try:
            tween.ANIMATION_SCALE = 0
            tw, frames, done = new_tween(250)
            tw.start(0)
            zero = tw.step(0) is False and frames == [1.0] and len(done) == 1
            tween.ANIMATION_SCALE = 0.5
            tw, frames, done = new_tween(100)
            tw.start(0)
            half = (
                tw.step(25) is True and abs(frames[-1] - 0.5) < 1e-9
                and tw.step(50) is False and frames[-1] == 1.0
            )
        finally:
            tween.ANIMATION_SCALE = scale
        expect("tween ANIMATION_SCALE=0 finishes in one step with t=1", zero)
        expect("tween ANIMATION_SCALE multiplies duration at start", half)

        import logging

        done = []

        def boom(_t):
            raise RuntimeError("boom")

        tw = tween.Tween(100, boom, lambda: done.append(1))
        tw.start(0)
        logging.disable(logging.CRITICAL)
        try:
            result = tw.step(10)
        finally:
            logging.disable(logging.NOTSET)
        expect(
            "tween frame exception cancels without on_done",
            result is False and tw.running is False and done == [],
        )

        cfg = _config_module()
        expect(
            "config exports ANIMATION_SCALE to the tween helper",
            cfg.ANIMATION_SCALE == 1.0
            and cfg.ui_tween.ANIMATION_SCALE == cfg.ANIMATION_SCALE,
        )

    # ui/flyout.py: popup enter/exit tweens (ANIMATION.md §4)
    flyout_path = REPO / "ui" / "flyout.py"
    if flyout_path.is_file():
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        from ui import flyout as flyout

        class _FakePopupWin:
            def __init__(self):
                self.opacity = 1.0

        class _FakePopupBase:
            def __init__(self, x=100, y=200, width=200, height=100):
                self.x, self.y = float(x), float(y)
                self.width, self.height = width, height
                self.win = _FakePopupWin()
                self.placed = []

            def place(self):
                self.placed.append((self.x, self.y))

        class _FakePopupTimer:
            def __init__(self, delay, callback):
                self.delay, self.callback = delay, callback
                self.cancelled = False
                self.fired = False

            def cancel(self):
                self.cancelled = True

        class _FakePopupQtile:
            def __init__(self):
                self.timers = []

            def call_later(self, delay, callback):
                timer = _FakePopupTimer(delay, callback)
                self.timers.append(timer)
                return timer

        class _FakePopup:
            def __init__(self):
                self.popup = _FakePopupBase()
                self.qtile = _FakePopupQtile()
                self._killed = False
                self.finalized = False

            def show(self, x=None, y=None, relative_to=None):
                if x is not None:
                    self.popup.x, self.popup.y = float(x), float(y)

            def kill(self):
                self._killed = True

        from types import SimpleNamespace

        bar = SimpleNamespace(screen=SimpleNamespace(y=0), y=1042, height=44)
        clock = [0.0]
        real_now = flyout.ui_tween.monotonic_ms
        flyout.ui_tween.monotonic_ms = lambda: clock[0]
        popup_scale = flyout.ui_tween.ANIMATION_SCALE

        def step_popup(popup, ms=16.0):
            pending = [
                t for t in popup.qtile.timers if not t.cancelled and not t.fired
            ]
            if not pending:
                return False
            timer = pending[-1]
            timer.fired = True
            clock[0] += ms
            timer.callback()
            return True

        def frames_until_done(popup, limit=200):
            ys, ops = [], []
            for _ in range(limit):
                if not step_popup(popup):
                    break
                ys.append(popup.popup.y)
                ops.append(popup.popup.win.opacity)
            return ys, ops

        try:
            popup = _FakePopup()
            flyout.show_qtile_popup(popup, 120, 900, bar=bar)
            expect(
                "popup enter starts 8px toward the bar, fully transparent",
                popup.popup.y == 908 and popup.popup.win.opacity == 0.0,
            )
            ys, ops = frames_until_done(popup)
            expect(
                "popup enter offset and opacity are monotonic",
                len(ys) > 1
                and all(a >= b for a, b in zip(ys, ys[1:]))
                and all(a <= b for a, b in zip(ops, ops[1:])),
            )
            expect(
                "popup enter ends at the final spot, opaque and mapped",
                popup.popup.y == 900 and popup.popup.win.opacity == 1.0
                and popup._killed is False,
            )

            flyout.close_qtile_popup(popup)
            expect(
                "popup exit keeps the popup mapped until the tween ends",
                popup._killed is False and popup.popup.y >= 900,
            )
            ys, ops = frames_until_done(popup)
            expect(
                "popup exit moves back toward the bar and hides at the end",
                popup._killed is True and popup.popup.y == 908
                and popup.popup.win.opacity == 0.0
                and all(a <= b for a, b in zip(ys, ys[1:])),
            )

            popup = _FakePopup()
            flyout.show_qtile_popup(popup, 60, 400, bar=bar)
            step_popup(popup)
            step_popup(popup)
            before_y = popup.popup.y
            before_opacity = popup.popup.win.opacity
            flyout.close_qtile_popup(popup)
            step_popup(popup)
            expect(
                "popup reversal mid-flight continues from the current value",
                popup._killed is False
                and before_y <= popup.popup.y <= 408
                and 0.0 < popup.popup.win.opacity <= before_opacity,
            )
            frames_until_done(popup)

            flyout.ui_tween.ANIMATION_SCALE = 0
            popup = _FakePopup()
            flyout.show_qtile_popup(popup, 10, 300, bar=bar)
            expect(
                "popup enter snaps with animation scale 0",
                popup.popup.y == 300 and popup.popup.win.opacity == 1.0
                and popup.qtile.timers == [],
            )
            flyout.close_qtile_popup(popup)
            expect("popup exit snaps with animation scale 0", popup._killed is True)
        finally:
            flyout.ui_tween.ANIMATION_SCALE = popup_scale
            flyout.ui_tween.monotonic_ms = real_now

    # osd.py: pop/hold/fade animation (ANIMATION.md §4.2)
    osd_path = REPO / "osd.py"
    if osd_path.is_file():
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        spec = importlib.util.spec_from_file_location("checks_osd_animation", osd_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        class _OsdTarget:
            def __init__(self):
                self.frames = []
                self.killed = False

            def set_frame(self, opacity, scale):
                self.frames.append((opacity, scale))

            def kill(self):
                self.killed = True

        class _OsdTimer:
            def __init__(self, delay, callback):
                self.delay = delay
                self.callback = callback
                self.cancelled = False
                self.fired = False

            def cancel(self):
                self.cancelled = True

        clock = [0.0]
        timers = []

        def schedule(delay, callback):
            timer = _OsdTimer(delay, callback)
            timers.append(timer)
            return timer

        def cancel(timer):
            timer.cancel()

        def pending():
            return [t for t in timers if not t.cancelled and not t.fired]

        def fire():
            queue = pending()
            if not queue:
                return False
            timer = queue[0]
            timer.fired = True
            clock[0] += timer.delay * 1000.0
            timer.callback()
            return True

        def run_phase(anim, phase, limit=400):
            for _ in range(limit):
                if anim.phase != phase:
                    return True
                if not fire():
                    return False
            return False

        real_ms = mod.ui_tween.monotonic_ms
        real_scale = mod.ui_tween.ANIMATION_SCALE
        mod.ui_tween.monotonic_ms = lambda: clock[0]
        try:

            def make_anim():
                timers.clear()
                clock[0] = 0.0
                target = _OsdTarget()
                return target, mod._OsdAnim(
                    target, hold_s=1.5, schedule=schedule, cancel=cancel
                )

            target, anim = make_anim()
            anim.enter()
            finished = run_phase(anim, "enter")
            opacities = [f[0] for f in target.frames]
            scales = [f[1] for f in target.frames]
            expect(
                "osd enter is monotonic from transparent 0.98 to opaque 1.0",
                finished
                and len(target.frames) > 2
                and opacities == sorted(opacities)
                and scales == sorted(scales)
                and target.frames[0] == (0.0, mod.OSD_ENTER_SCALE)
                and target.frames[-1] == (1.0, 1.0),
            )

            holds = [t for t in pending() if t.delay == 1.5]
            first_hold = holds[0] if len(holds) == 1 else None
            anim.retrigger()
            fresh_holds = [t for t in pending() if t.delay == 1.5]
            expect(
                "osd retrigger mid-hold extends the hold",
                first_hold is not None
                and first_hold.cancelled
                and len(fresh_holds) == 1
                and fresh_holds[0] is not first_hold,
            )

            exit_start = len(target.frames)
            fire()  # the extended hold expires
            mapped = []
            while anim.phase == "exit":
                mapped.append(not target.killed)
                if not fire():
                    break
            exit_opacities = [f[0] for f in target.frames[exit_start:]]
            expect(
                "osd fade-out completes before the popup is destroyed",
                len(mapped) > 1
                and all(mapped)
                and target.killed
                and exit_opacities == sorted(exit_opacities, reverse=True)
                and exit_opacities[-1] == 0.0,
            )

            target, anim = make_anim()
            anim.enter()
            run_phase(anim, "enter")
            fire()  # hold -> exit
            fire()  # one frame into the fade
            before = anim.opacity
            anim.retrigger()
            reversed_ok = anim.phase == "enter"
            fire()
            no_jump = before <= anim.opacity <= 1.0
            run_phase(anim, "enter")
            expect(
                "osd reversal mid-fade continues from the current opacity",
                reversed_ok and no_jump and anim.phase == "hold"
                and anim.opacity == 1.0,
            )

            mod.ui_tween.ANIMATION_SCALE = 0
            target, anim = make_anim()
            anim.enter()
            snapped_in = target.frames == [(1.0, 1.0)] and anim.phase == "hold"
            fire()  # hold
            expect(
                "osd snaps in one step with animation scale 0",
                snapped_in and target.killed and anim.phase == "done",
            )

            expect(
                "osd fallback without a Qtile instance returns False",
                mod._show_osd("Volume 50%", 50, None) is False,
            )
        finally:
            mod.ui_tween.ANIMATION_SCALE = real_scale
            mod.ui_tween.monotonic_ms = real_ms

    failed = results.count(False)
    print(f"self-test: {len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0

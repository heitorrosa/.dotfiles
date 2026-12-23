"""Flyout framework and volume/battery/network flyout checks."""
import re
from pathlib import Path

from .common import REPO
from .helpers import (
    _class_method_source,
    _combined_source,
    _read_source,
    _read_ui_source,
    _source_class,
    _source_function,
    _ui_source,
)


FLYOUT_SPECS = (
    # class, KIND, row height constant, poll interval, overridden hooks
    (
        "VolumeFlyout",
        "volume",
        "VOLUME_ROW_HEIGHT",
        "VOLUME_POLL_INTERVAL",
        (
            "query_state",
            "signature",
            "lines",
            "dragging",
            "apply_update",
            "on_action",
        ),
    ),
    (
        "BatteryFlyout",
        "battery",
        "BATTERY_ROW_HEIGHT",
        "None",
        ("query_state", "lines", "on_action"),
    ),
    (
        "NetworkFlyout",
        "network",
        "NETWORK_ROW_HEIGHT",
        "NETWORK_POLL_INTERVAL",
        ("query_state", "signature", "lines", "apply_update", "on_action"),
    ),
)


FLYOUT_WRAPPERS = {
    "_show_volume_popup": "VolumeFlyout",
    "_show_battery_popup": "BatteryFlyout",
    "_show_network_popup": "NetworkFlyout",
}


def flyout_framework_problems(source, ui_sources=None):
    """T159: shared Flyout invariants (one registry, poll only while open, named rows)."""
    problems = []
    ui_sources = ui_sources or {}
    flyout_source = ui_sources.get("flyout") or _ui_source("flyout.py")
    geometry_source = ui_sources.get("geometry") or _ui_source("geometry.py")
    source = _combined_source(
        source,
        ui_sources.get("battery") or _ui_source("battery.py"),
        ui_sources.get("network") or _ui_source("network.py"),
    )
    if _source_class(flyout_source, "Flyout") is None:
        return ["ui/flyout.py missing the Flyout base"]
    if _source_function(geometry_source, "menu_position") is None:
        problems.append("ui/geometry.py missing menu_position()")
    for token in ("BAR_BG", "FG", "HAIR", "ACCENT", "SEL"):
        if not re.search(rf"^{token}\s*=", source, re.M):
            problems.append(f"config.py palette is missing {token}")
    style_match = re.search(r"Flyout\.STYLE\s*=\s*\{(.*?)\}", source, re.S)
    style_body = style_match.group(1) if style_match else ""
    for token in ("FONT", "FG", "BAR_BG", "HAIR", "ACCENT", "SEL"):
        if token not in style_body:
            problems.append(f"Flyout.STYLE does not pass rice palette {token}")
    for wrapper in FLYOUT_WRAPPERS:
        legacy = wrapper.replace("_show_", "_", 1)
        if re.search(rf"^{re.escape(legacy)}\s*=", source, re.M):
            problems.append(f"config.py still defines the legacy {legacy} holder")
    for class_name, kind, row_height, poll_interval, hooks in FLYOUT_SPECS:
        class_body = _source_class(source, class_name)
        if class_body is None:
            problems.append(f"config.py missing {class_name}()")
            continue
        if class_body.splitlines()[0].strip() != f"class {class_name}(Flyout):":
            problems.append(f"{class_name} does not subclass Flyout")
        if f'KIND = "{kind}"' not in class_body:
            problems.append(f"{class_name} does not declare KIND = {kind!r}")
        if f"ROW_HEIGHT = {row_height}" not in class_body:
            problems.append(f"{class_name} does not use {row_height}")
        if f"POLL_INTERVAL = {poll_interval}" not in class_body:
            problems.append(f"{class_name} does not set POLL_INTERVAL = {poll_interval}")
        for hook in hooks:
            if _class_method_source(source, class_name, hook) is None:
                problems.append(f"{class_name} does not override {hook}()")
    open_body = _class_method_source(flyout_source, "Flyout", "open") or ""
    close_body = _class_method_source(flyout_source, "Flyout", "close") or ""
    tick_body = _class_method_source(flyout_source, "Flyout", "poll_tick") or ""
    schedule_body = _class_method_source(flyout_source, "Flyout", "schedule_poll") or ""
    fired_body = _class_method_source(flyout_source, "Flyout", "_poll_fired") or ""
    close_active_body = _source_function(source, "_close_active_flyout") or ""
    ui_close_body = _source_function(flyout_source, "close_active_flyout") or ""
    if "close_active_flyout()" not in open_body:
        problems.append("Flyout.open does not cross-close through close_active_flyout")
    if "_active_flyout = self" not in open_body:
        problems.append("Flyout.open does not register in _active_flyout")
    if (
        "_active_flyout is self" not in close_body
        or "_active_flyout = None" not in close_body
    ):
        problems.append("Flyout.close does not clear its own registry entry")
    if "_active_flyout = None" not in ui_close_body:
        problems.append("close_active_flyout does not clear the registry")
    if "ui_flyout.close_active_flyout" not in close_active_body:
        problems.append("config _close_active_flyout does not delegate to the ui registry")
    if "if not self.is_open()" not in tick_body:
        problems.append("Flyout.poll_tick does not stop when the flyout is closed")
    if "not self.dragging()" not in tick_body:
        problems.append("Flyout.poll_tick does not guard a dragged control")
    if "_poll_pending" not in schedule_body:
        problems.append("Flyout.schedule_poll does not prevent a doubled poll timer")
    if "if not self.is_open()" not in fired_body:
        problems.append("Flyout._poll_fired keeps polling after the flyout closed")
    rebuild_body = _class_method_source(flyout_source, "Flyout", "rebuild") or ""
    for token in ("expanded", "mute_memory"):
        if token not in rebuild_body:
            problems.append(f"Flyout.rebuild drops {token} state")
    if "def text(" in flyout_source or "def slider(" in flyout_source:
        problems.append("ui/flyout.py still carries the unused text()/slider() factories")
    for wrapper, own_class in FLYOUT_WRAPPERS.items():
        body = _source_function(source, wrapper) or ""
        if not body:
            problems.append(f"config.py missing {wrapper}()")
            continue
        if "close_active_flyout()" not in body:
            problems.append(f"{wrapper} does not cross-close through _close_active_flyout")
        if "_active_flyout =" in body:
            problems.append(f"{wrapper} assigns the _active_flyout registry")
        for other in FLYOUT_WRAPPERS.values():
            if other != own_class and other in body:
                problems.append(f"{wrapper} closes {other} by hand")
    if "schedule_poll" in (_source_function(source, "_show_battery_popup") or ""):
        problems.append("_show_battery_popup schedules a poll but battery is event-driven")
    grid_body = _source_function(flyout_source, "build_grid") or ""
    if not grid_body:
        problems.append("ui/flyout.py missing build_grid()")
    for token in (
        'row.get("name")',
        'row.get("row"',
        'row.get("col"',
        'row.get("span"',
        'row.get("row_span"',
        "row_height",
        "on_action",
    ):
        if token not in grid_body:
            problems.append(f"build_grid does not lay rows out by {token}")
    lines_body = _class_method_source(source, "VolumeFlyout", "lines") or ""
    if "volume_popup_rows(" not in lines_body:
        problems.append("VolumeFlyout.lines does not build rows from volume_popup_rows")
    for lines_fn in ("_battery_popup_lines", "_network_popup_lines"):
        body = _source_function(source, lines_fn) or ""
        for token in ('"name"', '"row"', '"col"', '"span"'):
            if token not in body:
                problems.append(f"{lines_fn} rows are missing {token}")
    menu_body = _source_function(source, "_task_menu_position") or ""
    if "menu_position(" not in menu_body:
        problems.append("_task_menu_position does not use ui.geometry.menu_position")
    return problems


def volume_flyout_problems(config_path=None, volume_path=None):
    """T143/T159: volume flyout checks (framework invariants, devices, mute, mixer)."""
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    vpath = Path(volume_path) if volume_path else REPO / "ui" / "volume.py"
    volume_source = _read_source(vpath)
    if volume_source is None:
        return [f"cannot read ui/volume.py: {vpath}"]
    problems += flyout_framework_problems(source)
    for label, module_source in (
        ("config.py", source),
        ("dock.py", _read_source(REPO / "dock.py")),
        ("osd.py", _read_source(REPO / "osd.py")),
    ):
        if module_source is not None and "ui.volume import" not in module_source:
            problems.append(f"{label} does not import the volume logic from ui.volume")
    for name in (
        "parse_short_devices",
        "parse_sink_inputs",
        "query_volume_flyout_state",
        "volume_popup_rows",
        "toggle_volume_icon",
    ):
        if _source_function(volume_source, name) is None:
            problems.append(f"ui/volume.py missing {name}()")
    for token in (
        "set-default-sink",
        "set-default-source",
        "set-sink-input-volume",
        "set-source-volume",
        "set-sink-mute",
    ):
        if token not in volume_source:
            problems.append(f"ui/volume.py never calls pactl {token}")
    popup_body = _source_function(volume_source, "volume_popup_rows") or ""
    for token in ("Applications", "apps_toggle", "_mark_", "source_slider"):
        if token not in popup_body:
            problems.append(f"volume_popup_rows missing {token}")
    mute_body = _source_function(volume_source, "toggle_volume_icon") or ""
    if "mute_memory" not in mute_body:
        problems.append("toggle_volume_icon does not remember the muted level")
    drag_body = _class_method_source(source, "VolumeFlyout", "dragging") or ""
    if "any_volume_slider_dragging" not in drag_body:
        problems.append("VolumeFlyout.dragging does not protect dragged sliders")
    return problems


def battery_flyout_problems(config_path=None, battery_path=None, network_path=None):
    """T144/T159: battery flyout checks (framework invariants, progression, sum, hide)."""
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    battery_source = _read_ui_source("battery.py", battery_path)
    network_source = _read_ui_source("network.py", network_path)
    problems += flyout_framework_problems(
        source, {"battery": battery_source, "network": network_source}
    )
    source = _combined_source(source, battery_source, network_source)
    for name in (
        "_battery_device_names",
        "_battery_present",
        "_battery_device_state",
        "_battery_summary",
        "_battery_progress_bar",
        "_battery_popup_lines",
        "_power_mode_state",
        "_set_power_mode",
    ):
        if _source_function(source, name) is None:
            problems.append(f"config.py missing {name}()")
    length_body = _class_method_source(source, "SysBattery", "calculate_length") or ""
    if "_present" not in length_body or "return 0" not in length_body:
        problems.append(
            "SysBattery.calculate_length does not hide (return 0) when no battery"
        )
    draw_body = _class_method_source(source, "SysBattery", "draw") or ""
    if "_present" not in draw_body:
        problems.append("SysBattery.draw does not skip drawing when no battery")
    poll_body = _class_method_source(source, "SysBattery", "poll") or ""
    if "_present" not in poll_body:
        problems.append("SysBattery.poll does not check battery presence")
    for token in ("energy_now", "energy_full", "charge_now", "charge_full"):
        if token not in battery_source:
            problems.append(f"ui/battery.py never aggregates multi-battery {token}")
    lines_body = _source_function(source, "_battery_popup_lines") or ""
    for token in ("battery_big_icon", "battery_progress"):
        if token not in lines_body:
            problems.append(f"_battery_popup_lines missing {token}")
    action_body = _class_method_source(source, "BatteryFlyout", "on_action") or ""
    if "power_mode" not in action_body:
        problems.append("BatteryFlyout.on_action does not handle power_mode")
    if "ACCENT" not in lines_body:
        problems.append("_battery_popup_lines does not use rice palette ACCENT")
    mode_body = _source_function(source, "_power_mode_state") or ""
    for token in ("powerprofilesctl", "platform_profile"):
        if token not in mode_body:
            problems.append(f"_power_mode_state does not detect {token}")
    if "platform_profile_choices" not in mode_body:
        problems.append("_power_mode_state does not read platform_profile_choices")
    set_body = _source_function(source, "_set_power_mode") or ""
    if "modes" not in set_body:
        problems.append("_set_power_mode does not restrict to detected modes")
    return problems


def network_flyout_problems(config_path=None, network_path=None, battery_path=None):
    """T145b/T159: network flyout checks (framework invariants, nmcli, actions, no sudo)."""
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    battery_source = _read_ui_source("battery.py", battery_path)
    network_source = _read_ui_source("network.py", network_path)
    problems += flyout_framework_problems(
        source, {"battery": battery_source, "network": network_source}
    )
    source = _combined_source(source, battery_source, network_source)
    for name in (
        "_parse_nmcli_device_status",
        "_parse_nmcli_addresses",
        "_parse_nmcli_wifi_list",
        "_query_network_flyout_state",
        "_network_popup_lines",
        "_apply_network_action",
        "_show_network_popup",
    ):
        if _source_function(source, name) is None:
            problems.append(f"config.py missing {name}()")
    if _class_method_source(source, "SysNetwork", "button_press") is not None:
        problems.append("SysNetwork.button_press still opens the network flyout")
    query_body = _source_function(source, "_query_network_flyout_state") or ""
    for token in ("device", "status", "radio", "wifi", "list", "--rescan"):
        if token not in query_body:
            problems.append(f"_query_network_flyout_state missing nmcli {token}")
    if "fe80" not in query_body:
        problems.append("_query_network_flyout_state does not filter link-local IPv6")
    action_body = _source_function(source, "_apply_network_action") or ""
    for token in ("wifi", "wired", "editor"):
        if token not in action_body:
            problems.append(f"_apply_network_action missing {token} action")
    connect_body = _source_function(source, "_set_device_connected") or ""
    for token in ('"device"', '"connect"', '"disconnect"'):
        if token not in connect_body:
            problems.append(f"_set_device_connected does not call nmcli device {token}")
    lines_body = _source_function(source, "_network_popup_lines") or ""
    for token in ("nm-connection-editor", "NETWORK_EDITOR_PACKAGE", "ACCENT"):
        if token not in lines_body:
            problems.append(f"_network_popup_lines missing {token}")
    network_bodies = "\n".join(
        _source_function(source, name) or ""
        for name in (
            "_run_nmcli",
            "_set_wifi_radio",
            "_set_device_connected",
            "_open_connection_editor",
            "_apply_network_action",
            "_show_network_popup",
        )
    )
    for token in ("sudo", "pkexec"):
        if token in network_bodies:
            problems.append(f"network flyout runs {token}")
    if "networking" in network_bodies:
        problems.append(
            "network flyout uses nmcli networking instead of device connect/disconnect"
        )
    return problems

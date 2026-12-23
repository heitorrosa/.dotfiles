"""Dock, hover preview, thumbnail and taskbar checks."""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .common import REPO
from .helpers import (
    _class_defaults,
    _class_method_source,
    _combined_source,
    _literal_assignment,
    _read_source,
    _read_ui_source,
    _source_class,
    _source_function,
)
from .switcher import parse_switcher_constants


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


def widget_popup_problems(
    config_path=None, network_path=None, battery_path=None, bar_path=None
):
    """T26: bar widgets must not open click popups we own."""
    problems = []
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(
        source,
        _read_ui_source("bar.py", bar_path),
        _read_ui_source("network.py", network_path),
        _read_ui_source("battery.py", battery_path),
    )
    for name in (
        "_is_gsimplecal_window",
        "_place_gsimplecal_window",
        "_schedule_gsimplecal_popup",
        "_toggle_gsimplecal",
    ):
        if _source_function(source, name) is not None:
            problems.append(f"config.py still has gsimplecal popup helper {name}()")
    make_bar = _source_function(source, "_make_bar") or ""
    if "_toggle_gsimplecal" in make_bar:
        problems.append("Clock still toggles the gsimplecal popup")
    for cls, method in (
        ("VolumeDockWidget", "button_press"),
        ("SysNetwork", "button_press"),
        ("SysBattery", "button_press"),
    ):
        if _class_method_source(source, cls, method) is not None:
            problems.append(f"{cls}.{method} still opens a widget popup")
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


def hover_preview_problems(dock_path=None, config_path=None, previews_path=None):
    problems = []
    dpath = Path(dock_path) if dock_path else REPO / "dock.py"
    cpath = Path(config_path) if config_path else REPO / "config.py"
    ppath = Path(previews_path) if previews_path else REPO / "ui" / "previews.py"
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
    previews = _read_source(ppath)
    if previews is None:
        problems.append(f"cannot read ui/previews.py: {ppath}")
    else:
        for method in ("_update_preview", "_show_preview", "_hide_preview"):
            if not re.search(r"(?m)^\s*def\s+" + method + r"\s*\(", previews):
                problems.append(f"ui/previews.py missing {method} hover preview method")
        if "self.preview_delay" not in previews:
            problems.append("ui/previews.py hover preview does not use preview_delay")
        if "self.preview_width" not in previews or "self.preview_height" not in previews:
            problems.append(
                "ui/previews.py hover preview does not use preview_width/preview_height"
            )
        if "_resolve_thumbnail" not in previews:
            problems.append(
                "ui/previews.py hover preview does not reuse thumbnails._resolve_thumbnail"
            )
    cfg = _read_source(cpath)
    if cfg is None:
        problems.append(f"cannot read config.py: {cpath}")
    elif re.search(r"preview_enabled\s*=\s*False", cfg):
        problems.append("config.py disables dock preview_enabled")
    return problems


def thumbnail_reuse_problems(thumbnails_path=None, previews_path=None):
    """T120: memory-only thumbnail cache and synchronous bounded previews."""
    problems = []
    sw_path = Path(thumbnails_path) if thumbnails_path else REPO / "thumbnails.py"
    sw = _read_source(sw_path)
    if sw is None:
        problems.append(f"cannot read thumbnails.py: {sw_path}")
    else:
        match = re.search(
            r"(?m)^_THUMB_CACHE_FRESH_SECONDS\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*$",
            sw,
        )
        if not match:
            problems.append("thumbnails.py missing bounded _THUMB_CACHE_FRESH_SECONDS")
        elif not (0.0 < float(match.group(1)) <= 5.0):
            problems.append(
                "thumbnails.py thumbnail freshness is not bounded: "
                f"{match.group(1)}s"
            )
        if not re.search(r"(?m)^_THUMB_CACHE_MAX_BYTES\s*=\s*[0-9*\s]+$", sw):
            problems.append("thumbnails.py missing in-RAM _THUMB_CACHE_MAX_BYTES cap")
        for token, label in (
            ("_thumb_cache_dir", "on-disk cache directory"),
            ("_thumb_cache_commit_tmp", "disk commit helper"),
            ("shutil.copyfile", "disk cache copies"),
            ("os.replace", "disk cache renames"),
        ):
            if token in sw:
                problems.append(f"thumbnails.py still has {label} ({token})")
        resolve = _source_function(sw, "_resolve_thumbnail") or ""
        if resolve:
            for token, label in (
                (
                    "_thumb_cache_get(wid, max_age=_THUMB_CACHE_FRESH_SECONDS)",
                    "fresh cache lookup before capture",
                ),
                ("_thumb_cache_materialize(", "synchronous cached image write"),
                ("deadline=None", "bounded capture deadline"),
                ("_thumb_cache_put(wid, captured)", "captured bytes cached in RAM"),
                ("_thumb_cache_get(wid)", "stale cache fallback"),
            ):
                if token not in resolve:
                    problems.append(f"thumbnails._resolve_thumbnail missing {label}")
        else:
            problems.append("thumbnails.py missing _resolve_thumbnail()")
        put = _source_function(sw, "_thumb_cache_put") or ""
        if "_maybe_thumb_cache_prune()" not in put:
            problems.append("_thumb_cache_put does not throttle cache pruning")
        if "_thumb_cache_prune()" not in put:
            problems.append("_thumb_cache_put does not enforce the RAM cap")
        cleanup = _source_function(sw, "_thumb_cache_cleanup_disk") or ""
        if not cleanup or "_THUMB_CACHE_NAME" not in cleanup:
            problems.append("thumbnails.py missing one-shot legacy cache cleanup")
    dpath = Path(previews_path) if previews_path else REPO / "ui" / "previews.py"
    previews = _read_source(dpath)
    if previews is None:
        problems.append(f"cannot read ui/previews.py: {dpath}")
    else:
        preview = (
            _class_method_source(previews, "PreviewMixin", "_preview_image_path") or ""
        )
        if not preview:
            problems.append("ui/previews.py missing _preview_image_path()")
        else:
            if "_thumb_cache_get" not in preview or "get_cached(" not in preview:
                problems.append("dock preview does not check cached thumbnails")
            if "_thumb_cache_materialize" not in preview:
                problems.append("dock preview does not present cached bytes")
            if "_xopen" not in preview:
                problems.append("dock preview does not open X for cache misses")
            elif (
                "get_cached(" in preview
                and preview.index("get_cached(") > preview.index("_xopen")
            ):
                problems.append("dock preview opens X before checking cache")
            if "deadline=" not in preview:
                problems.append("dock preview capture is not bounded")
        if _class_method_source(previews, "PreviewMixin", "_prewarm_preview") is None:
            problems.append("ui/previews.py missing hover-delay prewarm")
        update = _class_method_source(previews, "PreviewMixin", "_update_preview") or ""
        if "_prewarm_preview(" not in update:
            problems.append("_update_preview does not prewarm during the delay")
        if _class_method_source(previews, "PreviewMixin", "_preview_file") is None:
            problems.append("ui/previews.py missing preview scratch file helper")
    return problems


def thumbnail_reuse_behavior_problems(thumbnails_path=None, dock_path=None):
    """T120: run memory-cache, RAM-cap, bounded-capture and dock sync checks."""
    problems = []
    sw_path = Path(thumbnails_path) if thumbnails_path else REPO / "thumbnails.py"
    try:
        spec = importlib.util.spec_from_file_location(
            "checks_switcher_thumb_cache", sw_path
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        orig_tmp = mod.TMP_BASE
        orig_capture = mod._capture_thumbnail
        orig_cleaned = mod._THUMB_DISK_CLEANED[0]
        orig_max = mod._THUMB_CACHE_MAX_BYTES
        with tempfile.TemporaryDirectory() as td:
            mod.TMP_BASE = td
            mod._THUMB_DISK_CLEANED[0] = True  # never touch the live cache
            mod._THUMB_CACHE.clear()
            calls = []

            class FakeWindow:
                wid = 5101

            def fake_capture(dpy, win, max_w, max_h, out_path):
                calls.append(out_path)
                with open(out_path, "wb") as fh:
                    fh.write(b"png")
                return True

            win = FakeWindow()
            mod._capture_thumbnail = fake_capture
            try:
                fresh_out = os.path.join(td, "out.png")
                first = mod._resolve_thumbnail(object(), win, 220, 132, fresh_out)
                if first != fresh_out or len(calls) != 1:
                    problems.append("thumbnail capture did not present synchronously")
                with open(first, "rb") as fh:
                    if fh.read() != b"png":
                        problems.append("synchronous thumbnail file is empty")
                if mod._thumb_cache_get(5101) != b"png":
                    problems.append("captured thumbnail was not cached in RAM")
                second = mod._resolve_thumbnail(object(), win, 220, 132, fresh_out)
                if second != fresh_out or len(calls) != 1:
                    problems.append("fresh cached thumbnail did not skip capture")
                mod._THUMB_CACHE[5101]["stamp"] = (
                    time.time() - mod._THUMB_CACHE_FRESH_SECONDS - 1
                )
                if (
                    mod._thumb_cache_get(
                        5101, max_age=mod._THUMB_CACHE_FRESH_SECONDS
                    )
                    is not None
                ):
                    problems.append("stale cached thumbnail reported fresh")
                third = mod._resolve_thumbnail(object(), win, 220, 132, fresh_out)
                if third != fresh_out or len(calls) != 2:
                    problems.append("stale cached thumbnail was not refreshed")
                mod._THUMB_CACHE[5101]["stamp"] = (
                    time.time() - mod._THUMB_CACHE_FRESH_SECONDS - 1
                )
                mod._capture_thumbnail = lambda *args, **kwargs: False
                if (
                    mod._resolve_thumbnail(object(), win, 220, 132, fresh_out)
                    != fresh_out
                ):
                    problems.append("failed capture did not fall back to stale cache")
                if os.path.exists(os.path.join(td, mod._THUMB_CACHE_NAME)):
                    problems.append("thumbnail capture wrote the disk cache")
                mod._THUMB_CACHE.clear()
                mod._THUMB_CACHE_MAX_BYTES = 10
                mod._thumb_cache_put(6001, b"aaaa")
                mod._thumb_cache_put(6002, b"bbbb")
                mod._thumb_cache_put(6003, b"cccc")
                if set(mod._THUMB_CACHE) != {6002, 6003}:
                    problems.append("in-RAM cap did not evict the LRU entry")
            finally:
                mod._capture_thumbnail = orig_capture
                mod.TMP_BASE = orig_tmp
                mod._THUMB_DISK_CLEANED[0] = orig_cleaned
                mod._THUMB_CACHE_MAX_BYTES = orig_max
                mod._THUMB_CACHE.clear()
    except Exception as exc:
        problems.append(f"thumbnail cache behavior check raised: {exc}")
    dpath = Path(dock_path) if dock_path else REPO / "dock.py"
    try:
        spec = importlib.util.spec_from_file_location(
            "checks_dock_preview_cache", dpath
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, "_preview_cache_self_test", None)
        if not callable(fn):
            problems.append("dock.py missing _preview_cache_self_test()")
        elif fn() is not True:
            problems.append("_preview_cache_self_test() did not return True")
    except Exception as exc:
        problems.append(f"preview cache self-test raised: {exc}")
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


def preview_clamp_problems(previews_path=None):
    """T57: preview position clamps to bar.screen and converts via current_screen."""
    path = Path(previews_path) if previews_path else REPO / "ui" / "previews.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read ui/previews.py: {path}"]
    body = _class_method_source(source, "PreviewMixin", "_preview_position")
    if body is None:
        return ["PreviewMixin missing _preview_position()"]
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


def preview_key_order_problems(previews_path=None):
    """T57: _preview_key is latched only after _show_preview reports success."""
    path = Path(previews_path) if previews_path else REPO / "ui" / "previews.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read ui/previews.py: {path}"]
    problems = []
    update = _class_method_source(source, "PreviewMixin", "_update_preview")
    show = _class_method_source(source, "PreviewMixin", "_show_preview")
    if update is None:
        problems.append("PreviewMixin missing _update_preview()")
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
        problems.append("PreviewMixin missing _show_preview()")
    else:
        if not re.search(r"return True\s*$", show):
            problems.append("_show_preview does not return True on success")
        if "return False" not in show:
            problems.append("_show_preview does not return False on failure")
    return problems


def preview_strip_problems(dock_path=None, previews_path=None):
    """T92: grouped hover preview strip, thumbnail click and drag-reorder."""
    dpath = Path(dock_path) if dock_path else REPO / "dock.py"
    ppath = Path(previews_path) if previews_path else REPO / "ui" / "previews.py"
    source = _read_source(dpath)
    if source is None:
        return [f"cannot read dock.py: {dpath}"]
    previews = _read_source(ppath)
    if previews is None:
        return [f"cannot read ui/previews.py: {ppath}"]
    problems = []
    for method, label in (
        ("_ordered_windows", "per-item window ordering"),
        ("_reorder_group_window", "drag reorder helper"),
    ):
        if _class_method_source(source, "DockWidget", method) is None:
            problems.append(f"DockWidget missing {method}() ({label})")
    for method, label in (
        ("_bind_preview_drag", "preview drag wrappers"),
        ("_preview_drag_press", "drag press handler"),
        ("_preview_drag_motion", "drag motion handler"),
        ("_preview_drag_release", "drag release handler"),
        ("_pointer_in_preview", "preview hover region"),
    ):
        if _class_method_source(previews, "PreviewMixin", method) is None:
            problems.append(f"PreviewMixin missing {method}() ({label})")
    targets = _class_method_source(previews, "PreviewMixin", "_preview_targets")
    if targets is None or "self._ordered_windows(" not in targets:
        problems.append("_preview_targets does not order preview windows")
    show = _class_method_source(previews, "PreviewMixin", "_show_preview")
    if show is None:
        problems.append("PreviewMixin missing _show_preview()")
    else:
        for token, label in (
            ("self._preview_strip", "strip metadata"),
            ("self._bind_preview_drag(", "multi-window drag binding"),
            ("cols=count", "grid columns matching window count"),
            ("self._preview_rect", "preview pointer rectangle"),
        ):
            if token not in show:
                problems.append(f"_show_preview missing {label}")
    release = _class_method_source(previews, "PreviewMixin", "_preview_drag_release")
    if release is None:
        problems.append("PreviewMixin missing _preview_drag_release()")
    else:
        if "self._reorder_group_window(" not in release:
            problems.append("_preview_drag_release does not reorder groups on drag")
        if "self._hide_preview()" not in release:
            problems.append("_preview_drag_release does not hide preview after reorder")
        if "self._trigger_pulse(" not in release:
            problems.append("_preview_drag_release does not pulse on thumbnail click")
    leave = _class_method_source(source, "DockWidget", "mouse_leave")
    if leave is None or "self._pointer_in_preview()" not in leave:
        problems.append("mouse_leave hides preview while pointer is over strip")
    update = _class_method_source(source, "DockWidget", "_update_pointer")
    if update is None or "_pointer_in_preview(pointer_root)" not in update:
        problems.append("_update_pointer does not retain hover over strip")
    ensure = _class_method_source(source, "DockWidget", "_ensure_items")
    if ensure is None or "self._ordered_windows(" not in ensure:
        problems.append("_ensure_items does not reapply persisted window order")
    target = _class_method_source(source, "DockWidget", "_target_window")
    if target is None or "self._ordered_windows(" not in target:
        problems.append("_target_window ignores persisted window order")
    return problems


def preview_strip_behavior_problems(dock_path=None):
    """T92: run dock.py's offline grouped-preview assertions."""
    path = Path(dock_path) if dock_path else REPO / "dock.py"
    if not path.is_file():
        return [f"cannot read dock.py: {path}"]
    if sys.flags.optimize:
        # The preview self-test relies on assert side effects, which -O strips.
        # Re-run it in a child interpreter with optimization disabled.
        code = (
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('checks_dock_preview', {str(path)!r})\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "fn = getattr(mod, '_preview_strip_self_test', None)\n"
            "if not callable(fn):\n"
            "    sys.exit(3)\n"
            "sys.exit(0 if fn() is True else 2)\n"
        )
        env = dict(os.environ)
        env.pop("PYTHONOPTIMIZE", None)
        try:
            proc = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
        except Exception as exc:
            return [f"preview strip self-test subprocess failed: {exc}"]
        if proc.returncode == 3:
            return ["dock.py missing _preview_strip_self_test()"]
        if proc.returncode != 0:
            lines = (proc.stderr or proc.stdout).strip().splitlines()
            tail = lines[-1] if lines else f"exit code {proc.returncode}"
            return [f"preview strip self-test raised: {tail}"]
        return []
    try:
        spec = importlib.util.spec_from_file_location("checks_dock_preview", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, "_preview_strip_self_test", None)
        if not callable(fn):
            return ["dock.py missing _preview_strip_self_test()"]
        if fn() is not True:
            return ["_preview_strip_self_test() did not return True"]
    except Exception as exc:
        return [f"preview strip self-test raised: {exc}"]
    return []


def tasklist_fallback_problems(config_path=None, bar_path=None):
    """T57: TaskList fallback is per-bar dock presence, not global state."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(source, _read_ui_source("bar.py", bar_path))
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


def taskbar_stacking_problems(config_path=None, bar_path=None):
    """T78b: taskbar/dock windows restack above normal/floating windows."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    source = _combined_source(source, _read_ui_source("bar.py", bar_path))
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

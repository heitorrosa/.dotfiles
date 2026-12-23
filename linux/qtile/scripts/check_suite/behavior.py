"""Opt-in behavior checks driving libqtile and XTEST."""
import ast
import subprocess
import time
import traceback
from pathlib import Path

from .common import BEHAVIOR_CHECKS, WORKSPACE_BASES
from .switcher import switcher_config_problems, switcher_geometry_problems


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
        client.call("simulate_keypress", ["mod4", "control"], "d")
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
        client.call("simulate_keypress", ["mod4", "control"], "d")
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
            client.call("simulate_keypress", ["mod4", "control"], "d")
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
        conn, ext, alt_kc, _root, (xtest_w, xtest_h), (orig_px, orig_py) = (
            _xtest_open()
        )
        root_w = root_w or xtest_w
        root_h = root_h or xtest_h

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
            _xtest_alt_drag(conn, ext, alt_kc, 1, (sx, sy), (ex, ey))
        finally:
            try:
                # Restore pointer position even on failure.
                _xtest_fake(conn, ext, 6, 0, orig_px, orig_py)
            except Exception:
                pass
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

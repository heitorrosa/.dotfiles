"""Live-session checks: syntax, IPC, processes, screens, groups, battery, font, desktop."""
import json
import re
import subprocess
import sys
import time

from .common import EXPECTED_GROUPS, PROCESS_NAMES, REPO, SCRIPT_DIR, run_cmd
from .desktop import desktop_geometry_problems
from .helpers import STALE_CONFIG_PREFIX, config_bar_auto_hide, config_snapshot
from .source_guards import battery_problems, config_battery_widget_names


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


def check_screens(
    report, probe, probe_ev, config_path=None, deployed_config_path=None
):
    qt = probe["qtile"]
    screens = qt.get("screens") or []
    randr = probe.get("randr") or {}
    monitors = randr.get("monitors") or []
    bars = qt.get("bars") or []
    auto_hide_enabled, auto_hide_problems = config_bar_auto_hide(
        config_path, deployed_config_path
    )
    config_snapshots = {
        "checked": config_snapshot(config_path or REPO / "config.py"),
        "deployed": (
            config_snapshot(deployed_config_path) if deployed_config_path else None
        ),
    }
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
                "config_snapshot": config_snapshots,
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
            if int(b.get("height", -1)) != 44:
                problems.append(f"screen {idx}: bottom bar height {b.get('height')} != 44")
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
                    elif any(
                        p.startswith(STALE_CONFIG_PREFIX) for p in auto_hide_problems
                    ):
                        mapped_detail += (
                            "; T15 auto-hide assertions skipped for a stale config "
                            "snapshot: " + "; ".join(auto_hide_problems)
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
                "config_snapshot": config_snapshots,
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
                "(T15 auto_hide verified)"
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

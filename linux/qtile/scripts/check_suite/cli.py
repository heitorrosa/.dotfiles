"""Automated read-only acceptance checks for the Qtile rice.

Default checks are non-mutating: syntax, IPC, processes, screens/bars, groups,
battery widget, font, and desktop-window properties. Behavior checks (Alt+Tab,
Win+D, Alt+m, workspace switch, AltSnap desktop/tiled drag) are opt-in with
--behavior and snapshot/restore user-session state where possible.

No xdotool/wmctrl/jq/PIL: uses Python libqtile/xcffib/dbus, xfce4-screenshooter,
xprop, pgrep and standard utilities only.
"""
import argparse
import datetime
import json
import os
from pathlib import Path

from .behavior import run_behavior_checks
from .common import BEHAVIOR_CHECKS, DEPLOYED_CONFIG, Report, utc_now
from .live import (
    check_battery,
    check_desktop,
    check_font,
    check_groups,
    check_ipc,
    check_processes,
    check_screens,
    check_syntax,
    run_probe,
)
from .report import write_markdown
from .selftest import run_self_test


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
        check_ipc(report, args.ipc_retries, args.ipc_retry_delay)
        probe, probe_ev = run_probe(report)
        if probe is not None:
            check_screens(
                report,
                probe,
                probe_ev,
                deployed_config_path=(
                    DEPLOYED_CONFIG if DEPLOYED_CONFIG.is_file() else None
                ),
            )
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

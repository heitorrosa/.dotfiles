#!/usr/bin/env python3
"""Read-only Qtile session probe.

Uses libqtile's IPC CommandClient plus xcffib.randr (no xrandr/xdotool/wmctrl).
Prints one JSON document to stdout. Exits 2 with a clear error when DISPLAY or
the Qtile IPC socket is unavailable.
"""
import argparse
import ast
import datetime
import json
import os
import subprocess
import sys

TARGET_PROCS = (
    "qtile",
    "picom",
    "dunst",
    "pcmanfm-qt",
    "xsettingsd",
    "xss-lock",
    "polkit-gnome-au",
    "Xorg",
    "lightdm",
)


def die(message):
    print(f"qtile-probe: error: {message}", file=sys.stderr)
    sys.exit(2)


def json_default(value):
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def parse_eval(value):
    if isinstance(value, str):
        try:
            return ast.literal_eval(value)
        except (SyntaxError, ValueError):
            return value
    return value


def get_processes():
    try:
        out = subprocess.check_output(
            ["ps", "-eo", "pid=,ppid=,comm=,rss=,pcpu=,args="],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception as exc:
        return {"error": str(exc), "counts": {}, "processes": []}
    processes = []
    counts = {name: 0 for name in TARGET_PROCS}
    for line in out.splitlines():
        parts = line.strip().split(None, 5)
        if len(parts) < 5:
            continue
        pid, ppid, comm, rss, pcpu = parts[:5]
        args = parts[5] if len(parts) > 5 else ""
        if comm not in counts:
            continue
        counts[comm] += 1
        processes.append(
            {
                "pid": int(pid),
                "ppid": int(ppid),
                "comm": comm,
                "rss_kb": int(rss),
                "pcpu": float(pcpu),
                "args": args,
            }
        )
    processes.sort(key=lambda p: (p["comm"], p["pid"]))
    return {"counts": counts, "processes": processes}


def get_randr():
    import xcffib
    import xcffib.randr  # noqa: F401 - registers randr extension
    import xcffib.xproto  # noqa: F401 - registers core protocol

    conn = xcffib.Connection()
    try:
        root = conn.setup.roots[0].root
        geom = conn.core.GetGeometry(root).reply()
        ext = conn(xcffib.randr.key)
        resources = ext.GetScreenResources(root).reply()
        primary = None
        try:
            primary = ext.GetOutputPrimary(root).reply().output
        except Exception:
            primary = None

        def decode_name(name):
            if isinstance(name, str):
                return name
            try:
                return bytes(name).decode("utf-8", "replace")
            except Exception:
                return str(name)

        outputs = []
        monitors = []
        for output in resources.outputs:
            info = ext.GetOutputInfo(output, resources.config_timestamp).reply()
            name = decode_name(info.name)
            active = bool(info.crtc)
            crtc_info = None
            if active:
                ci = ext.GetCrtcInfo(info.crtc, resources.config_timestamp).reply()
                crtc_info = {
                    "x": ci.x,
                    "y": ci.y,
                    "width": ci.width,
                    "height": ci.height,
                    "rotation": ci.rotation,
                }
                monitors.append(
                    {
                        "name": name,
                        "output": output,
                        "crtc": info.crtc,
                        "x": ci.x,
                        "y": ci.y,
                        "width": ci.width,
                        "height": ci.height,
                        "rotation": ci.rotation,
                        "primary": output == primary,
                    }
                )
            outputs.append(
                {
                    "name": name,
                    "output": output,
                    "connected": info.connection == 0,
                    "connection": info.connection,
                    "crtc": info.crtc,
                    "active": active,
                    "primary": output == primary,
                    "crtc_info": crtc_info,
                }
            )
        monitors.sort(key=lambda m: (m["x"], m["y"], m["name"]))
        outputs.sort(key=lambda o: o["name"])
        return {
            "root": root,
            "width": geom.width,
            "height": geom.height,
            "primary": primary,
            "monitors": monitors,
            "outputs": outputs,
        }
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass


def gap_rect(gap):
    if gap is None:
        return None
    if isinstance(gap, dict):
        if all(k in gap for k in ("x", "y", "width", "height")):
            return {k: int(gap[k]) for k in ("x", "y", "width", "height")}
        return None
    if isinstance(gap, (list, tuple)) and len(gap) >= 4:
        return {
            "x": int(gap[0]),
            "y": int(gap[1]),
            "width": int(gap[2]),
            "height": int(gap[3]),
        }
    return None


def find_internal_window(rect, internal_windows):
    best = None
    best_score = -1
    for iw in internal_windows:
        try:
            ix, iy = int(iw["x"]), int(iw["y"])
            iw_w, iw_h = int(iw["width"]), int(iw["height"])
        except Exception:
            continue
        overlap_w = max(0, min(rect["x"] + rect["width"], ix + iw_w) - max(rect["x"], ix))
        overlap_h = max(0, min(rect["y"] + rect["height"], iy + iw_h) - max(rect["y"], iy))
        area = overlap_w * overlap_h
        if area <= 0:
            continue
        score = area + (1000 if abs(ix - rect["x"]) <= 2 and abs(iy - rect["y"]) <= 2 else 0)
        if score > best_score:
            best_score = score
            best = iw
    return best


def query_map_states(wids):
    """Return X11 MapState for each window id (2 == Viewable/mapped)."""
    names = {0: "Unmapped", 1: "Unviewable", 2: "Viewable"}
    out = {}
    try:
        import xcffib
        import xcffib.xproto  # noqa: F401
    except Exception as exc:
        for wid in wids:
            out[int(wid)] = {
                "map_state": None,
                "mapped": False,
                "map_state_name": f"xcffib unavailable: {exc}",
            }
        return out
    conn = None
    try:
        conn = xcffib.Connection()
    except Exception as exc:
        for wid in wids:
            out[int(wid)] = {
                "map_state": None,
                "mapped": False,
                "map_state_name": f"X11 connection failed: {exc}",
            }
        return out
    try:
        for wid in wids:
            try:
                state = int(conn.core.GetWindowAttributes(int(wid)).reply().map_state)
                out[int(wid)] = {
                    "map_state": state,
                    "mapped": state == 2,
                    "map_state_name": names.get(state, str(state)),
                }
            except Exception as exc:
                out[int(wid)] = {
                    "map_state": None,
                    "mapped": False,
                    "map_state_name": f"error: {exc}",
                }
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass
    return out


def get_qtile():
    from libqtile.command.client import CommandClient

    try:
        client = CommandClient()
    except Exception as exc:
        raise RuntimeError(f"cannot connect to Qtile IPC: {exc}") from exc

    try:
        status = client.call("status")
    except Exception as exc:
        raise RuntimeError(f"Qtile IPC status failed: {exc}") from exc

    calls = {}
    for name in (
        "get_screens",
        "get_groups",
        "windows",
        "internal_windows",
        "list_widgets",
        "get_current_group",
    ):
        try:
            calls[name] = client.call(name) if name != "get_current_group" else None
        except Exception:
            calls[name] = None

    def ev(expr):
        try:
            return parse_eval(client.call("eval", expr))
        except Exception:
            return None

    current_group = ev("self.current_group.name if self.current_group else None")
    current_window = ev(
        "self.current_window.window.wid if self.current_window else None"
    )
    extra = ev(
        "{w.window.wid: {'wm_type': w.window.get_wm_type(), "
        "'net_wm_state': list(w.window.get_net_wm_state()), "
        "'screen': (w.group.screen.index if w.group and w.group.screen else None), "
        "'can_steal_focus': bool(w.can_steal_focus)} "
        "for w in self.windows_map.values() "
        "if type(w).__name__ == 'Window'}"
    )
    if not isinstance(extra, dict):
        extra = {}
    # Eval may return integer keys; normalize to int where possible.
    mapped_extra = {}
    for key, value in extra.items():
        try:
            mapped_extra[int(key)] = value
        except (TypeError, ValueError):
            mapped_extra[key] = value
    extra = mapped_extra

    screens = calls.get("get_screens") or []
    groups = calls.get("get_groups") or {}
    if isinstance(groups, dict):
        for info in groups.values():
            if isinstance(info, dict):
                for key in ("tiled_windows",):
                    if isinstance(info.get(key), set):
                        info[key] = sorted(info[key])

    basic_windows = calls.get("windows") or []
    internal_windows = calls.get("internal_windows") or []
    windows = []
    for win in basic_windows:
        wid = win.get("id")
        ex = extra.get(wid, {}) if isinstance(extra, dict) else {}
        item = dict(win)
        item["geometry"] = {
            "x": win.get("x"),
            "y": win.get("y"),
            "width": win.get("width"),
            "height": win.get("height"),
        }
        item["wm_type"] = ex.get("wm_type") if ex else None
        item["screen"] = ex.get("screen") if ex else None
        item["net_wm_state"] = ex.get("net_wm_state", []) if ex else []
        item["can_steal_focus"] = ex.get("can_steal_focus") if ex else None
        windows.append(item)

    bars = []
    for screen in screens:
        gaps = screen.get("gaps") or {}
        if not isinstance(gaps, dict):
            continue
        for edge in ("top", "bottom", "left", "right"):
            rect = gap_rect(gaps.get(edge))
            if rect is None:
                continue
            matched = find_internal_window(rect, internal_windows)
            bars.append(
                {
                    "screen": screen.get("index"),
                    "edge": edge,
                    "x": rect["x"],
                    "y": rect["y"],
                    "width": rect["width"],
                    "height": rect["height"],
                    "internal_window": matched,
                    "map_state": None,
                    "mapped": False,
                    "map_state_name": "no matched internal window",
                }
            )
    bar_wids = []
    for bar in bars:
        matched = bar.get("internal_window")
        if isinstance(matched, dict) and matched.get("id") is not None:
            try:
                bar_wids.append(int(matched["id"]))
            except (TypeError, ValueError):
                pass
    if bar_wids:
        states = query_map_states(sorted(set(bar_wids)))
        for bar in bars:
            matched = bar.get("internal_window")
            if not isinstance(matched, dict) or matched.get("id") is None:
                continue
            try:
                info = states.get(int(matched["id"]))
            except (TypeError, ValueError):
                info = None
            if info:
                bar["map_state"] = info.get("map_state")
                bar["mapped"] = info.get("mapped")
                bar["map_state_name"] = info.get("map_state_name")
    bars.sort(key=lambda b: (b["screen"], b["edge"]))

    battery_raw = ev(
        "[(s.index, type(w).__name__, getattr(w, 'poll', lambda: None)()) "
        "for s in self.screens if getattr(s, 'bottom', None) is not None "
        "for w in s.bottom.widgets "
        "if 'battery' in type(w).__name__.lower() or 'upower' in type(w).__name__.lower()]"
    )
    battery_widgets = []
    if isinstance(battery_raw, (list, tuple)):
        for item in battery_raw:
            try:
                screen_idx, cls_name, polled = item
            except (TypeError, ValueError):
                continue
            battery_widgets.append(
                {"screen": screen_idx, "class": cls_name, "text": polled}
            )

    return {
        "status": status,
        "current_group": current_group,
        "current_window": current_window,
        "screens": screens,
        "groups": groups,
        "windows": windows,
        "internal_windows": internal_windows,
        "widgets": calls.get("list_widgets") or [],
        "battery_widgets": battery_widgets,
        "bars": bars,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compact", action="store_true", help="compact JSON output")
    args = parser.parse_args()

    display = os.environ.get("DISPLAY")
    if not display:
        die("DISPLAY is not set (run inside the X11 session)")

    try:
        qtile = get_qtile()
    except Exception as exc:
        die(str(exc))
    try:
        randr = get_randr()
    except Exception as exc:
        die(f"cannot query XRandR on DISPLAY={display}: {exc}")

    probe = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "display": display,
        "qtile": qtile,
        "randr": randr,
        "processes": get_processes(),
    }
    json.dump(
        probe,
        sys.stdout,
        indent=None if args.compact else 2,
        sort_keys=True,
        default=json_default,
    )
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

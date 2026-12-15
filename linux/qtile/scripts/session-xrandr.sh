#!/usr/bin/env bash
# session-xrandr.sh — apply the session display layout once, at login.
# HDMI-2 is primary at 0x0; the laptop panel (eDP-1) is disabled. Uses the
# xrandr CLI when present, otherwise python-xcffib (no extra packages).
# Safe to re-run: with HDMI-2 disconnected the current layout is untouched.
set -u

if command -v xrandr >/dev/null 2>&1; then
  if query="$(xrandr --query 2>/dev/null)"; then
    if printf '%s\n' "$query" | grep -q '^HDMI-2 connected'; then
      xrandr --output eDP-1 --off --output HDMI-2 --primary --pos 0x0 --auto
      exit $?
    fi
    exit 0
  fi
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "session-xrandr: neither working xrandr nor python3 is available" >&2
  exit 0
fi

exec python3 - <<'PY'
import sys

try:
    import xcffib
except ImportError:
    print("session-xrandr: python xcffib is not installed", file=sys.stderr)
    raise SystemExit(0)

STATUS = {0: "Success", 1: "InvalidConfigTime", 2: "InvalidTime", 3: "Failed"}


def status_name(status):
    return STATUS.get(status, f"status {status}")


def main(conn):
    setup = conn.get_setup()
    root = setup.roots[0].root
    randr = conn(xcffib.randr.key)

    def resources():
        return randr.GetScreenResources(root).reply()

    def output_info(output, res):
        info = randr.GetOutputInfo(output, res.config_timestamp).reply()
        if info.status != 0:
            raise RuntimeError(
                f"GetOutputInfo({output}) returned {status_name(info.status)}"
            )
        return info

    def crtc_info(crtc, config_timestamp):
        info = randr.GetCrtcInfo(crtc, config_timestamp).reply()
        if info.status != 0:
            raise RuntimeError(
                f"GetCrtcInfo({crtc}) returned {status_name(info.status)}"
            )
        return info

    def set_crtc(crtc, mode, rotation, outputs):
        # Fresh timestamps each time: stale values are silently rejected with
        # InvalidTime/InvalidConfigTime, so a layout change would be a no-op.
        res = resources()
        reply = randr.SetCrtcConfig(
            crtc,
            res.timestamp,
            res.config_timestamp,
            0,
            0,
            mode,
            rotation,
            len(outputs),
            list(outputs),
            is_checked=True,
        ).reply()
        if reply.status != 0:
            raise RuntimeError(
                f"SetCrtcConfig(crtc={crtc}) returned {status_name(reply.status)}"
            )

    res = resources()
    connected = {}
    for output in res.outputs:
        info = output_info(output, res)
        if info.connection == 0:
            name = bytes(info.name).decode("ascii", "replace")
            connected[name] = (output, info)

    if "HDMI-2" not in connected:
        return 0
    hdmi, hinfo = connected["HDMI-2"]
    if not hinfo.modes:
        print("session-xrandr: HDMI-2 advertises no modes", file=sys.stderr)
        return 0

    crtc = hinfo.crtc
    if crtc:
        cinfo = crtc_info(crtc, res.config_timestamp)
        mode = cinfo.mode or hinfo.modes[0]
        rotation = cinfo.rotation or 1
    else:
        # First mode is the RandR preferred mode. Prefer a free CRTC so an
        # active panel keeps its CRTC until the explicit disable step below.
        mode = hinfo.modes[0]
        rotation = 1
        crtc = None
        for candidate in hinfo.crtcs:
            if not crtc_info(candidate, res.config_timestamp).outputs:
                crtc = candidate
                break
        if crtc is None:
            crtc = hinfo.crtcs[0]

    set_crtc(crtc, mode, rotation, [hdmi])

    # Re-read state after the HDMI-2 change; disable eDP-1 only if it is still
    # driving a CRTC (it may have shared the one just reassigned).
    res = resources()
    edp = None
    einfo = None
    for output in res.outputs:
        info = output_info(output, res)
        if bytes(info.name).decode("ascii", "replace") == "eDP-1":
            edp, einfo = output, info
            break
    if edp is not None and einfo.connection == 0 and einfo.crtc:
        ecrtc = einfo.crtc
        ecinfo = crtc_info(ecrtc, res.config_timestamp)
        remaining = [o for o in ecinfo.outputs if o != edp]
        if remaining:
            set_crtc(ecrtc, ecinfo.mode, ecinfo.rotation, remaining)
        else:
            set_crtc(ecrtc, 0, ecinfo.rotation, [])

    randr.SetOutputPrimary(root, hdmi, is_checked=False)
    primary = randr.GetOutputPrimary(root).reply().output
    if primary != hdmi:
        raise RuntimeError(
            f"SetOutputPrimary failed (primary={primary}, expected={hdmi})"
        )
    return 0


conn = xcffib.Connection()
try:
    raise SystemExit(main(conn))
except Exception as exc:
    print(f"session-xrandr: {exc}", file=sys.stderr)
    raise SystemExit(1)
finally:
    conn.disconnect()
PY

#!/usr/bin/env bash
# capture.sh — timestamped screenshot plus read-only session state snapshot.
# Usage: scripts/capture.sh OUTDIR [--window]
# No destructive actions. Writes screenshot, qtile-probe JSON, ps snapshot and
# xprop -root output into OUTDIR.
set -uo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/capture.sh OUTDIR [--window]

  OUTDIR    Directory to create/use for artifacts (required)
  --window  Capture the active window instead of the full screen

Files written (timestamped with YYYYmmdd-HHMMSS):
  screenshot-<stamp>.png
  qtile-probe-<stamp>.json
  processes-<stamp>.txt
  xprop-root-<stamp>.txt
EOF
}

OUTDIR=""
WINDOW_MODE=0
for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --window) WINDOW_MODE=1 ;;
    --*) echo "capture.sh: unknown option: $arg" >&2; usage >&2; exit 2 ;;
    *)
      if [ -n "$OUTDIR" ]; then
        echo "capture.sh: too many positional arguments" >&2
        usage >&2
        exit 2
      fi
      OUTDIR="$arg"
      ;;
  esac
done
if [ -z "$OUTDIR" ]; then
  usage >&2
  exit 2
fi
if [ -z "${DISPLAY:-}" ]; then
  echo "capture.sh: error: DISPLAY is not set (run inside the X11 session)" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUTDIR" || { echo "capture.sh: cannot create $OUTDIR" >&2; exit 1; }

SCREENSHOT="$OUTDIR/screenshot-$STAMP.png"
PROBE_JSON="$OUTDIR/qtile-probe-$STAMP.json"
PROCESSES_TXT="$OUTDIR/processes-$STAMP.txt"
XPROP_TXT="$OUTDIR/xprop-root-$STAMP.txt"
rc=0

detect_shot_tool() {
  local c
  for c in xfce4-screenshooter scrot maim import; do
    if command -v "$c" >/dev/null 2>&1; then
      echo "$c"
      return 0
    fi
  done
  return 1
}

run_shot() {
  if command -v timeout >/dev/null 2>&1; then
    timeout 20 "$@"
  else
    "$@"
  fi
}

SHOT_TOOL="$(detect_shot_tool || true)"
if [ -z "$SHOT_TOOL" ]; then
  echo "capture.sh: warning: no screenshot tool found (tried xfce4-screenshooter, scrot, maim, import)" >&2
  rc=1
else
  case "$SHOT_TOOL" in
    xfce4-screenshooter)
      if [ "$WINDOW_MODE" -eq 1 ]; then shot_args=(-w -s "$SCREENSHOT"); else shot_args=(-f -s "$SCREENSHOT"); fi
      ;;
    scrot)
      if [ "$WINDOW_MODE" -eq 1 ]; then shot_args=(-u "$SCREENSHOT"); else shot_args=("$SCREENSHOT"); fi
      ;;
    maim)
      [ "$WINDOW_MODE" -eq 1 ] && echo "capture.sh: note: $SHOT_TOOL has no active-window mode here; capturing the full screen" >&2
      shot_args=("$SCREENSHOT")
      ;;
    import)
      [ "$WINDOW_MODE" -eq 1 ] && echo "capture.sh: note: $SHOT_TOOL has no active-window mode here; capturing the full screen" >&2
      shot_args=(-window root "$SCREENSHOT")
      ;;
  esac
  if run_shot "$SHOT_TOOL" "${shot_args[@]}"; then
    echo "screenshot: $SCREENSHOT ($SHOT_TOOL)"
  else
    echo "capture.sh: warning: screenshot failed: $SHOT_TOOL ${shot_args[*]}" >&2
    rc=1
  fi
fi

if python3 "$SCRIPT_DIR/qtile-probe.py" >"$PROBE_JSON"; then
  echo "probe: $PROBE_JSON"
else
  echo "capture.sh: warning: qtile-probe failed (see $PROBE_JSON)" >&2
  rc=1
fi

if ps -eo pid,ppid,comm,pcpu,pmem,rss,args --sort=pid >"$PROCESSES_TXT"; then
  echo "processes: $PROCESSES_TXT"
else
  echo "capture.sh: warning: ps snapshot failed" >&2
  : >"$PROCESSES_TXT"
  rc=1
fi

if xprop -root >"$XPROP_TXT" 2>"$XPROP_TXT.err"; then
  rm -f "$XPROP_TXT.err"
  echo "xprop-root: $XPROP_TXT"
else
  echo "capture.sh: warning: xprop -root failed (see $XPROP_TXT.err)" >&2
  rc=1
fi

exit "$rc"

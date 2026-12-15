#!/usr/bin/env bash
# visual-smoke.sh — automated live Qtile visual captures (V5/V7/V9/V12 + task view/OSD/preview).
# Usage: visual-smoke.sh OUTDIR [--dry-run]
set -uo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)
OSD_PY="$SCRIPT_DIR/../osd.py"

DRY_RUN=0
OUTDIR=""
SHOT_TOOL=""
INPUT_TOOL=""
MANIFEST=""
ROFI_PID=""
KITTY_PID_1=""
KITTY_PID_2=""
OSD_PID=""
NOTIFY_ID=""
ORIG_PTR_X=""
ORIG_PTR_Y=""
POINTER_MOVED=0
ALT_DOWN=0
TAB_DOWN=0
SUPER_DOWN=0
TASKVIEW_OPEN=0
CLEANED=0
SKIPPED=0
FAILED=0

usage() {
  cat <<'EOF'
Usage: visual-smoke.sh OUTDIR [--dry-run]

Capture live Qtile visuals into OUTDIR:
  v5-dock-hover.png  dock hover state (pointer injected over DockWidget tile)
  preview.png        T31 dock window hover preview (>0.5s preview_delay)
  v7-rofi.png        rofi -show drun open
  v9-alt-tab.png     Alt+Tab switcher with two temporary kitty windows
  v12-dunst.png      dunst test notification ("Test" / "Hello")
  task-view.png      Win+Tab (Super+Tab) task view, when bound and input helper exists
  osd-volume.png     osd.py volume OSD popup (needs osd.py, python3, DISPLAY)
  osd-brightness.png osd.py brightness OSD popup (needs osd.py, python3, DISPLAY)
  manifest.txt       TSV status manifest

Options:
  -n, --dry-run  print planned actions and tool availability; touch nothing
  -h, --help     show this help

Missing tools/states are reported as SKIP. Temporary windows, notifications,
rofi, OSD popups, dock preview, pointer position, and held keys are cleaned up on exit.
EOF
}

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

detect_input_tool() {
  if command -v xdotool >/dev/null 2>&1; then
    echo xdotool
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    if python3 - >/dev/null 2>&1 <<'PY'
import ctypes
ctypes.CDLL("libX11.so.6")
ctypes.CDLL("libXtst.so.6")
PY
    then
      echo ctypes
      return 0
    fi
  fi
  return 1
}

pyxdo() {
  python3 - "$@" <<'PY'
import ctypes
import sys

x11 = ctypes.CDLL("libX11.so.6")
xtst = ctypes.CDLL("libXtst.so.6")

c_void_p = ctypes.c_void_p
c_int = ctypes.c_int
c_uint = ctypes.c_uint
c_ulong = ctypes.c_ulong
c_ubyte = ctypes.c_ubyte

x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
x11.XOpenDisplay.restype = c_void_p
x11.XCloseDisplay.argtypes = [c_void_p]
x11.XCloseDisplay.restype = c_int
x11.XDefaultRootWindow.argtypes = [c_void_p]
x11.XDefaultRootWindow.restype = c_ulong
x11.XSync.argtypes = [c_void_p, c_int]
x11.XSync.restype = c_int
x11.XKeysymToKeycode.argtypes = [c_void_p, c_ulong]
x11.XKeysymToKeycode.restype = c_ubyte
x11.XQueryPointer.argtypes = [
    c_void_p, c_ulong,
    ctypes.POINTER(c_ulong), ctypes.POINTER(c_ulong),
    ctypes.POINTER(c_int), ctypes.POINTER(c_int),
    ctypes.POINTER(c_int), ctypes.POINTER(c_int),
    ctypes.POINTER(c_uint),
]
x11.XQueryPointer.restype = c_int

xtst.XTestQueryExtension.argtypes = [
    c_void_p,
    ctypes.POINTER(c_int), ctypes.POINTER(c_int),
    ctypes.POINTER(c_int), ctypes.POINTER(c_int),
]
xtst.XTestQueryExtension.restype = c_int
xtst.XTestFakeMotionEvent.argtypes = [c_void_p, c_int, c_int, c_int, c_ulong]
xtst.XTestFakeMotionEvent.restype = c_int
xtst.XTestFakeKeyEvent.argtypes = [c_void_p, c_uint, c_int, c_ulong]
xtst.XTestFakeKeyEvent.restype = c_int

KEYSYMS = {"alt_l": 0xFFE9, "super_l": 0xFFEB, "tab": 0xFF09, "escape": 0xFF1B}


def main(argv):
    if len(argv) < 2:
        return 2
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        print("cannot open X display", file=sys.stderr)
        return 3
    try:
        ev = c_int()
        er = c_int()
        maj = c_int()
        minr = c_int()
        if not xtst.XTestQueryExtension(
            dpy, ctypes.byref(ev), ctypes.byref(er),
            ctypes.byref(maj), ctypes.byref(minr)
        ):
            print("XTEST extension unavailable", file=sys.stderr)
            return 4
        root = x11.XDefaultRootWindow(dpy)
        cmd = argv[1]
        if cmd == "probe":
            return 0
        if cmd == "pointer":
            root_ret = c_ulong()
            child_ret = c_ulong()
            rx = c_int()
            ry = c_int()
            wx = c_int()
            wy = c_int()
            mask = c_uint()
            if not x11.XQueryPointer(
                dpy, root, ctypes.byref(root_ret), ctypes.byref(child_ret),
                ctypes.byref(rx), ctypes.byref(ry),
                ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask)
            ):
                return 5
            print(rx.value, ry.value)
            return 0
        if cmd == "move":
            if len(argv) != 4:
                return 2
            x = int(argv[2])
            y = int(argv[3])
            if not xtst.XTestFakeMotionEvent(dpy, -1, x, y, 0):
                return 6
            x11.XSync(dpy, 0)
            return 0
        if cmd in ("keydown", "keyup"):
            if len(argv) != 3 or argv[2] not in KEYSYMS:
                return 2
            code = x11.XKeysymToKeycode(dpy, KEYSYMS[argv[2]])
            if not code:
                return 7
            press = 1 if cmd == "keydown" else 0
            if not xtst.XTestFakeKeyEvent(dpy, code, press, 0):
                return 8
            x11.XSync(dpy, 0)
            return 0
        return 2
    finally:
        x11.XCloseDisplay(dpy)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:
        print(f"xdo error: {exc}", file=sys.stderr)
        sys.exit(9)
PY
}

input_probe() {
  case "$INPUT_TOOL" in
    xdotool) xdotool getmouselocation >/dev/null 2>&1 ;;
    ctypes) pyxdo probe >/dev/null 2>&1 ;;
    *) return 1 ;;
  esac
}

input_pointer_get() {
  case "$INPUT_TOOL" in
    xdotool)
      local out x y
      out=$(xdotool getmouselocation --shell 2>/dev/null) || return 1
      x=$(printf '%s\n' "$out" | sed -n 's/^X=//p' | head -n1)
      y=$(printf '%s\n' "$out" | sed -n 's/^Y=//p' | head -n1)
      [ -n "$x" ] && [ -n "$y" ] || return 1
      printf '%s %s\n' "$x" "$y"
      ;;
    ctypes)
      pyxdo pointer
      ;;
    *) return 1 ;;
  esac
}

input_move() {
  local x="$1" y="$2"
  case "$INPUT_TOOL" in
    xdotool) xdotool mousemove --sync "$x" "$y" >/dev/null 2>&1 ;;
    ctypes) pyxdo move "$x" "$y" ;;
    *) return 1 ;;
  esac
}

input_key_down() {
  local key="$1" xk
  case "$key" in
    alt_l) xk=Alt_L ;;
    super_l) xk=Super_L ;;
    tab) xk=Tab ;;
    escape) xk=Escape ;;
    *) return 2 ;;
  esac
  case "$INPUT_TOOL" in
    xdotool) xdotool keydown "$xk" >/dev/null 2>&1 ;;
    ctypes) pyxdo keydown "$key" ;;
    *) return 1 ;;
  esac
}

input_key_up() {
  local key="$1" xk
  case "$key" in
    alt_l) xk=Alt_L ;;
    super_l) xk=Super_L ;;
    tab) xk=Tab ;;
    escape) xk=Escape ;;
    *) return 2 ;;
  esac
  case "$INPUT_TOOL" in
    xdotool) xdotool keyup "$xk" >/dev/null 2>&1 ;;
    ctypes) pyxdo keyup "$key" ;;
    *) return 1 ;;
  esac
}

pid_alive() {
  local pid="${1:-}" stat
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  if command -v ps >/dev/null 2>&1; then
    stat=$(ps -o stat= -p "$pid" 2>/dev/null | tr -d '[:space:]')
    case "$stat" in
      ""|Z*) return 1 ;;
    esac
  fi
  return 0
}

cleanup_pid() {
  local pid="${1:-}" i
  [ -n "$pid" ] || return 0
  if ! pid_alive "$pid"; then
    wait "$pid" 2>/dev/null || true
    return 0
  fi
  kill "$pid" 2>/dev/null || true
  for i in 1 2 3 4 5 6 7 8 9 10; do
    pid_alive "$pid" || break
    sleep 0.1
  done
  if pid_alive "$pid"; then
    kill -9 "$pid" 2>/dev/null || true
  fi
  wait "$pid" 2>/dev/null || true
}

dismiss_notification() {
  local id="${NOTIFY_ID:-}"
  [ -n "$id" ] || return 0
  if command -v dunstify >/dev/null 2>&1; then
    dunstify -C "$id" >/dev/null 2>&1 || true
  fi
  NOTIFY_ID=""
}

dismiss_task_view() {
  [ "${TASKVIEW_OPEN:-0}" -eq 1 ] || return 0
  TASKVIEW_OPEN=0
  if [ -n "$INPUT_TOOL" ]; then
    input_key_down escape >/dev/null 2>&1 || true
    input_key_up escape >/dev/null 2>&1 || true
  fi
}

cleanup() {
  [ "$CLEANED" -eq 1 ] && return 0
  CLEANED=1
  if [ "$TAB_DOWN" -eq 1 ] && [ -n "$INPUT_TOOL" ]; then
    input_key_up tab >/dev/null 2>&1 || true
    TAB_DOWN=0
  fi
  if [ "$ALT_DOWN" -eq 1 ] && [ -n "$INPUT_TOOL" ]; then
    input_key_up alt_l >/dev/null 2>&1 || true
    ALT_DOWN=0
  fi
  if [ "$SUPER_DOWN" -eq 1 ] && [ -n "$INPUT_TOOL" ]; then
    input_key_up super_l >/dev/null 2>&1 || true
    SUPER_DOWN=0
  fi
  dismiss_task_view
  if [ "$POINTER_MOVED" -eq 1 ] && [ -n "$INPUT_TOOL" ] \
     && [ -n "$ORIG_PTR_X" ] && [ -n "$ORIG_PTR_Y" ]; then
    input_move "$ORIG_PTR_X" "$ORIG_PTR_Y" >/dev/null 2>&1 || true
    POINTER_MOVED=0
  fi
  dismiss_notification
  cleanup_pid "$OSD_PID"
  OSD_PID=""
  cleanup_pid "$ROFI_PID"
  ROFI_PID=""
  cleanup_pid "$KITTY_PID_1"
  KITTY_PID_1=""
  cleanup_pid "$KITTY_PID_2"
  KITTY_PID_2=""
}

record() {
  local id="$1" status="$2" file="$3" detail="$4"
  if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
    printf '%s\t%s\t%s\t%s\n' "$id" "$status" "$file" "$detail" >> "$MANIFEST"
  fi
  case "$status" in
    SKIP)
      SKIPPED=$((SKIPPED + 1))
      echo "SKIP: $id - $detail"
      ;;
    OK)
      echo "OK: $id - $file"
      ;;
    FAIL)
      FAILED=$((FAILED + 1))
      echo "FAIL: $id - $detail"
      ;;
  esac
}

run_with_timeout() {
  local secs="$1"
  shift
  if command -v timeout >/dev/null 2>&1; then
    timeout "$secs" "$@"
  else
    "$@"
  fi
}

capture_shot() {
  local out="$1" rc=0
  case "$SHOT_TOOL" in
    xfce4-screenshooter)
      run_with_timeout 20 xfce4-screenshooter -f -s "$out" >/dev/null 2>&1 || rc=$?
      ;;
    scrot)
      run_with_timeout 20 scrot "$out" >/dev/null 2>&1 || rc=$?
      ;;
    maim)
      run_with_timeout 20 maim "$out" >/dev/null 2>&1 || rc=$?
      ;;
    import)
      run_with_timeout 20 import -window root "$out" >/dev/null 2>&1 || rc=$?
      ;;
    *)
      return 127
      ;;
  esac
  if [ "$rc" -eq 0 ] && [ -s "$out" ]; then
    return 0
  fi
  rm -f -- "$out" 2>/dev/null || true
  return 1
}

dock_target() {
  python3 - <<'PY'
import ast
import sys

try:
    from libqtile.command.client import CommandClient
    client = CommandClient()
    expr = (
        "[(s.index, w.bar.x + w.offsetx, w.bar.y + w.offsety, "
        "[(sl['cx'], sl['cy']) for sl in w._compute_slots()]) "
        "for s in self.screens if getattr(s, 'bottom', None) is not None "
        "for w in s.bottom.widgets if type(w).__name__ == 'DockWidget']"
    )
    raw = client.call("eval", expr)
    data = ast.literal_eval(raw)
except Exception as exc:
    print(str(exc), file=sys.stderr)
    sys.exit(1)

targets = []
for screen_index, wx, wy, slots in data or []:
    if slots:
        cx, cy = slots[0]
        targets.append((int(screen_index), int(wx + cx), int(wy + cy)))
if not targets:
    sys.exit(2)
targets.sort()
print(targets[0][1], targets[0][2])
PY
}

dock_preview_target() {
  python3 - <<'PY'
import ast
import sys

try:
    from libqtile.command.client import CommandClient
    client = CommandClient()
    expr = (
        "[(s.index, w.bar.x + w.offsetx, w.bar.y + w.offsety, "
        "[(sl['cx'], sl['cy']) for sl in w._compute_slots() "
        "if getattr(sl['item'], 'kind', None) != 'volume' and "
        "bool(getattr(sl['item'], 'windows', None))]) "
        "for s in self.screens if getattr(s, 'bottom', None) is not None "
        "for w in s.bottom.widgets if type(w).__name__ == 'DockWidget' "
        "and bool(getattr(w, 'preview_enabled', True))]"
    )
    raw = client.call("eval", expr)
    data = ast.literal_eval(raw)
except Exception as exc:
    print(str(exc), file=sys.stderr)
    sys.exit(1)

targets = []
for screen_index, wx, wy, slots in data or []:
    if slots:
        cx, cy = slots[0]
        targets.append((int(screen_index), int(wx + cx), int(wy + cy)))
if not targets:
    sys.exit(2)
targets.sort()
print(targets[0][1], targets[0][2])
PY
}

temp_kitty_count() {
  local prefix="$1"
  python3 - "$prefix" 2>/dev/null <<'PY'
import sys
try:
    from libqtile.command.client import CommandClient
    prefix = sys.argv[1]
    wins = CommandClient().call("windows")
    print(sum(1 for w in wins if prefix in str(w.get("name", ""))))
except Exception:
    sys.exit(1)
PY
}

wait_for_kitty_windows() {
  local prefix="$1" i=0 count="" probe_fail=0
  while [ "$i" -lt 25 ]; do
    if count=$(temp_kitty_count "$prefix"); then
      probe_fail=0
      if [ "${count:-0}" -ge 2 ]; then
        return 0
      fi
    else
      probe_fail=$((probe_fail + 1))
      if [ "$probe_fail" -ge 3 ]; then
        sleep 1.5
        return 0
      fi
    fi
    sleep 0.2
    i=$((i + 1))
  done
  return 1
}

capture_rofi() {
  local id="v7-rofi" out="$OUTDIR/v7-rofi.png"
  if ! command -v rofi >/dev/null 2>&1; then
    record "$id" SKIP "-" "rofi not found"
    return
  fi
  if command -v pgrep >/dev/null 2>&1 && pgrep -x rofi >/dev/null 2>&1; then
    record "$id" SKIP "-" "rofi already running"
    return
  fi
  rofi -show drun >/dev/null 2>&1 &
  ROFI_PID=$!
  sleep 0.8
  if ! pid_alive "$ROFI_PID"; then
    cleanup_pid "$ROFI_PID"
    ROFI_PID=""
    record "$id" SKIP "-" "rofi exited early"
    return
  fi
  if capture_shot "$out"; then
    record "$id" OK "$out" "rofi -show drun"
  else
    record "$id" FAIL "-" "screenshot failed"
  fi
  cleanup_pid "$ROFI_PID"
  ROFI_PID=""
  sleep 0.2
}

capture_dunst() {
  local id="v12-dunst" out="$OUTDIR/v12-dunst.png" nid rc
  if ! command -v notify-send >/dev/null 2>&1; then
    record "$id" SKIP "-" "notify-send not found"
    return
  fi
  if command -v pgrep >/dev/null 2>&1 && ! pgrep -x dunst >/dev/null 2>&1; then
    record "$id" SKIP "-" "dunst is not running"
    return
  fi
  nid=$(notify-send -p "Test" "Hello" 2>/dev/null)
  rc=$?
  if [ "$rc" -ne 0 ]; then
    record "$id" SKIP "-" "notify-send failed (notification service unavailable)"
    return
  fi
  nid=$(printf '%s' "$nid" | tr -d '[:space:]')
  if printf '%s' "$nid" | grep -Eq '^[0-9]+$'; then
    NOTIFY_ID="$nid"
  else
    NOTIFY_ID=""
  fi
  sleep 0.8
  if capture_shot "$out"; then
    record "$id" OK "$out" "notify-send Test/Hello"
  else
    record "$id" FAIL "-" "screenshot failed"
  fi
  dismiss_notification
  sleep 0.2
}

capture_hover() {
  local id="v5-dock-hover" out="$OUTDIR/v5-dock-hover.png"
  if [ -z "$INPUT_TOOL" ]; then
    record "$id" SKIP "-" "no input injection tool (xdotool or python3+libXtst)"
    return
  fi
  local target px py pt
  if ! target=$(dock_target 2>/dev/null); then
    record "$id" SKIP "-" "Qtile DockWidget probe unavailable"
    return
  fi
  read -r px py <<<"$target" || true
  if ! [[ "${px:-}" =~ ^[0-9]+$ && "${py:-}" =~ ^[0-9]+$ ]]; then
    record "$id" SKIP "-" "invalid DockWidget target"
    return
  fi
  if [ -z "$ORIG_PTR_X" ] || [ -z "$ORIG_PTR_Y" ]; then
    if ! pt=$(input_pointer_get); then
      record "$id" SKIP "-" "could not read pointer position"
      return
    fi
    ORIG_PTR_X="${pt%% *}"
    ORIG_PTR_Y="${pt##* }"
  fi
  if ! input_move "$px" "$py"; then
    record "$id" SKIP "-" "pointer move failed"
    return
  fi
  POINTER_MOVED=1
  sleep 0.35
  if capture_shot "$out"; then
    record "$id" OK "$out" "dock tile center ($px,$py), hover settle 350ms"
  else
    record "$id" FAIL "-" "screenshot failed"
  fi
  input_move "$ORIG_PTR_X" "$ORIG_PTR_Y" >/dev/null 2>&1 || true
  POINTER_MOVED=0
  sleep 0.1
}

capture_hover_preview() {
  local id="hover-preview" out="$OUTDIR/preview.png"
  if [ -z "$INPUT_TOOL" ]; then
    record "$id" SKIP "-" "no input injection tool (xdotool or python3+libXtst)"
    return
  fi
  local target px py pt rc=0
  target=$(dock_preview_target 2>/dev/null)
  rc=$?
  if [ "$rc" -ne 0 ]; then
    if [ "$rc" -eq 2 ]; then
      record "$id" SKIP "-" "no dock window item or preview disabled"
    else
      record "$id" SKIP "-" "Qtile DockWidget window probe unavailable"
    fi
    return
  fi
  read -r px py <<<"$target" || true
  if ! [[ "${px:-}" =~ ^[0-9]+$ && "${py:-}" =~ ^[0-9]+$ ]]; then
    record "$id" SKIP "-" "invalid DockWidget window target"
    return
  fi
  if [ -z "$ORIG_PTR_X" ] || [ -z "$ORIG_PTR_Y" ]; then
    if ! pt=$(input_pointer_get); then
      record "$id" SKIP "-" "could not read pointer position"
      return
    fi
    ORIG_PTR_X="${pt%% *}"
    ORIG_PTR_Y="${pt##* }"
  fi
  if ! input_move "$px" "$py"; then
    record "$id" SKIP "-" "pointer move failed"
    return
  fi
  POINTER_MOVED=1
  # T31 default preview_delay is 0.5s; wait 0.65s so the preview popup is visible.
  sleep 0.65
  if capture_shot "$out"; then
    record "$id" OK "$out" "dock window preview at ($px,$py), wait 650ms (>0.5s preview_delay)"
  else
    record "$id" FAIL "-" "screenshot failed"
  fi
  input_move "$ORIG_PTR_X" "$ORIG_PTR_Y" >/dev/null 2>&1 || true
  POINTER_MOVED=0
  sleep 0.1
}

capture_alt_tab() {
  local id="v9-alt-tab" out="$OUTDIR/v9-alt-tab.png"
  if [ -z "$INPUT_TOOL" ]; then
    record "$id" SKIP "-" "no input injection tool (xdotool or python3+libXtst)"
    return
  fi
  if ! command -v kitty >/dev/null 2>&1; then
    record "$id" SKIP "-" "kitty not found"
    return
  fi
  local prefix="visual-smoke-kitty-$$"
  kitty --hold --title "${prefix}-1" --class visual-smoke true >/dev/null 2>&1 &
  KITTY_PID_1=$!
  kitty --hold --title "${prefix}-2" --class visual-smoke true >/dev/null 2>&1 &
  KITTY_PID_2=$!
  sleep 0.3
  if ! pid_alive "$KITTY_PID_1" || ! pid_alive "$KITTY_PID_2"; then
    cleanup_pid "$KITTY_PID_1"
    KITTY_PID_1=""
    cleanup_pid "$KITTY_PID_2"
    KITTY_PID_2=""
    record "$id" SKIP "-" "temporary kitty windows failed to start"
    return
  fi
  if ! wait_for_kitty_windows "$prefix"; then
    cleanup_pid "$KITTY_PID_1"
    KITTY_PID_1=""
    cleanup_pid "$KITTY_PID_2"
    KITTY_PID_2=""
    record "$id" SKIP "-" "temporary kitty windows did not map"
    return
  fi
  local input_ok=1 reason=""
  if ! input_key_down alt_l; then
    reason="Alt_L keydown failed"
    input_ok=0
  else
    ALT_DOWN=1
    sleep 0.05
    if ! input_key_down tab; then
      reason="Tab keydown failed"
      input_ok=0
    else
      TAB_DOWN=1
      sleep 0.05
      if ! input_key_up tab; then
        reason="Tab keyup failed"
        input_ok=0
      else
        TAB_DOWN=0
      fi
    fi
  fi
  if [ "$input_ok" -eq 1 ]; then
    sleep 0.45
    if ! capture_shot "$out"; then
      reason="screenshot failed"
      input_ok=0
    fi
  fi
  if [ "$TAB_DOWN" -eq 1 ]; then
    input_key_up tab >/dev/null 2>&1 || true
    TAB_DOWN=0
  fi
  if [ "$ALT_DOWN" -eq 1 ]; then
    input_key_up alt_l >/dev/null 2>&1 || true
    ALT_DOWN=0
  fi
  sleep 0.35
  cleanup_pid "$KITTY_PID_1"
  KITTY_PID_1=""
  cleanup_pid "$KITTY_PID_2"
  KITTY_PID_2=""
  sleep 0.2
  if [ "$input_ok" -eq 1 ]; then
    record "$id" OK "$out" "Alt+Tab switcher with two temp kitty windows"
  elif [ "$reason" = "screenshot failed" ]; then
    record "$id" FAIL "-" "$reason"
  else
    record "$id" SKIP "-" "$reason"
  fi
}

task_view_bound() {
  command -v qtile >/dev/null 2>&1 || return 1
  local kb
  kb=$(run_with_timeout 3 qtile cmd-obj -o root -f display_kb 2>/dev/null) || return 1
  printf '%s\n' "$kb" | awk '$2 == "Tab" && $3 == "mod4" {found=1} END {exit !found}'
}

capture_task_view() {
  local id="task-view" out="$OUTDIR/task-view.png"
  if [ -z "$INPUT_TOOL" ]; then
    record "$id" SKIP "-" "no input injection tool (xdotool or python3+libXtst)"
    return
  fi
  if ! task_view_bound; then
    record "$id" SKIP "-" "Win+Tab (Super+Tab) binding not found in Qtile keymap"
    return
  fi
  local input_ok=1 reason=""
  if ! input_key_down super_l; then
    reason="Super_L keydown failed"
    input_ok=0
  else
    SUPER_DOWN=1
    sleep 0.05
    if ! input_key_down tab; then
      reason="Tab keydown failed"
      input_ok=0
    else
      TAB_DOWN=1
      TASKVIEW_OPEN=1
      if ! input_key_up tab; then
        reason="Tab keyup failed"
        input_ok=0
      else
        TAB_DOWN=0
      fi
    fi
  fi
  if [ "$SUPER_DOWN" -eq 1 ]; then
    input_key_up super_l >/dev/null 2>&1 || true
    SUPER_DOWN=0
  fi
  if [ "$TAB_DOWN" -eq 1 ]; then
    input_key_up tab >/dev/null 2>&1 || true
    TAB_DOWN=0
  fi
  if [ "$input_ok" -eq 1 ]; then
    sleep 0.45
    if ! capture_shot "$out"; then
      reason="screenshot failed"
      input_ok=0
    fi
  fi
  dismiss_task_view
  sleep 0.2
  if [ "$input_ok" -eq 1 ]; then
    record "$id" OK "$out" "Win+Tab (Super+Tab) task view"
  elif [ "$reason" = "screenshot failed" ]; then
    record "$id" FAIL "-" "$reason"
  else
    record "$id" SKIP "-" "$reason"
  fi
}

osd_probe() {
  local kind="$1"
  python3 - "$OSD_PY" "$kind" 2>/dev/null <<'PY'
import importlib.util
import sys

path, kind = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("visual_smoke_osd", path)
osd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(osd)
if kind == "volume":
    state = osd.get_volume_state()
    label = "Volume"
else:
    state = osd.get_brightness_state()
    label = "Brightness"
pct = state.percent
if pct is None:
    print(f"{label}\t")
else:
    print(f"{label} {int(pct)}%\t{int(pct)}")
PY
}

capture_osd() {
  local kind="$1" id="$2" out="$3"
  case "$kind" in
    volume|brightness) ;;
    *) return 2 ;;
  esac
  if ! command -v python3 >/dev/null 2>&1; then
    record "$id" SKIP "-" "python3 not found"
    return
  fi
  if [ ! -f "$OSD_PY" ]; then
    record "$id" SKIP "-" "osd.py not found"
    return
  fi
  if [ -z "${DISPLAY:-}" ]; then
    record "$id" SKIP "-" "no DISPLAY"
    return
  fi
  local probe label pct
  if ! probe=$(osd_probe "$kind"); then
    record "$id" SKIP "-" "osd.py state probe failed"
    return
  fi
  IFS=$'\t' read -r label pct <<<"$probe"
  if [ -z "${label:-}" ]; then
    label="$kind"
  fi
  pct="${pct:-}"
  python3 "$OSD_PY" --x11-osd "$label" "$pct" 3 >/dev/null 2>&1 &
  OSD_PID=$!
  sleep 0.35
  if ! pid_alive "$OSD_PID"; then
    cleanup_pid "$OSD_PID"
    OSD_PID=""
    record "$id" SKIP "-" "osd.py popup unavailable (display or popup backend unavailable)"
    return
  fi
  if capture_shot "$out"; then
    record "$id" OK "$out" "osd.py --x11-osd $kind ($label)"
  else
    record "$id" FAIL "-" "screenshot failed"
  fi
  cleanup_pid "$OSD_PID"
  OSD_PID=""
  sleep 0.2
}

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    -n|--dry-run)
      DRY_RUN=1
      shift
      ;;
    -*)
      echo "error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [ -n "$OUTDIR" ]; then
        echo "error: unexpected argument: $1" >&2
        usage >&2
        exit 2
      fi
      OUTDIR="$1"
      shift
      ;;
  esac
done

if [ -z "$OUTDIR" ]; then
  echo "error: OUTDIR is required" >&2
  usage >&2
  exit 2
fi

SHOT_TOOL=$(detect_shot_tool 2>/dev/null || true)

if [ "$DRY_RUN" -eq 1 ]; then
  INPUT_TOOL=$(detect_input_tool 2>/dev/null || true)
  echo "DRY-RUN: no files created, no live state touched"
  echo "OUTDIR: $OUTDIR"
  echo "screenshot tool: ${SHOT_TOOL:-none}"
  echo "input tool: ${INPUT_TOOL:-none}"
  echo "planned captures:"
  echo "  v5-dock-hover: move pointer to DockWidget tile via input helper + Qtile IPC probe"
  echo "  hover-preview: move pointer to DockWidget window item, wait 650ms (>0.5s preview_delay), screenshot preview.png, move pointer away"
  echo "  v7-rofi: launch rofi -show drun, wait 800ms, screenshot, close tracked rofi"
  echo "  v9-alt-tab: launch two temporary kitty windows, Alt+Tab, wait 450ms, screenshot, release Alt, close temp kitty"
  echo "  v12-dunst: notify-send -p Test Hello, wait 800ms, screenshot, dunstify -C <id>"
  echo "  task-view: probe Qtile display_kb for Super+Tab, send Super_L+Tab, wait 450ms, screenshot, Escape cancel"
  echo "  osd-volume: probe osd.py volume state, show osd.py --x11-osd popup, wait 350ms, screenshot, close popup"
  echo "  osd-brightness: probe osd.py brightness state, show osd.py --x11-osd popup, wait 350ms, screenshot, close popup"
  echo "  manifest.txt: TSV status record"
  if [ -z "$SHOT_TOOL" ]; then
    echo "note: no screenshot tool found (xfce4-screenshooter/scrot/maim/import); all captures would SKIP"
  fi
  if [ -z "$INPUT_TOOL" ]; then
    echo "note: no input injection helper; v5-dock-hover, hover-preview, v9-alt-tab and task-view would SKIP"
  fi
  command -v rofi >/dev/null 2>&1 || echo "note: rofi not found; v7-rofi would SKIP"
  command -v notify-send >/dev/null 2>&1 || echo "note: notify-send not found; v12-dunst would SKIP"
  command -v kitty >/dev/null 2>&1 || echo "note: kitty not found; v9-alt-tab would SKIP"
  command -v qtile >/dev/null 2>&1 || echo "note: qtile CLI not found; task-view would SKIP"
  command -v python3 >/dev/null 2>&1 || echo "note: python3 not found; osd-volume and osd-brightness would SKIP"
  [ -f "$OSD_PY" ] || echo "note: osd.py not found at $OSD_PY; osd-volume and osd-brightness would SKIP"
  [ -n "${DISPLAY:-}" ] || echo "note: DISPLAY not set; all live captures would SKIP"
  exit 0
fi

mkdir -p "$OUTDIR" || {
  echo "error: cannot create OUTDIR: $OUTDIR" >&2
  exit 1
}
MANIFEST="$OUTDIR/manifest.txt"

INPUT_TOOL=$(detect_input_tool 2>/dev/null || true)
if [ -n "$INPUT_TOOL" ]; then
  if ! input_probe; then
    INPUT_TOOL=""
  fi
fi

{
  echo "# visual-smoke manifest"
  echo "# timestamp: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "# outdir: $OUTDIR"
  echo "# display: ${DISPLAY:-}"
  echo "# screenshot_tool: ${SHOT_TOOL:-none}"
  echo "# input_tool: ${INPUT_TOOL:-none}"
  printf '# id\tstatus\tfile\tdetail\n'
} > "$MANIFEST" || {
  echo "error: cannot write manifest: $MANIFEST" >&2
  exit 1
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [ -z "${DISPLAY:-}" ]; then
  for id in v5-dock-hover hover-preview v7-rofi v9-alt-tab v12-dunst task-view osd-volume osd-brightness; do
    record "$id" SKIP "-" "no DISPLAY (X11 required)"
  done
  echo "Manifest: $MANIFEST"
  exit 0
fi

if [ -z "$SHOT_TOOL" ]; then
  for id in v5-dock-hover hover-preview v7-rofi v9-alt-tab v12-dunst task-view osd-volume osd-brightness; do
    record "$id" SKIP "-" "no screenshot tool (xfce4-screenshooter/scrot/maim/import)"
  done
  echo "Manifest: $MANIFEST"
  exit 0
fi

capture_rofi
capture_dunst
capture_hover
capture_hover_preview
capture_alt_tab
capture_task_view
capture_osd volume osd-volume "$OUTDIR/osd-volume.png"
capture_osd brightness osd-brightness "$OUTDIR/osd-brightness.png"

echo "---"
echo "Summary: ${SKIPPED} skipped, ${FAILED} failed. Manifest: $MANIFEST"
if [ "$FAILED" -gt 0 ]; then
  exit 1
fi
exit 0

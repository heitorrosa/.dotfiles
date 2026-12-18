#!/usr/bin/env bash
# verify-config.sh — static checks for this repo's Qtile config tree.
# No system changes; compiles into a temp pycache prefix and isolates validator
# state so the repo stays clean and live configs/processes are never touched.
# Exit nonzero if config.py/dock.py/switcher.py/osd.py/mouse_spotlight.py/screen_ruler.py is missing, py_compile fails,
# `qtile check` fails (when qtile is installed), a config validator fails, or
# forbidden legacy-desktop references are found.
# Missing companion files are listed as warnings, not failures.
set -uo pipefail

REPO_ROOT="${QTILE_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
CONFIG="$REPO_ROOT/config.py"
fails=0
warns=0

tmp="$(mktemp -d)"
if [ -z "$tmp" ] || [ ! -d "$tmp" ]; then
  echo "FAIL: mktemp -d failed"
  exit 1
fi
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/home/.config" "$tmp/run"
chmod 700 "$tmp/run" 2>/dev/null || true

echo "verify-config.sh repo=$REPO_ROOT"

# 1. Syntax/import compile for all Python modules
if command -v python3 >/dev/null 2>&1; then
  for rel in config.py dock.py switcher.py osd.py mouse_spotlight.py screen_ruler.py; do
    f="$REPO_ROOT/$rel"
    if [ ! -f "$f" ]; then
      echo "FAIL: missing $rel"
      fails=$((fails + 1))
    elif PYTHONPYCACHEPREFIX="$tmp/pycache" python3 -m py_compile "$f"; then
      echo "PASS: python3 -m py_compile $rel"
    else
      echo "FAIL: python3 -m py_compile $rel"
      fails=$((fails + 1))
    fi
  done
else
  echo "FAIL: python3 not found"
  fails=$((fails + 1))
fi

# 1b. Shell syntax checks (bash -n; no execution, no DISPLAY)
if command -v bash >/dev/null 2>&1; then
  for rel in scripts/visual-smoke.sh scripts/desktop-shortcuts.sh \
             scripts/deploy.sh scripts/deploy-reload.sh scripts/verify-config.sh \
             scripts/session-xrandr.sh \
             configs/rofi/scripts/quick-actions.sh configs/rofi/scripts/files.sh \
             configs/rofi/scripts/powertoys-run.sh; do
    f="$REPO_ROOT/$rel"
    if [ ! -f "$f" ]; then
      echo "FAIL: missing $rel"
      fails=$((fails + 1))
    elif bash -n "$f"; then
      echo "PASS: bash -n $rel"
    else
      echo "FAIL: bash -n $rel"
      fails=$((fails + 1))
    fi
  done
else
  echo "FAIL: bash not found"
  fails=$((fails + 1))
fi

# 1c. Rofi config modes include quick-actions, and every named combi submode is enabled
rofi_conf="$REPO_ROOT/configs/rofi/config.rasi"
if [ ! -f "$rofi_conf" ]; then
  echo "SKIP: configs/rofi/config.rasi not present"
elif grep -Eq '^[[:space:]]*modes[[:space:]]*:[[:space:]]*"[^"]*quick-actions' "$rofi_conf"; then
  echo "PASS: rofi modes include quick-actions"
else
  echo "FAIL: rofi modes missing quick-actions"
  fails=$((fails + 1))
fi
if [ -f "$rofi_conf" ] && grep -Eq '^[[:space:]]*combi-modes[[:space:]]*:[[:space:]]*"[^"]*powertoys-run' "$rofi_conf"; then
  if grep -Eq '^[[:space:]]*modes[[:space:]]*:[[:space:]]*"[^"]*powertoys-run' "$rofi_conf"; then
    echo "PASS: rofi powertoys-run combi submode is enabled in modes"
  else
    echo "FAIL: rofi combi-modes names powertoys-run but modes does not enable it"
    fails=$((fails + 1))
  fi
fi

# 1d. deploy.sh maps the Qtile Python modules
deploy_sh="$REPO_ROOT/scripts/deploy.sh"
if [ ! -f "$deploy_sh" ]; then
  echo "FAIL: missing scripts/deploy.sh"
  fails=$((fails + 1))
else
  for rel in osd.py mouse_spotlight.py screen_ruler.py; do
    if grep -qF "$rel" "$deploy_sh"; then
      echo "PASS: deploy.sh maps $rel"
    else
      echo "FAIL: deploy.sh does not mention $rel"
      fails=$((fails + 1))
    fi
  done
fi

# 1e. session-xrandr.sh offline branch/hardening self-test (no DISPLAY touched)
sx="$REPO_ROOT/scripts/session-xrandr.sh"
xp="$REPO_ROOT/configs/xprofile"
if [ ! -f "$sx" ] || [ ! -x "$sx" ]; then
  echo "FAIL: scripts/session-xrandr.sh missing or not executable"
  fails=$((fails + 1))
else
  sxlog="$tmp/sx.log"
  sxbin="$tmp/sxbin"
  mkdir -p "$sxbin"
  cat > "$sxbin/xrandr" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$SX_LOG"
case "$1" in
  --query) printf '%s\n' "${SX_QUERY:-}"; exit "${SX_QUERY_RC:-0}" ;;
  *) exit "${SX_MUTATE_RC:-0}" ;;
esac
STUB
  cat > "$sxbin/python3" <<'STUB'
#!/usr/bin/env bash
printf 'python3\n' >> "$SX_LOG"
exit 0
STUB
  chmod +x "$sxbin/xrandr" "$sxbin/python3"

  : > "$sxlog"
  if PATH="$sxbin:$PATH" SX_LOG="$sxlog" SX_QUERY=$'eDP-1 connected\nHDMI-2 connected' "$sx" \
     && grep -qxF -- '--output eDP-1 --off --output HDMI-2 --primary --pos 0x0 --auto' "$sxlog"; then
    echo "PASS: session-xrandr applies HDMI-2 primary/eDP-1 off via xrandr"
  else
    echo "FAIL: session-xrandr connected-xrandr branch"
    fails=$((fails + 1))
  fi

  : > "$sxlog"
  if PATH="$sxbin:$PATH" SX_LOG="$sxlog" SX_QUERY='eDP-1 connected' "$sx" \
     && ! grep -q '^--output' "$sxlog" && ! grep -qx 'python3' "$sxlog"; then
    echo "PASS: session-xrandr leaves layout untouched when HDMI-2 is absent"
  else
    echo "FAIL: session-xrandr HDMI-2-absent branch"
    fails=$((fails + 1))
  fi

  : > "$sxlog"
  if PATH="$sxbin:$PATH" SX_LOG="$sxlog" SX_QUERY_RC=1 "$sx" \
     && grep -qx 'python3' "$sxlog"; then
    echo "PASS: session-xrandr falls back to xcffib python when xrandr query fails"
  else
    echo "FAIL: session-xrandr xrandr-query-failure fallback"
    fails=$((fails + 1))
  fi

  if grep -qF 'res.timestamp' "$sx" && grep -qF 'res.config_timestamp' "$sx" \
     && grep -qF 'reply.status != 0' "$sx" && grep -qF 'GetOutputPrimary' "$sx"; then
    echo "PASS: session-xrandr xcffib branch uses fresh timestamps and checks status"
  else
    echo "FAIL: session-xrandr xcffib timestamp/status hardening missing"
    fails=$((fails + 1))
  fi
fi

if [ -f "$xp" ] && grep -qF 'session-xrandr.sh' "$xp" \
   && grep -qF '|| true' "$xp" && ! grep -qF 'lxqt-config-monitor' "$xp"; then
  echo "PASS: configs/xprofile runs session-xrandr.sh before Qtile starts"
else
  echo "FAIL: configs/xprofile missing guarded session-xrandr.sh hook"
  fails=$((fails + 1))
fi

# 2. qtile check (only if qtile is installed)
if [ -f "$CONFIG" ]; then
  if command -v qtile >/dev/null 2>&1; then
    if PYTHONPYCACHEPREFIX="$tmp/pycache" qtile check -c "$CONFIG"; then
      echo "PASS: qtile check -c config.py"
    else
      echo "FAIL: qtile check -c config.py"
      fails=$((fails + 1))
    fi
  else
    echo "SKIP: qtile not installed; run 'qtile check -c config.py' on the host"
  fi
fi

# 3. Forbidden legacy desktop references in active config tree
PATTERN='xfce|xfsettingsd|xfwm4|xfdesktop|xfconf|xflock4|tumbler|thunar'
targets=()
[ -f "$CONFIG" ] && targets+=("$CONFIG")
[ -d "$REPO_ROOT/configs" ] && targets+=("$REPO_ROOT/configs")

if [ "${#targets[@]}" -gt 0 ]; then
  if command -v rg >/dev/null 2>&1; then
    out=""
    rg_rc=0
    out="$(rg -n -i -e "$PATTERN" "${targets[@]}" 2>/dev/null)" || rg_rc=$?
    if [ "$rg_rc" -eq 1 ]; then
      echo "PASS: no forbidden XFCE references in config tree"
    elif [ "$rg_rc" -eq 0 ]; then
      echo "FAIL: forbidden XFCE references found:"
      printf '%s\n' "$out"
      fails=$((fails + 1))
    else
      echo "FAIL: rg error (exit $rg_rc)"
      fails=$((fails + 1))
    fi
  elif command -v grep >/dev/null 2>&1; then
    out=""
    grep_rc=0
    out="$(grep -RIniE "$PATTERN" "${targets[@]}" 2>/dev/null)" || grep_rc=$?
    if [ "$grep_rc" -eq 1 ]; then
      echo "PASS: no forbidden XFCE references in config tree"
    elif [ "$grep_rc" -eq 0 ]; then
      echo "FAIL: forbidden XFCE references found:"
      printf '%s\n' "$out"
      fails=$((fails + 1))
    else
      echo "FAIL: grep error (exit $grep_rc)"
      fails=$((fails + 1))
    fi
  else
    echo "FAIL: neither rg nor grep found; cannot scan for forbidden references"
    fails=$((fails + 1))
  fi
else
  echo "SKIP: no config tree to scan"
fi

# 4. Config validators (use installed tools; fail clearly on bad input)
# kitty
kitty_conf="$REPO_ROOT/configs/kitty/kitty.conf"
if [ ! -f "$kitty_conf" ]; then
  echo "SKIP: configs/kitty/kitty.conf not present"
elif ! command -v kitty >/dev/null 2>&1; then
  echo "SKIP: kitty not installed"
else
  krc=0
  kout="$(kitty +runpy 'import sys
from kitty.config import load_config
bad = []
load_config(sys.argv[1], accumulate_bad_lines=bad)
if bad:
    for b in bad:
        print(f"{b.file}:{b.number}: {b.line}: {b.exception}", file=sys.stderr)
    raise SystemExit(1)
' "$kitty_conf" 2>&1)" || krc=$?
  if [ "$krc" -eq 0 ] && [ -z "$kout" ]; then
    echo "PASS: kitty config parses"
  else
    echo "FAIL: kitty config invalid"
    if [ -n "$kout" ]; then printf '%s\n' "$kout"; fi
    fails=$((fails + 1))
  fi
fi

# rofi (parse both config and embedded theme via -theme dump; stderr catches warnings)
rofi_conf="$REPO_ROOT/configs/rofi/config.rasi"
if [ ! -f "$rofi_conf" ]; then
  echo "SKIP: configs/rofi/config.rasi not present"
elif ! command -v rofi >/dev/null 2>&1; then
  echo "SKIP: rofi not installed"
else
  rrc=0
  rerr="$(rofi -theme "$rofi_conf" -dump-theme 2>&1 >/dev/null)" || rrc=$?
  if [ "$rrc" -eq 0 ] && [ -z "$rerr" ]; then
    echo "PASS: rofi config parses"
  else
    echo "FAIL: rofi config invalid"
    if [ -n "$rerr" ]; then printf '%s\n' "$rerr"; fi
    fails=$((fails + 1))
  fi
fi

# picom (--diagnostics is read-only; needs an X display)
if ! command -v picom >/dev/null 2>&1; then
  echo "SKIP: picom not installed"
elif [ -z "${DISPLAY:-}" ]; then
  echo "SKIP: picom validation needs DISPLAY"
else
  for rel in configs/picom/picom.conf configs/picom/picom-xrender.conf; do
    pfile="$REPO_ROOT/$rel"
    if [ ! -f "$pfile" ]; then
      echo "SKIP: $rel not present"
      continue
    fi
    if timeout 10 picom --config "$pfile" --diagnostics >/dev/null 2>"$tmp/picom.err"; then
      echo "PASS: picom $rel parses"
    else
      echo "FAIL: picom $rel invalid"
      sed -n '1,5p' "$tmp/picom.err"
      fails=$((fails + 1))
    fi
  done
fi

# dunst (run on an isolated D-Bus with DISPLAY unset; config warnings precede X11 error)
dunst_conf="$REPO_ROOT/configs/dunst/dunstrc"
if [ ! -f "$dunst_conf" ]; then
  echo "SKIP: configs/dunst/dunstrc not present"
elif ! command -v dunst >/dev/null 2>&1; then
  echo "SKIP: dunst not installed"
elif ! command -v timeout >/dev/null 2>&1 || ! command -v dbus-run-session >/dev/null 2>&1; then
  echo "SKIP: dunst validation needs timeout and dbus-run-session"
else
  drc=0
  derr="$(timeout 2 dbus-run-session -- env -u DISPLAY \
    HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/home/.config" \
    XDG_CACHE_HOME="$tmp/home/.cache" XDG_STATE_HOME="$tmp/home/.state" \
    XDG_RUNTIME_DIR="$tmp/run" \
    dunst -conf "$dunst_conf" -print 2>&1 >/dev/null)" || drc=$?
  remaining="$(printf '%s\n' "$derr" | grep -vE 'Cannot open X11 display|get_x11_output|Couldn.t initialize X11 output' || true)"
  if [ -n "$remaining" ]; then
    echo "FAIL: dunst config invalid"
    printf '%s\n' "$remaining"
    fails=$((fails + 1))
  elif [ "$drc" -eq 124 ]; then
    echo "FAIL: dunst config validation timed out"
    fails=$((fails + 1))
  else
    echo "PASS: dunst config parses"
  fi
fi

# gtk settings.ini (INI parse; no GTK display needed)
gtk_conf="$REPO_ROOT/configs/gtk-3.0/settings.ini"
if [ ! -f "$gtk_conf" ]; then
  echo "SKIP: configs/gtk-3.0/settings.ini not present"
elif ! command -v python3 >/dev/null 2>&1; then
  echo "SKIP: python3 not found; cannot validate gtk settings.ini"
else
  if python3 -c 'import configparser, sys
parser = configparser.ConfigParser(interpolation=None)
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        parser.read_file(fh, source=sys.argv[1])
except configparser.Error as exc:
    print(f"gtk settings parse error: {exc}", file=sys.stderr)
    raise SystemExit(1)
if not parser.has_section("Settings"):
    print("gtk settings error: missing [Settings] section", file=sys.stderr)
    raise SystemExit(1)
' "$gtk_conf"; then
    echo "PASS: gtk configs/gtk-3.0/settings.ini parses"
  else
    echo "FAIL: gtk configs/gtk-3.0/settings.ini invalid"
    fails=$((fails + 1))
  fi
fi

# gtk.css (static brace/comment sanity; no GTK display needed)
gtk_css="$REPO_ROOT/configs/gtk-3.0/gtk.css"
if [ ! -f "$gtk_css" ]; then
  echo "SKIP: configs/gtk-3.0/gtk.css not present"
elif ! command -v python3 >/dev/null 2>&1; then
  echo "SKIP: python3 not found; cannot validate gtk.css"
else
  if python3 -c 'import sys
text = open(sys.argv[1], encoding="utf-8").read()
if not text.strip():
    print("gtk css error: empty file", file=sys.stderr)
    raise SystemExit(1)
depth = 0
in_comment = False
i = 0
while i < len(text):
    if in_comment:
        if text.startswith("*/", i):
            in_comment = False
            i += 2
            continue
        i += 1
        continue
    if text.startswith("/*", i):
        in_comment = True
        i += 2
        continue
    if text[i] == "{":
        depth += 1
    elif text[i] == "}":
        depth -= 1
        if depth < 0:
            print("gtk css error: unexpected }", file=sys.stderr)
            raise SystemExit(1)
    i += 1
if in_comment or depth != 0:
    print("gtk css error: unbalanced braces or comment", file=sys.stderr)
    raise SystemExit(1)
' "$gtk_css"; then
    echo "PASS: gtk configs/gtk-3.0/gtk.css braces balanced"
  else
    echo "FAIL: gtk configs/gtk-3.0/gtk.css invalid"
    fails=$((fails + 1))
  fi
fi

# gtk bookmarks (each non-comment line is "URI label")
gtk_bookmarks="$REPO_ROOT/configs/gtk-3.0/bookmarks"
if [ ! -f "$gtk_bookmarks" ]; then
  echo "SKIP: configs/gtk-3.0/bookmarks not present"
elif ! command -v python3 >/dev/null 2>&1; then
  echo "SKIP: python3 not found; cannot validate gtk bookmarks"
else
  if python3 -c 'import sys
lines = [ln.strip() for ln in open(sys.argv[1], encoding="utf-8")
         if ln.strip() and not ln.lstrip().startswith("#")]
if not lines:
    print("gtk bookmarks error: no entries", file=sys.stderr)
    raise SystemExit(1)
for ln in lines:
    if " " not in ln:
        print(f"gtk bookmarks error: missing label: {ln}", file=sys.stderr)
        raise SystemExit(1)
    uri, label = ln.split(" ", 1)
    if not (uri.startswith("file://") or uri.startswith("/") or "://" in uri) or not label.strip():
        print(f"gtk bookmarks error: invalid entry: {ln}", file=sys.stderr)
        raise SystemExit(1)
' "$gtk_bookmarks"; then
    echo "PASS: gtk configs/gtk-3.0/bookmarks valid"
  else
    echo "FAIL: gtk configs/gtk-3.0/bookmarks invalid"
    fails=$((fails + 1))
  fi
fi

# lxqt.conf (INI parse; lock_command must stay unset until verified)
lxqt_conf="$REPO_ROOT/configs/lxqt/lxqt.conf"
if [ ! -f "$lxqt_conf" ]; then
  echo "SKIP: configs/lxqt/lxqt.conf not present"
elif ! command -v python3 >/dev/null 2>&1; then
  echo "SKIP: python3 not found; cannot validate lxqt.conf"
else
  if python3 -c 'import configparser, sys
parser = configparser.ConfigParser(interpolation=None)
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        parser.read_file(fh, source=sys.argv[1])
except configparser.Error as exc:
    print(f"lxqt.conf parse error: {exc}", file=sys.stderr)
    raise SystemExit(1)
for section in ("General", "Palette"):
    if not parser.has_section(section):
        print(f"lxqt.conf error: missing [{section}] section", file=sys.stderr)
        raise SystemExit(1)
locker = parser.get("Screensaver", "lock_command", fallback="").strip()
if locker:
    print("lxqt.conf error: [Screensaver] lock_command must stay unset until a verified locker is chosen", file=sys.stderr)
    raise SystemExit(1)
' "$lxqt_conf"; then
    echo "PASS: lxqt configs/lxqt/lxqt.conf parses"
  else
    echo "FAIL: lxqt configs/lxqt/lxqt.conf invalid"
    fails=$((fails + 1))
  fi
fi

# fontconfig fonts.conf (XML parse; sans-serif -> Inter, monospace -> JetBrainsMono Nerd Font)
fc_conf="$REPO_ROOT/configs/fontconfig/fonts.conf"
if [ ! -f "$fc_conf" ]; then
  echo "SKIP: configs/fontconfig/fonts.conf not present"
elif ! command -v python3 >/dev/null 2>&1; then
  echo "SKIP: python3 not found; cannot validate fonts.conf"
else
  if python3 -c 'import sys
import xml.etree.ElementTree as ET
root = ET.parse(sys.argv[1]).getroot()
if root.tag != "fontconfig":
    print("fonts.conf error: root element is not <fontconfig>", file=sys.stderr)
    raise SystemExit(1)
aliases = {}
for alias in root.findall("alias"):
    family = (alias.findtext("family") or "").strip()
    prefer = [(f.text or "").strip() for f in alias.findall("prefer/family")]
    aliases[family] = prefer
sans = aliases.get("sans-serif") or []
mono = aliases.get("monospace") or []
if not sans or sans[0] != "Inter":
    print("fonts.conf error: sans-serif must prefer Inter, got %r" % (sans,), file=sys.stderr)
    raise SystemExit(1)
if not mono or mono[0] != "JetBrainsMono Nerd Font":
    print("fonts.conf error: monospace must prefer JetBrainsMono Nerd Font, got %r" % (mono,), file=sys.stderr)
    raise SystemExit(1)
' "$fc_conf"; then
    echo "PASS: fontconfig configs/fontconfig/fonts.conf parses (sans-serif -> Inter, monospace -> JetBrainsMono Nerd Font)"
  else
    echo "FAIL: fontconfig configs/fontconfig/fonts.conf invalid"
    fails=$((fails + 1))
  fi
fi

# 5. Companion files (expected repo layout; missing files are reported)
required_companions=(
  "configs/pcmanfm-qt/default/settings.conf"
  "configs/picom/picom.conf"
  "configs/dunst/dunstrc"
  "configs/xsettingsd/xsettingsd.conf"
  "configs/fontconfig/fonts.conf"
  "configs/gtk-3.0/settings.ini"
  "configs/gtk-3.0/gtk.css"
  "configs/gtk-3.0/bookmarks"
  "configs/lxqt/lxqt.conf"
  "configs/xprofile"
)
optional_companions=(
  "configs/picom/picom-xrender.conf"
)
echo "Companion files:"
for f in "${required_companions[@]}"; do
  if [ -f "$REPO_ROOT/$f" ]; then
    echo "  present: $f"
  else
    echo "  MISSING: $f"
    warns=$((warns + 1))
  fi
done
for f in "${optional_companions[@]}"; do
  if [ -f "$REPO_ROOT/$f" ]; then
    echo "  present (optional): $f"
  else
    echo "  missing (optional): $f"
    warns=$((warns + 1))
  fi
done

echo
if [ "$fails" -gt 0 ]; then
  echo "RESULT: FAIL ($fails failure(s), $warns missing companion warning(s))"
  exit 1
fi
echo "RESULT: PASS ($warns missing companion warning(s))"
exit 0

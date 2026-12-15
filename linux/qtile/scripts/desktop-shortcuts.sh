#!/usr/bin/env bash
# desktop-shortcuts.sh — create standard .desktop shortcuts for the Qtile
# desktop (pcmanfm-qt file manager, kitty terminal, rofi app launcher).
# Respects $XDG_DESKTOP_DIR (or ~/.config/user-dirs.dirs), defaults to
# ~/Desktop. Applies by default; --dry-run previews only; existing differing
# shortcuts are refused unless --force is given. Never elevates privileges.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: desktop-shortcuts.sh [--dry-run] [--force] [--self-test] [--help]

Create standard .desktop shortcuts on the user's desktop:
  File Manager (pcmanfm-qt)
  Terminal (kitty)
  App Launcher (rofi -show drun)
  Text Editor (optional; added only when a supported editor is installed)

Desktop directory: $XDG_DESKTOP_DIR if set, else XDG_DESKTOP_DIR from
$XDG_CONFIG_HOME/user-dirs.dirs, else $HOME/Desktop.

Applies unless --dry-run is given. Existing differing shortcut files are
refused unless --force is given. --self-test runs offline checks in a temp HOME.
EOF
}

self_test() {
  local self
  self="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
  local tmp
  tmp="$(mktemp -d)" || { echo "self-test: mktemp failed" >&2; return 1; }
  local fakebin="$tmp/bin" home="$tmp/home" desk
  desk="$home/Desktop"
  mkdir -p "$fakebin" "$home/.config"
  printf '#!/bin/sh\nexit 0\n' > "$fakebin/mousepad"
  chmod +x "$fakebin/mousepad"
  local path="$fakebin:/usr/bin:/bin"
  local fail=0
  run() {
    env -u XDG_DESKTOP_DIR HOME="$home" XDG_CONFIG_HOME="$home/.config" PATH="$path" bash "$self" "$@"
  }
  local names=(file-manager.desktop terminal.desktop app-launcher.desktop text-editor.desktop)
  local out n

  if ! out="$(run --dry-run)"; then
    echo "FAIL self-test: --dry-run exited nonzero" >&2
    fail=1
  fi
  for n in "${names[@]}"; do
    if ! grep -Fq "create $desk/$n" <<<"$out" || [ -e "$desk/$n" ]; then
      echo "FAIL self-test: dry-run did not plan $n without writing" >&2
      fail=1
    fi
  done

  if ! out="$(run)"; then
    echo "FAIL self-test: apply exited nonzero" >&2
    fail=1
  fi
  for n in "${names[@]}"; do
    if [ ! -x "$desk/$n" ]; then
      echo "FAIL self-test: missing executable $n" >&2
      fail=1
    fi
  done
  if ! grep -Fq 'Name=File Manager' "$desk/file-manager.desktop" \
     || ! grep -Fq 'Exec=kitty' "$desk/terminal.desktop" \
     || ! grep -Fq 'Exec=rofi -show drun' "$desk/app-launcher.desktop" \
     || ! grep -Fq 'Exec=mousepad' "$desk/text-editor.desktop"; then
    echo "FAIL self-test: shortcut content mismatch" >&2
    fail=1
  fi

  printf 'keep me\n' > "$desk/keep-me.txt"
  find "$desk" -maxdepth 1 -name '*.desktop' -exec touch -d '2000-01-01 00:00:00' {} +
  if ! out="$(run)"; then
    echo "FAIL self-test: second apply exited nonzero" >&2
    fail=1
  fi
  for n in "${names[@]}"; do
    if ! grep -Fq "unchanged $desk/$n" <<<"$out"; then
      echo "FAIL self-test: second apply rewrote $n" >&2
      fail=1
    fi
  done
  if [ -n "$(find "$desk" -maxdepth 1 -name '*.desktop' -newermt '2001-01-01' -print)" ]; then
    echo "FAIL self-test: idempotent run modified shortcut mtimes" >&2
    fail=1
  fi
  if [ "$(cat "$desk/keep-me.txt")" != "keep me" ]; then
    echo "FAIL self-test: unrelated desktop file changed" >&2
    fail=1
  fi

  printf 'X-Test=1\n' >> "$desk/terminal.desktop"
  if run >/dev/null 2>&1; then
    echo "FAIL self-test: conflict was overwritten without --force" >&2
    fail=1
  fi
  if ! grep -Fq 'X-Test=1' "$desk/terminal.desktop"; then
    echo "FAIL self-test: conflict file was modified without --force" >&2
    fail=1
  fi
  if ! out="$(run --force)" || ! grep -Fq 'overwrote' <<<"$out" || grep -Fq 'X-Test=1' "$desk/terminal.desktop"; then
    echo "FAIL self-test: --force did not restore shortcut" >&2
    fail=1
  fi

  mkdir -p "$home/MyDesk"
  printf 'XDG_DESKTOP_DIR="$HOME/MyDesk"\n' > "$home/.config/user-dirs.dirs"
  if ! out="$(run)" || [ ! -x "$home/MyDesk/file-manager.desktop" ] || [ ! -x "$home/MyDesk/text-editor.desktop" ]; then
    echo "FAIL self-test: user-dirs desktop path not honored" >&2
    fail=1
  fi

  rm -rf "$tmp"
  if [ "$fail" -eq 0 ]; then
    echo "self-test: PASS (4 shortcuts, idempotent, conflict guard, unrelated preserved, user-dirs)"
  fi
  return "$fail"
}

dry_run=0
force=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=1 ;;
    --force) force=1 ;;
    --self-test) self_test; exit $? ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown option: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

desktop_dir="${XDG_DESKTOP_DIR:-}"
if [ -z "$desktop_dir" ]; then
  user_dirs="${XDG_CONFIG_HOME:-$HOME/.config}/user-dirs.dirs"
  if [ -r "$user_dirs" ]; then
    desktop_dir="$(sed -n 's/^[[:space:]]*XDG_DESKTOP_DIR="\([^"]*\)"[[:space:]]*$/\1/p' "$user_dirs" | tail -n 1)"
  fi
fi
desktop_dir="${desktop_dir:-$HOME/Desktop}"
case "$desktop_dir" in
  '$HOME') desktop_dir="$HOME" ;;
  '$HOME'/*) desktop_dir="$HOME/${desktop_dir#\$HOME/}" ;;
  '~') desktop_dir="$HOME" ;;
  '~'/*) desktop_dir="$HOME/${desktop_dir#\~/}" ;;
esac

shortcut_body() {
  local title="$1" exec_cmd="$2" icon="$3" comment="$4" categories="$5"
  cat <<EOF
[Desktop Entry]
Type=Application
Name=$title
Comment=$comment
Exec=$exec_cmd
Icon=$icon
Terminal=false
Categories=$categories
EOF
}

names=()
bodies=()
add_shortcut() {
  names+=("$1")
  bodies+=("$2")
}

add_shortcut "file-manager.desktop" \
  "$(shortcut_body "File Manager" "pcmanfm-qt" "pcmanfm-qt" "Browse files" "System;FileManager;")"
add_shortcut "terminal.desktop" \
  "$(shortcut_body "Terminal" "kitty" "kitty" "Terminal emulator" "System;TerminalEmulator;")"
add_shortcut "app-launcher.desktop" \
  "$(shortcut_body "App Launcher" "rofi -show drun" "rofi" "Application launcher" "Utility;")"

editor_cmd=""
for candidate in mousepad featherpad xed gedit kate leafpad l3afpad geany; do
  if command -v "$candidate" >/dev/null 2>&1; then
    editor_cmd="$candidate"
    break
  fi
done
if [ -n "$editor_cmd" ]; then
  add_shortcut "text-editor.desktop" \
    "$(shortcut_body "Text Editor" "$editor_cmd" "accessories-text-editor" "Text editor" "Utility;TextEditor;")"
else
  echo "skip: Text Editor (no supported editor command found)"
fi

if [ -e "$desktop_dir" ] && [ ! -d "$desktop_dir" ]; then
  echo "error: desktop path is not a directory: $desktop_dir" >&2
  exit 1
fi

conflicts=()
for i in "${!names[@]}"; do
  path="$desktop_dir/${names[$i]}"
  if [ -d "$path" ]; then
    echo "error: shortcut path is a directory: $path" >&2
    exit 1
  fi
  if [ -e "$path" ] && [ "$(cat "$path")" != "${bodies[$i]}" ]; then
    conflicts+=("$path")
  fi
done

if [ "${#conflicts[@]}" -gt 0 ] && [ "$force" -eq 0 ]; then
  echo "error: refusing to overwrite existing shortcut(s); use --force:" >&2
  printf '  %s\n' "${conflicts[@]}" >&2
  exit 1
fi

if [ "$dry_run" -eq 1 ]; then
  echo "dry-run: target desktop directory: $desktop_dir"
  for i in "${!names[@]}"; do
    path="$desktop_dir/${names[$i]}"
    if [ ! -e "$path" ]; then
      echo "  create $path"
    elif [ "$(cat "$path")" = "${bodies[$i]}" ]; then
      echo "  unchanged $path"
    else
      echo "  overwrite $path (--force)"
    fi
  done
  exit 0
fi

mkdir -p -- "$desktop_dir"
for i in "${!names[@]}"; do
  path="$desktop_dir/${names[$i]}"
  if [ -f "$path" ] && [ "$(cat "$path")" = "${bodies[$i]}" ]; then
    chmod 0755 -- "$path"
    echo "unchanged $path"
    continue
  fi
  existed=0
  [ -e "$path" ] && existed=1
  printf '%s\n' "${bodies[$i]}" > "$path"
  chmod 0755 -- "$path"
  if [ "$existed" -eq 1 ]; then
    echo "overwrote $path"
  else
    echo "created $path"
  fi
done

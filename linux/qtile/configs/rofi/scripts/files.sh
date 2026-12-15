#!/usr/bin/env bash
# rofi script mode "files": filename search with coreutils find + xdg-open.
# Deployed to ~/.config/rofi/scripts/files.sh (auto-loaded by rofi as mode "files").
# No fd/fzf/plocate/FSearch dependency; optional tools are not required.
# Paths are shown relative to $HOME and opened with the default application.
set -u

case "${ROFI_RETV:-0}" in
  1)
    [ "$#" -gt 0 ] || exit 0
    case "/$1/" in */../*) exit 0 ;; esac
    target="$HOME/$1"
    if [ -e "$target" ] && command -v xdg-open >/dev/null 2>&1; then
      nohup xdg-open "$target" >/dev/null 2>&1 &
    fi
    exit 0
    ;;
esac

# Header: label and disallow free-form/custom rows (only real files activate).
printf '\0prompt\x1fFiles\n'
printf '\0no-custom\x1ftrue\n'

if ! command -v xdg-open >/dev/null 2>&1; then
  printf 'xdg-open not found: install xdg-utils to open files\n'
  exit 0
fi

# Bounded filename search over $HOME; skip cache/git/vendor/trash trees.
find "$HOME" -maxdepth 4 \
  \( -path "$HOME/.cache" -o -path "$HOME/.git" \
     -o -path "$HOME/.local/share/Trash" \
     -o -name node_modules -o -name .git \) -prune -o \
  -type f -printf '%P\n' 2>/dev/null \
  | head -n 2000

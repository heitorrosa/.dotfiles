#!/usr/bin/env bash
# wallpaper-theme.sh - set a wallpaper and derive a warm accent theme from it.
#
# Sets the wallpaper with feh, extracts a palette with wallust and renders the
# accent-only include files for rofi, dunst, kitty, GTK and Qtile, then reloads
# the running session pieces. Hand-written configs are never overwritten: every
# generated file is an include/drop-in or lives under ~/.cache/wallpaper-theme/.
#
# Usage: wallpaper-theme.sh [--dry-run] <image | next | prev>
#   image      file name inside $WALLPAPER_DIR, or a path to an image
#   next|prev  cycle through $WALLPAPER_DIR (state: ~/.cache/wallpaper-theme/current)
#   --dry-run  print the exact commands without changing anything
#
# Dependencies: feh and wallust (sudo pacman -S --needed feh wallust).
# A missing tool only skips its own step with a message; --dry-run never needs them.
set -euo pipefail

WALLPAPER_DIR="${WALLPAPER_DIR:-/home/h/.dotfiles/wallpapers}"
WARM_ACCENT="#d2b48c" # fixed warm accent the extracted colors are pulled toward
WARM_BLEND=30        # percent toward WARM_ACCENT

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
TEMPLATES_DIR="${WALLPAPER_THEME_TEMPLATES:-$SCRIPT_DIR/../configs/wallust/templates}"
CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/wallpaper-theme"
STATE_FILE="$CACHE_DIR/current"
WALLUST_DIR="$CACHE_DIR/wallust"
WALLUST_CONFIG="$WALLUST_DIR/wallust.toml"

# Generated includes only - never a hand-written config.
ROFI_TARGET="$HOME/.config/rofi/wallpaper-accent.rasi"
DUNST_TARGET="$HOME/.config/dunst/dunstrc.d/50-wallpaper-accent.conf"
KITTY_TARGET="$HOME/.config/kitty/wallpaper-accent.conf"
GTK_TARGET="$HOME/.config/gtk-3.0/wallpaper-accent.css"
QTILE_TARGET="$CACHE_DIR/qtile_colors.py"
GENERATED_TARGETS=("$ROFI_TARGET" "$DUNST_TARGET" "$KITTY_TARGET" "$GTK_TARGET" "$QTILE_TARGET")

dry_run=false
did_something=false

usage() {
  cat <<'EOF'
Usage: wallpaper-theme.sh [--dry-run] <image | next | prev>

  image      wallpaper name inside the wallpaper dir, or a path to an image
  next       next wallpaper in the directory (wraps)
  prev       previous wallpaper in the directory (wraps)
  --dry-run  print the exact commands that would run; needs no tools
  -h, --help show this help

Environment:
  WALLPAPER_DIR              wallpaper directory (default: /home/h/.dotfiles/wallpapers)
  WALLPAPER_THEME_TEMPLATES   wallust template dir (default: ../configs/wallust/templates)

Generated files (includes/drop-ins, never hand-written configs):
  ~/.config/rofi/wallpaper-accent.rasi
  ~/.config/dunst/dunstrc.d/50-wallpaper-accent.conf
  ~/.config/kitty/wallpaper-accent.conf
  ~/.config/gtk-3.0/wallpaper-accent.css
  ~/.cache/wallpaper-theme/qtile_colors.py
EOF
}

say() { printf 'wallpaper-theme: %s\n' "$*"; }
warn() { printf 'wallpaper-theme: %s\n' "$*" >&2; }

have() { command -v "$1" >/dev/null 2>&1; }

# fmt_cmd <arg...> - one printable command line, quoting args with spaces.
fmt_cmd() {
  local out="" a
  for a in "$@"; do
    if [[ $a == *[[:space:]\"\'\\]* ]]; then
      printf -v a '%q' "$a"
    fi
    out+="${out:+ }$a"
  done
  printf '%s' "$out"
}

# run <cmd...> - execute, or print in dry-run mode.
run() {
  if $dry_run; then
    printf 'DRY-RUN: %s\n' "$(fmt_cmd "$@")"
  else
    printf '+ %s\n' "$(fmt_cmd "$@")"
    "$@"
    did_something=true
  fi
}

# list_wallpapers - null-delimited image files in WALLPAPER_DIR (handles spaces).
list_wallpapers() {
  find "$WALLPAPER_DIR" -maxdepth 1 -type f \
    \( -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' \
       -o -iname '*.webp' -o -iname '*.gif' -o -iname '*.bmp' \) \
    -print0 | sort -z
}

# cycle <next|prev> - resolve the next/previous wallpaper, wrapping around.
cycle() {
  local direction=$1 current="" file
  local -a files=()
  local -i i idx=-1 n

  if [ ! -d "$WALLPAPER_DIR" ]; then
    warn "wallpaper directory not found: $WALLPAPER_DIR"
    exit 1
  fi
  while IFS= read -r -d '' file; do
    files+=("$file")
  done < <(list_wallpapers)
  n=${#files[@]}
  if [ "$n" -eq 0 ]; then
    warn "no wallpapers in $WALLPAPER_DIR"
    exit 1
  fi
  if [ -f "$STATE_FILE" ]; then
    current=$(head -n 1 "$STATE_FILE" || true)
  fi
  for i in "${!files[@]}"; do
    if [ "${files[$i]}" = "$current" ]; then
      idx=$i
      break
    fi
  done
  if [ "$idx" -lt 0 ]; then
    if [ "$direction" = next ]; then idx=0; else idx=$((n - 1)); fi
  elif [ "$direction" = next ]; then
    idx=$(((idx + 1) % n))
  else
    idx=$(((idx - 1 + n) % n))
  fi
  printf '%s\n' "${files[$idx]}"
}

# resolve_image <image|next|prev> - absolute path of the wallpaper to use.
resolve_image() {
  local name=$1
  case "$name" in
    next|prev)
      cycle "$name"
      ;;
    *)
      if [ -f "$name" ]; then
        realpath -- "$name"
      elif [ -f "$WALLPAPER_DIR/$name" ]; then
        printf '%s\n' "$WALLPAPER_DIR/$name"
      else
        warn "no such wallpaper: $name (looked in $WALLPAPER_DIR)"
        exit 1
      fi
      ;;
  esac
}

# wallust_toml - the per-run wallust config: dark, contrast-checked, templates
# mapped onto include targets only.
wallust_toml() {
  cat <<EOF
# Generated by wallpaper-theme.sh - rewritten on every run, do not edit.
backend = "fastresize"
palette = "dark"
colorspace = "salience"
check_contrast = true
style = "dark"
# Warm cap: lower saturation pulls extracted colors toward the fixed warm roles.
saturation = 35

[templates]
rofi  = { template = "rofi-accent.rasi",   target = "$ROFI_TARGET" }
dunst = { template = "dunst-accent.conf",  target = "$DUNST_TARGET" }
kitty = { template = "kitty-accent.conf",  target = "$KITTY_TARGET" }
gtk   = { template = "gtk-accent.css",     target = "$GTK_TARGET" }
qtile = { template = "qtile_colors.py",    target = "$QTILE_TARGET" }
EOF
}

# blend_hex <#rrggbb> <#rrggbb> <percent> - mix two colors, pure bash.
blend_hex() {
  local src=${1#\#} dst=${2#\#} weight=$3
  local -i r g b
  r=$(((16#${src:0:2} * (100 - weight) + 16#${dst:0:2} * weight) / 100))
  g=$(((16#${src:2:2} * (100 - weight) + 16#${dst:2:2} * weight) / 100))
  b=$(((16#${src:4:2} * (100 - weight) + 16#${dst:4:2} * weight) / 100))
  printf '#%02x%02x%02x' "$r" "$g" "$b"
}

# warm_blend - pull the generated accent toward the fixed warm accent so a
# wallpaper color never clashes with the warm chrome (#d2b48c).
warm_blend() {
  local accent blended file
  local fixed=" #1a1714 #261f1a #f2eee8 #3a3028 #8a8276 #3b332b #b3aba0 "
  accent=$(sed -n 's/^ACCENT_WALLPAPER = "\(#[0-9a-fA-F]\{6\}\)"$/\1/p' "$QTILE_TARGET" | head -n 1)
  if [ -z "$accent" ]; then
    warn "could not read the generated accent from $QTILE_TARGET; skipping warm blend"
    return 0
  fi
  if [[ $fixed == *" $accent "* ]]; then
    say "accent $accent equals a fixed warm token; keeping it as-is"
    return 0
  fi
  blended=$(blend_hex "$accent" "$WARM_ACCENT" "$WARM_BLEND")
  if [ "$blended" = "$accent" ]; then
    return 0
  fi
  for file in "${GENERATED_TARGETS[@]}"; do
    if [ -f "$file" ]; then
      sed -i "s/${accent}/${blended}/g" "$file"
    fi
  done
  say "accent $accent -> $blended (${WARM_BLEND}% warm blend)"
}

# apply_theme <image> - render the accent includes with wallust.
apply_theme() {
  local image=$1 target

  if ! have wallust; then
    if $dry_run; then
      say "wallust not installed; showing the accent plan anyway (sudo pacman -S wallust)"
    else
      warn "wallust not installed; accent theme skipped (sudo pacman -S wallust)"
      return 0
    fi
  fi
  if [ ! -d "$TEMPLATES_DIR" ]; then
    warn "templates dir not found: $TEMPLATES_DIR (set WALLPAPER_THEME_TEMPLATES)"
    return 0
  fi

  for target in "${GENERATED_TARGETS[@]}"; do
    run mkdir -p "$(dirname -- "$target")"
  done
  run mkdir -p "$WALLUST_DIR/templates"
  if $dry_run; then
    printf 'DRY-RUN: cp -f %s/* %s\n' "$TEMPLATES_DIR" "$WALLUST_DIR/templates"
    printf "DRY-RUN: cat > %s <<'TOML'\n" "$WALLUST_CONFIG"
    wallust_toml
    printf 'TOML\n'
  else
    cp -f "$TEMPLATES_DIR"/* "$WALLUST_DIR/templates/"
    wallust_toml >"$WALLUST_CONFIG"
  fi
  run wallust run "$image" -d "$WALLUST_DIR" -s -q

  if $dry_run; then
    printf 'DRY-RUN: warm-blend the accent in generated files %d%% toward %s\n' \
      "$WARM_BLEND" "$WARM_ACCENT"
  else
    warm_blend
  fi
}

# set_wallpaper <image> - feh --bg-fill on the given image.
set_wallpaper() {
  local image=$1
  if ! have feh; then
    warn "feh not installed; wallpaper unchanged (sudo pacman -S feh)"
    if ! $dry_run; then
      return 0
    fi
  fi
  run feh --bg-fill --no-fehbg "$image"
}

# guarded reload helpers: only when the tool exists and the session is running.
reload_qtile() {
  if ! have qtile; then
    say "qtile not found; not reloading Qtile"
    return 0
  fi
  if ! $dry_run && ! qtile cmd-obj -o cmd -f status >/dev/null 2>&1; then
    say "Qtile is not running; not reloading Qtile"
    return 0
  fi
  run qtile cmd-obj -o cmd -f reload_config
}

reload_dunst() {
  if ! have dunstctl; then
    say "dunstctl not found; not reloading dunst"
    return 0
  fi
  if ! $dry_run && ! dunstctl is-paused >/dev/null 2>&1; then
    say "dunst is not running; not reloading dunst"
    return 0
  fi
  run dunstctl reload
}

reload_kitty() {
  if ! have pkill || ! have pgrep; then
    say "pkill/pgrep not found; not reloading kitty"
    return 0
  fi
  if ! $dry_run && ! pgrep -x kitty >/dev/null 2>&1; then
    say "kitty is not running; not reloading kitty"
    return 0
  fi
  run pkill -SIGUSR1 kitty
}

# save_state <image> - remember the selection for next/prev.
save_state() {
  local image=$1
  if $dry_run; then
    printf 'DRY-RUN: printf %%s\\n %q > %s\n' "$image" "$STATE_FILE"
  else
    mkdir -p "$CACHE_DIR"
    printf '%s\n' "$image" >"$STATE_FILE"
  fi
}

action=""
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=true ;;
    -h|--help) usage; exit 0 ;;
    -*) warn "unknown option: $arg"; usage >&2; exit 2 ;;
    *)
      if [ -n "$action" ]; then
        warn "too many arguments"
        usage >&2
        exit 2
      fi
      action=$arg
      ;;
  esac
done
if [ -z "$action" ]; then
  usage >&2
  exit 2
fi

image=$(resolve_image "$action")
say "wallpaper: $image"

set_wallpaper "$image"
apply_theme "$image"
reload_qtile
reload_dunst
reload_kitty
save_state "$image"

if ! $dry_run && ! $did_something; then
  warn "nothing was applied; install the tools with: sudo pacman -S --needed feh wallust"
  exit 1
fi
if $dry_run; then
  say "dry run complete; nothing changed"
else
  say "done (rofi picks the accent up at its next launch)"
fi

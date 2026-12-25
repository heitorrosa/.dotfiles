#!/usr/bin/env bash
# deploy.sh — copy this repo's Qtile/user configs into $HOME safely.
# Dry-run is the default; pass --apply to copy. Existing targets are backed up
# under ~/.config/qtile-backups/<timestamp>/ before being overwritten.
# Scope: config files and helper scripts only. Never touches packages, LightDM, ~/.dmrc, or
# anything outside $HOME; never runs sudo.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/deploy.sh [--dry-run | --apply]

  --dry-run   Show planned backup/copy operations (default)
  --apply     Perform the copy, backing up existing targets first

Mapping (repo -> $HOME):
  config.py                    -> ~/.config/qtile/config.py
  dock.py                      -> ~/.config/qtile/dock.py
  switcher.py                  -> ~/.config/qtile/switcher.py
  workspaces.py                -> ~/.config/qtile/workspaces.py
  thumbnails.py                -> ~/.config/qtile/thumbnails.py
  osd.py                       -> ~/.config/qtile/osd.py
  mouse_spotlight.py           -> ~/.config/qtile/mouse_spotlight.py
  screen_ruler.py              -> ~/.config/qtile/screen_ruler.py
  ui/                          -> ~/.config/qtile/ui/
  scripts/                     -> ~/.config/qtile/scripts/
  configs/wallust/             -> ~/.config/qtile/configs/wallust/
  configs/picom/               -> ~/.config/picom/
  configs/dunst/               -> ~/.config/dunst/
  configs/kitty/               -> ~/.config/kitty/
  configs/fastfetch/           -> ~/.config/fastfetch/
  configs/rofi/                -> ~/.config/rofi/
  configs/gtk-3.0/             -> ~/.config/gtk-3.0/
  configs/gtk-4.0/             -> ~/.config/gtk-4.0/
  configs/lxqt/                -> ~/.config/lxqt/
  configs/autostart/           -> ~/.config/autostart/
  configs/fontconfig/          -> ~/.config/fontconfig/
  configs/xprofile             -> ~/.xprofile
  configs/XCompose             -> ~/.XCompose
  configs/xsettingsd/          -> ~/.config/xsettingsd/
  configs/applications/        -> ~/.local/share/applications/
  configs/Thunar/              -> ~/.config/Thunar/
  configs/xfconf/xfce-perchannel-xml/ -> ~/.config/xfce4/xfconf/xfce-perchannel-xml/
  configs/wireplumber/60-device-names.conf -> ~/.config/wireplumber/wireplumber.conf.d/60-device-names.conf
  configs/alsa-card-profile/mixer/paths/analog-input-mic.conf -> ~/.config/alsa-card-profile/mixer/paths/analog-input-mic.conf

After copying (or as a preview in --dry-run), scripts/desktop-shortcuts.sh
creates the standard desktop shortcuts (file-manager, terminal, app-launcher,
and text-editor when a supported editor is installed).

Never touched (manual, see docs/INSTALL.md §4): packages, LightDM,
~/.dmrc (configs/dmrc is a manual template only).
EOF
}

MODE="dry-run"
case "${1:-}" in
  ""|--dry-run) MODE="dry-run" ;;
  --apply)      MODE="apply" ;;
  -h|--help)    usage; exit 0 ;;
  *)            echo "deploy: unknown argument: $1" >&2; usage >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then
  echo "deploy: too many arguments" >&2; usage >&2; exit 2
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${HOME:?HOME must be set}"
if [ ! -f "$REPO/config.py" ] || [ ! -d "$REPO/configs" ]; then
  echo "deploy: $REPO is not a repo checkout (missing config.py or configs/)." >&2
  echo "deploy: this looks like the deployed tree; run the copy from your checkout." >&2
  exit 1
fi
STAMP="$(date +%Y%m%d-%H%M%S-%N)"
BACKUP_ROOT="$HOME/.config/qtile-backups/$STAMP"

# Directory entries are copied recursively, so scripts/ and mapped configs/
# subtrees include newly added files automatically. configs/dmrc is omitted on
# purpose: ~/.dmrc is a manual LightDM template (docs/INSTALL.md §4).
# configs/wireplumber is mapped file-by-file on purpose: the user's existing
# 50-alsa-audio.conf in ~/.config/wireplumber/wireplumber.conf.d/ is user-owned
# and must never be clobbered. configs/alsa-card-profile is likewise mapped as
# the one local ACP override file, not the whole directory.
SOURCES=(
  "config.py"
  "dock.py"
  "switcher.py"
  "workspaces.py"
  "thumbnails.py"
  "osd.py"
  "mouse_spotlight.py"
  "screen_ruler.py"
  "ui"
  "scripts"
  "configs/wallust"
  "configs/picom"
  "configs/dunst"
  "configs/kitty"
  "configs/fastfetch"
  "configs/rofi"
  "configs/gtk-3.0"
  "configs/gtk-4.0"
  "configs/lxqt"
  "configs/autostart"
  "configs/fontconfig"
  "configs/xprofile"
  "configs/XCompose"
  "configs/xsettingsd"
  "configs/applications"
  "configs/Thunar"
  "configs/xfconf/xfce-perchannel-xml"
  "configs/wireplumber/60-device-names.conf"
  "configs/alsa-card-profile/mixer/paths/analog-input-mic.conf"
)
TARGETS=(
  ".config/qtile/config.py"
  ".config/qtile/dock.py"
  ".config/qtile/switcher.py"
  ".config/qtile/workspaces.py"
  ".config/qtile/thumbnails.py"
  ".config/qtile/osd.py"
  ".config/qtile/mouse_spotlight.py"
  ".config/qtile/screen_ruler.py"
  ".config/qtile/ui"
  ".config/qtile/scripts"
  ".config/qtile/configs/wallust"
  ".config/picom"
  ".config/dunst"
  ".config/kitty"
  ".config/fastfetch"
  ".config/rofi"
  ".config/gtk-3.0"
  ".config/gtk-4.0"
  ".config/lxqt"
  ".config/autostart"
  ".config/fontconfig"
  ".xprofile"
  ".XCompose"
  ".config/xsettingsd"
  ".local/share/applications"
  ".config/Thunar"
  ".config/xfce4/xfconf/xfce-perchannel-xml"
  ".config/wireplumber/wireplumber.conf.d/60-device-names.conf"
  ".config/alsa-card-profile/mixer/paths/analog-input-mic.conf"
)

planned=0
missing=0

backup_and_copy() {
  # $1 = repo source file, $2 = target path relative to $HOME
  local src="$1" dst_rel="$2"
  local dst="$HOME/$dst_rel"
  local bak="$BACKUP_ROOT/$dst_rel"

  planned=$((planned + 1))
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    if [ "$MODE" = "apply" ]; then
      mkdir -p "$(dirname "$bak")"
      cp -a "$dst" "$bak"
      echo "backup: $dst_rel -> ${bak#"$HOME"/}"
    else
      echo "WOULD backup: $dst_rel -> ${bak#"$HOME"/}"
    fi
  fi
  if [ "$MODE" = "apply" ]; then
    # Record every deployed target so rollback can remove files this deploy
    # added (targets with no backup entry did not exist before).
    mkdir -p "$BACKUP_ROOT"
    printf '%s\n' "$dst_rel" >>"$BACKUP_ROOT/targets"
    mkdir -p "$(dirname "$dst")"
    cp -a "$src" "$dst"
    echo "copy:   $src -> $dst_rel"
  else
    echo "WOULD copy:   $src -> $dst_rel"
  fi
}

echo "deploy.sh ($MODE) repo=$REPO home=$HOME"
if [ "$MODE" = "apply" ]; then
  echo "backup root: $BACKUP_ROOT"
fi
echo

for i in "${!SOURCES[@]}"; do
  src_rel="${SOURCES[$i]}"
  dst_rel="${TARGETS[$i]}"
  src="$REPO/$src_rel"

  if [ ! -e "$src" ]; then
    echo "MISSING (skipped): $src_rel (not present in repo)"
    missing=$((missing + 1))
    continue
  fi

  if [ -d "$src" ]; then
    # Skip transient Python bytecode caches if present in the working tree.
    while IFS= read -r -d '' f; do
      rel="${f#"$src"/}"
      # deploy.sh never deploys itself: the running copy must not be replaced,
      # and a deployed copy cannot resolve the repo's configs/ anyway.
      if [ "$src_rel" = "scripts" ] && [ "$rel" = "deploy.sh" ]; then
        echo "skip:   scripts/deploy.sh (deployer is not deployed)"
        continue
      fi
      backup_and_copy "$f" "$dst_rel/$rel"
    done < <(find "$src" -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -print0 | sort -z)
  else
    backup_and_copy "$src" "$dst_rel"
  fi
done

echo
# Default handlers (T88): Thorium owns the web, thunar owns directories.
# xdg-mime/xdg-settings rewrite only the affected keys of mimeapps.list, so
# unrelated user associations are preserved.
if command -v xdg-mime >/dev/null 2>&1; then
  if [ "$MODE" = "apply" ]; then
    xdg-settings set default-web-browser thorium-browser-avx2.desktop || \
      echo "warning: xdg-settings could not set the default browser" >&2
    xdg-mime default thorium-browser-avx2.desktop text/html
    xdg-mime default thunar.desktop inode/directory
    echo "mime: http/https/html -> thorium-browser-avx2.desktop, inode/directory -> thunar.desktop"
  else
    echo "WOULD set mime: http/https/html -> thorium-browser-avx2.desktop, inode/directory -> thunar.desktop"
  fi
else
  echo "MISSING (skipped): xdg-mime (cannot set default browser/file manager)"
  missing=$((missing + 1))
fi
echo
shortcut_script="$REPO/scripts/desktop-shortcuts.sh"
if [ -f "$shortcut_script" ]; then
  if [ "$MODE" = "apply" ]; then
    echo "== desktop-shortcuts.sh =="
    if ! bash "$shortcut_script"; then
      echo "deploy: desktop-shortcuts.sh failed" >&2
      exit 1
    fi
  else
    echo "== desktop-shortcuts.sh --dry-run =="
    if ! bash "$shortcut_script" --dry-run; then
      echo "deploy: desktop-shortcuts.sh --dry-run failed" >&2
      exit 1
    fi
  fi
else
  echo "MISSING (skipped): scripts/desktop-shortcuts.sh (not present in repo)"
  missing=$((missing + 1))
fi
echo
if [ "$planned" -eq 0 ]; then
  echo "Nothing to deploy ($missing source path(s) missing from repo)."
  exit 0
fi
if [ "$MODE" = "dry-run" ]; then
  echo "Dry run: $planned file(s) planned, $missing missing source path(s). Re-run with --apply to copy."
else
  echo "Applied: $planned file(s) copied, $missing missing source path(s). Backups: $BACKUP_ROOT"
fi

#!/usr/bin/env bash
# install-optional.sh — report optional parity packages via `pacman -Q`.
# Read-only: prints installed/missing status and exact install commands.
# Never installs packages and never runs sudo.
set -euo pipefail

PACKAGES=(
  fsearch plocate fd fzf fastfetch rofi-calc rofi-emoji wmctrl xdotool xorg-xprop
  qt6ct kvantum adw-gtk-theme papirus-icon-theme skippy-xd
)
# skippy-xd is not in the official repos; the AUR package is skippy-xd-git.
AUR_PACKAGE="skippy-xd"
AUR_CMD="paru -S skippy-xd-git"

usage() {
  cat <<'EOF'
Usage: scripts/install-optional.sh [--dry-run] [--json]

Checks optional parity packages with `pacman -Q` (read-only) and prints the
installed/missing status plus exact install commands. Never runs sudo.

  --dry-run   Mark output as a dry run (still read-only)
  --json      Emit machine-readable JSON instead of text
  -h, --help  Show this help
EOF
}

dry_run=false
json=false
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=true ;;
    --json)    json=true ;;
    -h|--help) usage; exit 0 ;;
    *) echo "install-optional: unknown argument: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

if ! command -v pacman >/dev/null 2>&1; then
  echo "install-optional: pacman not found; cannot query package state" >&2
  exit 1
fi

declare -A state=()
installed=()
missing=()
missing_official=()
missing_aur=()
for pkg in "${PACKAGES[@]}"; do
  if pacman -Q "$pkg" >/dev/null 2>&1; then
    state["$pkg"]="installed"
    installed+=("$pkg")
  else
    state["$pkg"]="missing"
    missing+=("$pkg")
    if [ "$pkg" = "$AUR_PACKAGE" ]; then
      missing_aur+=("$pkg")
    else
      missing_official+=("$pkg")
    fi
  fi
done

pacman_cmd=""
if [ "${#missing_official[@]}" -gt 0 ]; then
  pacman_cmd="sudo pacman -S --needed ${missing_official[*]}"
fi

if [ "$json" = true ]; then
  printf '{\n'
  printf '  "dry_run": %s,\n' "$dry_run"
  printf '  "packages": ['
  for i in "${!PACKAGES[@]}"; do
    [ "$i" -gt 0 ] && printf ', '
    printf '{"name": "%s", "installed": %s}' "${PACKAGES[$i]}" \
      "$([ "${state[${PACKAGES[$i]}]}" = installed ] && echo true || echo false)"
  done
  printf '],\n'
  printf '  "installed": ['
  for i in "${!installed[@]}"; do
    [ "$i" -gt 0 ] && printf ', '
    printf '"%s"' "${installed[$i]}"
  done
  printf '],\n'
  printf '  "missing": ['
  for i in "${!missing[@]}"; do
    [ "$i" -gt 0 ] && printf ', '
    printf '"%s"' "${missing[$i]}"
  done
  printf '],\n'
  if [ -n "$pacman_cmd" ]; then
    printf '  "pacman_command": "%s",\n' "$pacman_cmd"
  else
    printf '  "pacman_command": null,\n'
  fi
  if [ "${#missing_aur[@]}" -gt 0 ]; then
    printf '  "aur": {"package": "skippy-xd-git", "command": "%s"}\n' "$AUR_CMD"
  else
    printf '  "aur": null\n'
  fi
  printf '}\n'
  exit 0
fi

if [ "$dry_run" = true ]; then
  echo "Dry run: read-only package check; no installs or sudo will run."
fi

echo "Optional parity packages (pacman -Q):"
for pkg in "${PACKAGES[@]}"; do
  printf '  %-9s %s\n' "${state[$pkg]}" "$pkg"
done

echo
if [ -n "$pacman_cmd" ]; then
  echo "Install missing official packages:"
  echo "  $pacman_cmd"
else
  echo "All official optional packages are already installed."
fi

echo
if [ "${#missing_aur[@]}" -gt 0 ]; then
  echo "AUR only (not in official repos):"
  echo "  skippy-xd -> $AUR_CMD"
else
  echo "AUR package skippy-xd is already installed."
fi

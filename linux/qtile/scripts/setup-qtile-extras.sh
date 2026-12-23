#!/usr/bin/env bash
# setup-qtile-extras.sh — build/install qtile-extras from the AUR (the only
# AUR package in this stack) following docs/INSTALL.md §3.
# Verifies .SRCINFO and source/PGP tag signatures before building.
# Never pass --skipinteg/--skippgpcheck/-d; no sudo except makepkg -si itself.
set -euo pipefail

echo "setup-qtile-extras.sh — signed AUR build for qtile-extras"
echo "Run as normal user (never root). Requires base-devel + git (INSTALL.md §2)."

if [ "${EUID:-$(id -u)}" -eq 0 ]; then
  echo "error: do not run as root; makepkg refuses to run as root." >&2
  exit 1
fi

for c in git makepkg; do
  if ! command -v "$c" >/dev/null 2>&1; then
    echo "error: missing required command: $c (install base-devel + git)" >&2
    exit 1
  fi
done

BUILD_DIR="$HOME/build"
REPO_DIR="$BUILD_DIR/qtile-extras"

mkdir -p "$BUILD_DIR"
if [ -d "$REPO_DIR/.git" ]; then
  echo "== Updating existing AUR checkout: $REPO_DIR =="
  git -C "$REPO_DIR" pull --ff-only
elif [ -e "$REPO_DIR" ]; then
  echo "error: $REPO_DIR exists but is not a git checkout; move it aside first." >&2
  exit 1
else
  echo "== Cloning qtile-extras from AUR (https://aur.archlinux.org/qtile-extras.git) =="
  git clone https://aur.archlinux.org/qtile-extras.git "$REPO_DIR"
fi

cd "$REPO_DIR"

echo "== PKGBUILD review (first 200 lines of $REPO_DIR/PKGBUILD) =="
sed -n '1,200p' PKGBUILD
echo

echo "== Step 1/3: check .SRCINFO matches PKGBUILD =="
if ! makepkg --printsrcinfo | diff -u .SRCINFO -; then
  echo "error: PKGBUILD and .SRCINFO differ; review before building." >&2
  exit 1
fi

echo "== Step 2/3: verify sources and signed tag (makepkg --verifysource) =="
echo "    No --skipinteg / --skippgpcheck / -d; stop on any verification failure."
makepkg --verifysource

echo "== Step 3/3: build and install (makepkg -si; may prompt for sudo pacman) =="
echo "    Verify transaction targets; qtile-extras is the only AUR package."
makepkg -si

echo
echo "== Done. Verify installation =="
echo "  pacman -Q qtile python qtile-extras"
site_packages="$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])' 2>/dev/null || echo '<python site-packages>')"
echo "  pacman -Qo $site_packages/qtile_extras/__init__.py"
echo "  python -c \"from importlib.metadata import version; print(version('qtile-extras'))\""
echo "  python -c \"from qtile_extras import widget; print(widget.StatusNotifier, widget.GroupBox2)\""

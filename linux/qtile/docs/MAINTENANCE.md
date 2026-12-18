# Maintenance — Arch rolling, qtile-extras, picom, backups

Target: Qtile 0.37.1-1 (extra) + qtile-extras 0.37.1-1 (AUR only) + picom 13-2 + pcmanfm-qt 2.5.0-1 + kitty 0.51.1-1 + rofi 2.1.2-1 + dunst 1.13.2-3 + lxqt-config 2.5.1-1 on Arch rolling, LightDM, XFCE removed except the screenshot lib chain (see §9). Facts/pins checked 2026-12-15; re-check before updating (**verify on host**). Nothing is installed by this doc.

## 1. Routine update checklist

```bash
sudo pacman -Syu
pacman -Q qtile qtile-extras picom pcmanfm-qt kitty rofi dunst lxqt-config lxqt-qtplugin xsettingsd python-dbus-fast python-pyxdg brightnessctl
qtile --version
pacman -Qm | grep qtile-extras          # confirm AUR package still 0.37.1-1 or matching qtile
```

After any upgrade affecting Qtile/extras/Qt/Python:
```bash
python3 -m py_compile ~/.config/qtile/config.py ~/.config/qtile/dock.py ~/.config/qtile/switcher.py ~/.config/qtile/workspaces.py ~/.config/qtile/thumbnails.py ~/.config/qtile/osd.py
qtile check -c ~/.config/qtile/config.py
qtile cmd-obj -o root -f reload_config   # or restart for state changes; aborts on config error
tail -n 50 ~/.local/share/qtile/qtile.log
pgrep -a picom; pgrep -a pcmanfm-qt; pgrep -a dunst; pgrep -a xsettingsd   # no xss-lock/slock by default
pgrep -a xss-lock; pgrep -a slock || true   # both should be empty (no automatic idle locker)
```
Run the repo static gate (`scripts/verify-config.sh`) before deploying updates.
Back up first when a Qtile/Qt/Python update is pending (see §7).

## 2. qtile-extras: rebuild on every Qtile upgrade

`qtile-extras` is AUR-only (`0.37.1-1`, last updated 2026-09-23; upstream tag v0.37.1) and its PKGBUILD depends on **unversioned** `qtile` + `python`. pacman therefore allows `qtile` to upgrade without rebuilding extras → import/attribute errors at login. Do not use `qtile-extras-git` (stale 0.29.0.r23, last modified 2024-12-19).

```bash
# one-time clone (no AUR helper); run as normal user
mkdir -p ~/build && cd ~/build
git clone https://aur.archlinux.org/qtile-extras.git
cd qtile-extras
# on every qtile upgrade:
cd ~/build/qtile-extras
git pull --ff-only
git log -1 --format='%H %cd'
less PKGBUILD
makepkg --printsrcinfo | diff -u .SRCINFO -
makepkg --verifysource                  # signed tag + validpgpkeys; no --skipinteg/--skippgpcheck
makepkg -si                             # build + install (sudo prompts); use -f only to overwrite same pkgver
```

Verify:
```bash
pacman -Q qtile qtile-extras python
pacman -Qo /usr/lib/python3.14/site-packages/qtile_extras/__init__.py
python -c "from importlib.metadata import version; print(version('qtile-extras'))"
python -c "from qtile_extras import widget; print(widget.StatusNotifier, widget.GroupBox2)"
```
- Versions should match (e.g. qtile 0.37.1-1 + qtile-extras 0.37.1-1). AUR typically lags Arch qtile by ~2 days; while waiting either postpone the qtile upgrade or pin `IgnorePkg = qtile` in `/etc/pacman.conf` **caveat:** blocks qtile fixes/security updates — remove it and `-Syu` once AUR updates.
- Rollback cached qtile: `sudo pacman -U /var/cache/pacman/pkg/qtile-0.37.1-1-x86_64.pkg.tar.zst` (adjust old version).
- Uninstall extras: `sudo pacman -Rns qtile-extras`.
- If extras imports break and cannot be rebuilt immediately, use core widgets (§6).

## 3. picom 13 config migration and validation

picom 13 supports the preferred nested `blur: { ... }` settings; top-level `blur-*` options and CLI flags remain accepted for compatibility. Example keys (full tokens in [VISUAL_SPEC.md](VISUAL_SPEC.md)):

```ini
backend = "glx";            # or "egl"; xrender cannot blur
blur: {
  method = "dual_kawase";
  size = 5;
  deviation = 5.0;
  strength = 5;
}
# excludes moved under rules; e.g.
# rules = [ "match = \"class_g = 'qtile'\"", "opacity = 1.0", ... ];
```
- Intel HD 520: GLX/EGL needs OpenGL 3.3; xrender works but **no blur**. Keep `~/.config/picom/picom-xrender.conf` with `backend = "xrender"; blur-background = false;` (and method `none`) as fallback.
- Validate / restart:
  ```bash
  pkill -x picom 2>/dev/null || true   # only one picom process
  picom --config ~/.config/picom/picom.conf --daemon --log-file ~/.cache/picom.log
  pgrep -a picom
  tail -n 50 ~/.cache/picom.log
  ```
  If `unredir-if-possible=false` was needed to stop flicker, keep it; check fullscreen/video tearing and vsync.
- Known upstream caveat: `unredir-if-possible` and rounded corners on some drivers (#3380, #1515); test on the real HD 520 session, not nested X.

## 4. pcmanfm-qt, lxqt-config, kitty, rofi, LightDM

- **pcmanfm-qt/Qt6:** settings live in `~/.config/pcmanfm-qt/default/settings.conf` (or `lxqt/` only when launched with `--profile=lxqt`). After updates: `pgrep -a pcmanfm-qt`; `pcmanfm-qt --desktop &`; verify window type with `xprop -name pcmanfm-desktop0 WM_CLASS _NET_WM_WINDOW_TYPE` (**verify** window name). Config keys used: `[Desktop]` `Wallpaper`, `WallpaperMode`, `BgColor`, `DesktopIconSize`, `DesktopShortcuts`. pcmanfm-qt 2.5.0 X11 creates one union `DesktopWindow` (3840×1080) and renders all 8 desktop shortcuts on the primary/left monitor only; right monitor icon-free is the accepted V10 LIMIT (T79/T70/T83; Windows reference primary-only; Wayland fixes #2206/#2208 not applicable; no upstream patch planned; T48 4-left/0-right historical measurement and T72 8-left/0-right live evidence in VISUAL_PARITY.md).
- **lxqt-config 2.5.1-1:** inspect `pacman -Ql lxqt-config`; no `lxqt-session` dependency. Appearance writes `~/.config/lxqt/lxqt.conf` and GTK `settings.ini`; `xsettingsd` is started once by the Qtile startup hook as the single GTK bridge (do not let `lxqt-config-appearance` spawn a second); Qt apps need `lxqt-qtplugin` + `QT_QPA_PLATFORMTHEME=lxqt` in `~/.xprofile` (or qt6ct, not both). Locale writes config only and is ineffective without lxqt-session; set `LANG` in `~/.xprofile`. The startup hook launches only `lxqt-config-input --load-touchpad` (autostarts do not reapply without lxqt-session); `lxqt-config-monitor -l` is deliberately not launched (display layout comes from `~/.xprofile`/`scripts/session-xrandr.sh`). `lxqt-config` reads `config.menu`, so optional `lxqt-powermanagement` adds the `lxqt-config-powermanagement` module. **No locker is auto-started by default** (automatic idle xss-lock/slock startup was removed 2026-12-15); `Super+L` spawns `light-locker-command -l` but is inert while no locker runs. Optional manual lock only with a locker verified to unlock correctly on this host (slock caused a red-screen incident; guard the binding and test unlock); never add xss-lock/slock to `startup_once`. Optional lxqt lock/power path (`lxqt-powermanagement 2.5.0-1` + `lxqt-globalkeys 2.5.0-1`, not default): start `lxqt-powermanagement` and `lxqt-globalkeysd` from the startup hook only if chosen, keep `enableIdlenessWatcher=false` in `~/.config/lxqt/lxqt-powermanagement.conf` until a verified locker is configured, and set `[Screensaver] lock_command` in `~/.config/lxqt/lxqt.conf` to that verified locker (repo copy leaves `lock_command` unset; never use slock). Avoid `-l/--transfer-sleep-lock` with slock if manually used (slock never closes `$XSS_SLEEP_LOCK_FD`). After an lxqt/Qt update, reopen modules and verify theme/cursor/file-association persistence after relogin.
- **kitty 0.51.1-1:** update via pacman; check `kitty --version`; config (if present) under `~/.config/kitty/kitty.conf`; verify launch from keybinding/rofi/pcmanfm-qt and font/cursor rendering. Replaces qterminal (removed).
- **rofi 2.1.2-1:** `rofi --version`; verify `Win+R` → `rofi -show combi` launches apps after update. Known focus behavior issue — see REFERENCE (#4466). Alt+Tab is **not** rofi; it is the in-config MRU switcher.
- **LightDM:** `/usr/share/xsessions/qtile.desktop` is owned by the `qtile` package (`pacman -Qo /usr/share/xsessions/qtile.desktop`); do not edit it. `/etc/lightdm/Xsession` sources `~/.xprofile`. Verify `cat ~/.dmrc` has `Session=qtile`, `systemctl is-active lightdm`, and `/var/log/lightdm/lightdm.log`. After greeter/lightdm updates, relogin and check session selection.

## 5. Python minor upgrades

Qtile and qtile-extras install into `/usr/lib/python3.14/site-packages/` (python 3.14.10-1 on 2026-12-15). Arch rebuilds official `qtile` when Python changes; AUR `qtile-extras` must be rebuilt against the new Python/qtile:
```bash
pacman -Q python qtile qtile-extras
python --version
cd ~/build/qtile-extras && git pull --ff-only && makepkg -si
python -c "import qtile_extras; print(qtile_extras.__file__)"
python3 -m py_compile ~/.config/qtile/config.py ~/.config/qtile/dock.py ~/.config/qtile/switcher.py ~/.config/qtile/workspaces.py ~/.config/qtile/thumbnails.py ~/.config/qtile/osd.py
```
Also re-run `qtile check` and reload/restart afterward; if a new Python site-packages path appears, `pacman -Qo` the extra path to confirm.

## 6. Fallback to core widgets if qtile-extras breaks

Keep a working backup first: `cp ~/.config/qtile/config.py ~/.config/qtile/config.extras.bak`. Map extras → core:

| qtile-extras | Core/fallback |
|---|---|
| `StatusNotifier` | `widget.Systray()` (XEmbed only; SNI-only apps disappear; context menus lost) |
| `GroupBox2` | `widget.GroupBox()` |
| `PopupMenu`/popup toolkit | `rofi -show drun` / `-show window`, or keep popup in a separate guarded try/except |
| `UPowerWidget` (unused; config uses custom `SysBattery`) | `SysBattery` reads `/sys/class/power_supply` BAT0 `capacity`/`status` and renders `BAT n%` (+ ` CHG`/` AC`); fallback core `widget.Battery` or `upower -d`; do **not** reintroduce XFCE |
| `PulseVolume`/`PulseVolumeExtra` | `pactl`/`pavucontrol` (extras needs AUR `python-pulsectl-asyncio`; not allowed) |
| `Mpris2` | core/default or `playerctl` if installed (**verify**) |
| `Plasma` layout | core `libqtile.layout.Plasma()` (no border_highlight_*) |
| `Bluetooth`/`WiFiIcon` | core `widget.Bluetooth()` / `widget.Wlan()`/`WlanIw()` (extra deps may be absent) |

Core-only restore:
```bash
cp ~/.config/qtile/config.core.py ~/.config/qtile/config.py   # if kept
python3 -m py_compile ~/.config/qtile/config.py ~/.config/qtile/dock.py ~/.config/qtile/switcher.py ~/.config/qtile/workspaces.py ~/.config/qtile/thumbnails.py ~/.config/qtile/osd.py
qtile check -c ~/.config/qtile/config.py
qtile cmd-obj -o root -f restart
# optionally: sudo pacman -Rns qtile-extras
```
If only one extras import fails, guard optional imports in `try/except ImportError` and log via `logger.exception` — never let a missing optional import raise at module scope (a fresh start would fall back to default config).

## 7. Config backup and restore

```bash
BK=~/backup-qtile-$(date +%F); mkdir -p "$BK"
cp -a ~/.dmrc ~/.xprofile ~/.config/qtile ~/.config/picom ~/.config/pcmanfm-qt ~/.config/dunst ~/.config/kitty ~/.config/rofi ~/.config/lxqt ~/.config/gtk-3.0 ~/.config/xsettingsd "$BK"/ 2>/dev/null || true
# also record package state (not just Qtile files):
pacman -Qqe > "$BK/pacman-Qqe-$(date +%F).txt"
```
Deploy-time backups live under `~/.config/qtile-backups/<timestamp>/` (created by `scripts/deploy.sh --apply` or `scripts/deploy-reload.sh --apply`). Restore with `scripts/deploy-reload.sh --rollback [BACKUP_DIR] --apply`, which stops `pcmanfm-qt` before restoring (same stop-before-copy guard), or restore selected files manually and validate:
```bash
cp -a "$BK/qtile/config.py" ~/.config/qtile/config.py
cp -a "$BK/picom/picom.conf" ~/.config/picom/picom.conf
cp -a "$BK/pcmanfm-qt/default/settings.conf" ~/.config/pcmanfm-qt/default/settings.conf
python3 -m py_compile ~/.config/qtile/config.py ~/.config/qtile/dock.py ~/.config/qtile/switcher.py ~/.config/qtile/workspaces.py ~/.config/qtile/thumbnails.py ~/.config/qtile/osd.py
qtile check -c ~/.config/qtile/config.py
qtile cmd-obj -o root -f reload_config
```
Keep backups until a relogin and acceptance check pass; see [VERIFICATION.md](VERIFICATION.md) for rollback/rescue steps after XFCE removal.


## 8. Deploy, harness and limitations

- **Current files:** 8 modules `config.py`, `dock.py`, `switcher.py`, `workspaces.py`, `thumbnails.py`, `osd.py`, `mouse_spotlight.py`, `screen_ruler.py` + the `ui/` package (`flyout.py`, `geometry.py`, `menus.py`, `previews.py`, `tray.py`, `volume.py`, `battery.py`, `network.py`); `scripts/` (14 deployed files: deploy, deploy-reload, verify-config, checks, probe, capture, visual-smoke, desktop-shortcuts, qtile-acceptance, run-checks, session-xrandr, install-optional, setup-qtile-extras, …); `configs/` templates including recursive `configs/gtk-3.0/` (`gtk.css`, `settings.ini`, `bookmarks`), `configs/fontconfig/`, and `configs/rofi/` (`config.rasi`, `scripts/files.sh`, `scripts/quick-actions.sh`, `scripts/powertoys-run.sh`); `configs/dmrc` is a manual template and is never deployed.
- **Deploy:** `scripts/deploy.sh` (dry-run default) plans **47 files**: 8 modules (`config.py`, `dock.py`, `switcher.py`, `workspaces.py`, `thumbnails.py`, `osd.py`, `mouse_spotlight.py`, `screen_ruler.py`) + 9 `ui/` files → `~/.config/qtile/`, 14 scripts from `scripts/` → `~/.config/qtile/scripts/` (skips `__pycache__/` and `*.pyc`), and 16 config files from `configs/{pcmanfm-qt,picom,dunst,kitty,rofi,gtk-3.0,lxqt,fontconfig,xsettingsd}/` → `~/.config/<name>/` plus `configs/xprofile` → `~/.xprofile`. `--apply` backs up overwritten targets under `~/.config/qtile-backups/<timestamp>/`; packages, LightDM/system paths and sudo are never touched. `scripts/deploy-reload.sh --apply` runs `verify-config.sh` + `qtile check`, **stops `pcmanfm-qt` before copying** so its exit save cannot overwrite fresh settings, reloads Qtile over IPC and restarts picom/pcmanfm; `--rollback [BACKUP_DIR] --apply` uses the same guard.
- **Static gate:** `scripts/verify-config.sh` — compiles 6 Python modules (config, dock, switcher, osd, mouse_spotlight, screen_ruler), `bash -n` on nine shell scripts (`visual-smoke.sh`, `desktop-shortcuts.sh`, `deploy.sh`, `deploy-reload.sh`, `verify-config.sh`, `session-xrandr.sh`, `quick-actions.sh`, `files.sh`, `powertoys-run.sh`), offline fake-`xrandr` branch tests for `session-xrandr.sh` + the guarded `configs/xprofile` hook, checks rofi `quick-actions` mode and every named combi submode plus deploy `osd.py` mapping, runs `qtile check` when available, validates kitty/rofi/picom (main + xrender)/dunst/GTK/LXQt configs, and scans `config.py` + `configs/` for legacy desktop names; exits 0/1.
- **Live checks/evidence:** `scripts/run-checks.sh [--behavior]` wraps `scripts/checks.py` (non-mutating `syntax/ipc/processes/screens/groups/battery/font/desktop` including T15 `FloatingPillBar` auto-hide/hover-reveal and per-screen battery widgets, plus opt-in behavior checks; options `--json`, `--md`, `--out-dir`, `--behavior`, `--self-test`, `--ipc-retries`, `--ipc-retry-delay`). `scripts/qtile-probe.py` emits read-only JSON (screens/RandR, bars mapped/`map_state`, groups, windows, battery widgets, process counts); `scripts/capture.sh OUTDIR` saves screenshot when a helper exists + probe/ps/xprop; `scripts/visual-smoke.sh OUTDIR [--dry-run]` captures **6 stages** (`v5-dock-hover.png`, `preview.png` hover-preview, `v7-rofi.png`, `v9-alt-tab.png`, `v12-dunst.png`, `task-view.png`) plus `manifest.txt` (`OK`/`SKIP`/`FAIL`); `scripts/desktop-shortcuts.sh [--dry-run|--force]` writes desktop shortcuts without elevation; `python3 osd.py --self-test` checks the OSD offline.
- **Known limitations:** **no native titlebars/buttons** (borderless; CSD only); **picom blur FPS/tearing unmeasured** on Intel HD 520; **T16/T48/T72 measured results and V10 acceptance are recorded in [VISUAL_PARITY.md](./VISUAL_PARITY.md)** (T16 V1–V14: V2/V4/V7/V9/V11–V14 PASS, V1/V3 superseded by the T15 floating auto-hide pill, V5/V6 PARTIAL; T48 V8 PASS, V10 ACCEPTED LIMIT T79/T70/T83: all 8 desktop shortcuts primary/left only via one union `DesktopWindow`, right icon-free, historical T48 4-left/0-right retained, T72 live 8-left/0-right; T41 raises dock hover magnification to 1.45× and adds click pulse, not yet re-captured); no automatic idle locker (`Super+L` spawns `light-locker-command -l` but is inert without a locker; optional manual verified locker only); `Win+Tab` task view (12-window cap in `switcher.py`) and `osd.py` are wired in `config.py` (T30; live visual captures unverified); hover previews use cached switcher thumbnails with icon/glyph fallback; OSD brightness sysfs needs `video` group/udev or `brightnessctl`; rofi lacks a left accent stripe and two-line subtitles (accepted LIMIT).

## 9. Old-XFCE cleanup audit (T110, 2026-12-16)

**Keep boundary (do not remove yet):** screenshot scripts still call `xfce4-screenshooter` (`scripts/capture.sh:65`, `scripts/visual-smoke.sh:377-378`, `scripts/checks.py:3823`). Its dependency chain must stay: `xfce4-screenshooter` → `xfce4-panel` → `exo`, `garcon`, `xfconf`, `libxfce4ui`, `libxfce4util`, `libxfce4windowing` (plus `gtk-layer-shell`, `libwnck3`). `thunar` (and its `exo`/libxfce deps) is also kept for Thunar/file-action compatibility. Keep runtime services `xsettingsd`, `polkit`/`polkit-gnome`, `xdg-desktop-portal*`, `gvfs*`, `udisks2`, `upower`, `pcmanfm-qt`, `dunst`, `picom`, and GTK theme packages `gnome-themes-extra` (owns Adwaita/Adwaita-dark) and `elementary-icon-theme`.

**Audit result (2026-12-16):**
- No XFCE systemd user units enabled: `thunar.service`, `tumblerd.service`, `xfconfd.service`, `xfce4-notifyd.service` are `static`; `~/.config/autostart` is empty; `/etc/xdg/autostart` XFCE entries are `OnlyShowIn=XFCE` (inert under Qtile). Therefore no `configs/xprofile` or `scripts/deploy.sh` changes were needed.
- **Done (user-level, reversible):**
  - Killed stray `/usr/bin/xfce4-appfinder --collapsed` PID 57867 (uid 1000): freed **1912 kB PSS / 5160 kB RSS** and 1.34 s accumulated CPU (`utime 91 + stime 43` ticks); no respawn (`pgrep -ax xfce4-appfinder` empty).
  - Archived old `~/.config/xfce4` + `~/.config/Thunar` (25 files) to `~/xfce-config-backup.tgz` (8129 bytes, SHA-256 `b84456fd0554b636bbc0c21a067ac07599462c9c02cade6f9c96602479d349b7`) and removed both originals. Restore: `tar -xzf ~/xfce-config-backup.tgz -C ~`.
  - Verified `xfce4-screenshooter -f -s /tmp/t110-screen-test.png` still exits 0 and writes a 3840x1080 PNG with configs removed; it recreates a minimal `~/.config/xfce4/xfce4-screenshooter` on demand (defaults; deleted after test).
- **Residual, not killed:** `Thunar --daemon` PID 50201 (`PSS 5316–5671 kB`, `RSS 8680 kB`). T109 audited only `xfce4-appfinder` as kill-safe and the brief preserves Thunar; re-audit before killing it (D-Bus activation: `org.xfce.FileManager`, `org.xfce.Thunar`, `org.xfce.Thunar.FileManager1`).
- **Packages not removed:** `sudo -n true` fails (`sudo: a password is required`); no noninteractive root was available. XFCE packages remain installed until the manual removal below.

**Manual package removal (needs interactive sudo).** First mark shared/kept packages explicit so `-Rns` does not prune them as orphaned deps; this protects `polkit-gnome` (autostarted by `config.py`), `upower` (battery/upowerd), `gnome-themes-extra` (Adwaita/Adwaita-dark in GTK config), `elementary-icon-theme` (icon fallback), `accountsservice` (LightDM optional), `colord`, `xorg-xauth`:
```bash
sudo pacman -D --asexplicit accountsservice colord elementary-icon-theme gnome-themes-extra polkit-gnome upower xorg-xauth
# preview: 88 packages before protection (44 listed + 44 XFCE-only deps); after the -D --asexplicit step expect 75 (44 listed + 31 deps; protected packages keep their chains)
pacman -Rs --print mousepad parole ristretto thunar-archive-plugin thunar-media-tags-plugin thunar-volman tumbler xfburn \
  xfce4-appfinder xfce4-battery-plugin xfce4-clipman-plugin xfce4-cpufreq-plugin xfce4-cpugraph-plugin xfce4-dict \
  xfce4-diskperf-plugin xfce4-eyes-plugin xfce4-fsguard-plugin xfce4-genmon-plugin xfce4-mailwatch-plugin \
  xfce4-mount-plugin xfce4-mpc-plugin xfce4-netload-plugin xfce4-notes-plugin xfce4-notifyd xfce4-places-plugin \
  xfce4-power-manager xfce4-pulseaudio-plugin xfce4-screensaver xfce4-sensors-plugin xfce4-session xfce4-settings \
  xfce4-smartbookmark-plugin xfce4-systemload-plugin xfce4-taskmanager xfce4-terminal xfce4-time-out-plugin \
  xfce4-timer-plugin xfce4-verve-plugin xfce4-wavelan-plugin xfce4-weather-plugin xfce4-whiskermenu-plugin \
  xfce4-xkb-plugin xfdesktop xfwm4
# execute:
sudo pacman -Rns mousepad parole ristretto thunar-archive-plugin thunar-media-tags-plugin thunar-volman tumbler xfburn \
  xfce4-appfinder xfce4-battery-plugin xfce4-clipman-plugin xfce4-cpufreq-plugin xfce4-cpugraph-plugin xfce4-dict \
  xfce4-diskperf-plugin xfce4-eyes-plugin xfce4-fsguard-plugin xfce4-genmon-plugin xfce4-mailwatch-plugin \
  xfce4-mount-plugin xfce4-mpc-plugin xfce4-netload-plugin xfce4-notes-plugin xfce4-notifyd xfce4-places-plugin \
  xfce4-power-manager xfce4-pulseaudio-plugin xfce4-screensaver xfce4-sensors-plugin xfce4-session xfce4-settings \
  xfce4-smartbookmark-plugin xfce4-systemload-plugin xfce4-taskmanager xfce4-terminal xfce4-time-out-plugin \
  xfce4-timer-plugin xfce4-verve-plugin xfce4-wavelan-plugin xfce4-weather-plugin xfce4-whiskermenu-plugin \
  xfce4-xkb-plugin xfdesktop xfwm4
```
This leaves `xfce4-screenshooter`, `xfce4-panel`, `exo`, `garcon`, `xfconf`, `libxfce4*`, `thunar` and all kept service/GTK packages installed; `-s` also prunes now-unneeded XFCE-only deps (Parole GStreamer stack, xfburn libisofs/libburn, `colord`'s removed chain, `vte3`, `libyaml`, `xorg-xinit`, `qrencode`, etc.). Removing `xfce4-session` drops `/usr/share/xsessions/xfce.desktop`; `/usr/share/xsessions/qtile.desktop` remains. Afterward re-run `scripts/verify-config.sh` and the screenshot smoke test above.

**Rollback:** reinstall all 44 packages and their deps, then restore the archived configs:
```bash
sudo pacman -S --needed mousepad parole ristretto thunar-archive-plugin thunar-media-tags-plugin thunar-volman tumbler xfburn \
  xfce4-appfinder xfce4-battery-plugin xfce4-clipman-plugin xfce4-cpufreq-plugin xfce4-cpugraph-plugin xfce4-dict \
  xfce4-diskperf-plugin xfce4-eyes-plugin xfce4-fsguard-plugin xfce4-genmon-plugin xfce4-mailwatch-plugin \
  xfce4-mount-plugin xfce4-mpc-plugin xfce4-netload-plugin xfce4-notes-plugin xfce4-notifyd xfce4-places-plugin \
  xfce4-power-manager xfce4-pulseaudio-plugin xfce4-screensaver xfce4-sensors-plugin xfce4-session xfce4-settings \
  xfce4-smartbookmark-plugin xfce4-systemload-plugin xfce4-taskmanager xfce4-terminal xfce4-time-out-plugin \
  xfce4-timer-plugin xfce4-verve-plugin xfce4-wavelan-plugin xfce4-weather-plugin xfce4-whiskermenu-plugin \
  xfce4-xkb-plugin xfdesktop xfwm4
tar -xzf ~/xfce-config-backup.tgz -C ~
```

**T111 residual daemon kill (2026-12-16):** `/usr/bin/Thunar --daemon` PID 50201 (`PPid 761` = `systemd --user`; D-Bus names `org.xfce.FileManager`/`org.xfce.Thunar`/`org.freedesktop.FileManager1`; `thunar.service` is `static`, `Restart=no`) was terminated once with `kill -TERM`. Freed **5671 kB PSS / 8680 kB RSS**. `thunar.service` is now `inactive (dead)`, `pcmanfm-qt --desktop` (PID 183206) is unaffected, and `pgrep -af 'xfce|thunar|tumbler|xfconf'` returns nothing after 8 s (no respawn). D-Bus activation files remain, so an explicit Thunar/file-manager request can start it again. Re-verified `~/xfce-config-backup.tgz` (8129 bytes, SHA-256 `b84456fd0554b636bbc0c21a067ac07599462c9c02cade6f9c96602479d349b7`) and `bash scripts/verify-config.sh` PASS. The 44-package removal still awaits the user's interactive `sudo`.

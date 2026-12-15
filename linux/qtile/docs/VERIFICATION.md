# Verification — gates, safe tests, acceptance, PSS protocol, rescue

Target: bare Qtile 0.37.1 X11 + qtile-extras 0.37.1 + picom 13 + pcmanfm-qt + kitty + dunst + lxqt-config, LightDM, XFCE removed. Snapshot 2026-12-15; refreshed through T52–T87 (T72/T74/T75c/T76d/T78b/T80/T86). **Nothing below is a measured result**; it is the runbook to execute in a live session. Automated harness: `scripts/verify-config.sh`, `scripts/run-checks.sh [--behavior]`, `scripts/qtile-probe.py`, `scripts/capture.sh`, `scripts/visual-smoke.sh`; V1–V14 measurements are recorded in [VISUAL_PARITY.md](VISUAL_PARITY.md) §3 (T16/T48/T72). Known limitations: no native titlebars; picom blur FPS unmeasured on HD 520; Win+Tab task view and `osd.py` are wired in `config.py` (T30; 12-window cap; OSD brightness needs sysfs/`brightnessctl`). Items marked **verify** cannot be proven offline.

## 1. Preflight and cleanup safety gates (run before installing/removing anything)

Source of truth: [INSTALL.md](INSTALL.md), [CLEANUP.md](CLEANUP.md), D4/D6 (2026-12-15). Run in the existing XFCE session before removal (skip section 1 if already on bare Qtile; section 2 runs in the live Qtile session):

1. **Audit + backup first:**
   ```bash
   BK=~/backup-prequitile-$(date +%F); mkdir -p "$BK"
   pacman -Qqe > "$BK/pkgs-explicit.txt"; pacman -Qq > "$BK/pkgs-all.txt"
   pacman -Qs xfce > "$BK/qs-xfce.txt"
   pacman -Qi lightdm lightdm-gtk-greeter polkit polkit-gnome dbus xdg-desktop-portal-gtk > "$BK/core-qi.txt"
   cp -a ~/.config/xfce4 ~/.config/autostart ~/.cache/sessions "$BK"/ 2>/dev/null || true
   ```
   Record exact XFCE removal target list (`$BK/xfce-removed-pkgs.txt`), keep LightDM/greeter/polkit/dbus/portals/Xorg/mesa/input/audio/network/fonts/Qt6/Python/qtile/qtile-extras/picom/pcmanfm-qt/lxqt-config out of it.
2. **Dry-run removal:** `sudo pacman -Rns --print $(cat "$BK/xfce-removed-pkgs.txt")` (**verify** flag order/`--print` semantics on host). Read Targets; abort if LightDM/greeter/polkit/dbus/portal/Xorg/mesa/audio/network/Qt6/Qtile/picom/pcmanfm-qt/lxqt-config or needed shared Qt6/libfm-qt packages appear. Never use `-Rsc`, `-Rdd`, `--noconfirm`, or cascade removal.
3. **Install-first gates before removing XFCE:** `/usr/share/xsessions/qtile.desktop` exists (`test -f`, package-owned by `qtile`); `~/.dmrc` has `Session=qtile`; LightDM active (`systemctl is-active lightdm`); a real Qtile login was proven; Qtile config passes `qtile check`; rescue TTY drill done (below). Only then remove XFCE packages; review `pacman -Qdtq` orphans separately.
4. **Post-cleanup gates:** `pacman -Qs xfce` empty (or D6-approved only); `pacman -Q qtile qtile-extras picom pcmanfm-qt kitty rofi dunst lxqt-config lxqt-qtplugin` succeeds; `test -f /usr/share/xsessions/qtile.desktop`; `systemctl is-active lightdm`; no active XFCE references:
   ```bash
   rg -n 'xfce4|xfsettingsd|xfwm4|xfdesktop|xfconf|xflock4|tumbler|thunar' ~/.config/qtile ~/.config/pcmanfm-qt ~/.config/autostart ~/.xprofile
   ```
   Relogin and re-measure PSS baseline after cleanup (§5).

## 2. Safe static/nested tests (no real-session lockout)

```bash
python3 -m py_compile ~/.config/qtile/config.py ~/.config/qtile/dock.py ~/.config/qtile/switcher.py ~/.config/qtile/osd.py
python3 ~/.config/qtile/osd.py --self-test                 # offline OSD state/render self-test
scripts/visual-smoke.sh /tmp/qtile-smoke --dry-run         # report available capture tools only
scripts/desktop-shortcuts.sh --dry-run                     # preview standard desktop shortcuts
qtile check -c ~/.config/qtile/config.py                  # validate; "Missing dependencies. Skipping type checking." expected without mypy
qtile cmd-obj -o root -f display_kb                       # only while a session is running
picom --config ~/.config/picom/picom.conf --daemon --log-file ~/.cache/picom.log   # then pgrep -a picom; tail ~/.cache/picom.log
pcmanfm-qt --desktop & sleep 1; pgrep -a pcmanfm-qt; xprop -name pcmanfm-desktop0 WM_CLASS _NET_WM_WINDOW_TYPE   # verify window name
notify-send "Test" "Hello"; pgrep -a dunst; busctl --user list | grep org.freedesktop.Notifications
```
Nested X for config smoke only (**verify**; Xephyr availability not assumed):
```bash
Xephyr :1 -screen 1280x800 & DISPLAY=:1 qtile start -b x11 -c ~/.config/qtile/config.py
```
Nested X is **not** valid for GPU/blur FPS, tearing, or RAM numbers; do those on a real login. `qtile check` exit 0 alone does not prove optional widget deps load — check `qtile.log` for widget import errors and do a real-session test.

## 2.1 Automated harness and deploy safety

- **Static gate:** `scripts/verify-config.sh` compiles `config.py`/`dock.py`/`switcher.py`/`osd.py` (temp pycache), `bash -n`-checks eight shell scripts (`visual-smoke.sh`/`desktop-shortcuts.sh`/`deploy.sh`/`deploy-reload.sh`/`verify-config.sh`/`session-xrandr.sh`/`quick-actions.sh`/`files.sh`), runs offline fake-`xrandr` branch tests for `session-xrandr.sh` and checks the guarded `configs/xprofile` hook (T81), checks rofi modes include `quick-actions` and `deploy.sh` maps `osd.py`, runs `qtile check` when available, scans `config.py` + `configs/` for forbidden legacy-desktop references, validates kitty/rofi/picom/dunst/gtk `settings.ini`/`gtk.css`/`bookmarks` and `lxqt.conf` (incl. no active `lock_command`), and reports missing companions (exit 0/1).
- **Deploy mapping/safety (T10):** `scripts/deploy.sh` dry-run default; `--apply` backs up overwritten targets under `~/.config/qtile-backups/<timestamp>/`. It maps `config.py`, `dock.py`, `switcher.py`, `osd.py` → `~/.config/qtile/`, `scripts/` → `~/.config/qtile/scripts/`, `configs/{pcmanfm-qt,picom,dunst,kitty,rofi,gtk-3.0,lxqt,xsettingsd}/` → `~/.config/<name>/`, `configs/xprofile` → `~/.xprofile`; `configs/dmrc` is manual. `scripts/deploy-reload.sh --apply` validates, **stops `pcmanfm-qt` before copying** (waiting so its exit save cannot overwrite fresh `settings.conf`), deploys, reloads Qtile over IPC and restarts picom/pcmanfm; `--rollback [BACKUP_DIR] --apply` uses the same stop-before-copy guard.
- **Harness commands:** `scripts/qtile-probe.py` (read-only JSON: screens/RandR, bars with mapped/map_state, groups, windows, battery_widgets, processes); `scripts/run-checks.sh [--behavior]` (checks `syntax`, `ipc`, `processes`, `screens` mapped/map_state per screen, `groups`, `battery` SysBattery/BAT0, `font`, `desktop` union geometry; opt-in `behavior.*`; `--self-test` offline checks; reports under `--out-dir` or `$XDG_STATE_HOME/qtile-checks/<timestamp>`); `scripts/capture.sh OUTDIR [--window]` (screenshot via a legacy helper + probe + ps + xprop); `scripts/visual-smoke.sh OUTDIR [--dry-run]` (targeted V5/V7/V9/V12 evidence + `manifest.txt`, missing tools/states `SKIP`/`FAIL`, cleanup on exit); `scripts/desktop-shortcuts.sh [--dry-run|--force]` (standard desktop shortcuts, no elevation).
- **Known limitations:** no native titlebars/buttons (borderless; CSD only); picom blur FPS/tearing unmeasured on Intel HD 520; V1–V14 measurements recorded in VISUAL_PARITY §3 (T16/T48/T72; V5 PASS T72, V8 PASS T48/T72, V10 accepted LIMIT T79/T70) — runtime checks here remain **verify**; no automatic idle lock/locker (T14); `Win+Tab` task view (`switcher.py`, 12-window cap, all-window) and `osd.py` are wired in `config.py` (T30); `Alt+Tab` is cursor-monitor filtered, `Win+Alt+Tab` unions every monitor, and `Win+D`/12 px ShowDesktopStrip act per monitor (T75c/T76d); taskbar restacking stays below fullscreen/scratchpad layers (T78b); OSD brightness sysfs writes need `video` group/udev or `brightnessctl`.

## 3. Acceptance checklist (map to requirements)

Run in the real Qtile session after fresh login. Record pass/fail + evidence; **verify** marks runtime-only checks.

**Session / cleanliness**
- [ ] LightDM session is Qtile (`~/.dmrc` `Session=qtile`); `xprop -root _NET_SUPPORTING_WM_CHECK` present; `qtile cmd-obj -o root -f status` returns OK.
- [ ] `pacman -Qs xfce` shows no removed XFCE packages; `pgrep -a` shows no `xfwm4/xfdesktop/xfce4-panel/xfce4-session/xfsettingsd/xfce4-notifyd/xfce4-power-manager/xfce4-screensaver`; only one `qtile`, one `picom`, one `pcmanfm-qt`, one `xsettingsd`, one notification owner; no locker by default (optional `lxqt-powermanagement` only if that path is chosen and verified).
- [ ] Logs clean: `tail -n 80 ~/.local/share/qtile/qtile.log`, `~/.cache/picom.log`, `journalctl --user -b` — no repeated errors; `qtile check` passes.

**Keymap/behavior** (check `qtile cmd-obj -o root -f display_kb` matches [OPERATIONS.md](OPERATIONS.md); **verify** live)
- [ ] `Alt+hjkl` focus (also `a/d/w/s` + arrows); `Alt+Shift+a/d/w/s` + arrows move (GlazeWM parity; optional `Alt+Shift+hjkl` extension is not bound by default); `Alt+u/p/o/i` resize width/height; `Alt+r` resize mode (exit works); `Alt+t` float/tile; `Alt+f` fullscreen; `Alt+m` minimize/restore; `Alt+q` close.
- [ ] `Alt+1..9` switch workspace pairs (`1/1b`…`9/9b`); `Alt+0` switches `parsec/parsecb`; `Alt+Shift+1..9` move the focused window into the current screen's pair member then switch both monitors; `Alt+Shift+0` for `parsec/parsecb`; `Win+Shift+Left/Right` moves the focused window to the spatial neighbor monitor's current group and focuses that screen without warping the pointer (T80).
- [ ] `Alt+Space` or `Win+R` opens `rofi -show combi` (unified `powertoys-run,drun,window,files` + quick-actions, T74); `Ctrl+Tab` cycles all modes; `=`/unit/`time`/`date`/`? test`/URL rows work via `quick-actions.sh` (`python3`/`xdg-open`; e.g. `= 1+2` shows `= 3`, `10 km to miles` converts, `time`/`date` rows, text filters files), and `files` mode opens a selection; `Alt+Tab` opens the `switcher.py` thumbnail grid filtered to the current group of the monitor under the pointer (4×3, cached last-good thumbnails), cycles/activates including minimized restore; `Win+Alt+Tab` cycles the union of every monitor's current group; `Win+D` hides/restores windows independently per cursor monitor without losing them or hiding desktop permanently; the right-end 12 px `ShowDesktopStrip` toggles show desktop for its bar's screen (T76d). (`Win+Tab` opens the `switcher.py` task view capped at 12, all-window, with cached thumbnails/icon fallback.)
- [ ] Gaps 12 px inner (6 px outer accepted with `margin=6`; exact 12 px outer needs custom layout/screen padding), no titlebars, tiling/resize behavior; floating desktop does not tile/steal focus.
- [ ] `lxqt-config` launches from launcher; modules open/apply/persist after relogin (appearance/theme/cursor/input/monitor; locale limitation documented; no lxqt-session).

**Desktop/bar/tray**
- [ ] pcmanfm-qt desktop visible on all groups, bottom layer, not covered by tiled windows, clicks don't steal focus; 38 px bottom bar visible on every active output with centered icon-only CompactGroupBox (paired workspace dots, T80) + 56 px icon-only TaskList cluster, right-side DockWidget (hover magnification 1.45×/100 px/200 ms, 2 px accent underline active / 6 px dim running indicator, plain Vol/Mute), two-line Clock, StatusNotifier-or-Systray, custom SysBattery (`BAT n%` + ` CHG`/` AC` from sysfs BAT0), and right-end 12 px ShowDesktopStrip (T76d); taskbar stays above eligible normal/floating/kept-above windows and desktop but below focused fullscreen/scratchpad (T78b); TaskList shows current group, buttons click, minimize/restore works; tray SNI icons appear (qtile-extras `StatusNotifier` + `python-dbus-fast`); fallback `Systray` documented for XEmbed apps.
- [ ] pcmanfm-qt launches files/folders; kitty launches from keybinding/rofi/pcmanfm-qt; file associations via lxqt-config work (**verify**).

**Services**
- [ ] Notifications: `notify-send` shows once; exactly one `org.freedesktop.Notifications` owner; dunst autostarted; Qtile `Notify` off.
- [ ] GTK bridge: `pgrep -a xsettingsd` shows exactly one process (started by startup hook; never `xfsettingsd`); theme/cursor changes apply to Qt and GTK apps and persist after relogin; new GTK 3 apps pick up `~/.config/gtk-3.0/gtk.css` warm widgets and CSD min/max/close layout.
- [ ] Volume: DockWidget plain `Vol`/`Mute` item (wheel ±2%, click mute via `pactl`) or `pactl`/`pavucontrol` works; no extras `PulseVolume` dependency failure. Brightness: `brightnessctl --list`/set works (user in `video` afterwards relogin). OSD: `osd.py` self-test passes; `XF86AudioRaiseVolume`/`LowerVolume` call `show_volume(±5)`, `XF86AudioMute` toggles `pactl`/`wpctl` and refreshes OSD, `XF86MonBrightnessUp`/`Down` call `show_brightness(±5)`; each renders a warm 240×76 popup that closes after ~1.5 s (`verify`).
- [ ] Lock/idle (T14, 2026-12-15): no automatic idle locker or startup entry — `pgrep -a xss-lock` and `pgrep -a slock` are empty, `Super+L` is unbound, power-menu Lock runs `loginctl lock-session` and is inert with no handler (expected), no DPMS/screensaver auto-lock. Optional manual lock only with a verified locker (slock caused the red-screen incident); optional lxqt-powermanagement path only if installed: start `lxqt-powermanagement` + `lxqt-globalkeysd` once, keep `enableIdlenessWatcher=false` until a verified locker is configured, uncomment/set `[Screensaver] lock_command` in `~/.config/lxqt/lxqt.conf` to that verified locker (repo copy leaves it unset/commented; never slock); never multiple lock owners (**verify**).
- [ ] Network (T98): `systemctl is-active systemd-networkd` active, `systemctl is-enabled iwd` disabled, `nmcli`/NetworkManager absent (default), `lxqt-config` shows no network module. NetworkManager opt-in only in a maintenance window after stopping/disabling `systemd-networkd` (conflicts on `en*`); rollback = re-enable/start networkd, disable/stop NetworkManager. No live network changes by default.
- [ ] Polkit agent running; `systemctl suspend`/reboot/poweroff work or auth prompt appears; `qtile cmd-obj -o root -f shutdown` logs out cleanly.
- [ ] Desktop shortcuts (V10): `scripts/desktop-shortcuts.sh --dry-run` lists file-manager/terminal/app-launcher (+ editor if installed); apply creates executable `.desktop` files in the configured desktop dir without elevation (`deploy.sh` runs it after copying). V10 criterion (T79/T70): all 8 shortcuts (4 pcmanfm-qt + 4 helpers) visible on primary/left monitor, 40±4 px, readable labels, none under the bar, one union pcmanfm-qt `DesktopWindow` (3840×1080), no duplicate daemon; right monitor icon-free accepted LIMIT (pcmanfm-qt 2.5.0 X11 primary-only rendering; Windows screenshots/dotfiles primary-only; Wayland fixes not applicable; optional future upstream patch not planned; T48/T70 evidence in VISUAL_PARITY.md).
- [ ] picom: one process; blur visible behind semi-transparent windows; rounded corners on floating/normal; desktop/bar/tooltips/popup exclusions work; no black windows/tearing; log clean. xrender fallback starts with no blur; check `glxinfo -B` renderer (HD 520, not llvmpipe) and responsiveness (**verify**).

**DBus/session**
- [ ] `echo "$DBUS_SESSION_BUS_ADDRESS"` non-empty; `busctl --user list` works in Qtile terminal; `~/.xprofile` exports as specified.

## 4. RAM protocol: 3 fresh logins × 60 s idle (PSS)

Run before switching (XFCE, if still available) **and** after cleanup in Qtile; save each run. Use fresh login/reboot, close apps, wait 60 s. Instruments:
```bash
free -m
ps -eo pid,comm,rss,pmem --sort=-rss | head -20
for p in $(pgrep -f 'qtile|picom|pcmanfm-qt|dunst|polkit-gnome-authentication-agent-1|xsettingsd'); do
  awk '/^Pss:/{s+=$2} END{print s+0}' /proc/$p/smaps_rollup 2>/dev/null
done | awk '{s+=$1} END{print s " kB"}'
```
(Adjust the `pgrep -f` pattern to the final daemon set; record both total and per-process values. For XFCE baseline capture its session daemons instead; a prior busy-session number is not a baseline.)

Thresholds (brief/D4):
- **PASS:** Qtile median PSS ≤ XFCE median PSS **and** `MemAvailable` delta ≥ −50 MB; no leak growth >20 MB/min after idle; no repeated errors.
- **FAIL:** >+100 MB over XFCE median, growth >20 MB/min, or repeated picom/Qtile errors.
- Growth check: measure at 60 s idle and again 60 s later; `(later−first)/minutes` must stay ≤20 MB/min. Error check: `grep -i error ~/.local/share/qtile/qtile.log ~/.cache/picom.log | tail`. Record all 3 runs + median; after XFCE cleanup compare Qtile post-cleanup median against the saved XFCE pre-cleanup baseline (record both).

## 5. Rescue/rollback (TTY needed; no XFCE fallback after cleanup)

**Pre-cleanup drill:** Ctrl+Alt+F2 → login as `h` → `sudo -v` works → `loginctl list-sessions` → Ctrl+Alt+F1 back. Check `command -v startx xinit Xorg` for emergency X.

**Failed Qtile login / black screen / broken config:**
1. Ctrl+Alt+F2, login as `h`.
2. Inspect `journalctl -b -u lightdm`, `~/.local/share/qtile/qtile.log`, `~/.xsession-errors`.
3. Kill hung session if needed: `loginctl terminate-session "$XDG_SESSION_ID"` (verify variable in TTY; use session id from `loginctl list-sessions`; last resort `loginctl terminate-user h`).
4. Fix config: restore last-known-good `~/.config/qtile/config.py` from backup, or move broken file aside for built-in default, or fix syntax/import; validate `python3 -m py_compile` + `qtile check -c ~/.config/qtile/config.py`; retry login.
5. `sudo systemctl restart lightdm` only if the greeter itself is broken (kills X sessions).
6. If packages/removal caused it: restore from backups. Rollback to XFCE (only if reinstalling): `sudo pacman -S --needed $(cat "$BK/xfce-removed-pkgs.txt")`, restore `~/.config/xfce4`, `~/.config/autostart`, `~/.cache/sessions`, `~/.dmrc` (`Session=xfce`), relogin/reboot. If only Qtile config broke, restore last-good Qtile config; do not reinstall XFCE.
7. Keep `$BK` and pacman cache until acceptance passes; rescue relies on TTY/console (kitty may be unavailable if the session cannot start).

Cross-reference: D4 runbook (`t-mxoby8tv-fa89`) and revised addendum; D6 cleanup gate details; `INSTALL.md`/`CLEANUP.md` own package commands. Open verification items: live keymap/window checks and actual PSS medians; V1–V14 measurements are recorded in VISUAL_PARITY §3 (T16/T48/T72; T14 removed automatic xss-lock/slock idle lock; optional manual lock only with verified locker; runtime checks still **verify**).

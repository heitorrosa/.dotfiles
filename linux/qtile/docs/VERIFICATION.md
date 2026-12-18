# Verification — gates, safe tests, acceptance, PSS protocol, rescue

Target: bare Qtile 0.37.1 X11 + qtile-extras 0.37.1 + picom 13 + pcmanfm-qt + kitty + dunst + lxqt-config, LightDM, XFCE removed. Snapshot 2026-12-15; refreshed through T52–T87 (T72/T74/T75c/T76d/T78b/T80/T86/T102). **Nothing below is a measured result**; it is the runbook to execute in a live session. Automated harness: `scripts/verify-config.sh`, `scripts/run-checks.sh [--behavior]`, `scripts/qtile-probe.py`, `scripts/capture.sh`, `scripts/visual-smoke.sh`, `scripts/qtile-acceptance`; V1–V14 measurements are recorded in [VISUAL_PARITY.md](VISUAL_PARITY.md) §3 (T16/T48/T72). Known limitations: no native titlebars; picom blur FPS unmeasured on HD 520; Win+Tab task view and `osd.py` are wired in `config.py` (T30; 12-window cap; OSD brightness needs sysfs/`brightnessctl`). Items marked **verify** cannot be proven offline.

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
python3 -m py_compile ~/.config/qtile/config.py ~/.config/qtile/dock.py ~/.config/qtile/switcher.py ~/.config/qtile/workspaces.py ~/.config/qtile/thumbnails.py ~/.config/qtile/osd.py ~/.config/qtile/mouse_spotlight.py
python3 ~/.config/qtile/osd.py --self-test                 # offline OSD state/render self-test
python3 ~/.config/qtile/mouse_spotlight.py --self-test    # offline spotlight geometry/dismiss/render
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

- **Static gate:** `scripts/verify-config.sh` compiles `config.py`/`dock.py`/`switcher.py`/`osd.py`/`mouse_spotlight.py`/`screen_ruler.py` (temp pycache), `bash -n`-checks nine shell scripts (`visual-smoke.sh`/`desktop-shortcuts.sh`/`deploy.sh`/`deploy-reload.sh`/`verify-config.sh`/`session-xrandr.sh`/`quick-actions.sh`/`files.sh`/`powertoys-run.sh`), runs offline fake-`xrandr` branch tests for `session-xrandr.sh` and checks the guarded `configs/xprofile` hook (T81), checks rofi modes include `quick-actions` and every named combi submode is enabled and `deploy.sh` maps `osd.py`, runs `qtile check` when available, scans `config.py` + `configs/` for forbidden legacy-desktop references, validates kitty/rofi/picom/dunst/gtk `settings.ini`/`gtk.css`/`bookmarks` and `lxqt.conf` (incl. no active `lock_command`), and reports missing companions (exit 0/1).
- **Deploy mapping/safety (T10):** `scripts/deploy.sh` dry-run default; `--apply` backs up overwritten targets under `~/.config/qtile-backups/<timestamp>/`. It maps 47 tracked files: the 8 modules `config.py`, `dock.py`, `switcher.py`, `workspaces.py`, `thumbnails.py`, `osd.py`, `mouse_spotlight.py`, `screen_ruler.py` + the 9-file `ui/` package → `~/.config/qtile/`, `scripts/` → `~/.config/qtile/scripts/`, 16 config files from `configs/{pcmanfm-qt,picom,dunst,kitty,rofi,gtk-3.0,lxqt,fontconfig,xsettingsd}/` → `~/.config/<name>/`, `configs/xprofile` → `~/.xprofile`; `configs/dmrc` is manual. `scripts/deploy-reload.sh --apply` validates, **stops `pcmanfm-qt` before copying** (waiting so its exit save cannot overwrite fresh `settings.conf`), deploys, reloads Qtile over IPC and restarts picom/pcmanfm; `--rollback [BACKUP_DIR] --apply` uses the same stop-before-copy guard.
- **Harness commands:** `scripts/qtile-probe.py` (read-only JSON: screens/RandR, bars with mapped/map_state, groups, windows, battery_widgets, processes); `scripts/run-checks.sh [--behavior]` (checks `syntax`, `ipc`, `processes`, `screens` mapped/map_state per screen, `groups`, `battery` SysBattery/BAT0, `font`, `desktop` union geometry; opt-in `behavior.*`; `--self-test` offline checks; reports under `--out-dir` or `$XDG_STATE_HOME/qtile-checks/<timestamp>`); `scripts/capture.sh OUTDIR [--window]` (screenshot via a legacy helper + probe + ps + xprop); `scripts/visual-smoke.sh OUTDIR [--dry-run]` (targeted V5/V7/V9/V12 evidence + `manifest.txt`, missing tools/states `SKIP`/`FAIL`, cleanup on exit); `scripts/desktop-shortcuts.sh [--dry-run|--force]` (standard desktop shortcuts, no elevation); `scripts/qtile-acceptance` (default no-arg summary unchanged; `--self-test` offline fixture checks; `pss-run` 3×60s fresh-login PSS/CPU/wakeup/growth capture; `pss-report` median report + frozen baseline compare/freeze; `bench` launch/Alt+Tab/dock-hover p95 latency; `baseline` prints the frozen TSV; writes only under `--state-dir`, default `$XDG_STATE_HOME/qtile-acceptance`).
- **Benchmark harness details (T102):** `pss-run` long-polls 60s settle then snapshots `/proc` (PSS from `smaps_rollup` with `ps` RSS fallback, per-process + total, CPU ticks from `/proc/<pid>/stat`, context switches from `status`), waits 60s growth, and stores `runs/run-<utc>.json`; it rejects a second run from the same `boot_id:XDG_SESSION_ID` so the three runs must be three fresh logins. `pss-report` validates the latest three runs (>=60s settle/growth, distinct sessions), reports medians of total/per-process PSS, CPU %, wakeups/s, growth kB/min, and optional `bench.json` p95 values. Frozen baseline TSV columns are `metric<TAB>unit<TAB>frozen<TAB>warn_above<TAB>fail_above` with `#` metadata (`frozen_at`, `runs`, `settle_s`, `growth_s`, optional `xfce_median_pss_kb`); `--freeze-baseline` writes once (`--force` overwrites) and refuses when growth exceeds 20 MB/min. Compare statuses: PSS frozen +20 MB warn / +100 MB fail, growth fail at 20480 kB/min, CPU/wakeups relative warn/fail, latency ms warn at +max(2,25%) and fail at +max(5,50%); `--xfce-pss-kb` checks Qtile median vs saved XFCE median. `bench --samples 20` measures launch (Popen→new mapped X11 window), Alt+Tab (XTEST keypress→new Qtile internal popup id, Esc cancel while Alt held), and dock hover preview (XTEST pointer→new internal popup id) with nearest-rank p95, p50/max and failure counts; missing X11/Xtst/Qtile IPC reports `SKIP`, never restarts or deploys anything.
- **Known limitations:** no native titlebars/buttons (borderless; CSD only); picom blur FPS/tearing unmeasured on Intel HD 520; V1–V14 measurements recorded in VISUAL_PARITY §3 (T16/T48/T72; V5 PASS T72, V8 PASS T48/T72, V10 accepted LIMIT T79/T70) — runtime checks here remain **verify**; no automatic idle lock/locker (T14); `Win+Tab` task view (`switcher.py`, 12-window cap, all-window) and `osd.py` are wired in `config.py` (T30); `Alt+Tab` is cursor-monitor filtered, `Win+Alt+Tab` unions every monitor, and `Win+D`/12 px ShowDesktopStrip act per monitor (T75c/T76d); taskbar restacking stays below fullscreen/scratchpad layers (T78b); OSD brightness sysfs writes need `video` group/udev or `brightnessctl`.

## 3. Acceptance checklist (map to requirements)

Run in the real Qtile session after fresh login. Record pass/fail + evidence; **verify** marks runtime-only checks.

**Session / cleanliness**
- [ ] LightDM session is Qtile (`~/.dmrc` `Session=qtile`); `xprop -root _NET_SUPPORTING_WM_CHECK` present; `qtile cmd-obj -o root -f status` returns OK.
- [ ] `pacman -Qs xfce` shows no removed XFCE packages; `pgrep -a` shows no `xfwm4/xfdesktop/xfce4-panel/xfce4-session/xfsettingsd/xfce4-notifyd/xfce4-power-manager/xfce4-screensaver`; only one `qtile`, one `picom`, one `pcmanfm-qt`, one `xsettingsd`, one notification owner; no locker by default (optional `lxqt-powermanagement` only if that path is chosen and verified).
- [ ] Logs clean: `tail -n 80 ~/.local/share/qtile/qtile.log`, `~/.cache/picom.log`, `journalctl --user -b` — no repeated errors; `qtile check` passes.

**Keymap/behavior** (check `qtile cmd-obj -o root -f display_kb` matches [OPERATIONS.md](OPERATIONS.md); **verify** live)
- [ ] `Alt+hjkl`/arrows focus (the old `a/d/w/s` aliases are gone); `Alt+Shift+arrows` move the window (no hjkl move binding); `Alt+u/p/o/i` resize width/height; `Alt+r` resize mode (exit works); `Alt+v` split toggle; `Alt+t` float/tile; `Alt+f` fullscreen; `Alt+m` minimize/restore; `Super+w` close (the old `Alt+q`/`Alt+Shift+q` close bindings are gone).
- [ ] `Alt+1..9` switch workspace pairs (`1/1b`…`9/9b`) on the focused screen only (the other monitor keeps its workspace); `Alt+0` switches `parsec/parsecb`; `Alt+Shift+1..9` move the focused window into the focused screen's pair member then switch that screen; `Alt+Shift+0` for `parsec/parsecb`; `Win+Shift+Left/Right` moves the focused window to the spatial neighbor monitor's current group and warps the pointer to the moved window (T80, T113, T124).
- [ ] `Win+R` opens `rofi -show combi` (unified `powertoys-run,drun,window,files` + quick-actions, T74); `Ctrl+Tab` cycles all modes; `=` arithmetic, `? test`/URL rows, `> cmd` (confirm row), uuid/hash rows and file search work via `quick-actions.sh`/`powertoys-run.sh` (`python3`/`xdg-open`; e.g. `= 1+2` shows `= 3`, text searches files with fd/plocate), and `files` mode opens a selection; `Alt+Tab` opens the `switcher.py` thumbnail grid filtered to the current group of the monitor under the pointer (4×3, cached last-good thumbnails), cycles/activates including minimized restore; `Win+Alt+Tab` cycles the union of every monitor's current group; `Win+D` hides/restores windows independently per cursor monitor without losing them or hiding desktop permanently; the right-end 12 px `ShowDesktopStrip` toggles show desktop for its bar's screen (T76d). (`Win+Tab` opens the `switcher.py` task view capped at 12, all-window, with cached thumbnails/icon fallback.)
- [ ] Gaps 12 px inner (6 px outer accepted with `margin=6`; exact 12 px outer needs custom layout/screen padding), no titlebars, tiling/resize behavior; floating desktop does not tile/steal focus.
- [ ] `lxqt-config` launches from launcher; modules open/apply/persist after relogin (appearance/theme/cursor/input/monitor; locale limitation documented; no lxqt-session).

**Desktop/bar/tray**
- [ ] pcmanfm-qt desktop visible on all groups without a wallpaper blink on group switches (desktop window pinned on its group; T124), bottom layer, not covered by tiled windows, clicks don't steal focus; 38 px bottom bar visible on every active output with centered icon-only CompactGroupBox (paired workspace dots, T80) + 56 px icon-only TaskList cluster, right-side DockWidget (hover magnification 1.45×/100 px/200 ms, 2 px accent underline active / 6 px dim running indicator, plain Vol/Mute), two-line Clock, StatusNotifier-or-Systray, custom SysBattery (`BAT n%` + ` CHG`/` AC` from sysfs BAT0), and right-end 12 px ShowDesktopStrip (T76d); taskbar stays above eligible normal/floating/kept-above windows and desktop but below focused fullscreen/scratchpad (T78b); TaskList shows current group, buttons click, minimize/restore works; tray SNI icons appear (qtile-extras `StatusNotifier` + `python-dbus-fast`); fallback `Systray` documented for XEmbed apps.
- [ ] pcmanfm-qt launches files/folders; kitty launches from keybinding/rofi/pcmanfm-qt; file associations via lxqt-config work (**verify**).

**Services**
- [ ] Notifications: `notify-send` shows once; exactly one `org.freedesktop.Notifications` owner; dunst autostarted; Qtile `Notify` off.
- [ ] GTK bridge: `pgrep -a xsettingsd` shows exactly one process (started by startup hook; never `xfsettingsd`); theme/cursor changes apply to Qt and GTK apps and persist after relogin; new GTK 3 apps pick up `~/.config/gtk-3.0/gtk.css` warm widgets and CSD min/max/close layout.
- [ ] Volume: DockWidget plain `Vol`/`Mute` item (wheel ±2%, click mute via `pactl`) or `pactl`/`pavucontrol` works; no extras `PulseVolume` dependency failure. Brightness: `brightnessctl --list`/set works (user in `video` afterwards relogin). OSD: `osd.py` self-test passes; `XF86AudioRaiseVolume`/`LowerVolume` call `show_volume(±5)`, `XF86AudioMute` toggles `pactl`/`wpctl` and refreshes OSD, `XF86MonBrightnessUp`/`Down` call `show_brightness(±5)`; each renders a warm 240×76 popup that closes after ~1.5 s (`verify`). Flyouts (T159): `python3 linux/qtile/config.py` self-tests the shared `Flyout` lifecycle (single poll timer, poll only while open, drag guard, mute memory) and `scripts/checks.py --self-test` asserts one `_active_flyout` registry, named rows and the palette/row-height tokens.
- [ ] Lock/idle (T14, 2026-12-15): no automatic idle locker or startup entry — `pgrep -a xss-lock` and `pgrep -a slock` are empty, `Super+L` spawns `light-locker-command -l` (`config.py:3537`) but no locker runs so it is inert, power-menu Lock runs `loginctl lock-session` and is inert with no handler (expected), no DPMS/screensaver auto-lock. Optional manual lock only with a verified locker (slock caused the red-screen incident); optional lxqt-powermanagement path only if installed: start `lxqt-powermanagement` + `lxqt-globalkeysd` once, keep `enableIdlenessWatcher=false` until a verified locker is configured, uncomment/set `[Screensaver] lock_command` in `~/.config/lxqt/lxqt.conf` to that verified locker (repo copy leaves it unset/commented; never slock); never multiple lock owners (**verify**).
- [ ] Network (T98/T145b): `systemctl is-active NetworkManager` active and `nmcli device status` shows `enp0s31f6` connected and `wlan0` managed (systemd-networkd no longer manages them; iwd is still installed/running and must not be removed yet); clicking the bar network icon opens the nmcli flyout with device rows, IPv4/IPv6, the Wi-Fi line and action rows; `nmcli radio wifi off/on` and wired connect/disconnect work from the flyout; `nm-connection-editor` opens when installed; no `sudo` from the widget; `lxqt-config` shows no network module. Rollback = re-enable/start `systemd-networkd`, disable/stop NetworkManager; never both on one interface. The shared `Flyout` registry keeps one flyout open and polls only while open (T159; network 2 s, volume 1 s, battery event-driven).
- [ ] Polkit agent running; `systemctl suspend`/reboot/poweroff work or auth prompt appears; `qtile cmd-obj -o root -f shutdown` logs out cleanly.
- [ ] Desktop shortcuts (V10): `scripts/desktop-shortcuts.sh --dry-run` lists file-manager/terminal/app-launcher (+ editor if installed); apply creates executable `.desktop` files in the configured desktop dir without elevation (`deploy.sh` runs it after copying). V10 criterion (T79/T70): all 8 shortcuts (4 pcmanfm-qt + 4 helpers) visible on primary/left monitor, 40±4 px, readable labels, none under the bar, one union pcmanfm-qt `DesktopWindow` (3840×1080), no duplicate daemon; right monitor icon-free accepted LIMIT (pcmanfm-qt 2.5.0 X11 primary-only rendering; Windows screenshots/dotfiles primary-only; Wayland fixes not applicable; optional future upstream patch not planned; T48/T70 evidence in VISUAL_PARITY.md).
- [ ] picom: one process; blur visible behind semi-transparent windows; rounded corners on floating/normal; desktop/bar/tooltips/popup exclusions work; no black windows/tearing; log clean. xrender fallback starts with no blur; check `glxinfo -B` renderer (HD 520, not llvmpipe) and responsiveness (**verify**).

**DBus/session**
- [ ] `echo "$DBUS_SESSION_BUS_ADDRESS"` non-empty; `busctl --user list` works in Qtile terminal; `~/.xprofile` exports as specified.

## 4. RAM protocol: 3 fresh logins × 60 s idle (PSS)

Run before switching (XFCE, if still available) **and** after cleanup in Qtile; save each run. Use fresh login/reboot, close apps, wait 60 s. Automated protocol (T102):
```bash
scripts/qtile-acceptance pss-run                 # fresh login #1: waits 60s settle, measures, waits 60s growth, stores run JSON
# log out/in (new session id), close apps, repeat pss-run twice more (#2, #3)
scripts/qtile-acceptance pss-report              # medians of latest 3 runs: PSS/process, CPU %, wakeups/s, growth, MemAvailable
scripts/qtile-acceptance bench --samples 20      # optional p95: launch / Alt+Tab popup / dock hover preview
scripts/qtile-acceptance pss-report --freeze-baseline --xfce-pss-kb <XFCE_median_kB>
scripts/qtile-acceptance baseline                # print frozen baseline table
scripts/qtile-acceptance --self-test             # offline fixture checks, no X needed
```
`pss-run` waits 60 s before the first sample and 60 s before the second, reports total/per-process PSS (with RSS fallback), CPU seconds/percent, context-switch wakeups/s, MemAvailable, and growth kB/min; it refuses a repeat in the same boot+session id (`--allow-same-session` is non-protocol only). `pss-report` refuses fewer than 3 runs, short runs, or duplicate sessions. `--freeze-baseline` writes the frozen TSV once (refuses existing without `--force`, refuses growth >20 MB/min); `bench` writes `bench.json` with `SKIP` for unavailable X11/Xtst/Qtile IPC or tools. Manual spot-check instruments (optional; record both total and per-process values):
```bash
free -m
ps -eo pid,comm,rss,pmem --sort=-rss | head -20
for p in $(pgrep -f 'qtile|picom|pcmanfm-qt|dunst|polkit-gnome-authentication-agent-1|xsettingsd'); do
  awk '/^Pss:/{s+=$2} END{print s+0}' /proc/$p/smaps_rollup 2>/dev/null
done | awk '{s+=$1} END{print s " kB"}'
```
(Adjust the `pgrep -f` pattern to the final daemon set; for XFCE baseline capture its session daemons instead; a prior busy-session number is not a baseline. Do not treat fixture/self-test numbers as live measurements.)

Results placeholders (fill after live runs; **no measured baseline yet**):
| run | boot:session | settle/growth | total PSS kB | qtile kB | picom kB | CPU % total | wakeups/s total | growth kB/min | MemAvailable kB |
|-----|--------------|---------------|--------------|----------|----------|-------------|-----------------|---------------|-----------------|
| 1 | TODO | 60s/60s | TODO | TODO | TODO | TODO | TODO | TODO | TODO |
| 2 | TODO | 60s/60s | TODO | TODO | TODO | TODO | TODO | TODO | TODO |
| 3 | TODO | 60s/60s | TODO | TODO | TODO | TODO | TODO | TODO | TODO |
| median | — | — | TODO | TODO | TODO | TODO | TODO | TODO | — |
| XFCE median (pre-cleanup) | TODO | — | TODO | — | — | — | — | — | — |

Latency placeholders from `$XDG_STATE_HOME/qtile-acceptance/bench.json`:
| metric | samples | p50 ms | p95 ms | max ms | failures |
|--------|---------|--------|--------|--------|----------|
| launch | TODO | TODO | TODO | TODO | TODO |
| alt_tab | TODO | TODO | TODO | TODO | TODO |
| dock_hover | TODO | TODO | TODO | TODO | TODO |

Frozen baseline table placeholder: `frozen-baseline.tsv` is **not committed/frozen yet**; generate it only from live 3×60s runs via `pss-report --freeze-baseline --xfce-pss-kb <XFCE_median_kB>` (TSV header `metric unit frozen warn_above fail_above`, metadata time/runs/settle/growth/XFCE). Keep fixture/self-test values out of the live table.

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

## 6. T112 integrated deploy + live verification record (2026-12-16)

This records the live deploy/reload and verification executed on 2026-12-16 from `/home/h/.dotfiles` main HEAD `b5abaed` (ahead 90; all accepted T86/T89/T91/T92/T94/T96/T99/T103/T104/T107/T108/T110/T111 commits are ancestors). Untracked `linux/qtile/__pycache__/`, `linux/qtile/scripts/__pycache__/`, and `linux/qtile/scripts/setup-qtile-extras.sh` were preserved and not committed. **Historical record:** the counts below reflect that snapshot; the current tree maps 47 deploy files, `scripts/visual-smoke.sh` plans 6 captures (no OSD stages), and `python3 scripts/checks.py --self-test` reports 161/161.

Prechecks (all rc=0):
```bash
python3 config.py                              # rc=0
python3 scripts/checks.py --self-test          # self-test: 146/146 passed
python3 dock.py                                # dock self-test: OK
python3 switcher.py                            # switcher self-test: ok
bash scripts/verify-config.sh                  # RESULT: PASS (0 missing companion warning(s))
bash scripts/deploy-reload.sh --apply          # rc=0
```
Deploy output (T112 record; the current tree maps 47 files — `bash scripts/deploy.sh` dry-run): stopped pcmanfm-qt pid 183206 before copy; backup root `/home/h/.config/qtile-backups/20261216-010411`; `Applied: 34 file(s) copied, 0 missing source path(s)`; `reloaded: Qtile config via IPC`; restarted picom old pid 194362 -> new pid 209905; started pcmanfm-qt pid 209916; Qtile session survived (qtile pid 770 unchanged).

Final live processes (`bash scripts/qtile-acceptance summary`, 2026-12-16T01:18:25Z; `XDG_SESSION_DESKTOP=qtile`, `Type=x11`, `Name=h`): qtile 1 pid 770 (93015 kB PSS); picom 1 pid 209905 (43191 kB); dunst 1 pid 904 (3283 kB); xsettingsd 1 pid 906 (4 kB); pcmanfm-qt 1 pid 209916 (60345 kB); polkit-gnome 1 pid 905 (1386 kB); xss-lock 0; total 201224 kB PSS. Picom cmdline `picom --config /home/h/.config/picom/picom.conf`; live picom config matches `linux/qtile/configs/picom/picom.conf` (`cmp` match; backend=glx, vsync=true, dual_kawase size=4/strength=4). Live `config.py` matches repo (`cmp` match). Qtile log error count 97 historical, last entries 22:07–23:24, no T112 entries; `~/.cache/picom.log` absent (picom cmdline has no `--log-file`).

Visual smoke (`scripts/visual-smoke.sh /tmp/opencode/t112-visual-smoke`): manifest 7 OK / 1 SKIP — v7-rofi OK, v12-dunst OK, v5-dock-hover OK, hover-preview OK, v9-alt-tab OK, osd-volume OK, osd-brightness OK; task-view SKIP (Win+Tab/Super+Tab binding not found in keymap). Evidence screenshots in `/tmp/opencode/t112-visual-smoke/`.

Live interaction results:
| Check | Result | Measured live evidence |
|---|---|---|
| T86 Alt+Shift+a/d cross-monitor move | PASS | temp wid 29360128: screen 0/group 1 -> Alt+Shift+a -> screen 1/group 1b -> Alt+Shift+d -> screen 0/group 1; focus kept, pointer `[2235,553]` unchanged; cleanup restored OC wid 18874382 focus (`/tmp/opencode/t112_t86_retest.py`) |
| T91 tray/overflow | PASS | fake SNI two items: tray items=2 avail=1 hidden=1 width=40 off=1431; overflow popup 240x22 x=3262 y=1014 bottom 1036 above bar; Escape closed; after stop items=0 width=0 off=1471 both screens (`/tmp/opencode/t112_t91_fake_sni.py`, `t112_live_ui.out`) |
| T92 dock preview strip/reorder | PASS single-window / LIMIT multi | preview 200x120 x=2780 y=916 bottom 1036 at 0.725 s, closes 0.029 s after leave; multi-window reorder not live-triggerable with live `pinned=[]` (covered by dock self-test only) (`/tmp/opencode/t112_t92_clean.py`) |
| T94 upward context menu | PASS | menu 236x88 x=2762 y=948 bottom 1036 above bar; Escape closes; no extra windows (`/tmp/opencode/t112_t94_clean.py`) |
| T96 volume/battery popups | PASS | volume 261x112 x=3310 y=924 bottom 1036; battery 228x124 x=3363 y=912 bottom 1036; both close on second click; no residual windows (`/tmp/opencode/t112_live_ui.out`) |
| T99 Clock click gsimplecal fallback | PASS fallback | `command -v gsimplecal` rc=1, pgrep empty; click opened no window/process (`/tmp/opencode/t112_live_ui.out`) |
| T107 idle wakeup/poll | PASS | hidden bars: fast=false poll=0.08 idle=0.25; 3 s idle voluntary ctxt switches delta=50 (16.7/s), nonvol=0; hover: hidden=false fast=true delta=97 (32.3/s), nonvol=1; leave hides both (`/tmp/opencode/t112_t92_t107.py`) |
| T110/T111 no stray XFCE/Thunar | PASS after stop | stray `/usr/bin/Thunar --daemon` pid 203287 existed; `systemctl --user stop thunar.service` -> inactive; no process matching thunar/xfce/xfconf/tumbler; D-Bus only activatable `org.xfce.*` entries (explicit request can reactivate; T111 residual limitation) |
| T124 per-monitor workspaces + wallpaper blink | PASS | live 2-screen (:0): each screen kept its own group while the other switched - `['2','1b']` -> `['2','3b']` -> `['2','2b']` -> `['2','3b']` -> `['1','3b']` (screen 1 alternated 2b/3b with screen 0 staying on 2, then screen 0 moved to 1 with screen 1 staying on 3b); desktop window unmaps/maps on a 1->2->1 switch went 2 Unmap + 2 Map + 4 Configure (2 black frames of 75, wallpaper blink) before, to 0 Unmap/0 Map and 0 black frames of 72 after (`/tmp/opencode/blackcount.py`, `/tmp/opencode/xprobe.py`); Win+D minimized/restored the cursor-screen window, Win+Shift+Right moved the focused window to the neighbor monitor's group with focus follow, Win+Tab and Win+Alt+Tab popups opened and reset cleanly |

No other code or untracked files were changed by T112; only docs/VISUAL_PARITY.md and docs/VERIFICATION.md are appended and committed on dotfiles main.

## 7. T127 bar-FAILs triage + stale-snapshot rule (2026-12-16)

The two long-standing live FAILs in the screens check are stale assertions against an old config snapshot, not bar bugs: `screen 1 bottom bar unmapped with FloatingPillBar auto_hide=False != True` and `_reveal_bar lacking window.unhide()`. `scripts/checks.py` quotes the checked config source text, not live bar state, so a worktree config predating the floating pill bar fails these checks even while the live bars are healthy. T127 triaged this read-only; T127b (commit `78161d5`, 2026-12-16T11:56:59Z) made the stale case distinct.

| Item | Record |
|---|---|
| Date | 2026-12-16 (T127 triage, T127b fix, T127c record) |
| Symptom | screens FAIL: `FloatingPillBar auto_hide=False != True`; `_reveal_bar does not call window.unhide()` |
| Root cause | stale config snapshot in the checked tree; the assertions read config source, not the live bars |
| Source now | `("auto_hide", True, …)` config.py:2049; `_reveal_bar` config.py:2278-2292 restores via `_place_window(hidden=False)` + `set_layer` (the `window.unhide()` call this record tracked is gone from `FloatingPillBar`); `stale_config_problem()` checks.py:731-760, strict `auto_hide` assertion checks.py:776, stale call checks.py:780 |
| History | `13c2b74` (2026-12-15T19:28Z) added the floating pill bar and `window.unhide()`; `8ad9db1` (2026-12-15T19:53Z) added the T15 auto-hide check coverage |
| Live evidence | `run-checks.sh` reports `20261216-112131` (2026-12-16T11:21:37Z) and `20261216-113600` (11:36:05Z): screens PASS, 2 screens match 2 RandR monitors, both bottom bars 1920x38 with `mapped=false`/Unmapped accepted as auto-hidden, `hover_reveal_problems=[]` |

Stale-snapshot rule (T127b, `scripts/checks.py`):
- screens evidence (`screens.json` → `bar_auto_hide.config_snapshot`) records the checked and deployed config path, mtime and sha256.
- `stale_config_problem()` (checks.py:731-760) emits a distinct `stale config snapshot: …` problem when the checked config differs from the deployed one and is older (or its mtime is unknown), or predates the `auto_hide`/reveal markers; a snapshot provably newer than the deployed one is never called stale.
- `auto_hide=False` is a real failure only when the checked config is fresh: the strict assertion stays at checks.py:776; a stale snapshot is reported as its own problem instead.
- Offline coverage: `python3 scripts/checks.py --self-test` → `self-test: 161/161 passed` (fresh vs stale classification included; the bar hide/reveal path is now exercised behaviorally instead of regex-pinned).

Remaining risk:
- A genuine no-reveal bug must still fail strictly; the stale classification must never silence a fresh-config failure.
- Lane worktrees based before `13c2b74` keep reporting stale until refreshed to the current config.
- Docs-only change: `docs/VERIFICATION.md` is not in `scripts/deploy.sh`'s mapped set, so nothing is deployed.

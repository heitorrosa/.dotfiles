# XFCE Cleanup Runbook — Full Removal After Qtile Is Proven

2026-12-15 decision: remove XFCE completely (no XFCE fallback session, no XFCE daemons). Keep LightDM + `lightdm-gtk-greeter`, polkit/dbus/portals, Xorg/mesa/input, audio, network, fonts, `qtile`, `qtile-extras`, `kitty`, `picom`, `thunar`, `lxqt-config` and the lean replacements verified in [INSTALL.md](./INSTALL.md).

**Do not start this runbook until** all of INSTALL.md Phase C actions pass in a real Qtile login and `/usr/share/xsessions/qtile.desktop` is present. Once `xfce4-session`/`xfwm4`/`xfdesktop` are removed, LightDM has no XFCE fallback; recovery is a TTY, the saved package/config backups, and a live USB. Keep a live Arch USB and working TTY access throughout. Host package state was not inspectable from the drafting sandbox; every command is verify-on-host.

- **Phase D — cleanup dry run:** §§1–2 (preconditions, backups, audit, removal list review, `pacman -Rns --print`).
- **Phase E — remove XFCE and re-verify:** §§3–4 (execute removal, review `pacman -Qdtq` orphans, verify `pacman -Qs xfce` empty, LightDM active, replacements launch, re-measure PSS).

## 1. Preconditions and safety gates (Phase D)

Run as `h` in the working Qtile session (or from a TTY if necessary):

```bash
# Session must be Qtile, LightDM active, session file present
echo "$XDG_SESSION_DESKTOP ${XDG_CURRENT_DESKTOP:-}"; pgrep -a qtile
systemctl is-active lightdm
test -f /usr/share/xsessions/qtile.desktop && grep -E '^(Exec|Name)=' /usr/share/xsessions/qtile.desktop
cat ~/.dmrc

# Critical packages and their reverse dependencies — must not be removed
pacman -Q lightdm lightdm-gtk-greeter polkit polkit-gnome dbus \
  xdg-desktop-portal-gtk qtile qtile-extras kitty picom thunar lxqt-config
pacman -Qi lightdm lightdm-gtk-greeter polkit polkit-gnome dbus \
  xdg-desktop-portal-gtk | grep -E '^(Name|Version|Depends On|Required By)'
```

Pass conditions:
- Qtile is the current session (`.dmrc` has `Session=qtile`; LightDM greeter shows Qtile). If `.dmrc` was rewritten by the greeter, fix it and re-login before cleanup.
- `lightdm` and `lightdm-gtk-greeter` are installed and no installed XFCE package is required by either (the 2026-12-15 check found greeter depends on gtk3 + lightdm only; recheck with `pacman -Qi` and `pactree -r <pkg>` on the host).
- `qtile`, `qtile-extras`, `kitty`, `picom`, `thunar`, `lxqt-config` all answer with installed versions.
- User `h` is in `video` if brightnessctl is used; all replacement apps from INSTALL.md §5 are installed and working.

### Backup and TTY rescue drill

Backup first; these files are the rollback. Do not store them inside `~/.config/xfce4`:

```bash
BK="$HOME/backup/pre-xfce-cleanup-$(date +%F)"
mkdir -p "$BK"
pacman -Qqe > "$BK/pkgs-explicit.txt"
pacman -Qq  > "$BK/pkgs-all.txt"
pacman -Qs xfce > "$BK/qs-xfce.txt" || true
pacman -Qg xfce4 > "$BK/group-xfce4.txt" 2>/dev/null || true
pacman -Qi lightdm lightdm-gtk-greeter polkit polkit-gnome dbus \
  xdg-desktop-portal-gtk qtile qtile-extras > "$BK/core-qi.txt"
cp -a ~/.config/xfce4 ~/.config/autostart ~/.cache/sessions "$BK"/ 2>/dev/null || true
cp -a ~/.dmrc "$BK"/ 2>/dev/null || true
```

Before removing anything, prove the console rescue path (there is no XFCE fallback once cleanup runs):
- Press `Ctrl+Alt+F2`; the text console must accept login as `h` with the normal password.
- Run `sudo -v`, `loginctl list-sessions`, `journalctl -b -u lightdm --no-pager | tail -30`, then `Ctrl+Alt+F1` back to the GUI.
- Record an emergency command (from TTY): `loginctl terminate-session "$XDG_SESSION_ID"` (or `loginctl terminate-user h` as a last resort). If Xorg/startx is available, note it, but do not rely on a GUI terminal or xfce4-terminal after removal. Record a plan to reinstall packages from `$BK/pkgs-all.txt` or the saved removal list.
- Keep a live USB handy; if LightDM/Xorg cannot start after cleanup, boot the USB or stay in TTY, mount/repair as needed, and restore packages/configs from `$BK`.

## 2. Build and review the exact removal list (Phase D)

Build candidates from a fresh audit, not from an old list in docs:

```bash
pacman -Qq | grep -E '^(xfce4-|exo$|garcon$|thunar($|-)|tumbler$|xfconf$|xfwm4$|xfdesktop$|libxfce4|libwnck3$|mousepad$|parole$|ristretto$|xfburn$|gtksourceview4$)' \
  | tee "$BK/xfce-remove-candidates.txt"
```

The 2026-12-15 expected set (research snapshot, confirm on host) includes XFCE session/wm/desktop/panel/settings/notifyd/power-manager/screensaver, `xfce4-terminal`, `thunar`, `tumbler`, `exo`, `garcon`, `xfconf`, `libxfce4*`, `mousepad`, `parole`, `ristretto`, `xfburn`, plus leaf helpers (e.g. `xfce4-screenshooter`, `xfce4-clipman`, `thunar-volman`, `xfce4-taskmanager` if present). Deferred apps (screenshot/image viewer) are not replaced here and their XFCE packages should be removed as well.

For every candidate, check reverse dependencies before keeping it in the list:

```bash
while read -r p; do
  echo "=== $p ==="
  pactree -r "$p" 2>/dev/null || pacman -Qi "$p" | grep -E '^(Name|Required By)'
done < "$BK/xfce-remove-candidates.txt"
```

- If any **retained** package requires a candidate (especially `lightdm-gtk-greeter`, `qtile`, `picom`, `thunar`, `lxqt-config`, `polkit*`, `dbus`, portals, Xorg/mesa, fonts, network, audio, Qt6/libfm-qt/breeze), do **not** remove that candidate; drop it from the list and record why.
- Keep mandatory packages out of the removal list explicitly: `lightdm`, `lightdm-gtk-greeter`, `polkit`, `polkit-gnome`, `dbus`, `xdg-desktop-portal-gtk`, Xorg/mesa/input, pipewire/pulseaudio, network, fonts, `qtile`, `qtile-extras`, `kitty`, `picom`, `thunar`, `lxqt-config`, and shared runtime deps.
- Trim the candidate file to the reviewed final set and save both:

```bash
# after review/editing of $BK/xfce-remove-candidates.txt:
cp "$BK/xfce-remove-candidates.txt" "$BK/xfce-removed-pkgs.txt"
wc -l "$BK/xfce-removed-pkgs.txt"; cat "$BK/xfce-removed-pkgs.txt"
```

### Dry run

```bash
mapfile -t REMOVE < "$BK/xfce-removed-pkgs.txt"
printf '%s\n' "${REMOVE[@]}"
pacman -Rns --print "${REMOVE[@]}"     # verify on host: confirm --print is supported for -R; do not use --noconfirm
```

Read the entire target list and abort if any protected package, LightDM/greeter, polkit/dbus/portals, Xorg/mesa, fonts, network, audio, Qtile/kitty/picom/thunar/lxqt-config, or required shared Qt6/breeze/libfm-qt package appears. Never use `-Rsc`, `-Rdd`, `--noconfirm`, or an unreviewed cascade removal. If `--print` is unavailable on the host's pacman, do not run removal blind: review `pacman -Qi` reverse deps for every target and list them with `pacman -Rns --print` equivalent manually; stop if unsure.

## 3. Execute the cleanup (Phase E)

Only run after the dry-run target list is reviewed:

```bash
mapfile -t REMOVE < "$BK/xfce-removed-pkgs.txt"
sudo pacman -Rns "${REMOVE[@]}"
```

Do not pass `--noconfirm`; read the transaction summary and abort if unexpected packages are removed. After removal, check orphans:

```bash
pacman -Qdtq | tee "$BK/orphans-after-xfce.txt" || true
```

Review each orphan (`pacman -Qi <pkg>`); remove only orphans that are clearly XFCE-only and not needed by retained apps:

```bash
# after review:
mapfile -t ORPH < "$BK/orphans-after-xfce.txt"
[ "${#ORPH[@]}" -gt 0 ] && sudo pacman -Rns "${ORPH[@]}"
```

Do **not** blindly `pacman -Rns $(pacman -Qdtq)`: shared or optional runtime deps can appear as orphans and may be needed later. If unsure, leave the orphan installed and note it.

### Remove active XFCE config/autostart references

Backups already exist in `$BK`; remove only active references, not the backups:

```bash
# see what references XFCE in retained config locations
grep -rilE 'xfce|xfwm4|xfdesktop|xfsettingsd|xfconf|xfce4-panel|xfce4-session|xfce4-notifyd|xfce4-power-manager|xfce4-screensaver|xfce4-terminal|xfce4-screenshooter|xfce4-clipman|xflock4|tumbler|thunar' \
  ~/.config/qtile ~/.config/autostart ~/.config/lxqt ~/.xprofile 2>/dev/null || true
```

- Move `~/.config/xfce4` aside or remove it after the backup (e.g. `mv ~/.config/xfce4 "$BK/xfce4.active"`); do not delete `$BK/xfce4`.
- Move any XFCE `.desktop` entries from `~/.config/autostart` into `$BK/autostart-removed/`; leave non-XFCE entries (picom/dunst) untouched. Remove any legacy xss-lock/slock autostart entry; no automatic idle locker is started by default.
- Remove/empty `~/.cache/sessions` XFCE session files after the backup; `~/.dmrc` remains `Session=qtile`.
- Edit the repo templates — `config.py`, `dock.py`, `switcher.py`, `workspaces.py`, `thumbnails.py`, `osd.py`, `ui/`, `configs/gtk-3.0/`, `configs/rofi/` (including `scripts/`), `scripts/`, and the other mapped `configs/` — to drop `xfce4-terminal`, xfce4-notifyd/power-manager/screensaver, `xflock4`, `xfconf-query`, `xfsettingsd`, and thunar references. Replace with kitty, dunst, no automatic idle locker (do not add xss-lock/slock to `startup_once`; `Super+L` spawns `light-locker-command -l` but is inert without a locker), lxqt-config, thunar per INSTALL.md; optional lxqt-powermanagement path only with a verified locker and `enableIdlenessWatcher=false` (repo `configs/lxqt/lxqt.conf` leaves `[Screensaver] lock_command` unset). Keep historical cleanup notes in `docs/`, not `configs/`, because `scripts/verify-config.sh` scans `config.py` and the whole `configs/` tree (including `configs/README.md`).
- Deploy from the repo with `scripts/deploy.sh` (dry-run default; plans 92 files: 8 modules + 13 `ui/` files + 30 scripts (13 top-level + 17 check_suite) + 41 `configs/` files (including `xprofile`, 10 application entries and 5 wallust templates), mapping `configs/gtk-3.0/` and `configs/rofi/scripts/` recursively; `configs/dmrc` is manual only) or `scripts/deploy-reload.sh --apply` (runs `verify-config.sh` + `qtile check`, reloads Qtile; `--rollback [BACKUP_DIR] --apply` restores with the same guard). `--apply` backups go to `~/.config/qtile-backups/<timestamp>/`.
- Verify statically with `scripts/verify-config.sh` (compiles `config.py`/`dock.py`/`switcher.py`/`osd.py`/`mouse_spotlight.py`/`screen_ruler.py`, `bash -n` on nine shell scripts, checks rofi quick-actions mode and combi submodes and deploy `osd.py` mapping, validates kitty/rofi/picom/dunst/GTK/LXQt configs, scans for legacy desktop names) and `qtile check -c ~/.config/qtile/config.py`; run live checks with `scripts/run-checks.sh [--behavior]` and targeted capture evidence with `scripts/visual-smoke.sh OUTDIR [--dry-run]` (6 stages + `manifest.txt`).

## 4. Post-cleanup gate — Phase E verification (must pass)

```bash
# XFCE packages/processes must be gone
pacman -Qs xfce || echo 'no xfce packages remain'
ps -u h -o pid,comm,args | grep -E 'xfce|xfwm4|xfdesktop|xfsettingsd|xfconf|tumbler|thunar|xfce4-terminal|xflock4' | grep -v grep || echo 'no xfce processes'

# Lean stack intact and running
pacman -Q qtile qtile-extras kitty picom thunar lxqt-config dunst rofi brightnessctl
systemctl is-active lightdm
test -f /usr/share/xsessions/qtile.desktop
pgrep -a -u h -f 'qtile|picom|dunst|polkit-gnome'
pgrep -a lxqt-session || echo 'no lxqt-session (expected)'

# Repo gates and live checks (run from repo root)
scripts/verify-config.sh
scripts/run-checks.sh [--behavior]
scripts/visual-smoke.sh OUTDIR [--dry-run]
```

Process expectations after cleanup: Qtile (floating auto-hide pill bar), picom, dunst (one), polkit-gnome, xsettingsd (one), plus kitty/thunar/lxqt-config only while open; no xss-lock/slock or other locker by default (optional lxqt-powermanagement + lxqt-globalkeysd only if that path is chosen and its watcher/lock command verified). No XFCE daemon names. Verify replacement behavior with no XFCE daemon running:

| Function | Check |
|---|---|
| Notifications | `notify-send probe "one owner"` appears exactly once; `pgrep -a dunst` = 1; `busctl --user status org.freedesktop.Notifications` or `dbus-send --session --dest=org.freedesktop.DBus --type=method_call --print-reply /org/freedesktop/DBus org.freedesktop.DBus.GetNameOwner string:org.freedesktop.Notifications` shows the dunst owner; no Qtile Notify widget. |
| Theme/cursor | Change theme/cursor in `lxqt-config-appearance`; fresh Qt app and GTK app (thunar) change and persist after Qtile restart/relogin; `pgrep -a xsettingsd` = 1; no xfsettingsd. |
| Power/brightness | `upower -d` shows battery; icon-only `SysBattery` bar glyph reads sysfs BAT0 (poll text `BAT n%` with ` CHG`/` AC`, checked by `scripts/checks.py`) and updates; `brightnessctl --list` works after video-group relogin and `brightnessctl set 10%` then restore; lid/suspend behavior per systemd-logind; no xfce4-power-manager. |
| Lock | No automatic locker/idle lock by default: `pgrep -a xss-lock` and `pgrep -a slock` empty; `startup_once` starts none; `Super+L` is bound to `light-locker-command -l` (`config.py:2641`) but inert without a locker; power-menu Lock calls `loginctl lock-session` and is inert with no handler. Optional manual lock only with a locker verified to unlock on this host (slock caused the red-screen incident). Optional lxqt-powermanagement path: start `lxqt-powermanagement` + `lxqt-globalkeysd` once, keep `enableIdlenessWatcher=false` until verified, set `[Screensaver] lock_command` to a verified locker (repo copy leaves it unset), and keep no xfce4-screensaver/xflock4 references. |
| Settings center | `lxqt-config` opens, each module opens/closes; no lxqt-session. Appearance/theme, file associations, brightness, input, monitor work as tested; locale may require profile edit/relogin. |
| Terminal | kitty launches from keybinding/rofi/thunar and closes cleanly; no xfce4-terminal. |
| File manager/desktop/thumbnails | thunar opens, associations resolve with `xdg-mime query default text/plain image/png application/pdf`, icons render; wallpaper is drawn by `feh` (no desktop icon manager); no tumbler/pcmanfm-qt dependencies. |

`pacman -Qs xfce` must be empty; if anything remains, stop and investigate/remove it (report any package that cannot be removed because a retained package requires it). A residual `xfce` config reference from `grep` must be fixed or explained.

### New resource baseline

Old XFCE busy baseline (~5341 MB) and old XFCE-daemon component list are obsolete. After the clean Qtile session is settled, take 3 fresh-login idle samples at 60 s and record median total PSS/RSS of user processes; fail if growth exceeds +20 MB/min in a 5-minute idle sample or duplicate daemon processes appear. Compare against the saved XFCE baseline only for context, not as an acceptance threshold.

## 5. Rescue / TTY recovery

When Qtile login fails after cleanup (black screen, crash loop, missing binary):

1. `Ctrl+Alt+F2`, log in as `h` on the text console; do not expect any GUI terminal or XFCE fallback.
2. Inspect: `journalctl -b -u lightdm --no-pager | tail -50`, `~/.local/share/qtile/qtile.log`, `~/.xsession-errors`.
3. Kill the hung session: `loginctl list-sessions`; `loginctl terminate-session "$XDG_SESSION_ID"` (or the session ID from the list); `loginctl terminate-user h` only as last resort.
4. Fix config from TTY: restore via `scripts/deploy-reload.sh --rollback [BACKUP_DIR] --apply` (deploy backups are under `~/.config/qtile-backups/<timestamp>/`) or copy a last-good backup to `~/.config/qtile/config.py` (or rename the bad config), run `scripts/verify-config.sh` / `python -m py_compile ...` and `qtile check -c ...`; if `startx`/Xorg is available, test with a minimal X session, otherwise retry LightDM login.
5. `sudo systemctl restart lightdm` only if the greeter itself is broken; it kills all X sessions. If LightDM cannot start, stay in TTY, inspect logs, repair from backups, or reinstall missing packages from `$BK/pkgs-all.txt`.
6. If the problem is only a Qtile config error, do **not** reinstall XFCE; restore Qtile's last-good config instead.

## 6. Rollback

XFCE rollback is reinstall-only (there is no greeter fallback until reinstalled). It requires repo or cache access:

```bash
sudo pacman -S --needed $(cat "$BK/xfce-removed-pkgs.txt")
cp -a "$BK/xfce4" ~/.config/ 2>/dev/null || true
cp -a "$BK/autostart/." ~/.config/autostart/ 2>/dev/null || true
mkdir -p ~/.cache/sessions && cp -a "$BK/sessions/." ~/.cache/sessions/ 2>/dev/null || true
# if rolling back the session choice too, edit ~/.dmrc to [Desktop] Session=xfce
# (the pre-cleanup backup $BK/.dmrc holds Session=qtile, not the old XFCE choice)
```

Then relogin/reboot through LightDM and verify the XFCE session starts. For package set restoration, prefer `$BK/xfce-removed-pkgs.txt`; `$BK/pkgs-all.txt` is the full audit. Keep the backups and pacman cache until the lean stack has run cleanly through at least one update cycle and a relogin. If only the Qtile config broke, rollback scope is the config backup only.

## 7. lxqt-config without lxqt-session — known limits

Verified package facts (Arch `lxqt-config 2.5.1-1`, fetched 2026-12-15): it does not depend on `lxqt-session`, and no lxqt-session process exists under Qtile. Consequences to test and document during cleanup acceptance:

- `lxqt-config-locale` cannot change the running session environment without a session manager; set locale in the shell/session profile and relogin. Locale writes config only; treat the module as config-only, not guaranteed live.
- Monitor layout and touchpad persistence come from Qtile startup hooks (`lxqt-config-monitor -l`, `lxqt-config-input --load-touchpad`), not XDG autostart.
- Appearance writes `~/.config/lxqt/lxqt.conf` and GTK settings; Qt apps need `QT_QPA_PLATFORMTHEME=lxqt` in `~/.xprofile` plus `lxqt-qtplugin`, and GTK needs `xsettingsd`. Verify persistence after relogin; if a module cannot apply without lxqt-session, record the limitation and use the supported config file — do not install lxqt-session or add AUR dependencies.
- `lxqt-config-brightness` relies on backlight permission; user `h` must be in `video` (or use brightnessctl with the same permission path).
- The package file list for 2.5.1-1 contains `lxqt-config`, `-appearance`, `-brightness`, `-file-associations`, `-input`, `-locale`, `-monitor`; do not promise other modules (installing optional `lxqt-powermanagement` adds `lxqt-config-powermanagement` because `lxqt-config` reads `config.menu`; R24).

## 8. Sources and verification limits

Fetched/read 2026-12-15 UTC (read-only; no cleanup commands were executed while drafting):

- Arch package page/file list: `https://archlinux.org/packages/extra/x86_64/lxqt-config/` and `/files/`; search JSON for kept/replacement packages.
- D4 revised runbook addendum (t-mxoby8tv): cleanup safety gates, TTY recovery, replacement tests, lxqt-config verification.
- D6 cleanup report (t-mxochwp3): keep/remove lists, LightDM/greeter dependency verdict, lxqt-config and replacement package facts.
- D3 AUR report (t-mxoby8tn): qtile-extras package/update/fallback details.

Verify on host before executing: exact installed XFCE package set, reverse-dependency results, `pacman -Rns --print` flag support, LightDM `.dmrc` behavior, lxqt-config module persistence without lxqt-session, and post-cleanup memory baseline. The drafting sandbox could not run `pacman`; treat all version/package facts above as dated research, not as host state.

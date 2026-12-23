# Lean Qtile Stack — Install Runbook (Arch X11)

Status: install-first runbook for the T470s (Arch rolling, Xorg + LightDM, 2026-12-15 snapshot).
Goal: install and verify Qtile, kitty, lxqt-config, lxqt-qtplugin/xsettingsd and qtile-extras from the AUR **before** removing any XFCE package.
Then follow [CLEANUP.md](./CLEANUP.md). Never remove XFCE first: after `xfce4-session` is gone there is no XFCE fallback session in LightDM.

Terminal default: **kitty** (not qterminal). Screenshot tool, standalone image viewer, and standalone clipboard manager (`flameshot`, `lximage-qt`, `qterminal`, `copyq`) are deferred/excluded from the default install. **qtile-extras is the only AUR package**; everything else comes from official Arch repos. Package versions below are the 2026-12-15 research snapshot; confirm with `pacman -Si` on the host. Package state was **not** verifiable from the drafting sandbox — run every check below on the T470s.

## Phase checklist

- **Phase A — install while XFCE stays:** official packages (§2) + qtile-extras AUR (§3). Do not remove any XFCE package yet.
- **Phase B — configure and test Qtile session:** deploy config, session/env files and startup hook (§4), select Qtile in LightDM, and log in (§5).
- **Phase C — acceptance verification:** pass the D4 acceptance gates in §5 and [VERIFICATION.md](./VERIFICATION.md), then take the pre-cleanup resource baseline.
- **Phase D — cleanup dry run:** back up packages/configs and review `pacman -Rns --print` targets (see [CLEANUP.md](./CLEANUP.md) §1–§2).
- **Phase E — remove XFCE and re-verify:** execute the reviewed removal, review orphans with `pacman -Qdtq`, confirm `pacman -Qs xfce` is empty, LightDM is active, replacements launch, and re-measure memory/PSS (see [CLEANUP.md](./CLEANUP.md) §3–§4).

## 1. Preflight and backup (Phase A)

Run as user `h` (never run `makepkg` as root):

```bash
uname -r; cat /etc/os-release
pacman -Q qtile python git base-devel 2>&1 || true
pacman -Q lightdm lightdm-gtk-greeter polkit polkit-gnome upower dbus 2>&1 || true
pacman -Qi lightdm lightdm-gtk-greeter | grep -E '^(Name|Version|Depends On|Required By)'
ls -l /usr/share/xsessions/ /usr/share/xsessions/qtile.desktop 2>&1 || true
cat ~/.dmrc 2>/dev/null || echo 'no ~/.dmrc'
ls -l ~/.xprofile 2>/dev/null || echo 'no ~/.xprofile'
id h   # record groups; video group is needed for brightnessctl/backlight
```

Record what is installed before changing anything:

```bash
BK="$HOME/backup/pre-qtile-$(date +%F)"
mkdir -p "$BK"
pacman -Qqe > "$BK/pkgs-explicit.txt"
pacman -Qq  > "$BK/pkgs-all.txt"
cp -a ~/.config/xfce4 ~/.config/autostart ~/.cache/sessions "$BK"/ 2>/dev/null || true
cp -a ~/.dmrc "$BK"/ 2>/dev/null || true
```

Check the LightDM session files now. `qtile` 0.37.1-1 ships `/usr/share/xsessions/qtile.desktop` (`Exec=/usr/bin/qtile start`). If it is missing after installing qtile, stop and fix that before proceeding. `lightdm-gtk-greeter` deps are gtk3+lightdm only; LightDM has no dependency on XFCE packages.

## 2. Install official-repo packages (Phase A)

Minimal lean set (2026-12-15 versions in parentheses, all official repos):

| Area | Package(s) | Notes |
|---|---|---|
| Window manager / compositor / file manager | `qtile` (0.37.1-1), `picom` (13-2), `thunar` | X11 Qtile; thunar is the file manager (started on demand, not as a desktop daemon); no XFCE session or panel |
| Terminal | `kitty` (0.51.1-1, ~85.9 MiB installed) | default terminal, per current brief; replaces qterminal; kitty's own deps are resolved by pacman |
| Config center / theming | `lxqt-config` (2.5.1-1), `lxqt-qtplugin` (2.5.0-2), `libdbusmenu-lxqt`, `xsettingsd` (1.0.4-2) | `lxqt-config` pulls liblxqt, libqtxdg, libkscreen, lxqt-menu-data, lxqt-themes, qt6-base, qt6-svg, xf86-input-libinput; **no lxqt-session** |
| Notifications | `dunst` (1.13.2-3) | exactly one notification daemon; do not also run Qtile's `Notify` widget |
| Lock (optional manual only) | `xss-lock` (0.4.0-1), `slock` (1.7-1) | Not started by default (T14 removed automatic idle lock); packages optional for a guarded manual lock note; never add to startup; no xfce4-screensaver/xflock4 |
| Brightness / power visibility | `brightnessctl` (0.5.1-3), `upower` | lid/suspend handled by systemd-logind + upower; no GUI power manager required |
| Launcher / audio / media | `rofi` (2.1.2-1), `pavucontrol`, `playerctl` (2.4.1-5) | rofi unified launcher (`Win+R` -> `rofi -show combi`, T74); silence/pavucontrol and media keys via playerctl |
| Calendar popup | `gsimplecal` (2.5.4-1) | Clock left-click toggles a floating monthly calendar anchored above the bar clock (T99); official `extra`, ~60 KB, dependencies already in this set; if absent, Clock click is a no-op |
| URL/browser handoff (optional browser) | `xdg-utils` | `xdg-open` used by rofi web/URL quick actions; `Alt+b` launches Thorium directly (the dock Browser pin's `thorium-browser-avx2`, no URL). Requires a browser/default handler of your choice (e.g. Firefox/Chromium; none is bundled). `Alt+c` spawns `code`: VS Code is optional and not in the lean set — install it separately if wanted; no config.py fallback, otherwise the key no-ops. |
| Polkit / portals / removable media | `polkit-gnome` (0.105-12), `xdg-desktop-portal-gtk` (1.15.3-2), `gvfs`, `udisks2` | keep `polkit`, `dbus`, network and audio packages already installed |
| qtile-extras runtime deps | `python-dbus-fast` (5.2.0-1), `python-pyxdg` (0.28-8) | needed for StatusNotifier/UPower/Bluetooth/Mpris2/IWD; `python-dbus-next` is **not** used by qtile-extras 0.37.1 despite the stale optdepends |
| Build tools | `base-devel`, `git` | only needed to build qtile-extras |

```bash
sudo pacman -Syu --needed \
  qtile kitty picom thunar \
  lxqt-config lxqt-qtplugin libdbusmenu-lxqt xsettingsd \
  dunst brightnessctl upower \
  rofi pavucontrol playerctl gsimplecal xdg-utils \
  polkit-gnome xdg-desktop-portal-gtk gvfs udisks2 \
  python-dbus-fast python-pyxdg \
  base-devel git
```

Notes:
- Do **not** install `qtile-extras-git` (stale 0.29.0.r23.ga4de746-1, 2024-12-19) and do not use `python-dbus-next`.
- Do not add PulseVolume/PulseVolumeExtra widgets: qtile 0.37.1's `pulse_volume` backend needs `pulsectl_asyncio` / `python-pulsectl` from the AUR. Use `pavucontrol`/`pactl` supplied by the official repos instead.
- `lxqt-powermanagement` is **not** in the minimal default; no locker is auto-started by default (T14, 2026-12-15 removed automatic idle lock). Optional only if GUI lid/battery management is wanted: install `lxqt-powermanagement` 2.5.0-1 (896,328 B) + `lxqt-globalkeys` 2.5.0-1 (958,054 B); start **both** `lxqt-powermanagement` and `lxqt-globalkeysd` manually in the Qtile startup hook (autostart entries are `OnlyShowIn=LXQt`; no `lxqt-session` dependency; needs session DBus). First run enables the idleness watcher and disables X screensaver/DPMS via `xcb_screensaver_suspend` with DPMS timeouts 0: keep `enableIdlenessWatcher=false` in `~/.config/lxqt/lxqt-powermanagement.conf` until a locker is verified, or let lxqt own idle/lock only after verification. Lock command: liblxqt runs `[Screensaver] lock_command` from `~/.config/lxqt/lxqt.conf` (default `xdg-screensaver lock`; `session.conf` overrides; split via `QProcess::splitCommand`); repo copy leaves `[Screensaver] lock_command` unset/commented until a verified locker is chosen — slock caused a red-screen incident, so set it to a verified locker before enabling. Idle action `-2` calls it. Configure via `lxqt-config-powermanagement` (module appears once the package is installed; lxqt-config reads `config.menu`). Keep systemd-logind/upower as the underlying policy. RSS unmeasured, not live-tested.
- Locking (T14, 2026-12-15): automatic idle lock removed. No locker is started by default; `Super+L` is bound to `light-locker-command -l` but inert while no locker runs, and the power-menu Lock calls `loginctl lock-session` (inert with no handler). Do not add xss-lock/slock to `startup_once`. Optional manual lock only with a locker verified to unlock correctly on this host (slock previously caused a solid red screen; guard the binding with a `PATH` check and test unlock). If slock is ever used manually, avoid `xss-lock -l/--transfer-sleep-lock -- slock` (slock never closes `$XSS_SLEEP_LOCK_FD`, delaying lock until unlock). Keep exactly one lock/idle owner; `lxqt-config` is GUI-only and does not conflict; LightDM has no idle timer and `dm-tool lock` is unsuitable.
- Verify the transaction targets before answering `y`. If pacman proposes removing `lightdm`, `lightdm-gtk-greeter`, `polkit`, `polkit-gnome`, `dbus`, `xdg-desktop-portal-gtk`, Xorg/mesa, network, audio, fonts, `qtile`, `picom`, `thunar`, or `lxqt-config`, abort and investigate.

Verify official installs:

```bash
pacman -Q qtile kitty picom thunar lxqt-config lxqt-qtplugin xsettingsd xdg-utils \
  dunst brightnessctl rofi pavucontrol playerctl gsimplecal \
  polkit-gnome xdg-desktop-portal-gtk python-dbus-fast python-pyxdg
command -v gsimplecal || echo 'gsimplecal absent: Clock left-click is a no-op'
test -f /usr/share/xsessions/qtile.desktop && echo 'qtile.desktop OK'
ldd /usr/bin/lxqt-config | grep 'not found' || echo 'lxqt-config linked OK'
```

## 3. Install qtile-extras from the AUR (manual, no helper) — only AUR package

Research snapshot 2026-12-15: `qtile-extras 0.37.1-1`, Arch `any`, MIT, maintainer elParaguayo, 7 votes, last updated 2026-09-23; upstream signed tag `v0.37.1` (commit `756bd0e9700a07974ab054d7c148351a079506bc`, GitHub-verified; matching Arch `qtile 0.37.1-1`). `depends=("python" "qtile")`; installs to `/usr/lib/python3.14/site-packages/qtile_extras/`. Check the current AUR page/RPC before building; the package version may change, and this is deliberately the **only** AUR package in the stack.

```bash
# normal user, NOT root; ~/build is outside the system
mkdir -p ~/build && cd ~/build
git clone https://aur.archlinux.org/qtile-extras.git
cd qtile-extras
less PKGBUILD
makepkg --printsrcinfo | diff -u .SRCINFO -
makepkg --verifysource     # clones the signed tag and verifies validpgpkeys
makepkg -si                # installs any missing makedepends via sudo pacman, then builds/installs
```

- Never pass `--skipinteg`, `--skippgpcheck`, or `-d`. The tag signature + `validpgpkeys` is the integrity gate; an md5sums line is present in the PKGBUILD.
- If `--verifysource` or signature verification fails, stop and do not build.
- qtile-extras has `depends=("qtile")` **without a version constraint**; pacman will not force a rebuild when `qtile` upgrades. Rebuild as soon as Arch ships a new qtile and the AUR PKGBUILD follows (see §6).

Verify qtile-extras:

```bash
pacman -Q qtile python qtile-extras
pacman -Qo /usr/lib/python3.14/site-packages/qtile_extras/__init__.py
python -c "from importlib.metadata import version; print(version('qtile-extras'))"
python -c "from qtile_extras import widget; print(widget.StatusNotifier, widget.GroupBox2)"
```

## 4. Deploy config, session files and startup glue (Phase B)

Config files for this repo live under `qtile/` (see [README.md](../README.md) and [VERIFICATION.md](./VERIFICATION.md)); deploy from the repo root with `scripts/deploy.sh` (dry-run default) then `scripts/deploy.sh --apply`, or use `scripts/deploy-reload.sh --apply` which validates, deploys, reloads Qtile over IPC and restarts picom (`--rollback [BACKUP_DIR] --apply` restores a backup). `scripts/deploy.sh` plans 92 mapped files: 8 modules (`config.py`, `dock.py`, `switcher.py`, `workspaces.py`, `thumbnails.py`, `osd.py`, `mouse_spotlight.py`, `screen_ruler.py`) + the 13-file `ui/` package → `~/.config/qtile/`, 30 files from `scripts/` (13 top-level + 17 `check_suite/` modules) → `~/.config/qtile/scripts/` (skips `__pycache__`/`*.pyc`), the mapped `configs/` trees → `~/.config/<name>/` (including recursive `configs/gtk-3.0/`, T10, `configs/Thunar/` → `~/.config/Thunar/` and `configs/xfconf/xfce-perchannel-xml/` → `~/.config/xfce4/xfconf/xfce-perchannel-xml/`), 10 application entries → `~/.local/share/applications/`, `configs/XCompose` → `~/.XCompose` and `configs/xprofile` → `~/.xprofile`; `configs/dmrc` is manual and never copied. Dry-run reports `92 file(s) planned` plus any untracked local scripts; backups go to `~/.config/qtile-backups/<timestamp>/`; packages, LightDM, system paths and sudo are untouched. The manual steps below remain the fallback; **not verified in place on this host yet** — verify on the host.

```bash
mkdir -p ~/.config/qtile
# copy the repo config.py (and any companion files) to ~/.config/qtile/
# legacy backup, if one exists:
cp -a ~/.config/qtile/config.py ~/.config/qtile/config.py.pre-lean 2>/dev/null || true
python -m py_compile ~/.config/qtile/config.py
qtile check -c ~/.config/qtile/config.py
```

Thunar settings and custom actions are managed: `scripts/deploy.sh` copies
`configs/xfconf/xfce-perchannel-xml/thunar.xml` → `~/.config/xfce4/xfconf/xfce-perchannel-xml/thunar.xml`,
`configs/Thunar/uca.xml` → `~/.config/Thunar/uca.xml` and `configs/Thunar/accels.scm` →
`~/.config/Thunar/accels.scm` (F4 = kitty terminal; Folder Size replaced the old
pcmanfm-qt T136 action). Restart with `thunar -q; thunar`; see [THUNAR.md](./THUNAR.md).

Session selection — edit `~/.dmrc` (verified present before editing):

```ini
[Desktop]
Session=qtile
```

`/usr/share/xsessions/qtile.desktop` is the stock session entry (`Exec=/usr/bin/qtile start`). Do not create a second XFCE-dependent session wrapper.

Session/theme environment — create `~/.xprofile` (LightDM's `/etc/lightdm/Xsession` sources it; currently absent). LightDM does not always export a session bus address, and `XDG_SESSION_TYPE` is needed by some X11 tools:

```sh
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ]; then
  export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
fi
export XDG_SESSION_TYPE=x11
export QT_QPA_PLATFORMTHEME=lxqt
```

Verify after login: `echo "$DBUS_SESSION_BUS_ADDRESS $XDG_SESSION_TYPE $QT_QPA_PLATFORMTHEME"` and `busctl --user list >/dev/null`. `lxqt-qtplugin` reads `QT_QPA_PLATFORMTHEME`; `xsettingsd` (started by the Qtile startup hook) is the single GTK theme/cursor bridge used by `lxqt-config-appearance`. Do not start `xfsettingsd`.

`dunst` config: copy the package default once, then edit; ensure Qtile's own `Notify` widget is absent from the bar so only dunst owns `org.freedesktop.Notifications`:

```bash
mkdir -p ~/.config/dunst
cp -n /etc/dunst/dunstrc ~/.config/dunst/dunstrc
```

Bare Qtile does not process XDG autostart. The config's startup hook starts only the lean daemons (picom, dunst, polkit-gnome, xsettingsd, lxqt-config-input as needed; thunar runs on demand; no locker by default after T14). Key pieces:

- Lock: no automatic locker/idle lock in the startup hook (T14); keep it that way. Optional manual lock only with a verified locker and guarded `Super+L`; optional lxqt-powermanagement path only with `enableIdlenessWatcher=false` until a verified locker is set, then `lock_command` in `~/.config/lxqt/lxqt.conf` and `lxqt-powermanagement` + `lxqt-globalkeysd` started once. If manually using slock, avoid `-l/--transfer-sleep-lock` (slock never closes `$XSS_SLEEP_LOCK_FD`, delaying lock until unlock).
- Monitor/touchpad: `lxqt-config-monitor -l` and (if a touchpad/trackpoint config is wanted) `lxqt-config-input --load-touchpad` from the Qtile startup hook, since `lxqt-session` is not installed. `lxqt-config` 2.5.1-1 does not depend on `lxqt-session`.
- Brightness: ensure user `h` is in the `video` group, then **log out and back in** before testing `brightnessctl --list`.

## 5. Prove Qtile before touching XFCE (Phase C)

Phase C uses the D4 acceptance matrix (full command list in [VERIFICATION.md](./VERIFICATION.md); the key gates are repeated here). Only proceed to Phase D when every gate passes.

Log out and log back in through LightDM selecting Qtile (or reboot). If the greeter offers no Qtile entry, stop; do not remove XFCE. From a Qtile terminal (kitty):

```bash
echo "$XDG_SESSION_DESKTOP ${XDG_CURRENT_DESKTOP:-}"; pgrep -a qtile
systemctl is-active lightdm
pacman -Qo /usr/share/xsessions/qtile.desktop
command -v kitty dunst picom thunar lxqt-config rofi brightnessctl
ps -u h -o pid,comm,args | grep -E 'dunst|picom|polkit-gnome|xfce|xfwm4|xfdesktop|xfsettingsd' | grep -v grep
```

Expected: one Qtile process, LightDM active; before cleanup the XFCE processes may still appear in the last command because XFCE packages remain installed — that is expected until CLEANUP.md is executed. Verify these Qtile-session functions manually:

1. **Notifications**: `notify-send test "dunst single owner"` shows exactly one popup; `pgrep -a dunst` shows one process. No Qtile `Notify` widget duplication.
2. **lxqt-config**: launch `lxqt-config` from Qtile/rofi; process stays alive >5 s and no `lxqt-session` exists (`pgrep -a lxqt-session` empty). Open the Appearance, Brightness, File Associations, Input, Locale and Monitor modules (Power Management appears when optional `lxqt-powermanagement` is installed). Known limitation: locale writes config only and may not affect the session without lxqt-session; apply environment changes via shell profile and relogin. Monitor/touchpad persistence relies on the Qtile startup hook above (autostarts do not reapply without lxqt-session). If a module cannot apply, record it and use the supported config file (`~/.config/lxqt/lxqt.conf`, GTK `settings.ini`, `xdg-mime`) instead of installing lxqt-session.
3. **Theme/cursor**: set theme/cursor in `lxqt-config-appearance`, close/reopen a Qt app (lxqt-config) and a GTK app (thunar); verify both and `pgrep -a xsettingsd` = 1. No `xfsettingsd`.
4. **Terminal**: keybinding/rofi opens kitty, runs a shell and closes cleanly; no xfce4-terminal requirement.
5. **File manager/associations**: `xdg-mime query default text/plain image/png application/pdf` returns expected apps; thunar opens them.
6. **Lock/brightness/power**: no default locker (T14) — verify `pgrep -a xss-lock` and `pgrep -a slock` are empty, `Super+L` spawns `light-locker-command -l` but is inert without a locker, power-menu Lock (`loginctl lock-session`) inert with no handler; optional manual lock only with a verified locker or optional lxqt-powermanagement path per §4; `brightnessctl --list` works after video-group relogin; `upower -d` reports the battery; `SysBattery` bar widget shows `BAT n%` (+ ` CHG`/` AC`) from sysfs BAT0.
7. **Audio/media/OSD**: `XF86AudioRaiseVolume`/`LowerVolume` (±5), `XF86AudioMute` and `XF86MonBrightnessUp`/`Down` (±5) show `osd.py` popups; `python3 ~/.config/qtile/osd.py --self-test` passes; `pavucontrol` opens; `playerctl status` works if a player is running.
8. **Window manager**: `qtile cmd-obj -o cmd -f restart` restarts cleanly; bar widgets from qtile-extras load; no traceback in `~/.local/share/qtile/qtile.log`.
9. **Keybindings/workflows**: focus/move groups, terminal launch, rofi (`Win+R`; `Ctrl+Tab` to quick-actions for `= 1+2`, `? query`, URL/file modes), file manager, lock (optional manual only), Alt+Tab switcher, `Win+Tab`/`Super+Tab` task view, TaskList right-click menu (Minimize, Maximize toggle, Keep above toggle, Close, Close all, Launch when a dock pattern matches), dock hover previews after 0.5 s (200×120, cached thumbnails/icon fallback), Clock left-click toggling floating `gsimplecal` above the bar clock (centered fallback, raised above normal windows and focused; absent binary is a no-op), volume/brightness (XF86 volume ±5/mute/brightness ±5 OSD keys; DockWidget plain `Vol`/`Mute` + wheel ±2%), logout/reboot/suspend. Startup hook starts exactly one instance each of picom, dunst, polkit-gnome, xsettingsd (plus optional lxqt-config-input helper); no locker by default and no duplicate processes.
10. **Resource baseline**: settle 60 s after a fresh Qtile login and record median of 3 logins of total user-process PSS (or RSS if PSS tooling is unavailable) and `ps -u h -o pid,ppid,rss,comm`; also record the saved XFCE baseline from `$BK`. Do not proceed if Qtile is unstable or leaking >20 MB/min over a 5-minute idle sample. The post-cleanup baseline is re-measured in CLEANUP.md Phase E; old XFCE daemon lists are not carried over.

Only after items 1–10 pass, continue to [CLEANUP.md](./CLEANUP.md) Phase D (dry run) and Phase E (remove). Keep the pre-change backups and do not delete the XFCE config backup until the post-cleanup acceptance checks pass.

## 6. Updating qtile and qtile-extras

Watch `qtile` upgrades: qtile-extras depends on qtile without a version constraint, so an upgrade can leave a stale extras build until the AUR maintainer updates the PKGBUILD (usually 1–3 days; 0.37.1 was updated 2026-09-23 after qtile 2026-09-21).

```bash
pacman -Q qtile python qtile-extras
pacman -Si qtile | grep -E '^(Version|Build Date)'
cd ~/build/qtile-extras
git pull --ff-only
git log -1 --format='%H %cd'
less PKGBUILD
makepkg --printsrcinfo | diff -u .SRCINFO -
makepkg -si
```

If a qtile upgrade arrives before the AUR package is updated, temporarily pin qtile rather than running a mismatched extras:

```ini
# /etc/pacman.conf — temporary only, remove when qtile-extras matches
IgnorePkg = qtile
```

Pinning blocks qtile fixes/security updates; remove the pin and sync as soon as qtile-extras is updated. Roll back to a cached working qtile if needed:

```bash
ls /var/cache/pacman/pkg/qtile-*.pkg.tar.zst
sudo pacman -U /var/cache/pacman/pkg/qtile-<known-good-version>-x86_64.pkg.tar.zst
```

## 7. Core-only qtile-extras fallback

Keep a known-good `config.core.py` (copy of the config with core Qtile widgets only). To remove the AUR dependency temporarily:

```bash
cp ~/.config/qtile/config.py ~/.config/qtile/config.extras.bak
cp ~/.config/qtile/config.core.py ~/.config/qtile/config.py
python -m py_compile ~/.config/qtile/config.py
qtile cmd-obj -o cmd -f restart
# optional full removal:
sudo pacman -Rns qtile-extras
```

Core-only widget mapping (verified against qtile/qtile-extras 0.37.1 sources):

| qtile-extras | Core fallback |
|---|---|
| `extra.StatusNotifier()` | `widget.Systray()` (XEmbed only; SNI-only apps vanish, no context menus) |
| `extra.GroupBox2()` | not used; config uses core `widget.GroupBox()` (GroupBox2 has a different rule-based API; legacy kwargs fail) |
| `extra.UPowerWidget()` (not used; config uses custom `SysBattery`) | `SysBattery` in `config.py` (`InLoopPollText`) reads `/sys/class/power_supply` BAT0 `capacity`/`status` and renders `BAT n%` + ` CHG`/` AC`; no UPower DBus widget. Fallback: core `widget.Battery` or `upower -d`; do not reintroduce XFCE |
| `extra.PulseVolume()` / `PulseVolumeExtra` | `pavucontrol` / `pactl` |
| `extra.Mpris2()` | `playerctl` CLI |
| `extra.Bluetooth()` | core `widget.Bluetooth()` |
| `extra.WiFiIcon()` | core `widget.Wlan()` / `WlanIw()` |
| `extra.Plasma()` layout | `libqtile.layout.Plasma()` (no border_highlight_* options) |
| Popup toolkit / `PopupMenu` | `rofi -show combi` / `-show window`, or `dmenu_run` |

Do not remove qtile-extras unless the config has been switched to core-only imports; test the fallback with `qtile check -c ...` and a Qtile restart before uninstalling. `config.core.py` is the rollback, not a second live config.

## 8. Sources and verification limits

Research snapshot fetched 2026-12-15 (UTC); all external facts were read-only fetches, no packages were installed or removed during documentation drafting:

- Calendar popup (T99, fetched 2026-12-16): Arch `extra` package `gsimplecal` 2.5.4-1 (`https://archlinux.org/packages/extra/x86_64/gsimplecal/`, ~60 KB, dependencies already in the lean set); upstream `https://github.com/dmedvinsky/gsimplecal` (`src/MainWindow.cpp`, `src/Config.cpp`; keep-above/skip-taskbar defaults, reinvocation toggles the single window). Host check: `command -v gsimplecal` (absent -> Clock click is a no-op).
- Arch package pages/JSON: `https://archlinux.org/packages/extra/x86_64/qtile/json/`, `.../lxqt-config/` and `/files/`, `.../python/`, plus package search JSON for `python-dbus-fast`, `python-pyxdg`, `python-requests`, `python-iwlib`, `libpulse`, `dunst`, `xss-lock`, `slock`, `brightnessctl`, `rofi`, `pavucontrol`, `playerctl`, `upower`, `xfce4-power-manager`.
- AUR: `https://aur.archlinux.org/rpc/?v=5&type=info&arg[]=qtile-extras`, `https://aur.archlinux.org/cgit/aur.git/plain/PKGBUILD?h=qtile-extras`, `https://aur.archlinux.org/packages/qtile-extras`.
- Upstream: `https://github.com/elparaguayo/qtile-extras` tag `v0.37.1` (commit `756bd0e9700a07974ab054d7c148351a079506bc`), CHANGELOG, widget/layout sources; `https://raw.githubusercontent.com/qtile/qtile/v0.37.1/libqtile/widget/pulse_volume.py`.
- Earlier lane evidence: D3 AUR report (t-mxoby8tn), D4 revised cleanup/acceptance addendum (t-mxoby8tv), D6 cleanup/lxqt-config report (t-mxochwp3), D1/D2 session facts (t-mxoby8t2, t-mxoby8tg).

Unverified on the target (cannot be settled from the drafting sandbox): exact host package versions, whether `python-pulsectl-asyncio` builds on Python 3.14 (not used by this lean config), actual `pacman -Rns --print` behavior, LightDM `.dmrc` selection appearance, and lxqt-config module behavior without lxqt-session. Run the host checks in §§1–5 and record results; do not claim them from this document.


## 9. Known limitations and harness references

- **No native titlebars/buttons**: Qtile is borderless; only CSD apps draw their own controls (V13 LIMIT).
- **picom blur FPS/tearing unmeasured** on the Intel HD 520; verify on a real login and keep the xrender fallback.
- **V1–V14 visual measurements** are recorded in [VISUAL_PARITY.md](./VISUAL_PARITY.md) §3 from T16/T48/T72 captures (V5 PASS T72, V8 PASS T48/T72, V10 accepted LIMIT T79/T70); runtime acceptance checks remain **verify**.
- **No automatic idle lock/locker** (T14): session lock is optional; `Super+L` spawns `light-locker-command -l` but is inert without a locker; power-menu Lock only calls `loginctl lock-session` and is inert without a locker/handler.
- **Deploy/harness**: `scripts/deploy.sh` (dry-run default; plans 92 mapped files: 8 modules + 13 `ui/` files + 30 scripts (13 top-level + 17 check_suite) + 41 `configs/` files (incl. 10 application entries, 5 wallust templates and `xprofile`); gtk-3.0 recursively, `osd.py`/`workspaces.py`/`thumbnails.py` mapped, dmrc manual; skips `__pycache__`/`*.pyc`; untracked local scripts add to the planned count), `scripts/deploy-reload.sh` (validated deploy, reload, rollback), `scripts/verify-config.sh` (compiles 6 Python modules, `bash -n` 9 shell scripts, checks rofi quick-actions mode + combi submodes and deploy osd mapping, scans `config.py`+`configs/`), `scripts/run-checks.sh [--behavior]`, `scripts/qtile-probe.py`, `scripts/capture.sh`, `scripts/visual-smoke.sh OUTDIR [--dry-run]` (6 stages: `v5-dock-hover`/`preview`/`v7-rofi`/`v9-alt-tab`/`v12-dunst`/`task-view` + manifest `OK`/`SKIP`/`FAIL`, not T16's V1–V14), `scripts/desktop-shortcuts.sh [--dry-run|--force]`, `python3 osd.py --self-test` — see [OPERATIONS.md](./OPERATIONS.md) §7 and [VERIFICATION.md](./VERIFICATION.md) §2.1.
- **T99/T119 clock calendar**: Clock left-click toggles `gsimplecal` (Arch `extra` 2.5.4-1); Qtile floats it above the clicked bar clock on that monitor (centered fallback), keeps `can_steal_focus = False` so the group add does not warp the pointer, then raises it above normal windows and gives it input focus once it joins the group (T119). A second Clock click or Escape in gsimplecal closes it. If `gsimplecal` is not installed (`command -v gsimplecal` empty), the click is a no-op.
- **T18–T87 features/limits**: rofi unified launcher (`Win+R` -> `rofi -show combi`, T74; combi-modes `powertoys-run,drun,window,files`) + `quick-actions` (`= EXPR` safe Python ast, `?`/`web` DuckDuckGo, URLs, `> CMD` confirmed shell mode, uuid/hash/base64/service helpers, fd/plocate file search; no plugins/web previews/emoji/Everything/unit conversion/time-date; needs `python3`, and `xdg-open`/`xdg-utils` for web/URL); `gtk.css` warm GTK3 styling + CSD min/max/close/dialog-header keys and `lxqt.conf` warm palette apply to new apps; `desktop-shortcuts.sh` writes standard shortcuts without elevation; `Win+Tab`/`Super+Tab` task view wired in `config.py` (static all-window grid capped at 12 windows, cached thumbnails/icon fallback; no live visual measurement claimed); `Alt+Shift+p` pause, `Alt+v` split toggle (T52/T60); T61 DockWidget middle/Ctrl+Left-click closes all current-group taskbar windows; `osd.py` wired to XF86 volume/mute/brightness keys (±5 steps; Mute toggles and refreshes; brightness sysfs needs `video` group/udev or `brightnessctl`); T72 live hover-preview PASS (`_timer_ready=True`, 0.499 s, 200×120, cached thumbnails/icon fallback; T69 timer reset) and TaskList right-click menu (PopupMenu, safe no-op without qtile-extras) are deployed by `deploy.sh`.

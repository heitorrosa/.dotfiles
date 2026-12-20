# Operations — daily use, files, CLI, keymap

Target: bare Qtile 0.37.1 X11 session (LightDM), thunar file manager, feh wallpaper, picom 13, kitty, rofi, dunst, lxqt-config. XFCE removed. Docs snapshot 2026-12-15 (updated through T52–T87: T72 hover PASS, T74 combi launcher, T75c/T76d/T78b/T80/T81 dual-monitor parity, T86 pair normalization/spawn routing/restack); commands marked **verify** need a live Qtile login.

## 1. File and ownership map

| Path | Purpose / keys | Notes |
|---|---|---|
| `~/.config/qtile/config.py` | Keymap, default alternating Bsp layout (`fair=False, ratio=1.0, lower_right=True, grow_amount=2, margin=6, border_width=0`; 12 px gaps → `margin=6`, 6 px outer accepted), Alt+v split toggle, Alt+Shift+p pause, Win+R unified `rofi -show combi` (T74), 5–95 split-ratio resize helpers, paired workspace groups (`1/1b`…`9/9b`, `parsec/parsecb`, normalized on ready/screen change T86), spawn routing to cursor monitor/cross-monitor focus (T86), bar, paired-dot CompactGroupBox, TaskList subclass (right-click menu), per-monitor Win+D + 12 px ShowDesktopStrip, Alt+Tab/Win+Alt+Tab/Win+Tab wired to `switcher.py`, Win+Shift+Left/Right monitor move, taskbar stacking/restack on map (T78b/T86), XF86 volume/mute/brightness keys to `osd.py`, power menu, startup_once autostart | Source of truth; `Super+L` spawns `light-locker-command -l` (inert unless a locker runs), no automatic idle locker (T14); `cursor_warp=True` (T113: keyboard focus warps the pointer to the focused window center; click-focus and cross-monitor group bookkeeping stay no-warp) |
| `~/.config/qtile/workspaces.py` | Workspace/monitor/popup-geometry helpers extracted from `switcher.py`: cursor-monitor resolution (`XQueryPointer` root coords vs screen geometry), active group, paired persistent workspace members, all-monitor group union | Deployed by `scripts/deploy.sh`; shared by the switcher and `config.py` |
| `~/.config/qtile/thumbnails.py` | X11 thumbnail capture and the shared in-RAM PNG cache (bounded, keyed by window id; XComposite/XGetImage scaled via cairocffi) | Deployed by `scripts/deploy.sh`; single preview source for `switcher.py` and dock hover previews (`ui/previews.py`) |
| `~/.config/qtile/ui/` | Shared UI helpers: `flyout.py` (one flyout registry + generic `PopupGridLayout` builder), `geometry.py` (menu placement), `menus.py` (dock context menus), `previews.py` (dock hover previews), `tray.py` (SNI tray + hide filter + overflow), `volume.py`, `battery.py`, `network.py` (parsing, flyout rows and actions) | Deployed recursively by `scripts/deploy.sh`; `config.py`/`dock.py`/`osd.py` import from here |
| `~/.config/qtile/dock.py` | Self-contained `DockWidget`: no pinned launchers (`pinned=[]`, `show_windows=True`; Files/Terminal/Launcher are not pinned), running windows filtered independently per bar/screen to that screen's current group (focused window included, T54), hover magnification (1.45×/100 px/200 ms), 0.5 s hover window previews (200×120, cached switcher thumbnails/icon fallback; T72 live PASS 0.499 s, `_timer_ready=True`), V5 accent underline/running indicator, plain Vol/Mute, context menu; T61 clicks: left activates, middle/Ctrl+Left closes all current-group taskbar windows, right-click opens PopupMenu, wheel adjusts volume | Deployed by `scripts/deploy.sh`; falls back to an empty Spacer if unavailable; previews disable safely if switcher/preview toolkit unavailable |
| `~/.config/qtile/switcher.py` | Alt+Tab thumbnail grid filtered to the current group of the monitor under the pointer including its focused window (T75c; XQueryPointer root coords matched to screens, fallback current screen; `COLS=4`, `MAX_ROWS=3`, 220×132 thumbs, 44 px labels, margin 12); in-RAM PNG thumbnail cache per wid with a 16 MiB cap, 2 s freshness and LRU pruning, last-good fallback on capture failure (T12/T120; the old `/tmp/opencode/qtile-switcher-cache/` disk cache is deleted once at startup) and a 0.15 s capture budget so the popup never appears empty; `Win+Alt+Tab` unions every monitor's current group (`all_monitors=True`); static all-window `TaskView` grid with 12-window cap (`MAX_ITEMS=12`, T24) | Deployed by `scripts/deploy.sh`; Alt+Tab, Win+Alt+Tab and Win+Tab (`Super+Tab`) wired into `config.py` (`task_view`/`task_view_select`/`task_view_commit`/`task_view_cancel`) |
| `~/.config/qtile/osd.py` | OSD volume/brightness popup (240×76, warm tokens, ~1.5 s auto-close, T25): `show_volume`/`show_brightness` drawn with qtile-extras `PopupRelativeLayout` (the only OSD window; no standalone X11 fallback) | Deployed by `scripts/deploy.sh`; wired in `config.py` to `XF86AudioRaiseVolume`/`XF86AudioLowerVolume`/`XF86AudioMute` and `XF86MonBrightnessUp`/`XF86MonBrightnessDown` (±5 steps; Mute toggles via `pactl` then `wpctl` and refreshes the OSD); volume uses `pactl` then `wpctl`, brightness writes sysfs then `brightnessctl`; `python3 osd.py --self-test` |
| `~/.config/qtile/scripts/` | Repo helper scripts deployed from `scripts/` (`deploy*.sh`, `verify-config.sh`, `checks.py`, `qtile-probe.py`, `capture.sh`, `visual-smoke.sh`, `desktop-shortcuts.sh`, …) | Keep executable; no blocking calls at config import |
| `~/.config/picom/picom.conf` | Main picom 13 config (GLX/EGL blur + rounded corners) | Fallback: `~/.config/picom/picom-xrender.conf` (explicit `blur-background=false`, no blur) |
| `~/.config/rofi/config.rasi` + `~/.config/rofi/scripts/` | Rofi modes `combi,drun,run,files,quick-actions,window,powertoys-run`, combi-modes `powertoys-run,drun,window,files` (`Win+R` runs `rofi -show combi`, T74; `Ctrl+Tab` cycles): `powertoys-run.sh` wraps `quick-actions.sh` (`ROFI_POWERTOYS_COMBI=1`); `quick-actions.sh` handles `= EXPR` safe arithmetic, `?`/`web` DuckDuckGo query, URL open, `> CMD` confirmed shell mode, uuid/hash/base64/service helpers and fd/plocate file search; `files.sh` bounded find search | Warm palette/states (T18/T20/T21/T74); no `rofi-calc`/`rofi-emoji`; `quick-actions` needs `python3` (`xdg-open` for web/URL; install `xdg-utils`) |
| `~/.config/dunst/dunstrc` | Notification daemon config | Start with `/etc/dunst/dunstrc` as template |
| `~/.config/lxqt/` | `lxqt.conf` (`__userfile__=true`, Fusion style + warm `[Palette]`, `[Screensaver] lock_command`), GTK `settings.ini`, input settings written by lxqt-config-*, optional `lxqt-powermanagement.conf`. Saved monitor layouts (`lxqt-config-monitor.conf`) are **not** applied at login. | `lxqt-config-appearance` writes config; do not let it spawn a second xsettingsd; T23 palette updates apply to new/restarted apps; monitor layout is owned by `scripts/session-xrandr.sh` (see Monitor layout) |
| `~/.config/gtk-3.0/` | `settings.ini` GTK fallback theme/font + CSD controls (`gtk-decoration-layout=:minimize,maximize,close`, `gtk-dialogs-use-header=1`, T23), `gtk.css` warm dark GTK3 overrides (T23), and `bookmarks` sidebar places (W17/T10) | Mapped recursively by `scripts/deploy.sh`; `xsettingsd` remains the live single bridge; `gtk.css` loads in new GTK 3 apps |
| `~/.config/xsettingsd/xsettingsd.conf` | GTK theme/cursor bridge tokens ([VISUAL_SPEC.md](VISUAL_SPEC.md) §3.7) | `xsettingsd` is started once by the Qtile startup hook (single owner; no `xfsettingsd`) |
| `~/.xprofile` | Export `DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus` if unset, `XDG_SESSION_TYPE=x11`, `QT_QPA_PLATFORMTHEME=lxqt` (and `LANG` if needed); run `scripts/session-xrandr.sh` guarded by `|| true`; then start the heavy daemons `picom`, `dunst` and the `feh` wallpaper (each only if installed) | Sourced by `/etc/lightdm/Xsession` before `qtile start`; applies HDMI-2 primary at 0x0 with eDP-1 off; owns the compositor/notification/wallpaper daemons (the Qtile hook starts only polkit-gnome, xsettingsd and lxqt-config-input) |
| `~/.dmrc` | `Session=qtile` (rollback `Session=xfce` only while XFCE exists) | LightDM session selection |
| `~/.local/bin/` | User helper scripts (acceptance, optional MRU) | Ensure on `PATH` |
| `~/.local/share/qtile/qtile.log` | Qtile log, also `$XDG_DATA_HOME/qtile/qtile.log` when set | RotatingFileHandler 100000 B, 1 backup |
| `~/.cache/picom.log` | picom log when started with `--log-file` | Check after every config change |
| `~/.xsession-errors`, `journalctl -b -u lightdm` | Session/greeter diagnostics | First stop for login failures |

Owned by packages, do not edit: `/usr/share/xsessions/qtile.desktop` (owned by `qtile`), `/etc/lightdm/Xsession`, `/usr/lib/python3.14/site-packages/{libqtile,qtile_extras}`.

## 2. Qtile 0.37.1 CLI and logs

```bash
qtile --version
qtile start -b x11 -c ~/.config/qtile/config.py   # normal session uses Exec=/usr/bin/qtile start
qtile check -c ~/.config/qtile/config.py           # load + validate; type check skipped without mypy
qtile shell                                        # interactive command graph shell
qtile cmd-obj -o root -f display_kb                # current keymap
qtile cmd-obj -o root -f reload_config             # safe reload (aborts on config error)
qtile cmd-obj -o root -f restart                   # full restart (aborts on config error)
qtile cmd-obj -o root -f status                    # expect OK
qtile cmd-obj -o root -f shutdown                  # end Qtile/X session (logout)
qtile top                                          # tracemalloc top-like monitor (exit with q; --raw for non-curses)
```

- Subcommands in 0.37.1: `start`, `shell`, `top`, `run-cmd`, `cmd-obj`, `check` (also `migrate`, `launch`, `repl`, `x11-identify-output`). Global flags: `-l/--log-level`, `-p/--log-path`, `-v/--version`. `cmd-obj` flags: `-o/--object`, `-f/--function`, `-a/--args`, `-k/--kwargs`, `-i/--info`, `-s/--socket`.
- Config lookup: `-c`, `$XDG_CONFIG_HOME/qtile/config.py`, `~/.config/qtile/config.py`, `$XDG_CONFIG_DIRS`, built-in default.
- Log default: `$XDG_DATA_HOME/qtile/qtile.log` else `~/.local/share/qtile/qtile.log`.
- Behavior: first start with no valid config falls back to built-in defaults; `reload_config`/`restart` catch config errors, log `Configuration error:` / `Preventing restart because of a configuration error:`, notify, and keep the running config. `qtile check` prints `Missing dependencies. Skipping type checking.` when mypy/stubtest is absent — expected on this host; still run a real-session test.
- **Safe edit loop (verify live):**
  ```bash
  python3 -m py_compile ~/.config/qtile/config.py
  qtile check -c ~/.config/qtile/config.py
  qtile cmd-obj -o root -f reload_config
  tail -n 50 ~/.local/share/qtile/qtile.log
  ```
  Use `restart` only for state/session changes; never reload unvalidated config.

## 3. Inspect state

```bash
qtile cmd-obj -o cmd -f get_groups              # groups/workspace names
qtile cmd-obj -o root -f status                 # Qtile status
qtile cmd-obj -o root -f display_kb             # verify actual bindings
xprop -root _NET_SUPPORTING_WM_CHECK            # WM running / EWMH check
pgrep -a qtile; pgrep -a picom; pgrep -a dunst; pgrep -a xsettingsd
tail -n 50 ~/.local/share/qtile/qtile.log
tail -n 50 ~/.cache/picom.log
journalctl --user -b --no-pager | tail -n 50    # user session services
```

## 4. Keymap cheat sheet (GlazeWM mapping)

Exact bindings must match `qtile cmd-obj -o root -f display_kb`; this table is the target mapping (Mod = Alt).

| Key | Action | Notes / implementation |
|---|---|---|
| `Alt+h/j/k/l` | Focus left/down/up/right | Native Qtile focus (also arrow keys; the old `a/d/w/s` aliases are removed); falls back to directional monitor adjacency (`_neighbor_screen`) when no window lies that way, and warps the pointer to the focused window center (T86, T113; click-focus exempt) |
| `Alt+Shift+a/d/w/s` (+ arrows) | Move window left/right/up/down | `_move_window_direction`: swaps with the neighbor window on the same monitor first (T113: 2-window layouts stay in place); only when no window lies that way and a monitor does, moves the focused window to its paired/active group and focuses it (warps to the moved window); otherwise layout shuffle. Horizontal live (T86: HDMI-2 `1`→eDP-1 `1b`, back); vertical cross-monitor offline-only; no `Alt+Shift+hjkl` bindings |
| `Alt+u` / `Alt+p` | Shrink / grow width | Custom resize helpers: ±2 percentage points on the active Bsp split ratio, clamped 5–95; Columns fallback |
| `Alt+i` / `Alt+o` | Shrink / grow height | Custom resize helpers: ±2 percentage points on the active Bsp split ratio, clamped 5–95; Columns fallback |
| `Alt+r` | Enter resize mode | `KeyChord(mode=True)`; h/j/k/l adjust the active split ratio ±2 (5–95 clamp); exit with Escape/Enter **verify** |
| `Alt+v` | Toggle split direction | `lazy.layout.toggle_split()` on Bsp (alternating horizontal/vertical splits) |
| `Alt+t` | Toggle float/tile | `window.toggle_floating()` |
| `Alt+f` | Toggle fullscreen | `window.toggle_fullscreen()` |
| `Alt+m` | Minimize/restore | `window.toggle_minimize()`; TaskList subclass clears `clicked.minimized` |
| `Super+w` | Close focused window | `window.kill()` (`Key(["mod4"], "w")`; the old Alt+q/Alt+Shift+q bindings are gone) |
| `Alt+1..9` | Switch workspace pairs `1/1b`…`9/9b` | Custom `_switch_workspace` binds every monitor to pair members with `save_prev=False, warp=False`; `Alt+0` switches `parsec/parsecb` (T80) |
| `Alt+Shift+1..9` | Move window to workspace pair and follow | `_win_togroup` sends the focused window to the current screen's pair member then switches both monitors; `Alt+Shift+0` for `parsec/parsecb` (T80) |
| `Win+Shift+Left/Right` | Move focused window to spatial neighbor monitor | `_move_window_to_other_monitor` targets the neighbor screen's current group, moves the focused window there, and focuses screen/window with warp to the moved window's center (T80, T113) |
| `Win+R` | Unified launcher (rofi combi) | `rofi -show combi` (T74; `combi-modes powertoys-run,drun,window,files`; `powertoys-run.sh` + `quick-actions.sh`); `Ctrl+Tab` cycles `combi,drun,run,files,quick-actions,window,powertoys-run`; sole launcher binding after T139 |
| `Alt+Tab` | MRU window switcher (cursor monitor) | Thumbnail grid from `switcher.py`, filtered to the current group of the monitor under the pointer including its focused window (T75c; 4 cols × 3 rows, 220×132 thumbs, cached last-good thumbnail per wid); restores minimized windows; no external helper |
| `Win+Alt+Tab` | MRU switcher (all-monitor union) | Cycles the union of every monitor's current group via `switcher.next(..., all_monitors=True)` (`_alt_tab_next_pair`, T75c) |
| `Win+Tab` (`Super+Tab`) | Task view | `TaskView` static all-window (unfiltered across workspaces/screens) grid in `switcher.py` (4×3 max, 12-window cap, cached thumbnails/icon fallback, T24), bound in `config.py` (`Key(["mod4"], "Tab")`); `_task_view` guards import errors |
| `Win+D` | Show desktop (per-monitor toggle) | Resolves the cursor monitor (T76d), saves/restores that screen's minimized set independently, restores its previous group, skips desktop/kept-above/topmost/<100 px/blank-title windows; right-end 12 px `ShowDesktopStrip` toggles its bar's screen |
| `Super+x` (`Win+x`) | Power menu: Lock / Suspend / Reboot / Power off / Log out | `Key(["mod4"], "x")` in `config.py`; qtile-extras `PopupMenu` (no menu without extras). Brief called it `Alt+Super+x`, but the actual binding is `Super+x` only **verify**. Lock item calls `loginctl lock-session`; no locker is auto-started (see §5) |
| launcher | `lxqt-config` | Via rofi/app launcher or a user-chosen key; not a GlazeWM default key **verify** |

Mouse (T64, commit `8e6640e`): `Alt+Button1` on a tiled window swaps with the tile under the pointer within the same group/screen and stays tiled (never floats); dragging a tiled window across a screen boundary is a no-op. `Alt+Button3` (right-drag) on a tiled window resizes the nearest Bsp split on the matching axis via `_bsp_adjust_split`, clamped 5–95 (non-Bsp no-op). Floating windows keep `Alt+Button1` move (`set_position_floating`) and `Alt+Button3` resize (`set_size_floating`); desktop windows are guarded by `_is_desktop` and never moved or resized. Offline `config.py` self-test `_drag_tiled_self_test` covers these paths (`python3 linux/qtile/config.py` prints `config self-test: OK`). Taskbar/bar: centered icon-only `CompactGroupBox` (paired workspace dots, T80) + 56 px icon-only `TaskList` cluster; right side has `DockWidget` (hover scale 1.45×/100 px/200 ms, hover/active fills, 2 px accent underline active / 6 px dim running indicator, plain `Vol`/`Mute`, no titlebar; T54 running windows filtered per bar/screen's current group with focused window included), two-line `Clock`, `StatusNotifier` (fallback core `Systray`), custom `SysBattery` (`BAT n%` plus ` CHG`/` AC` from sysfs BAT0), and right-end 12 px `ShowDesktopStrip` (hover accent/hairline, click toggles that bar screen's Win+D; T76d). Taskbar internal windows are restacked above eligible normal/floating/kept-above windows and desktop but below focused fullscreen/scratchpad (T78b). Bar is 38 px bottom, visible (`reserve=False`), no automatic idle locker. TaskList shows its screen's current group only; right-clicking a task icon opens a PopupMenu (Minimize, Maximize toggle, Keep above toggle, Close, Close all, and Launch when a matching dock pattern exists; safe no-op if qtile-extras `PopupMenu` is unavailable). DockWidget clicks (T61): left click activates/restores; middle-click or Ctrl+Left-click on a window/application item closes all windows in that bar screen's current group (`_cancel_item_windows`/`_close_all_taskbar_windows`); right-click opens the DockWidget context menu; wheel 4/5 adjusts volume. Dock hover over a task item waits 0.5 s and shows a 200×120 window preview above the dock using cached switcher thumbnails (icon/glyph fallback; disabled safely if `switcher.py` or the preview toolkit is unavailable); T72 live PASS 0.499 s, `_timer_ready=True`, no stuck popup. T86: paired workspaces normalize on ready/screen change, spawns route to the cursor monitor, taskbars restack on map (clicker/map-restack fixes), and `Alt+Shift+a/d/w/s` (+ arrows) moves cross-monitor by adjacency with `warp=False` (horizontal live; vertical offline-only).

## 5. Session actions: lock, power, logout, notifications, audio/brightness

**Lock / idle (updated 2026-12-15 — automatic idle lock removed):** `startup_once` in `config.py` starts no idle locker (the automatic xss-lock/slock startup was removed after an idle lock left a solid red screen requiring a reboot). Idle/DPMS must not auto-lock. Verify after login: `pgrep -a xss-lock; pgrep -a slock` should print nothing. `Super+L` is bound to `light-locker-command -l` (`config.py:3537`) and no locker runs by default, so the chord is inert until a locker is started. The power menu's Lock item calls `loginctl lock-session`, which only has an effect if a locker/handler is running; none is provisioned.
- Optional manual lock (only if a locker is verified to unlock correctly on this host — slock caused the red-screen incident): start the verified locker and keep the existing `Super+L` spawn, or use another verified locker. Keep at most one lock owner and never add an automatic idle/startup locker. If slock is ever used manually, avoid `-l/--transfer-sleep-lock` (slock never closes `$XSS_SLEEP_LOCK_FD`, delaying lock until unlock).
- Optional path (only for GUI lid/battery management): `lxqt-powermanagement 2.5.0-1` (896,328 B) + `lxqt-globalkeys 2.5.0-1` (958,054 B). No `lxqt-session` dependency; start both `lxqt-powermanagement` and `lxqt-globalkeysd` manually in the Qtile `startup_once` hook (their autostart entries are `OnlyShowIn=LXQt`), needs session DBus. First run enables the idleness watcher and disables X screensaver/DPMS via `xcb_screensaver_suspend` and DPMS timeouts 0; leave it disabled (`enableIdlenessWatcher=false` in `~/.config/lxqt/lxqt-powermanagement.conf`) unless you intend it to own idle/lock. If you enable its lock path, set `[Screensaver] lock_command` in `~/.config/lxqt/lxqt.conf` to a verified locker (repo copy leaves `lock_command` unset/commented until a verified locker is chosen; liblxqt runs it via `QProcess::splitCommand`; default `xdg-screensaver lock`, `session.conf` overrides; idle action `-2` calls it). Configure via `lxqt-config-powermanagement` (module appears once the package is installed; lxqt-config reads `config.menu`). RSS unmeasured, not live-tested.
- `lxqt-config` is GUI-only and does not conflict with a locker; LightDM has no idle timer and `dm-tool lock` is unsuitable. Without lxqt-session, autostarts do not reapply; `lxqt-config-input --load-touchpad` remains in the Qtile startup hook, `lxqt-config-monitor -l` must **not** be added (see Monitor layout), and locale writes config only.

**Power/logout:** the in-config power menu is bound to `Super+x` (`Win+x`, `mod4+x` in `config.py`) and offers Lock, Suspend, Reboot, Power off and Log out; it needs qtile-extras `PopupMenu` and is undocumented as `Alt+Super+x` in the earlier brief (actual key is `Super+x` only). Equivalent CLI actions:
```bash
systemctl suspend            # suspend (polkit/logind; lid policy via systemd-logind/upower)
systemctl reboot
systemctl poweroff
qtile cmd-obj -o root -f shutdown   # logout/end the Qtile session
```
Power actions use the running polkit agent (`/usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1`, kept from D6); bare Qtile runs no XDG autostart, so it must be spawned by the startup hook (verify `pgrep -af polkit-gnome`). Lid/suspend defaults come from `systemd-logind`/`upower`, not XFCE (removed).

**Notifications (dunst):**
```bash
pgrep -a dunst
notify-send "Test" "Notifications work"
busctl --user list | grep org.freedesktop.Notifications   # exactly one owner
```
Qtile's internal error notifications also go through `org.freedesktop.Notifications`; Qtile's own `Notify` widget must stay disabled (single owner). If dunst is not running: spawn `dunst` via the startup hook or `dunst &` for a one-off.

**Audio / brightness:**
```bash
pactl info
pactl get-sink-volume @DEFAULT_SINK@
pactl set-sink-volume @DEFAULT_SINK@ +5%     # XF86AudioRaiseVolume/Lower use osd.py ±5%; verify display_kb
pavucontrol &                                 # if installed
brightnessctl --list
brightnessctl set 10%                         # requires user in video group; add then relogin
```
The bar's `DockWidget` volume item shows plain `Vol`/`Mute`; wheel adjusts `pactl set-sink-volume @DEFAULT_SINK@ ±2%`, central/left click toggles mute, and right click opens the context menu. Core Qtile extras `PulseVolume` is not usable without AUR `python-pulsectl-asyncio` (not allowed); `DockWidget` stays inert when `pactl`/PipeWire is unavailable.

**OSD (T25, wired T30):** `osd.py` provides `show_volume()` / `show_brightness()` popups (240×76, warm tokens, ~1.5 s auto-close) using qtile-extras `PopupRelativeLayout` (the only OSD window; no standalone X11 fallback). `config.py` binds `XF86AudioRaiseVolume` / `XF86AudioLowerVolume` (±5), `XF86AudioMute` (toggles `pactl set-sink-mute @DEFAULT_SINK@ toggle`, else `wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle`, then refreshes the OSD at delta 0), `XF86MonBrightnessUp` / `XF86MonBrightnessDown` (±5); handlers guard an unavailable `osd.py` and log failures. Volume reads/changes via `pactl`, falling back to `wpctl`; brightness writes `/sys/class/backlight/<dev>/brightness` (root-owned, so needs `video` group/udev write rules) and falls back to `brightnessctl` when sysfs is not writable. Offline check: `python3 osd.py --self-test`; copy to `~/.config/qtile/osd.py` via `scripts/deploy.sh`.

**Rofi unified launcher / quick actions (T20/T21/T74):** `Win+R` opens `rofi -show combi` (`combi-modes: "powertoys-run,drun,window,files"`); `powertoys-run.sh` is the first submode and delegates to `quick-actions.sh` with `ROFI_POWERTOYS_COMBI=1`, while empty queries show apps/windows/files; `Ctrl+Tab` cycles all modes (`combi,drun,run,files,quick-actions,window,powertoys-run`). `quick-actions.sh`: `= EXPR` evaluates arithmetic via Python 3 `ast` (no `eval`; `+ - * / // % **` and unary signs; limits 200-char input, exponent 1000, 10 000-bit result), `> CMD` runs a shell command only after the confirm row, `? QUERY`/`web QUERY` opens DuckDuckGo, `http(s)://…` opens the URL, uuid/hash/base64 generators and `service` systemd lookup are available, and other text searches files via `fd`/`fdfind` or `plocate`/`locate`, falling back to `files.sh` (empty input lists files). `python3` is required; `xdg-open` (`xdg-utils`) is needed for web/URL rows (a visible unavailable row is shown if missing). No plugins (`rofi-calc`/`rofi-emoji`) are installed.

**lxqt-config (config center):**
```bash
lxqt-config                      # main menu (also lxqt-config-appearance/-brightness/-file-associations/-input/-locale/-monitor)
lxqt-config-input --load-touchpad
```
Works without `lxqt-session`. Appearance writes `~/.config/lxqt/lxqt.conf` + GTK settings; monitor layout is **not** loaded from `lxqt-config-monitor` (see Monitor layout); `xsettingsd` is started once by the Qtile startup hook as the single GTK bridge (do not let `lxqt-config-appearance` spawn a second); Qt apps need `lxqt-qtplugin` and `QT_QPA_PLATFORMTHEME=lxqt` in `~/.xprofile` (or pick qt6ct instead, not both). Locale module is ineffective without lxqt-session — set `LANG` in `~/.xprofile`. **Verify** each module opens/persists in a bare Qtile session; do not promise modules not shipped.

**Desktop/file manager:**
```bash
pgrep -a thunar
thunar /path/to/dir &
```
Use `default/settings.conf` unless launching with `--profile=lxqt` (README note). `scripts/desktop-shortcuts.sh` creates standard desktop shortcuts (`file-manager`, `terminal`, `app-launcher`, optional `text-editor`) in `$XDG_DESKTOP_DIR`/user-dirs or `~/Desktop`; `--dry-run` previews, `--force` overwrites differing files, and it never elevates privileges.

## 6. Startup hook / autostart ownership

`startup_once` in `config.py` launches the remaining session daemons once with `subprocess.Popen(..., start_new_session=True)`: polkit-gnome agent (if present), `xsettingsd` (single GTK bridge owner), plus `lxqt-config-input --load-touchpad` (without lxqt-session autostarts do not reapply; locale writes config only). The heavy daemons `picom --config ~/.config/picom/picom.conf`, `dunst` and the `feh` wallpaper are started from `~/.xprofile` instead (each guarded by `command -v`). `lxqt-config-monitor -l` is deliberately absent: display layout is applied once from `~/.xprofile` by `scripts/session-xrandr.sh`. No `xss-lock`/`slock` autostart is launched (removed 2026-12-15 to stop unexpected idle red-screen locks); optional `lxqt-powermanagement` + `lxqt-globalkeysd` only if that path is chosen and its idle lock disabled until a locker is verified. Keep exactly one instance of each; no XFCE components (`xfsettingsd`, `xfce4-notifyd`, `xfconf`, `xfce4-power-manager`, `xflock4`, `xfce4-screensaver` are removed). `lxqt-config` itself is launched on demand.

### Monitor layout / laptop panel

- **Owner:** `configs/xprofile` runs `~/.config/qtile/scripts/session-xrandr.sh` once at X login (before `qtile start`). The script makes `HDMI-2` primary at `0x0` and disables the laptop panel `eDP-1`; if `HDMI-2` is not connected it leaves the existing layout untouched (so undocked sessions keep the panel). It uses the `xrandr` CLI when present, otherwise `python3` + `xcffib` (no `xrandr` package required). Immediately after, `configs/xprofile` runs `scripts/apply-layout.sh` to restore the dual layout (`HDMI-*` primary at `0x0`, `eDP-*` 1920x1080 at `1920x0`, root 3840x1080): it waits up to 15 s for both outputs to be connected, validates that `1920x1080` is advertised per output, applies both in one `xrandr` call (never half-applies), verifies the result, retries once, and appends every result to `~/.local/state/qtile-layout.log` (exit 0 only when verified).
- **Why the raw line was not enough:** the previous one-line `xrandr ... && xrandr --output ...` chain had no logging, no output/mode validation and no retry: when an output was not ready it failed silently and left the boot indistinguishable from a good one. `apply-layout.sh` fixes that; test it with `scripts/apply-layout.sh` after scrambling (`xrandr --output eDP-1 --off`, `xrandr --output HDMI-2 --mode 1280x720 --pos 300x200`).
- **Remaining revert causes fixed:** (1) `lxqt-config-monitor -l` previously replayed the saved `~/.config/lxqt/lxqt-config-monitor.conf` layout (eDP-1 enabled at `0,0`, HDMI-2 at `1920,0`) from live `config.py`/`startup_once` or an autostart desktop entry written when saving the GUI config. (2) The `xcffib` fallback passed `config_timestamp` as the RandR request timestamp and never checked `SetCrtcConfig` reply status; the server silently rejected it with `InvalidTime`, so even a deployed script was a no-op. The script now re-reads `GetScreenResources` timestamps before each change, checks `status`, re-reads eDP-1 state after enabling HDMI-2, and verifies `GetOutputPrimary`.
- **Do not fight the session:** never add `lxqt-config-monitor -l` to `config.py`, `~/.xprofile`, or `~/.config/autostart/`. Saving a layout in the `lxqt-config-monitor` GUI writes a `lxqt-config-monitor-autostart.desktop` entry (the GUI regenerated it on 2026-12-20 02:21 even though the deployed entry was a `Hidden=true` stub) and it also saves layouts that RandR rejects (the GUI itself logged `could not resize the screen to QSize(3840, 1080) error 8` / `RandR rejected the configuration`). Both LXQt autostart entries (monitor and touchpad) were moved to `~/.config/autostart-disabled/`; the touchpad settings still load from the Qtile startup hook (`lxqt-config-input --load-touchpad`). Check again after using the GUI:
  ```bash
  ls ~/.config/autostart/   # should not list lxqt-config-*-autostart.desktop again
  # optional: clear saved GUI layouts so nothing replays them
  rm -f ~/.config/lxqt/lxqt-config-monitor.conf
  ```
  To change the target layout, edit `scripts/session-xrandr.sh` (dock/undock) and `scripts/apply-layout.sh` (final dual layout), not the GUI's saved config. Verify after login with `pgrep -af lxqt-config-monitor` (empty), `xrandr --query` (root 3840x1080; HDMI-2 primary at `0x0`; eDP-1 at `1920x0`) and `cat ~/.local/state/qtile-layout.log`; `scripts/verify-config.sh` checks the scripts' offline branches without touching the live display.


### Network (T98/T145b, 2026-12-16)

**Default: NetworkManager** (T145b): `NetworkManager` is the active network stack with `enp0s31f6` connected; `wlan0` is managed by NetworkManager (Wi-Fi radio on). `systemd-networkd` no longer manages the interfaces (its unit may still be running; NetworkManager owns `en*`/`wl*`), and `iwd` is still installed (and running) but is not the Wi-Fi backend (kept for now; do not remove without a separate task). `lxqt-config` has no network module. Qtile's startup hook starts no network daemon.

The bar network widget (`SysNetwork`) still draws sysfs link state; left-click opens the `nmcli`-driven flyout (T145b): primary device/state, per-device rows, IPv4/IPv6, Wi-Fi SSID/signal when connected, and action rows (toggle the Wi-Fi radio, connect/disconnect a wired device, open `nm-connection-editor` when installed). The volume, battery and network flyouts share the `Flyout` base (T156-T159): rows are named dicts laid out by name, `_active_flyout` is the single open-flyout registry (cross-close only through `_close_active_flyout`, no per-flyout sibling code), and poll timers run only while open (volume 1 s, network 2 s; battery is event-driven). The network flyout never runs `sudo`: a missing tool is reported in the flyout, not installed.

**Rollback to systemd-networkd:** stop/disable NetworkManager, re-enable/start `systemd-networkd` (and `iwd` if Wi-Fi via iwd is wanted), verify `ip route`/`resolvectl`; never run both on the same interface.

## 7. Deployment, automated harness, and known limitations

**Deploy** (from repo root; dry-run default):

```bash
scripts/deploy.sh                 # show planned backup/copy operations
scripts/deploy.sh --apply         # back up overwritten targets, then copy
scripts/deploy-reload.sh --apply  # validate, deploy, reload Qtile, restart helpers
scripts/deploy-reload.sh --rollback [BACKUP_DIR] --apply  # restore a backup
```

- `scripts/deploy.sh` plans **48 mapped files**: 8 modules (`config.py`, `dock.py`, `switcher.py`, `workspaces.py`, `thumbnails.py`, `osd.py`, `mouse_spotlight.py`, `screen_ruler.py`) + the 10-file `ui/` package → `~/.config/qtile/`, 15 files from `scripts/` → `~/.config/qtile/scripts/` (skips `__pycache__/`/`*.pyc`), and 15 config files from `configs/{picom,dunst,kitty,rofi,gtk-3.0,lxqt,fontconfig,xsettingsd}/` → `~/.config/<name>/` plus `configs/xprofile` → `~/.xprofile`. `configs/gtk-3.0/` is mapped recursively (T10). `configs/dmrc` is a manual template and is **never** copied; dry-run reports the mapped file count (plus any untracked local scripts present) and missing source paths. Backups go to `~/.config/qtile-backups/<timestamp>/`; packages, LightDM, system paths and sudo are never touched.
- `scripts/deploy-reload.sh` runs `verify-config.sh` and `qtile check` first, then deploys, reloads Qtile over IPC and restarts running `picom`.

**Harness**:

- `scripts/verify-config.sh` — compiles `config.py`, `dock.py`, `switcher.py`, `osd.py` with a temp pycache; runs `bash -n` on the shipped shell scripts; runs offline fake-`xrandr` branch tests for `session-xrandr.sh` (connected applies layout, disconnected does nothing, failed query falls back to python, xcffib timestamp/status hardening tokens) and checks the guarded `configs/xprofile` hook; checks rofi modes include `quick-actions` and `deploy.sh` maps `osd.py`; runs `qtile check` when available; scans `config.py` + `configs/` for forbidden legacy-desktop references; validates kitty, rofi, picom (main + xrender), dunst (isolated dbus-run-session) and gtk `settings.ini`; reports missing companions; exits 0/1.
- `scripts/run-checks.sh [--behavior]` / `scripts/checks.py` — syntax/static checks plus live checks (`ipc`, `processes`, `screens` incl. mapped/`map_state=2` per screen, `groups`, `battery` SysBattery/BAT0, `font`, `desktop` union geometry); optional mutating behavior checks (`behavior.alt_tab_popup` 4×3 grid, `win_d`, `alt_m_minimize`, `workspace_switch`, `altsnap_desktop_drag`). Options include `--json`, `--md`, `--out-dir`, `--behavior`, `--self-test`, `--ipc-retries`, `--ipc-retry-delay`; writes `report.json`/`report.md`/`evidence/`.
- `scripts/qtile-probe.py` — read-only JSON probe via Qtile IPC/`xcffib.randr`/`pgrep`: screens, bars (mapped/map_state/internal window), groups, windows, battery widget texts, process counts; clean error exit without DISPLAY/IPC.
- `scripts/capture.sh OUTDIR [--window]` — screenshot (legacy helper; may be absent and then warns/exits 1) plus `qtile-probe.py` JSON, `ps` snapshot and `xprop -root` into `OUTDIR`.
- `scripts/visual-smoke.sh OUTDIR [--dry-run]` — captures 6 stages (`v5-dock-hover.png`, `preview.png`, `v7-rofi.png`, `v9-alt-tab.png`, `v12-dunst.png`, `task-view.png`) plus `manifest.txt` with `OK`/`SKIP`/`FAIL` per stage; `task-view` sends `Super+Tab`/Escape; needs a running X11 session, screenshot tool and xdotool or ctypes X11/XTest input; cleans up temp state. Does not replace T16 V1–V14 measurements.
- `scripts/desktop-shortcuts.sh [--dry-run|--force]` — writes standard desktop `.desktop` shortcuts (no elevation). `python3 osd.py --self-test` exercises the OSD offscreen.
- `scripts/qtile-acceptance` — read-only helper; its process count line still includes the legacy `xss-lock` name, which is expected to be 0 after T14.

**Known limitations**:

- **No native titlebars/buttons**: Qtile is borderless; only CSD apps draw their own controls. This is accepted (V13 LIMIT), not a bug to "fix" with Qtile decorations.
- **picom blur FPS/tearing unmeasured** on the Intel HD 520; validate on a real login (nested X is invalid for GPU/FPS/RAM numbers), and use the xrender fallback if needed.
- **V1–V14 visual measurements** are recorded in [VISUAL_PARITY.md](VISUAL_PARITY.md) §3 from T16/T48/T72 captures (V5 PASS T72, V8 PASS T48/T72, V10 accepted LIMIT T79/T70); runtime checks here remain **verify**.
- No automatic idle lock/locker (T14); `Super+L` spawns `light-locker-command -l` but is inert unless a verified locker runs, and optional manual lock only with a verified locker. Rofi rasi limits (no left accent stripe / no two-line subtitles) and 6 px outer gap remain accepted limits.
- **Task view / hover preview / TaskList menu limits**: TaskList and DockWidget show only their screen's current group (no cross-workspace taskbar); `Alt+Tab` is limited to the cursor monitor's current group while `Win+Alt+Tab` gives the all-monitor union and `TaskView` remains static all-window capped at 12 windows (4×3); hover previews depend on cached XComposite thumbnails and fall back to icon/glyph (or disable) when preview toolkit/`switcher.py` is unavailable; the TaskList right-click menu needs qtile-extras `PopupMenu` and is a no-op without it. T72 live hover-preview PASS is recorded in VISUAL_PARITY §3; task-view live visual capture is not claimed here.
- **OSD limits**: brightness sysfs writes need `video` group/udev permissions, otherwise `brightnessctl`; volume falls back to `wpctl` when `pactl` is absent. GTK CSS applies to new GTK 3 apps only after deploy; `capture.sh` still depends on an optional legacy screenshot helper.

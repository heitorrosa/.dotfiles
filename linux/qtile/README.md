# Qtile X11 desktop (Arch, T470s) — GlazeWM-style stack

Documentation source-of-truth for the chosen lean X11 setup: **Qtile 0.37.1 X11 + qtile-extras 0.37.1 (AUR, only AUR package) + picom 13 + pcmanfm-qt 2.5.0 + kitty + dunst + lxqt-config** on Arch rolling / LightDM. XFCE is removed once Qtile is verified; no other AUR packages; code-first config.

> **Status (docs snapshot 2026-12-15):** these files describe the target state and exact commands. Nothing here is installed by reading the docs; version pins and host facts were checked 2026-12-15 and must be re-verified with `pacman -Si` / `pacman -Q` before changes. Marked **verify** items need a live Qtile session.

## Stack at a glance

| Role | Component | Package source |
|---|---|---|
| Window manager / bar | Qtile 0.37.1-1 (X11) | official `extra` |
| Extra widgets/popups | qtile-extras 0.37.1-1 | AUR (only AUR package; never `qtile-extras-git`) |
| Compositor | picom 13-2 | official `extra` |
| Desktop + file manager | pcmanfm-qt 2.5.0-1 | official `extra` |
| Terminal | kitty 0.51.1-1 | official `extra` (replaces qterminal) |
| Launcher / Win+R drun | rofi 2.1.2-1 | official `extra` |
| Notifications | dunst 1.13.2-3 | official `extra` (single notification owner) |
| Settings center | lxqt-config 2.5.1-1 + lxqt-qtplugin 2.5.0-2 | official `extra` |
| Volume/brightness | pactl/pavucontrol, brightnessctl 0.5.1-3 | official `extra` |
| Screen lock | Manual only: `Super+L` spawns `light-locker-command -l` (no locker auto-started; T14 removed xss-lock/slock startup); optional lxqt-powermanagement 2.5.0-1 | optional official `extra` — see [OPERATIONS.md](docs/OPERATIONS.md) |
| Session | LightDM 1.33.1-1, `~/.dmrc` Session=qtile | existing / verify |

## Docs index

| Doc | What it covers |
|---|---|
| [INSTALL.md](docs/INSTALL.md) | Package install, qtile-extras AUR build, lxqt-config, phased install before XFCE cleanup |
| [CLEANUP.md](docs/CLEANUP.md) | XFCE package removal audit, dry-run, rollback, post-cleanup gates |
| [DOTFILES_MAPPING.md](docs/DOTFILES_MAPPING.md) | Windows GlazeWM/PowerToys/Windhawk preferences → Qtile implementation map |
| [VISUAL_SPEC.md](docs/VISUAL_SPEC.md) | Screenshot analysis, design tokens, bar/picom/pcmanfm-qt/kitty/dunst/rofi styling |
| [OPERATIONS.md](docs/OPERATIONS.md) | File map, CLI, reload/restart, inspect state, keymap cheat sheet, session actions |
| [MAINTENANCE.md](docs/MAINTENANCE.md) | Rolling updates, qtile-extras rebuild, picom migration, Python/LightDM updates, backups, core-widget fallback |
| [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Symptom → diagnosis → fix matrix (default config, extras, DBus, notifications, desktop, minimize, Alt+Tab, Win+D, picom, tray, permissions, LightDM) |
| [REFERENCE.md](docs/REFERENCE.md) | Exact versions, CLI/API/keymap names, source URLs + fetch dates, EWMH/upstream gaps |
| [VERIFICATION.md](docs/VERIFICATION.md) | Preflight/cleanup gates, safe tests, acceptance checklist, 3×60 s PSS protocol, rescue TTY/rollback |

## Repo layout

This tree is the source of truth; `scripts/deploy.sh` copies the 47 mapped config and helper-script files into place (`bash scripts/deploy.sh` dry-run prints `47 file(s) planned`) (dry-run by default, `--apply` copies with backups under `~/.config/qtile-backups/<timestamp>`). See [scripts/README.md](scripts/README.md).

| Repo path | Target home path |
|---|---|
| [config.py](config.py) | `~/.config/qtile/config.py` |
| [dock.py](dock.py) | `~/.config/qtile/dock.py` |
| [switcher.py](switcher.py) | `~/.config/qtile/switcher.py` |
| [workspaces.py](workspaces.py) | `~/.config/qtile/workspaces.py` |
| [thumbnails.py](thumbnails.py) | `~/.config/qtile/thumbnails.py` |
| [ui/](ui/) | `~/.config/qtile/ui/` (`flyout`, `geometry`, `menus`, `previews`, `tray`, `volume`, `battery`, `network`) |
| [osd.py](osd.py) | `~/.config/qtile/osd.py` |
| [mouse_spotlight.py](mouse_spotlight.py) | `~/.config/qtile/mouse_spotlight.py` |
| [screen_ruler.py](screen_ruler.py) | `~/.config/qtile/screen_ruler.py` |
| [configs/pcmanfm-qt/](configs/pcmanfm-qt/) | `~/.config/pcmanfm-qt/` (`default/settings.conf`) |
| [configs/picom/](configs/picom/) | `~/.config/picom/` (`picom.conf`, fallback `picom-xrender.conf`) |
| [configs/dunst/](configs/dunst/) | `~/.config/dunst/` (`dunstrc`) |
| [configs/kitty/](configs/kitty/) | `~/.config/kitty/` (`kitty.conf`) |
| [configs/rofi/](configs/rofi/) | `~/.config/rofi/` (`config.rasi`, `scripts/`) |
| [configs/gtk-3.0/](configs/gtk-3.0/) | `~/.config/gtk-3.0/` (`gtk.css`, `settings.ini`, `bookmarks`) |
| [configs/lxqt/](configs/lxqt/) | `~/.config/lxqt/` |
| [configs/fontconfig/](configs/fontconfig/) | `~/.config/fontconfig/` |
| [configs/xsettingsd/](configs/xsettingsd/) | `~/.config/xsettingsd/` (`xsettingsd.conf`) |
| [configs/xprofile](configs/xprofile) | `~/.xprofile` |
| [configs/dmrc](configs/dmrc) | `~/.dmrc` (manual template; not copied by `deploy.sh`) |
| [scripts/](scripts/) | `~/.config/qtile/scripts/` (deployed helper scripts: `deploy*.sh`, `verify-config.sh`, `visual-smoke.sh`, `desktop-shortcuts.sh`, `qtile-acceptance`, `setup-qtile-extras.sh`, etc.) |
| [docs/](docs/) | Runbooks/reference only, not deployed |

Session selection (`~/.dmrc`), packages and LightDM stay manual — see [INSTALL.md](docs/INSTALL.md) and [OPERATIONS.md](docs/OPERATIONS.md); `scripts/deploy.sh` never touches them and never runs sudo.

## Quick safety rules

- **Validate before reload:** `python3 -m py_compile ~/.config/qtile/config.py && qtile check -c ~/.config/qtile/config.py` then `qtile cmd-obj -o root -f reload_config`.
- **Config error behavior:** on first start with no valid config Qtile falls back to built-in defaults; `reload_config` and `restart` log the error, notify, and **abort, keeping the running config**. Fix the file and re-check; a broken file on disk only bites at the next fresh start.
- **Logs:** `$XDG_DATA_HOME/qtile/qtile.log`, else `~/.local/share/qtile/qtile.log`; picom at `~/.cache/picom.log`; session at `~/.xsession-errors`; `journalctl -b -u lightdm`.
- **Install first, remove XFCE last:** never remove XFCE packages until a real Qtile login and the acceptance checks pass. Once XFCE is gone, rescue is a TTY (`Ctrl+Alt+F2`), not the greeter — see [VERIFICATION.md](docs/VERIFICATION.md).
- **Don't claim files installed:** the dotfiles tree is the source; copy layout from [OPERATIONS.md](docs/OPERATIONS.md).
- **Layout and window switching (T52–T54, 2026-12-15):** default layout is alternating `Bsp` (`fair=False, ratio=1.0, lower_right=True, grow_amount=2, margin=6, border_width=0`); `Alt+v` toggles split direction and `Alt+u/p/i/o` resize the active split ratio ±2 clamped 5–95. `Alt+Tab` is filtered to the active screen's current workspace including the focused window; `Win+Tab` remains all-window. Each screen's `DockWidget` taskbar shows that screen's current workspace only (focused window included) — see [OPERATIONS.md](docs/OPERATIONS.md) and [REFERENCE.md](docs/REFERENCE.md).
- **Lock/power (T14 2026-12-15):** no automatic locker or idle lock is configured; `startup_once` starts no xss-lock/slock (removed after an idle red-screen lock). `Super+L` is bound to `light-locker-command -l` (`config.py:3537`) and does nothing unless a locker is running; the power menu's Lock calls `loginctl lock-session` and likewise needs a running locker. `lxqt-powermanagement` is optional only for GUI lid/battery management (start `lxqt-powermanagement` + `lxqt-globalkeysd`; leave `enableIdlenessWatcher=false` unless it owns idle/lock) — see [OPERATIONS.md](docs/OPERATIONS.md).

## pcmanfm-qt profile path (resolved)

D2's snippet used `~/.config/pcmanfm-qt/lxqt/settings.conf`, while D6 uses `~/.config/pcmanfm-qt/default/settings.conf`. Upstream `pcmanfm-qt` 2.5.0 sets profile `default` unless started with `--profile=<name>`; the LXQt session explicitly passes `--profile=lxqt`. Under bare Qtile autostart (`pcmanfm-qt --desktop`, no `--profile`) the correct path is **`~/.config/pcmanfm-qt/default/settings.conf`**. If the config is placed under `lxqt/`, launch with `--profile=lxqt` or move it to `default/`. Source verified 2026-12-15 (lxqt/pcmanfm-qt 2.5.0 `application.cpp`, LXQt wiki).

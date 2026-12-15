# Qtile repo helper scripts

Executable helper scripts for the Qtile config tree. `scripts/deploy.sh` deploys them
to `~/.config/qtile/scripts/` along with the top-level `config.py`, `dock.py`,
`switcher.py` and `osd.py` (dry-run default; only copies after an explicit `--apply`). None of them
install packages, edit LightDM/`~/.dmrc`, or change system files.

| Script | Purpose |
|---|---|
| `deploy.sh` | Dry-run by default; `--apply` copies repo configs/scripts into `$HOME`, backing up overwritten files to `~/.config/qtile-backups/<timestamp>/`. Maps `config.py`/`dock.py`/`switcher.py`/`osd.py` → `~/.config/qtile/`, `scripts/` → `~/.config/qtile/scripts/`, `configs/{pcmanfm-qt,picom,dunst,kitty,rofi,gtk-3.0,lxqt,xsettingsd}/` → `~/.config/<name>/`, `configs/xprofile` → `~/.xprofile`; `configs/dmrc` manual only. |
| `verify-config.sh` | Static config checks: `python3 -m py_compile config.py dock.py switcher.py osd.py` (temp pycache), `bash -n` on `scripts/visual-smoke.sh`, `scripts/desktop-shortcuts.sh`, `configs/rofi/scripts/quick-actions.sh`, `configs/rofi/scripts/files.sh`, rofi modes include `quick-actions`, deploy maps `osd.py`, `qtile check` when installed, forbidden legacy-desktop reference scan over `config.py` + `configs/`, kitty/rofi/picom/dunst/gtk `settings.ini` validation, missing companion-file report. |
| `qtile-acceptance` | Read-only session helper: process counts, key inspection commands, PSS/RSS summary. |
| `setup-qtile-extras.sh` | Signed AUR build sequence for `qtile-extras` (only AUR package): clone/update, PKGBUILD review, `.SRCINFO` diff, `makepkg --verifysource`, `makepkg -si`. |
| `qtile-probe.py` | Read-only JSON probe using Qtile IPC (`libqtile`), `xcffib.randr`, and `pgrep`: screens/RandR geometry, groups/screen mapping, windows, bar geometry with mapped/`map_state`, widgets, `battery_widgets`, process counts. Fails cleanly without `DISPLAY`/IPC. |
| `capture.sh` | Timestamped screenshot via a legacy screenshot helper (may be absent after cleanup; then warns/exits 1 — use `visual-smoke.sh` or another screenshot tool) plus `qtile-probe.py` JSON, `ps` snapshot, and `xprop -root` output into `OUTDIR`. `--window` captures the active window. |
| `visual-smoke.sh` | Targeted visual-smoke evidence capture (T19): `scripts/visual-smoke.sh OUTDIR [--dry-run]` captures `v5-dock-hover.png`, `v7-rofi.png`, `v9-alt-tab.png`, `v12-dunst.png` and writes `manifest.txt` (TSV status per item; missing tools/states are `SKIP`/`FAIL`, never crashes silently). `--dry-run` prints planned actions/tool availability without touching the session. Needs a running Qtile session plus a screenshot tool and input injection (xdotool or python3 ctypes X11/XTest); cleans up temporary windows, notifications, rofi, pointer and held keys on exit. Does **not** replace T16's V1–V14 measurements. |
| `desktop-shortcuts.sh` | Creates standard desktop `.desktop` shortcuts (T22) in `$XDG_DESKTOP_DIR`/user-dirs.dirs or `~/Desktop`: `file-manager.desktop` (`pcmanfm-qt`), `terminal.desktop` (`kitty`), `app-launcher.desktop` (`rofi -show drun`), and optional `text-editor.desktop` when mousepad/featherpad/xed/gedit/kate/leafpad/l3afpad/geany is installed. Applies by default; `--dry-run` previews, `--force` replaces differing existing files, otherwise differing existing shortcuts are left untouched. Never elevates privileges. |
| `deploy-reload.sh` | Validated deploy/reload/rollback: runs `verify-config.sh` + `qtile check`, **stops `pcmanfm-qt` before copying** so its exit save cannot overwrite fresh settings (T10), calls `deploy.sh --apply`, reloads Qtile over IPC, restarts running `picom`/`pcmanfm-qt`. Dry-run default; rollback from latest/selected backup uses the same stop-before-copy guard. |
| `checks.py` / `run-checks.sh` | Automated acceptance checks emitting `report.json` + `report.md` with evidence paths; exit 1 on failure. Checks `syntax/ipc/processes/screens/groups/battery/font/desktop` plus opt-in `--behavior` (Alt+Tab grid, Win+D, Alt+m, workspace switch, AltSnap desktop/tiled drag). Supports `--self-test`. |

## Automated harness usage

```bash
# Read-only probe (JSON to stdout; clear error exit when DISPLAY/IPC unavailable)
scripts/qtile-probe.py
python3 scripts/qtile-probe.py > /tmp/qtile-probe.json

# Snapshot screenshot + probe + processes + xprop root
scripts/capture.sh /tmp/qtile-capture
scripts/capture.sh /tmp/qtile-capture --window

# Visual smoke evidence (V5/V7/V9/V12) + manifest; --dry-run touches nothing
scripts/visual-smoke.sh /tmp/qtile-smoke --dry-run
scripts/visual-smoke.sh /tmp/qtile-smoke

# Desktop shortcuts (applies by default; --dry-run previews; --force overwrites differences)
scripts/desktop-shortcuts.sh --dry-run
scripts/desktop-shortcuts.sh

# Deploy/reload loop (dry-run default; --apply changes session)
scripts/deploy-reload.sh
scripts/deploy-reload.sh --apply
scripts/deploy-reload.sh --rollback                 # latest backup, dry-run
scripts/deploy-reload.sh --rollback --apply
scripts/deploy-reload.sh --rollback ~/.config/qtile-backups/<stamp> --apply

# Acceptance checks (syntax/static checks always; live checks skipped if DISPLAY unset)
scripts/run-checks.sh
scripts/run-checks.sh --json /tmp/qtile-report/report.json
scripts/run-checks.sh --behavior                    # opt-in mutating behavior checks
scripts/run-checks.sh --behavior --out-dir /tmp/qtile-checks
```

`checks.py` options: `--json PATH` (default `<outdir>/report.json`), `--md PATH`,
`--out-dir DIR` (default `$XDG_STATE_HOME/qtile-checks/<timestamp>`, falling
back to `~/.local/state/qtile-checks/<timestamp>`), `--ipc-retries N`
(default 3), `--ipc-retry-delay SEC` (default 5), `--behavior`, `--self-test`.
Evidence files (`evidence/`) sit beside the report by default. `scripts/checks.py
--self-test` runs offline fake-fixture checks for desktop union, bar mapping, battery
and Alt+Tab grid logic without touching the session.

### Check matrix

| Check | Mode | What it verifies |
|---|---|---|
| `syntax` | always | `verify-config.sh` passes (`py_compile`, `qtile check`, forbidden-reference scan). |
| `ipc` | live | `qtile cmd-obj -o root -f status` returns `OK` (with retries for reload races). |
| `processes` | live | Exactly one `qtile`, `picom`, `dunst`, `pcmanfm-qt`, `xsettingsd`. |
| `screens` | live | Qtile screen count equals RandR monitor count; exactly one 38px bottom bar per screen with matching width/internal window and mapped/`map_state=2` state. |
| `groups` | live | Group set is exactly `1`..`9` plus `parsec`. |
| `battery` | live | `upower -d` lists `BAT0`; config uses `SysBattery` (reads sysfs `/sys/class/power_supply/BAT0/{capacity,status}`) and bar `battery_widgets` texts show `BAT n%` (+ ` CHG`/` AC`); no `UPowerWidget` dependency. |
| `font` | live | `fc-match "JetBrainsMono Nerd Font"` resolves JetBrains Mono. |
| `desktop` | live | Desktop window has `wm_type=desktop`, `_NET_WM_STATE_BELOW`, `can_steal_focus=False`, and geometry covers the monitor union, plus `xprop -id` evidence. |
| `behavior.alt_tab_popup` | `--behavior` | Alt+Tab creates 4×3 thumbnail-grid popup internal window (cached last-good thumbnails per wid, T12), captures screenshot evidence, commits after ~0.6s. |
| `behavior.win_d` | `--behavior` | Win+D minimizes group windows and restores them; desktop window unchanged. |
| `behavior.alt_m_minimize` | `--behavior` | Alt+m toggles current window minimized state. |
| `behavior.workspace_switch` | `--behavior` | Alt+<group> switches workspace without changing group/screen/window screen mappings. |
| `behavior.altsnap_desktop_drag` | `--behavior` | XTEST Alt+Button1 drag on uncovered desktop does not move/resize the desktop window. |
| `behavior.altsnap_tiled_drag` | `--behavior` | XTEST Alt+Button1 swaps two tiled windows while keeping them tiled, Alt+Button3 clamps Bsp split ratio within 5-95, desktop stays unchanged, and floating move/resize still work. |

Default checks are read-only. Behavior checks send real key/pointer input via
`libqtile` `simulate_keypress` and `xcffib.xtest`; they snapshot and restore
focus, group, minimized state, pointer position, and desktop geometry where
possible, and skip when prerequisites are missing (e.g. fewer than two real
windows). They are skipped unless `--behavior` is passed. No `xdotool`,
`wmctrl`, `jq`, or `PIL` is used.

## Usage and safety notes

### deploy.sh

```bash
scripts/deploy.sh            # dry-run: prints planned backup/copy ops only
scripts/deploy.sh --apply    # copies files; backs up existing targets first
```

Mapping: `config.py`/`dock.py`/`switcher.py`/`osd.py` → `~/.config/qtile/`; `scripts/` →
`~/.config/qtile/scripts/`; `configs/{pcmanfm-qt,picom,dunst,kitty,rofi,gtk-3.0,lxqt,xsettingsd}/`
→ `~/.config/<name>/` (including `configs/gtk-3.0/` recursively, T10);
`configs/xprofile` → `~/.xprofile`. `configs/dmrc` is a manual template for `~/.dmrc` and is
**not** copied by `deploy.sh`; edit `~/.dmrc` manually per `docs/INSTALL.md` §4.
Plain `deploy.sh --apply` does not stop `pcmanfm-qt`; use `scripts/deploy-reload.sh --apply`
(or `--rollback [BACKUP_DIR] --apply`) which stops and waits for `pcmanfm-qt` **before** copying
so its exit save cannot overwrite fresh pcmanfm settings (T10).
- Missing repo sources are reported and skipped (the config tree may be added by
  other work); the script never deletes target files not present in the repo.
- Backups live at `~/.config/qtile-backups/<timestamp>/<relative target path>`
  and are only created when an existing target is overwritten.
- **Not touched by design:** packages, LightDM, `~/.dmrc`, system paths, sudo.
  Session selection and package installs stay manual — see
  `docs/INSTALL.md` §4 and `docs/OPERATIONS.md`.
- Dry-run creates nothing (no target dirs, no backup dirs). Validate after
  applying with `scripts/verify-config.sh` and, in the live session,
  `qtile check -c ~/.config/qtile/config.py`.

### verify-config.sh

```bash
scripts/verify-config.sh
QTILE_REPO_ROOT=/path/to/qtile scripts/verify-config.sh   # test another tree
```

- Runs `python3 -m py_compile config.py dock.py switcher.py osd.py` using a temporary pycache
  prefix so the repo working tree stays clean; missing any of these four fails.
- Runs `bash -n` on `scripts/visual-smoke.sh`, `scripts/desktop-shortcuts.sh`,
  `configs/rofi/scripts/quick-actions.sh` and `configs/rofi/scripts/files.sh`.
- Fails unless `configs/rofi/config.rasi` modes include `quick-actions` and `scripts/deploy.sh`
  maps `osd.py`.
- Runs `qtile check -c config.py` only if `qtile` is on `PATH`; otherwise prints
  `SKIP` (run it on the host before reloading/restarting Qtile).
- Scans `config.py` and the whole `configs/` tree (including README/docs under `configs/`) for
  forbidden legacy-desktop references (`rg`, falling back to `grep`); any match fails. Keep
  historical legacy-desktop names out of `configs/` docs; put cleanup history in `docs/`.
- Validates companion configs: kitty, rofi (rasi), picom (main + xrender), dunst
  (isolated `dbus-run-session`), and gtk `settings.ini` (configparser).
- Lists expected companion files (including `dock.py`, `switcher.py`, `osd.py`, `scripts/`,
  `configs/gtk-3.0/gtk.css` and `configs/rofi/scripts/quick-actions.sh`); missing ones are
  warnings (reported count), not failures. Missing a required module, a failed compile/check/scan,
  or the rofi/deploy checks above exit 1.
- Exit codes: `0` pass, `1` failure. No system changes.

### qtile-acceptance

```bash
scripts/qtile-acceptance
```

- Read-only. Prints counts for `qtile`, `picom`, `dunst`, `xss-lock` (expected 0 after
  T14 removed automatic idle locking), `polkit-gnome`, `xsettingsd`, `pcmanfm-qt` (warns when a
  count is > 1), the key inspection commands to run in the live session, and a per-process
  PSS/RSS summary (reads `/proc/<pid>/smaps_rollup` PSS with `ps` RSS fallback).
- Does not start/stop processes or touch configs. It is a reporting helper, not
  a pass/fail test; record the numbers with the `docs/VERIFICATION.md` checklist.

### setup-qtile-extras.sh

```bash
scripts/setup-qtile-extras.sh
```

- Refuses to run as root; requires `git` and `makepkg` (`base-devel`).
- Clones `https://aur.archlinux.org/qtile-extras.git` into `~/build/qtile-extras`
  (or updates an existing checkout with `git pull --ff-only`), prints the
  PKGBUILD, diffs `makepkg --printsrcinfo` against `.SRCINFO`, runs
  `makepkg --verifysource`, then `makepkg -si`.
- Never passes `--skipinteg`, `--skippgpcheck`, or `-d`. No sudo is invoked by
  the script itself; only `makepkg -si` prompts for sudo to install packages.
- Not live-tested in this repo-only lane; run on the host during Phase A.

## Deploy safety, harness and limitations

- `scripts/deploy-reload.sh --apply` is the safe live deploy: validates first, stops
  `pcmanfm-qt` before copying (T10), reloads Qtile IPC, restarts picom/pcmanfm;
  `--rollback [BACKUP_DIR] --apply` uses the same guard. Plain `deploy.sh --apply` does not
  stop `pcmanfm-qt`; stop it manually first or use `deploy-reload.sh`.
- `scripts/verify-config.sh` is the static gate; `scripts/checks.py --self-test` is offline;
  `scripts/run-checks.sh [--behavior]` is live and read-only by default. `scripts/visual-smoke.sh
  OUTDIR [--dry-run]` captures V5/V7/V9/V12 evidence and `manifest.txt`; it needs a running
  Qtile session, a screenshot tool and X11 input injection (`xdotool` or python3 ctypes
  X11/XTest), and skips unavailable states. `scripts/capture.sh` still depends on a legacy
  screenshot helper that may be absent after cleanup (failure warns and sets exit 1), so use
  `visual-smoke.sh` or another screenshot tool if it is absent.
- `osd.py` (repo root, deployed to `~/.config/qtile/osd.py`) is a standalone X11 volume/brightness
  OSD (240×76 warm popup, ~1.5 s auto-close, qtile-extras `PopupRelativeLayout` with a ctypes/libX11
  fallback). It is **not wired into `config.py` keybindings**; call `show_volume`/`show_brightness`
  from config or use the bar widget for volume. Volume uses `pactl` then `wpctl`; brightness writes
  `/sys/class/backlight/<dev>/brightness` then falls back to `brightnessctl`. Sysfs brightness is
  root-owned: grant write permission via `video` group/udev rules or rely on `brightnessctl`.
  Offline self-test: `python3 osd.py --self-test`.
- **V1–V14 visual measurements pending T16 capture** (criteria in `docs/VISUAL_PARITY.md`);
  known limitations: no native titlebars/buttons; picom blur FPS/tearing unmeasured on HD 520;
  no automatic idle locker (T14); `Win+Tab` task-view (`switcher.py`, static 12-window grid) is
  implemented but not wired in `config.py`; `osd.py` is standalone/unwired.

## Checks run on these scripts

- `bash -n` on the four shell scripts checked by `verify-config.sh` (`scripts/visual-smoke.sh`,
  `scripts/desktop-shortcuts.sh`, `configs/rofi/scripts/quick-actions.sh`,
  `configs/rofi/scripts/files.sh`).
- `scripts/desktop-shortcuts.sh --dry-run` exercised against a throwaway `HOME`; no real desktop
  shortcuts were written.
- `deploy.sh` dry-run and `--apply` exercised against a throwaway `HOME` only
  (no real home/system paths touched).
- No deployment or session changes were executed.

# Qtile X11 companion configs (templates)

These are repo templates derived from `docs/VISUAL_SPEC.md`, `docs/VISUAL_PARITY.md`,
`docs/INSTALL.md` and `docs/OPERATIONS.md`, updated for the warm canonical palette
(`#1a1714` background, `#1c1916` window surface, `#261f1a` overlay, `#d2b48c`/`#e2c59a`
cream accents, `#f2eee8` text, `#3b332b`/`#4a4035` borders) with translucent mica-like
panes, rounded corners, launcher/search parity. Deploy them with `scripts/deploy.sh` (dry-run default) / `--apply` or
`scripts/deploy-reload.sh --apply` (validates and stops `pcmanfm-qt` before copying, T10)
after the matching packages are installed.

| Repo path | Target home path | Notes |
|---|---|---|
| `configs/picom/picom.conf` | `~/.config/picom/picom.conf` | Main picom 13 GLX/EGL config: nested dual_kawase blur `size=5` `strength=5`, translucent frames (`frame-opacity=0.90`), 12 px window corners, 14 px rofi overlay; no shadows/fading by default; frosted normal windows with 0.94 focused / 0.88 unfocused opacity, app overrides (pcmanfm-qt 0.90, rofi/dunst 0.96, kitty keeps opacity 1.0 over its own background_opacity), rules excluding video players (`mpv`/`vlc`), desktop, dock, tooltips and fullscreen. Comments include the low-cost HD 520 fallback (`blur-background=false` / `size=4 strength=4`) and optional shadow block (`radius=14`, `opacity=0.28`, `offset-y=4`). |
| `configs/picom/picom-xrender.conf` | `~/.config/picom/picom-xrender.conf` | Fallback when GLX fails or overloads the HD 520: xrender backend, explicit `blur-background = false;`, 12 px corners optional/not guaranteed; same opacity/media/exclusion rules, no shadows/fading. |
| `configs/rofi/config.rasi` | `~/.config/rofi/config.rasi` | Polished single-file rasi config/theme for the Win+R launcher: 640 px width, 14 px radius, 4 list rows, `#261f1af0` warm overlay panel, `#4a4035` border, `#211d19` input bar, `#d2b48c` prompt, `#8a8276` entry placeholder, `#f2eee8` text, `#3a3028` selected row, active element text `#d2b48c`, urgent row `#3a2624`/`#f2eee8`, JetBrainsMono Nerd Font 11. `modes: "combi,drun,run,files,quick-actions,window,powertoys-run"` with `combi-modes: "powertoys-run,drun,window,files"` enables the unified launcher, app launcher, command run, filename search, quick actions, window switcher and the PowerToys-style first combi submode (Ctrl+Tab cycles modes). |
| `configs/rofi/scripts/powertoys-run.sh` | `~/.config/rofi/scripts/powertoys-run.sh` | Rofi script mode `powertoys-run`, the first combi submode: delegates to `quick-actions.sh` with `ROFI_POWERTOYS_COMBI=1` so empty queries list drun/window/files while Enter on an unmatched query reloads calculator, web, URL or fallback file rows. |
| `configs/rofi/scripts/files.sh` | `~/.config/rofi/scripts/files.sh` | Rofi script mode `files` (auto-loaded from `~/.config/rofi/scripts/`): bounded filename search over `$HOME` (maxdepth 4, first 2000 rows, skips `.cache`, `.git`, Trash, `node_modules`) using GNU `find -printf '%P\n'` so rows are safely relative to `$HOME`; rejects `../` path traversal, requires `xdg-open` (visible error row when absent), and opens selections with it. Requires no `fd`/`fzf`/`plocate`/FSearch; executable mode is preserved by `scripts/deploy.sh` (`cp -a`). |
| `configs/rofi/scripts/quick-actions.sh` | `~/.config/rofi/scripts/quick-actions.sh` | Rofi script mode `quick-actions`: `= EXPR` evaluates arithmetic in Python 3 `ast` (no `eval`; `+ - * / // % **` and unary signs; limits: 200-char expression, exponent 1000, 10 000-bit results); `? QUERY` or `web QUERY` opens a DuckDuckGo search; `http(s)://…` opens the URL; `> CMD` runs a shell command only after selecting the confirm row; `uuid`/`hash` generators, `base64`/`base64d`, and `service` systemd lookup with confirmed status/start/stop/restart; file or empty queries search with `fd`/`fdfind` or `plocate`/`locate` when present, else fall through to `files.sh`. Works without `rofi-calc`/`rofi-emoji`; if `python3` or `xdg-open` is missing it shows a visible unavailable row instead of failing silently. |
| `configs/pcmanfm-qt/default/settings.conf` | `~/.config/pcmanfm-qt/default/settings.conf` | Bare Qtile autostart (`pcmanfm-qt --desktop`, no `--profile`) uses the `default` profile. `lxqt/` applies only when launched with `--profile=lxqt`. Icon theme comes from `lxqt.conf`/`xsettingsd` (`icon_theme=Adwaita`; pcmanfm-qt has no `IconThemeName` settings key), with `FallbackIconThemeName=hicolor`; `SingleClick=false`; palette `BgColor=#1a1714`, `FgColor=#f2eee8`; `Font="JetBrainsMono Nerd Font,11,-1,5,400,0,0,0,0,0,0,0,0,0,0,1,,0,0"`; `DesktopIconSize=48`, `DesktopCellMargins=@Size(6 4)`, `WorkAreaMargins=12, 12, 12, 44`, warm `ShadowColor=#141210`; wallpaper is the warm sunset EVA frame `kaworu.png` with `WallpaperMode=zoom` and `PerScreenWallpaper=true` so each output gets its own sharp crop; `DesktopShortcuts=Home, Trash, Computer, Network`; folder-view `BigIconSize=64` plus `FolderViewCellMargins=@Size(6 4)`, small/side-pane/thumbnail 24/24/128; icon/name sorting and thumbnail defaults. pcmanfm-qt writes the four shortcut files (`trash-can.desktop`, `user-home.desktop`, `computer.desktop`, `network.desktop`) into `~/Desktop` on startup, so `~/Desktop` must exist and be writable (see Notes for custom app shortcuts). Stop the old `pcmanfm-qt` **before** copying this file: the daemon saves its in-memory settings on exit and otherwise overwrites the fresh copy; then start `pcmanfm-qt --desktop`. |
| `configs/gtk-3.0/settings.ini` | `~/.config/gtk-3.0/settings.ini` | Optional GTK 3 fallback settings for the same warm dark look if xsettingsd is not running: `Adwaita-dark`, Adwaita icons/cursor, `Inter 10` (T154b UI sans), `gtk-application-prefer-dark-theme=1`, client-side decorations `gtk-decoration-layout=:minimize,maximize,close`, dialogs use header bars `gtk-dialogs-use-header=1` (T23). `scripts/deploy.sh` maps `configs/gtk-3.0/` recursively to `~/.config/gtk-3.0/` (T10); manual alternative: `install -Dm644 configs/gtk-3.0/settings.ini ~/.config/gtk-3.0/settings.ini`. xsettingsd remains the live single bridge. |
| `configs/gtk-3.0/gtk.css` | `~/.config/gtk-3.0/gtk.css` | Warm dark GTK 3 theme overrides (T23, 497 lines) matching `docs/VISUAL_PARITY.md` tokens: remaps Adwaita `@define-color` theme colors and styles windows/dialogs, buttons, entries, lists, menus, scrollbars, tooltips and selected rows with the warm palette (`#1c1916` surface, `#f2eee8` text, `#d2b48c` accent, `#3b332b` hairlines, `#4a4035` strong borders). Loads automatically from `~/.config/gtk-3.0/gtk.css` once deployed; takes effect for new GTK 3 apps. |
| `configs/gtk-3.0/bookmarks` | `~/.config/gtk-3.0/bookmarks` | Optional GTK/libfm-qt sidebar bookmarks template (`Desktop`, `Downloads`, `dotfiles` places), deployed by `scripts/deploy.sh` from `configs/gtk-3.0/` (T10); manual alternative: `install -Dm644 configs/gtk-3.0/bookmarks ~/.config/gtk-3.0/bookmarks`; `pcmanfm-qt` also reads `~/.gtk-bookmarks` as fallback. |
| `configs/dunst/dunstrc` | `~/.config/dunst/dunstrc` | Lean dunst 1.13 config (JetBrainsMono Nerd Font 10, 340 px, top-right, warm `#261f1a` overlay alpha palette, `#3b332b` frame, `#f2eee8`/`#b3aba0` text, urgent `#3a2624f2`/`#d25a4e`, native `corner_radius = 12`, urgency rules); single notification owner. |
| `configs/kitty/kitty.conf` | `~/.config/kitty/kitty.conf` | JetBrainsMono Nerd Font 11 pt (official Arch package `ttf-jetbrains-mono-nerd`; installed on this host), fallback families `JetBrains Mono` or Noto Sans Mono; `#0d0f10` background, `#d8d6d2` foreground, `#d2b48c` cursor, warm selection `#3a3028`/`#f2eee8`, ANSI palette mapped to the canonical warm tokens; 0.90 opacity, borderless (`hide_window_decorations yes`), 12 px padding, scrollback 10000, picom blur rule. |
| `configs/lxqt/lxqt.conf` | `~/.config/lxqt/lxqt.conf` | Qt/LXQt palette, widget style and fonts (T23/T154b): `__userfile__=true` so LXQt tools keep the user file, dark theme, Adwaita icons, `palette_override=true`, Fusion style, icon-only toolbars with `tool_bar_icon_size=20` (`tool_button_style=0`; read by the LXQt platform theme), `[Qt] font="Inter,10,-1,5,50,0,0,0,0,0"` (UI sans) and `fixedFont="JetBrainsMono Nerd Font,10,-1,5,50,0,0,0,0,0"` (terminal/mono stays), warm `[Palette]` tokens (`#1c1916` window, `#141210` base, `#f2eee8` text, `#d2b48c` highlight, `#261f1a` tooltips); `[Screensaver] lock_command` is left unset (optional manual-lock template only; no automatic locker, T14). Restart LXQt apps/dialogs after deploying. |
| `configs/fontconfig/fonts.conf` | `~/.config/fontconfig/fonts.conf` | Font stack for the session (T154b): `sans-serif` prefers `Inter` (UI: GTK/Qt/Pango), `monospace` prefers `JetBrainsMono Nerd Font` then `JetBrains Mono`; the `Noto Color Emoji` alias stays commented until color emoji is an intended dependency (2026-12-16: `NotoColorEmoji.ttf` already present, uncommenting suffices). Included by the system `/etc/fonts/fonts.conf` XDG include, so new processes pick it up; verify with `fc-match sans-serif` / `fc-match monospace`. Deployed by `scripts/deploy.sh` (`configs/fontconfig/` -> `~/.config/fontconfig/`). |
| `configs/lxqt/lxqt-powermanagement.conf` | `~/.config/lxqt/lxqt-powermanagement.conf` | Optional companion only if lxqt-powermanagement is installed and the optional lock/power path is chosen; `enableIdlenessWatcher=false` until a verified locker is configured (T14: no automatic locker startup by default). |
| `configs/xprofile` | `~/.xprofile` | LightDM session env: DBus session bus fallback, `XDG_SESSION_TYPE=x11`, `QT_QPA_PLATFORMTHEME=lxqt`, guarded `~/.config/qtile/scripts/session-xrandr.sh` hook, then the heavy daemons `picom --config ~/.config/picom/picom.conf`, `dunst` and `pcmanfm-qt --desktop` (each started only if installed). |
| `configs/xsettingsd/xsettingsd.conf` | `~/.config/xsettingsd/xsettingsd.conf` | Minimal GTK bridge (verified present): `Gtk/FontName "Inter 10"` (T154b UI sans; Pango falls back to Noto Sans if Inter is absent), `Adwaita-dark` GTK theme, Adwaita icons/cursor, Xft antialias/hinting. Started once by the Qtile startup hook; `lxqt-config-appearance` must not spawn a second xsettingsd. |
| `configs/dmrc` | `~/.dmrc` | LightDM session selection `Session=qtile`. Manual template only; `scripts/deploy.sh` does not copy it. |

## Notes

- Palette source of truth: `docs/VISUAL_PARITY.md` §1 warm canonical tokens
  (`#1a1714` / `#1c1916` / `#211d19` / `#261f1a` / `#3a3028` / `#f2eee8` / `#b3aba0` /
  `#8a8276` / `#d2b48c` / `#e2c59a` / `#3b332b` / `#4a4035`); no cool-palette drift
  remains in the deployed templates.
- Optional packages not installed on this host (not required, no packages added):
  `rofi-calc` and `rofi-emoji` plugins are absent, so no plugin calc/emoji modes are enabled;
  `quick-actions.sh` still provides `= EXPR` arithmetic (Python 3 stdlib), `?`/`web` DuckDuckGo
  search, URL opening, and file passthrough without plugins. `fd`/`fdfind`, `fzf`, and
  `plocate`/`locate` are absent, so `scripts/files.sh` uses `find` (FSearch GUI is also
  optional/absent). Enable extra plugin modes later only after installing them.
- Install the Nerd Font package explicitly on hosts that lack it (official Arch repo):

  ```bash
  sudo pacman -S --needed ttf-jetbrains-mono-nerd
  ```

- Deploy configs from the repo root (dry-run by default; `--apply` backs up existing files to
  `~/.config/qtile-backups/<timestamp>/`):

  ```bash
  cd /home/h/.dotfiles/linux/qtile
  scripts/deploy.sh
  scripts/deploy.sh --apply
  ```

  `scripts/deploy.sh` maps `config.py`/`dock.py`/`switcher.py`/`workspaces.py`/`thumbnails.py`/`osd.py`/`mouse_spotlight.py`/`screen_ruler.py` and the `ui/` package → `~/.config/qtile/`,
  `scripts/` → `~/.config/qtile/scripts/`, `configs/{pcmanfm-qt,picom,dunst,kitty,rofi,gtk-3.0,lxqt,fontconfig,xsettingsd}/`
  → `~/.config/<name>/`, and `configs/xprofile` → `~/.xprofile`; `configs/dmrc` is a manual
  template and is never copied (`bash scripts/deploy.sh` dry-run reports `47 file(s) planned`). `configs/rofi/` and `configs/gtk-3.0/` are copied recursively
  (T10), so `configs/rofi/scripts/{files.sh,powertoys-run.sh,quick-actions.sh}` land in
  `~/.config/rofi/scripts/` with their executable bits. For live deploy use `scripts/deploy-reload.sh --apply`, which validates,
  **stops `pcmanfm-qt` before copying** so its exit save cannot overwrite fresh settings (T10),
  reloads Qtile over IPC and restarts picom/pcmanfm; `--rollback [BACKUP_DIR] --apply` uses the
  same guard. xsettingsd is a single owner; restart the session or `xsettingsd`, `picom`,
  `dunst`, `kitty`, and `pcmanfm-qt --desktop` after deploying so new colors/fonts/rules take
  effect. `pcmanfm-qt` also caches theme colors on startup; restart it after deploy.
- Font/icon fallbacks: the host has Inter (UI sans), JetBrainsMono Nerd Font, Noto Sans / Noto Sans Mono,
  and Adwaita icons installed; on hosts without them switch kitty's `font_family` to
  `JetBrains Mono` or `Noto Sans Mono` (kitty accepts one family name, not a comma-separated
  fallback list) and pick an installed icon theme in pcmanfm-qt.
- Rofi uses `lines: 4` (compact 4-row launcher per the visual parity brief); selected rows
  use the `#3a3028` fill and `#f2eee8` text because the selected-row left accent stripe is
  not a rasi property.
  `files` search is limited to maxdepth 4 and 2000 rows for responsiveness on the HD 520
  host; adjust those bounds in `scripts/files.sh` if a wider search is needed.
  `quick-actions` is selected via Ctrl+Tab (mode order in `config.rasi`); `= EXPR` is offline
  Python 3 `ast` arithmetic (no `eval`), `?`/`web` opens DuckDuckGo via `xdg-open`, and raw
  text falls through to `files.sh`. Limits: 200-char expression, exponent 1000, 10 000-bit
  results; no unit/date evaluation or web result previews. All rofi modes need `python3`; URL
  and web rows need `xdg-open`, otherwise a visible unavailable row is shown.
- xsettingsd configuration lives at `configs/xsettingsd/xsettingsd.conf` →
  `~/.config/xsettingsd/xsettingsd.conf`, owned by the Qtile startup hook (single owner; do not
  start a second instance). Palette overrides are Qt/LXQt-side (`lxqt.conf [Palette]`), not
  xsettingsd keys; GTK apps get dark Adwaita from `Net/ThemeName`.
- Desktop icons/places: `DesktopShortcuts` requires the exact comma-separated list in
  `settings.conf` (`Home, Trash, Computer, Network`); empty/invalid `@Invalid()` values
  suppress icons. On startup pcmanfm-qt generates `~/Desktop/trash-can.desktop`,
  `user-home.desktop`, `computer.desktop` and `network.desktop`; `~/Desktop` must exist and
  be writable (`mkdir -p ~/Desktop`). `scripts/desktop-shortcuts.sh` (T22) creates the standard
  `file-manager.desktop` (pcmanfm-qt), `terminal.desktop` (kitty), `app-launcher.desktop`
  (`rofi -show drun`) and, when an editor is installed, `text-editor.desktop` shortcuts in
  `$XDG_DESKTOP_DIR`/user-dirs.dirs or `~/Desktop`; it applies changes by default (`--dry-run`
  previews, `--force` replaces differing files) and never elevates privileges. Or add a
  Terminal or app shortcut by dropping a `.desktop` file into `~/Desktop`, e.g.:

  ```ini
  # ~/Desktop/terminal.desktop
  [Desktop Entry]
  Type=Application
  Name=Terminal
  Exec=kitty
  Icon=utilities-terminal
  Terminal=false
  ```

  The pcmanfm-qt context menu creates folders in `~/Desktop` without `~/Templates`; create
  `~/Templates` only to populate the optional New File template submenu. Sidebar Places
  bookmarks come from `~/.config/gtk-3.0/bookmarks` (deployed from `configs/gtk-3.0/bookmarks`;
  `scripts/deploy.sh` maps `configs/gtk-3.0/` recursively, T10).
- Multi-monitor wallpaper: `PerScreenWallpaper=true` makes pcmanfm-qt paint each output's
  own zoom crop, but the single `pcmanfm-qt --desktop` window must span the full virtual
  desktop `(0, 0, total_width, total_height)`. In Qtile that means `floating_layout` must
  not reposition/clamp the desktop window (e.g. `no_reposition_rules=[Match(wm_type="desktop")]`)
  and `_sync_desktops` should place it at virtual geometry; those are `config.py` changes,
  not part of `configs/**`. If one monitor is black, inspect the desktop window geometry.
- pcmanfm-qt 2.5.0 hardcodes `Icon=folder-network` for its generated Network shortcut,
  while Adwaita ships `network-workgroup` (no `folder-network`); if that icon falls back
  to a generic glyph, add a local `folder-network` icon in a user icon theme outside this
  repo. Volume/battery glyphs are icon-only Nerd glyphs from the bar widgets in `dock.py`
  (`DockWidget` with `ui/volume.py` `VolumeIconMixin`, `ui/battery.py` `SysBattery`);
  `StatusNotifier` width was 0 in T16 (no SNI apps, no placeholder boxes).
- Restart order after copying pcmanfm/lxqt configs: stop old `pcmanfm-qt`, copy
  `settings.conf`/`lxqt.conf`, then start `pcmanfm-qt --desktop`; otherwise the old daemon's
  exit `save()` overwrites the new `settings.conf` with stale values (T8 `@Invalid()`, 96 px,
  white). `scripts/deploy-reload.sh --apply` and `--rollback` enforce this stop-before-copy
  guard automatically (T10); plain `scripts/deploy.sh --apply` does not stop pcmanfm-qt.
- `configs/dmrc` is a manual LightDM session-selection template: `scripts/deploy.sh` never copies
  it, and `~/.dmrc` stays a manual edit per `docs/INSTALL.md` §4.
- No locker is auto-started by default (T14, 2026-12-15 removed automatic idle lock);
  `Super+L` spawns `light-locker-command -l` (`config.py:3537`, inert unless a locker runs)
  and power-menu Lock only calls `loginctl lock-session` (inert with no handler). Optional manual lock only with a verified locker; optional lxqt-powermanagement
  path needs `lxqt-powermanagement` + `lxqt-globalkeysd` started from the Qtile startup hook,
  `enableIdlenessWatcher=false` until verified, and `[Screensaver] lock_command` set to a
  verified locker.
- Harness/verification: `scripts/verify-config.sh` (static gate), `scripts/run-checks.sh
  [--behavior]`, `scripts/qtile-probe.py`, `scripts/capture.sh OUTDIR`,
  `scripts/visual-smoke.sh OUTDIR [--dry-run]` (captures V5 dock hover, dock preview, V7 rofi, V9 Alt+Tab, V12 dunst and task-view evidence + `manifest.txt`
  with per-item `CAPTURED`/`SKIP`/`FAIL` status; needs a running Qtile session and a screenshot
  tool; `--dry-run` only reports what would run). **T16 measured results (2026-12-15):** V7/V9/V11–V14
  PASS, V8 unmeasured (1 window), V10 right monitor unverified, V5 hover_scale=1.30 vs doc 1.45,
  V6 tray empty/cluster at pill edge; V1/V3 old full-width criteria superseded by the event-driven
  auto-hide pill (`FloatingPillBar`: pointer enter reveals, pointer leave hides after `hide_delay=0.55 s`, 8 px hot zone; criteria and evidence in `docs/VISUAL_PARITY.md`). Known limitations: no native
  titlebars/buttons; picom blur FPS/tearing unmeasured on HD 520; `capture.sh` still invokes a
  legacy screenshot helper that may be absent after cleanup and then warns/exits 1, so use
  `visual-smoke.sh` or another screenshot tool; `Win+Tab` task-view grid (`switcher.py`, 12-window
  cap) is wired via `Super+Tab` (T30); `osd.py` is wired to XF86 volume/brightness keys (T30), and
  brightness mediation needs `video` group/udev or `brightnessctl`.

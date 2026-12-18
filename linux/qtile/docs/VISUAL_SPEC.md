# VISUAL_SPEC — Qtile X11 visual target from `rice-references`

Scope: visual reference analysis and concrete styling/settings for the dry Qtile stack
(Qtile 0.37.1 X11 + qtile-extras 0.37.1 + picom 13 + pcmanfm-qt 2.5.0 + kitty + rofi + dunst +
lxqt-config). This document proposes values; it does not edit user configs. Updated for W16-W17/T9-T14,
T18–T25, T41–T57, T80/T75c/T81/T76d/T78b dual-monitor parity (paired workspace groups,
cursor-monitor Alt+Tab / Win+Alt+Tab union, hardened session-xrandr login layout, per-monitor
Win+D + 12 px ShowDesktopStrip, taskbar stacking), T16/T48/T72 measured results and T79/T70/T83
accepted V10 limit: current
bar/dock/switcher/rofi/GTK/LXQt/OSD implementation is summarized in §3.1/§3.6/§3.7/§4; T48
measured V8 PASS and V10 accepted primary/left-only icon limit (T72 remeasure; see
[VISUAL_PARITY.md](./VISUAL_PARITY.md) §3); known limitations: no native titlebars, picom blur
FPS unmeasured on Intel HD 520, no automatic idle locker (T14), Win+Tab task view (`switcher.py`
`TaskView`, 12-window cap) and `osd.py` are wired in `config.py` (T30), OSD brightness sysfs needs
`video` group/udev or `brightnessctl`. Target is a warm,
dark, translucent “acrylic” desktop close to the reference screenshots, adapted to an Intel HD 520
(T470s) and X11. All pixel values, radii, blur values and hex colors below are visual estimates from
the screenshots (Google-compressed PNG captures), not measured design tokens.

References analyzed (`/home/h/rice-references/`):

1. `Screenshot_20261214_203100_Google.png`
2. `Screenshot_20261214_203131_Google.png`
3. `Screenshot_20261214_203144_Google.png`
4. `Screenshot_20261214_203156_Google.png`
5. `Screenshot_20261214_203209_Google.png`

## 1. Per-screenshot observations

### 1.1 `Screenshot_20261214_203100_Google.png` — PowerToys Run / launcher overlay (cropped)

- **Content:** Search overlay over a dim, blurred terminal. Query is `screenshot`; results include
  a selected URL/app entry (`https://screenshot/ (Open in default browser)`), a web search action
  (`screenshot (Search the web in Thorium)`), and folders (`screenshot-cache`,
  `screenshot-metadata`) with small grey paths underneath. Slim scrollbar on the right.
- **Theme/acrylic:** Warm dark espresso/brown translucent panel, clearly lighter than the terminal
  behind it. Strong blurred backdrop with dimming; text on the overlay remains crisp. Selected row
  is a lighter warm grey-brown block with a ~3 px tan/cream accent bar at its left edge.
- **Layout:** Narrow centered overlay (~640–720 px at 1080p), search row with magnifier icon and
  ~16 px query text, thin separator, then ~44–48 px tall results with 18–20 px icons, two-line
  folder entries, ~12 px padding, ~2–4 px gap between rows, ~14–16 px corner radius.
- **Color impression:** Panel ≈ `#261f1a` at ~92–94% opacity; selected ≈ `#3a3028`; text primary
  ≈ `#f2eee8`; secondary path text ≈ `#9c9489`; accent ≈ `#d2b48c`; folder yellow ≈ `#f2c14e`.
- **Bar/taskbar:** Outside the crop; not visible. No window borders; only the rounded overlay
  silhouette and a soft shadow.

### 1.2 `Screenshot_20261214_203131_Google.png` — Explorer over browser + taskbar

- **Content:** Full-screen dark browser (Gemini) behind a floating dark File Explorer window on the
  center-left. Explorer shows a navigation sidebar, “View List”, folder entries and a title/toolbar.
  The backdrop browser page is visible through the Explorer body as blurred color/regions.
- **Explorer styling:** Dark warm-grey surface with rounded outer corners (~8–10 px), sharp UI text
  and icons, subtle 1 px hairline boundary, little/no visible focus border. Acrylic/blur is
  noticeable in the body and sidebar; content remains legible, so blur is less extreme than 1.3.
- **Desktop:** Not visible (covered by browser). Browser chrome is near-black; tab strip is dark.
- **Taskbar:** Bottom, full width, ~40–48 px tall, translucent dark warm grey with a faint hairline
  top edge. App icons are centered (roughly 7 icons, ~18–20 px glyphs with generous spacing), while
  tray icons and a two-line clock (`4:28 AM` / `12/15/2026`) sit at the far right. Icons are
  colorful and flat; labels are not shown.
- **Layout/borders/gaps:** Tiled/floating desktop appears nearly edge-to-edge as a maximized browser
  plus floating Explorer; no strong window borders. The reference does not demonstrate tiled gaps
  clearly. GlazeWM has 12 px gaps; see §4.
- **Color impression:** Explorer ≈ `#1b1815`/`#211d19` around 80–88% opacity; taskbar
  ≈ `#1c1917cc`; text primary `#f2eee8`, secondary `#aca397`; folder/icon accents warm yellow.

### 1.3 `Screenshot_20261214_203144_Google.png` — maximum acrylic/blur crop

- **Content:** Sharp terminal/fastfetch output at upper-left; a large dark rounded window with a
  muted red header band centered over warm beige wallpaper.
- **Blur/transparency:** Deliberately extreme backdrop blur — the foreground window contents are
  almost unreadable and the warm wallpaper becomes a broad amber/cream glow. Rounded corners remain
  visible; the red header band is the only strong chroma anchor.
- **Theme/color impression:** Warm beige/amber wallpaper glow (≈ `#c29a66`), dark brown window
  ≈ `#1c1815` with ~75–85% effective opacity behind heavy blur, red/maroon header ≈ `#7d3f38` or
  similar. Blur radius appears very large (~40–60 px visually).
- **Takeaway:** This is the upper bound, not the target for working windows. Use strong blur only
  on small overlays or accept lower legibility; the implementation chooses moderate blur
  (dual_kawase `strength = 5`, `size = 5`) so text stays readable and the HD 520 stays responsive.
  No taskbar visible.

### 1.4 `Screenshot_20261214_203156_Google.png` — desktop + Spotify + launcher overlay

- **Content:** Warm golden/red anime wallpaper; desktop shortcuts in left columns; floating dark
  Spotify window center (rounded ~8–10 px, `#121212` body, `#1ed760` green accent, red/pink album
  header); PowerToys Run overlay searching `openCode`, with selected first result, icons and
  subtitles.
- **Desktop:** Wallpaper average warm amber/gold ≈ `#b48a5a` with cream highlights and red accents.
  Desktop icons ~32–40 px with small white labels (~9–10 px) and subtle dark shadow; icons are
  colorful (yellow folders, app brand colors) rather than monochrome.
- **Overlay:** Same warm brown acrylic family as 1.1; ~14 px radius, dark translucent panel,
  selected row lighter with subtle accent, ~44–48 px rows, 18–20 px icons, result title ~14 px,
  subtitle ~11 px muted grey.
- **Taskbar/bar:** Not visible in this crop; Spotify does not show borders or focus ornament.
- **Layout:** Floating windows overlap; wallpaper remains visible at edges. Gap/spacing not
  measurable from this crop.

### 1.5 `Screenshot_20261214_203209_Google.png` — File Explorer “This PC” with heavy acrylic

- **Content:** File Explorer “This PC” window over the warm anime wallpaper; left navigation tree,
  top tab/title bar with search box, “Devices and drives” content with drive tiles, bottom status bar.
- **Explorer rounded corners + blur:** Rounded outer corners ~8–10 px; large body is heavily
  translucent and blurred so wallpaper colors (cream/amber/red) glow through. Sidebar is slightly
  differentiated from content; selected tile/row has a subtle lighter fill/hairline. Text stays
  sharp against the blurred background. Acrylic is stronger than 1.2 but more legible than 1.3.
- **Color impression:** Window base ≈ `#1b1815` at ~80–88% opacity; sidebar ≈ `#211d19`; text
  primary ≈ `#f2eee8`; secondary ≈ `#a9a299`; hairline ≈ `#ffffff14`/`#3b342c`; warm cream
  selection accent ≈ `#d2b48c`.
- **Taskbar/desktop:** Crop excludes taskbar. No visible window border/focus ring, minimal
  chrome decorations; layout is floating/overlapping.
- **Roundings/borders/gaps:** Windows read as rounded dark panes over a warm desktop; no strong
  outlines; gaps are not shown in this screenshot.

### 1.6 Cross-screenshot synthesis

- **Color mood:** Warm dark espresso/charcoal surfaces (`#1a1714`–`#261f1a`) over amber/cream anime
  wallpaper, with cream/tan accent (`#d2b48c`–`#e2c59a`), muted warm grey secondary text, colorful
  icons, and small red/green accents (wallpaper, Spotify). Avoid neutral blue-black or pure
  `#000000` surfaces; the reference is warm-tinted throughout.
- **Material:** Dark translucent “acrylic” panes with moderate-to-heavy blur over the wallpaper;
  rounded 8–10 px app windows, 14 px overlays, square full-width taskbar; hairline borders only,
  no prominent focus borders.
- **Layout:** Warm desktop visible at edges, floating/overlapping windows in reference; target Qtile
  preserves the GlazeWM 12 px gaps for tiled workspaces and uses floating windows for dialogs/
  desktop. Taskbar centered icons, right-side tray + two-line clock, launcher as centered overlay.
- **Typography:** Segoe UI–like humanist sans for UI, monospace terminal; primary ~12–14 px, titles
  ~14–16 px, subtitles ~10–11 px, bar ~10–11 px, desktop labels ~9–10 px. Host has JetBrainsMono
  Nerd Font, Noto Sans/Noto Sans Mono and Adwaita installed (W17); repo configs use JetBrainsMono
  Nerd Font 11 with Noto Sans Mono fallback if absent.

## 2. Design tokens (approximate)

### 2.1 Color palette

| Token | Approx value | Use |
|---|---|---|
| `wallpaper-avg` | `#b48a5a` | Reference average warm amber; not a UI fill |
| `wallpaper-highlight` | `#e3bd84` | Wallpaper glow / selection warmth |
| `surface-0` | `#1c1916` | Window/base dark warm charcoal (≈80–88% effective opacity) |
| `surface-1` | `#211d19` | Sidebar / Explorer panel |
| `surface-overlay` | `#261f1a` | Barrier/rofi/notification acrylic panel, ~92–94% opacity |
| `surface-hover` | `#2f2822` | Hover row / inactive task |
| `surface-selected` | `#3a3028` | Selected row / active task |
| `bar-bg` | `#1a1714` | Taskbar base (≈93% opacity; no blur on bar) |
| `hairline` | `#ffffff14` / `#3b342c` | 1 px borders/separators |
| `text-primary` | `#f2eee8` | Primary text |
| `text-secondary` | `#b3aba0` | Secondary text/subtitles |
| `text-muted` | `#8a8276` | Paths/muted labels |
| `accent` | `#d2b48c` | Cream/tan accent, selected edge, highlights |
| `accent-bright` | `#e2c59a` | Hover/active accent |
| `terminal-bg` | `#0d0f10` | Terminal body |
| `terminal-fg` | `#d8d6d2` | Terminal text |
| `folder-yellow` | `#f2c14e` | Folder icons / warm icon accent |
| `success/green` | `#9fbf7a` (UI) / `#1ed760` (Spotify only) | Status accents |
| `danger/red` | `#d25a4e` | Urgent/error; wallpaper red ≈ `#b8453d` |

### 2.2 Opacity, blur, radii, borders, shadows

| Token | Value | Notes |
|---|---|---|
| App window opacity | `0.88` (file manager); `1.0` others | Keep terminal/browser opaque or app-native alpha for legibility |
| Overlay opacity | `0.94` (rofi/dunst) | Warm brown acrylic |
| Bar opacity | `0.93` (`#1a1714ee`) | Excludes bar from picom blur for performance; close enough visually |
| Floating pill | `44 px` transparent bar window; `42 px` pill inset `1 px` (1080p y=1037–1078); content-sized width min `72%` of bar (T48 measured `1382 px` rel x269–1650); radius `18 px`; fill `#1a1714ee` | T43 config / T48 V1/V3 measured; centered pill; transparent outside; `reserve=False` auto-hide 0.55 s |
| Blur | dual_kawase, `strength = 5`, `size = 5` | Moderate; reference 1.3 is upper bound (~40–60 px visual) |
| Window corner radius | `12 px` | picom `corner-radius=12`; T48 measured ≈12 px; fullscreen `0` |
| Overlay radius | `14 px` | Launcher/notifications |
| Bar/desktop radius | `0 px` | Taskbar/desktop squared |
| Borders | `0 px` window focus border; floating pill border `1 px #3b332b` (`pill_border_width=1`); bar hairline `#3b332b` | T43/T48 current tokens; reference has subtle outlines only |
| Shadow | radius `14 px`, opacity `0.28`, y-offset `4 px` | Soft depth; disabled for desktop/bar/fullscreen |
| Tiled gaps | `12 px` inner (Qtile `margin=6`, `layout.Bsp` default T52) | Matches GlazeWM inner 12 px; `margin=6` yields 6 px outer in current plan (exact 12 px outer needs custom layout/screen padding); `layout.Columns` fallback for resize helpers |
| Screen edge padding | `0 px` bar side; `6 px` tiled outer gap accepted | GlazeWM config uses 12 px outer; current plan accepts 6 px outer unless screen padding/custom layout is added; picom radius handles corners |

### 2.3 Typography, icons, spacing

| Token | Approx value |
|---|---|
| UI font | `JetBrainsMono Nerd Font` 10–11 pt (bar/dunst/rofi), reference look ≈ Segoe UI / Inter; accepted Nerd Mono substitution |
| Terminal font | `JetBrainsMono Nerd Font` 11 pt (installed W17; Noto Sans Mono fallback if absent) |
| Desktop labels | `JetBrainsMono Nerd Font` 9–10 px (pcmanfm-qt `Font=JetBrainsMono Nerd Font,10`), white `#f2eee8`, label shadow not exposed by settings.conf |
| Taskbar/bar height | `44 px` bar window, `42 px` centered pill inset `1 px`, radius `18 px`, T48 measured width `1382 px`; padding `6–8 px`; icon size dock `24 px` / TaskList `22 px` (T43) |
| Launcher | width `640 px` (VISUAL_PARITY canonical), max 4 rows, row height `44–48 px`, search text `15–16 px`, result `13–14 px`, subtitle `10–11 px`; 3 px left stripe/2-line subtitles accepted LIMIT |
| Bar spacing | widget padding `4–8 px`; separator `1 px` line, `padding=8`; gap between centered icons ≈ `6–10 px` |
| Desktop icons | `DesktopIconSize=40`; grid spacing not exposed by `settings.conf` (closest default; optional qss/theme tuning) |
| Notification | width `340 px`, padding `12–14 px`, icon `48 px`, radius `12 px` (via picom) |

## 3. Implementation mapping

All paths are under the target user; nothing is applied by this document. Keep the existing
file map from [OPERATIONS.md](./OPERATIONS.md).

### 3.1 Qtile (`~/.config/qtile/config.py`)

Layouts/windows:

- `layout.Bsp(margin=6, border_width=0)` is the T52 default (`config.py:3182`), with `layout.Columns`
  fallback for resize helpers → **12 px inner gaps** (matching GlazeWM `inner_gap: 12px`); outer edge is 6 px in the current plan (exact 12 px outer needs custom layout/screen padding). Keep `border_width=0` on tiled/floating layouts (no focus ring).
- Floating rules for pcmanfm-qt desktop and dialogs remain as in the existing config; picom handles
  rounding/transparency; do not add Qtile border decorations.
- The bar is configured with `reserve=False` (W16/T9) and remains visibly mapped; launch
  `pcmanfm-qt --desktop` after bar creation and verify desktop geometry/shortcut placement on
  the primary/left monitor with one union `DesktopWindow` (T16/T72 measured; V10 accepted LIMIT
  T79/T70/T83: all 8 shortcuts primary/left, right icon-free; historical T48: right wallpaper/bar
  PASS, left 4 icons/right 0 before T70 helper fix).

Bar (`libqtile.bar.Bar`):

```python
from libqtile import bar, widget
from qtile_extras import widget as extras
from dock import DockWidget

# Style constants (current config.py palette)
BAR_BG = "#1a1714"
BAR_OPACITY = 0.93   # bar alpha; no picom blur on the bar
FG = "#f2eee8"
FG_DIM = "#b3aba0"
FG_MUTED = "#8a8276"
ACCENT = "#d2b48c"
SEL = "#3a3028"
HOVER = "#2f2822"
HAIR = "#3b332b"
FONT = "JetBrainsMono Nerd Font"

GROUPBOX_CORE = dict(
    font=FONT, fontsize=11,
    foreground=FG_DIM, active=FG, inactive=FG_MUTED,
    urgent_text="#d25a4e", highlight_method="block",
    block_highlight_text_color=BAR_BG,
    this_current_screen_border=ACCENT,
    this_screen_border=SEL,
    other_current_screen_border=SEL,
    other_screen_border=HOVER,
    urgent_border="#d25a4e",
    borderwidth=0, padding=6,
    background=BAR_BG, disable_drag=True,
)

TASKLIST = dict(
    font=FONT, fontsize=10,
    padding=4, spacing=4,
    background=BAR_BG, foreground=FG,
    border=SEL, borderwidth=2,
    unfocused_border=HAIR, urgent_border=ACCENT,
    highlight_method="border", rounded=False,
    max_title_width=24, txt_minimized="_ ",
    theme_mode="preferred", icon_size=22,
)

bar_widgets = [
    PillSpacer(length=bar.STRETCH, role="lead"),
    _groupbox(),                            # CompactGroupBox, 10 px dots, no labels (W16)
    PillSpacer(length=bar.STRETCH, role="gap1"),
    _dock_widget(),                         # pinned=[], open windows, 56/24, effective hover 1.45 (T41/T43)
    TaskList(**TASKLIST),                   # fallback; 56 px slots, per-screen current group (T54)
    PillSpacer(length=bar.STRETCH, role="gap2"),
    widget.Clock(
        format="%I:%M %p\n%m/%d/%Y", font=FONT, fontsize=9,
        foreground=FG, background=TRANSPARENT, padding=6, update_interval=1,
    ),
    _status_notifier(),                     # extras.StatusNotifier / Systray fallback
    _volume_widget(),                       # DockWidget volume 36/22, hover_scale=1.0, animation_ms=0
    _battery(),                             # SysBattery BAT0
    PillSpacer(length=bar.STRETCH, role="trail"),
]

bar_obj = FloatingPillBar(
    bar_widgets, 44,
    background="#00000000", opacity=1,
    border_width=0, margin=0, reserve=False,
    # transparent window; centered 42 px/r18 pill drawn by FloatingPillBar (T43/T48)
)
```

Notes:

- `extras.StatusNotifier` is preferred (qtile-extras 0.37.1 + `python-dbus-fast`/`python-pyxdg`);
  fallback to core `widget.Systray(background=BAR_BG, padding=4)` only if extras import fails
  (SNI-only apps vanish; see [MAINTENANCE.md](./MAINTENANCE.md)).
- `CompactGroupBox` draws 10 px group dots without labels (W16) and collapses paired workspace
  groups (`1`/`1b` … `9`/`9b`, `parsec`/`parsecb`) into one logical dot per base workspace, click
  switching the whole pair (T80); `TaskList` is a local subclass with
  `BUTTON_WIDTH=56`, `get_taskname` returning `""` (icon-only), T54 per-screen current-group
  filtering (focused window included, desktop excluded), clearing `clicked.minimized` before
  `super().select_window` so minimized windows restore on click (W16/T43/T54). Reference taskbar
  is app-icon centric; no text titles overlap.
- `DockWidget` (`dock.py`, T13/T41/T43/T54/T57) supplies open windows per bar screen current
  group (focused included, desktop excluded; T54), no pinned launchers (`pinned=[]`,
  `show_windows=True`), `config.py` `item_width=56`, `icon_size=24`, `item_gap=6`, legacy
  `hover_scale=1.30` normalized to effective `1.45` while animating (enforced `checks.py:1184,1250`),
  `hover_radius=100`, `animation_ms=200`; hover pill `#2f2822b0`, active fill `#3a3028`, 2 px
  accent underline active / 6 px dim underline running-unfocused; right-click PopupMenu,
  `auto_hide=False`, `show_labels=False`; hover preview 200×120 after 0.5 s clamped to bar screen
  with retry on failed show (T31/T57; T48 live `_timer_ready=False` defect recorded in
  [VISUAL_PARITY.md](./VISUAL_PARITY.md) §3). Icons fall back to first-letter glyphs if missing.
  Volume is a separate `DockWidget` (`_volume_widget`: `item_width=36`, `icon_size=22`,
  `hover_scale=1.0`, `animation_ms=0`, `volume_enabled=True`): plain `Vol`/`Mute` via `pactl`
  (wheel ±2%, click mute); stays inert without `pactl`/PipeWire.
- `SysBattery` is a custom `InLoopPollText` reading `/sys/class/power_supply` (prefers `BAT0`)
  `capacity`/`status` and rendering `BAT n%` plus ` CHG` (charging) or ` AC` (full/not charging
  with AC online), `BAT --` when missing. No `extras.UPowerWidget` and no UPower DBus widget is
  configured; fallback is core `widget.Battery` or `upower -d`.
- `_make_bar` uses `FloatingPillBar` with `PillSpacer` lead/gap markers (`PillSpacer` roles
  lead/gap1/gap2/trail) around `_groupbox()`, `_dock_widget()`, `TaskList(**TASKLIST)`, two-line
  `Clock`, `StatusNotifier`, `_volume_widget()`, `SysBattery`, and a 12 px `ShowDesktopStrip`
  (`_show_desktop_strip()`, T76d) at the right end; taskbar internal windows are restacked above
  eligible normal/floating/kept-above windows and desktop but below higher-layer windows such as
  focused fullscreen/scratchpad (T78b). Bar is 44 px bottom transparent
  window, `reserve=False`, centered pill 42 px high inset 1 px, content width min 72% (T48
  measured 1382 px), radius 18 px (T43/T48); `map_state=2` per screen (T9/W16). The old bar
  LaunchBar path/label widget is not in the current bar widgets (launcher is rofi Win+R).
- No automatic idle locker is started (T14): `Super+L` spawns `light-locker-command -l` but is inert while no locker runs, power-menu Lock calls
  `loginctl lock-session` (inert with no listener/handler); never add xss-lock/slock startup.
  Alt+Tab uses `switcher.py`'s 4×3 thumbnail grid with per-wid cached last-good thumbnails on
  capture failure (T12) and T75c cursor-monitor filtering: the monitor under the pointer's current
  group including its focused window; `Win+Alt+Tab` unions the current groups of every monitor.
  `Win+Tab` `TaskView` stays all-window. Known limitations: no native titlebars, picom blur FPS unmeasured; T16/T48/T72
  measurements are recorded in [VISUAL_PARITY.md](./VISUAL_PARITY.md) §3 (T48 V8 PASS, V10
  accepted primary/left-only limit with T48 4-left/0-right historical measurement retained,
  hover-preview defect).

### 3.2 picom (`~/.config/picom/picom.conf`)

Use GLX (or EGL if GLX fails) with v13 nested blur syntax from
[MAINTENANCE.md](./MAINTENANCE.md). `xrender` cannot blur. Illustrative config:

```ini
backend = "glx";
vsync = true;
detect-rounded-corners = true;
detect-client-opacity = true;
unredir-if-possible = false;
use-damage = true;

shadow = false;  # flat look for HD 520 (current configs/picom/picom.conf)
shadow-radius = 14;
shadow-opacity = 0.28;
shadow-offset-x = 0;
shadow-offset-y = 4;
shadow-color = "#000000";

fading = false;  # static for HD 520 (current configs/picom/picom.conf)
fade-in-step = 0.04;
fade-out-step = 0.04;
fade-delta = 10;
no-fading-openclose = true;

frame-opacity = 0.90;

# picom 13 structured blur (preferred; top-level blur-* keys remain accepted)
blur: {
  method = "dual_kawase";
  size = 5;
  strength = 5;
};

corner-radius = 12;

rules = (
  # Desktop: never blur, round, shadow, fade
  { match = "window_type = 'desktop'";
    blur-background = false; corner-radius = 0; shadow = false;
    fade = false; opacity = 1.0; },
  # Qtile bar/dock: no blur/rounding/shadow; bar supplies its own alpha
  { match = "window_type = 'dock'";
    blur-background = false; corner-radius = 0; shadow = false;
    fade = false; opacity = 1.0; },
  # Tooltips: crisp, no blur/rounding/shadow
  { match = "window_type = 'tooltip'";
    blur-background = false; corner-radius = 0; shadow = false;
    fade = false; opacity = 1.0; },
  # Fullscreen video/apps: no effects for performance and correct edges
  { match = "fullscreen";
    blur-background = false; corner-radius = 0; shadow = false; },
  # File manager: screenshot acrylic look, kept readable
  { match = "class_i = 'pcmanfm-qt' && window_type != 'desktop'";
    opacity = 0.90; corner-radius = 12; blur-background = true; shadow = false; },
  # Rofi launcher overlay: warm acrylic rounded panel
  { match = "class_i = 'rofi'";
    opacity = 0.96; corner-radius = 14; blur-background = true; shadow = false; },
  # Dunst notifications: subtle acrylic
  { match = "class_i = 'dunst' || class_i = 'Dunst'";
    opacity = 0.96; corner-radius = 12; blur-background = true; shadow = false; },
)
```

- Normal apps default to opaque; kitty uses its own `background_opacity = 0.94` and browser
  windows stay opaque, so no global `opacity-rule` is used (avoids double-dimming and text blur).
- If `class_i = 'pcmanfm-qt' && window_type != 'desktop'` syntax is rejected by the installed
  picom, split the match or rely on rule ordering with the desktop rule last; verify with the
  live config. `class_i` is case-insensitive; check the actual `WM_CLASS` with `xprop`.
- Nested `blur: { ... }` and `rules` are supported in picom 13; top-level `blur-*` keys and CLI
  flags remain accepted for compatibility. Validate before enabling autostart.
  If picom fails, fall back to `~/.config/picom/picom-xrender.conf`:
  `backend = "xrender"; blur-background = false; blur: { method = "none"; };` (no acrylic/blur,
  lower CPU; keep `corner-radius` optional, test on HD 520).
- Intel HD 520 tuning: `dual_kawase` with `size=5, strength=5` is moderate; if CPU/fan rises, drop
  to `size=4, strength=3` or reduce blur to overlays only. Reference 1.3-style `size=10,
  strength=8–10` is intentionally NOT recommended as default.
- Fading is subtle (0.04 steps, 10 ms); disable fading (`fading = false`) if video/tearing issues
  appear. Keep `unredir-if-possible = false` to avoid rounded-corner/flicker interactions; test
  fullscreen video on the real session.

### 3.3 pcmanfm-qt desktop (`~/.config/pcmanfm-qt/default/settings.conf`)

Under bare Qtile (no `--profile=lxqt`), use the `default` profile; `lxqt/` only if launched with
`--profile=lxqt`. Suggested `[Desktop]` values:

```ini
[Desktop]
Wallpaper=/home/h/.dotfiles/wallpapers/<warm-eva-or-asuka-image>.png
WallpaperMode=zoom
BgColor=#1a1714
DesktopIconSize=40
DesktopShortcuts=
```

- **Wallpaper:** use a warm amber/cream/red anime image from `/home/h/.dotfiles/wallpapers/`
  (e.g. an Asuka/EVA image with warm tones). The exact screenshot wallpaper was not identified from
  the compressed captures; `WallpaperMode=zoom` avoids tiling and keeps crops edge-to-edge.
  `BgColor=#1a1714` is the fallback behind letterboxing or before wallpaper load.
- **Icons/labels:** `DesktopIconSize=40` matches the 32–40 px reference icons. pcmanfm-qt does not
  expose label shadow or icon-grid spacing in `settings.conf`; labels use the Qt font/palette and a
  dark shadow by default in most LXQt themes. If spacing/contrast needs tuning, handle it via
  lxqt-config-appearance/Qt palette and leave grid spacing at default rather than adding a custom
  stylesheet. White labels (`#f2eee8`) with dark shadow; colorful icons (Adwaita or optional
  Papirus) approximate the reference.
- **Work area/bar overlap:** Qtile's bottom bar sets an EWMH strut; pcmanfm-qt should place icons
  inside the remaining work area. Restart `pcmanfm-qt --desktop` after the bar exists; verify with
  `xprop` / visible icon row that nothing sits under the 44 px bar. Do not enable a second desktop
  manager; keep one `pcmanfm-qt --desktop` from `startup_once`.
- **Picom relationship:** desktop window type is excluded from blur/rounding/shadow, so the
  wallpaper stays sharp and Windows-like desktop icons remain readable. Desktop file manager
  windows (non-desktop `pcmanfm-qt` windows) get the 0.88-opacity blurred acrylic rule.

### 3.4 kitty (`~/.config/kitty/kitty.conf`)

Sharp, near-black terminal over warm wallpaper; terminal text stays legible (unlike the overly
blurred reference 1.3). Repo config uses installed JetBrainsMono Nerd Font (W17), with Noto Sans Mono
fallback if absent.

```conf
font_family      JetBrainsMono Nerd Font
bold_font        auto
italic_font      auto
bold_italic_font auto
font_size        11.0

background        #0d0f10
foreground        #d8d6d2
background_opacity 0.90
selection_background #3a3028
selection_foreground #f2eee8
cursor            #d2b48c
cursor_text_color #0d0f10

# warm muted ANSI palette (approximate)
color0  #1c1916
color1  #d25a4e
color2  #9fbf7a
color3  #d8bd94
color4  #7fa6c9
color5  #b987b5
color6  #8fb8b0
color7  #d8d6d2
color8  #5f574f
color9  #e07a6e
color10 #b6d69b
color11 #e8cba6
color12 #9bbddb
color13 #d0a8cd
color14 #abd1c8
color15 #f2eee8

window_padding_width 12
hide_window_decorations yes
enable_audio_bell no
confirm_os_window_close 0
```

- `background_opacity = 0.94` gives subtle wallpaper bleed without hurting text; do not add a
  separate picom opacity rule for kitty.
- Kitty graphics/image support is on by default (`kitty +kitten icat`, graphics protocol); no extra
  setting needed. If sixel/legacy needed, add `enable_audio_bell no` etc. only; don't disable
  graphics for the visual target.
- `background_opacity` requires a running compositor (picom); if picom is in xrender fallback it
  still works for opacity, but blur will be absent.

### 3.5 dunst (`~/.config/dunst/dunstrc`)

Warm rounded acrylic notifications below the bar top-right. Rounded corners require picom (dunst
itself draws square windows); keep padding internal enough for the radius.

```ini
[global]
    font = JetBrainsMono Nerd Font 10
    width = 340
    height = (80, 180)
    origin = top-right
    offset = (12, 50)
    frame_width = 1
    frame_color = "#3b332b"
    separator_color = frame
    gap_size = 8
    padding = 12
    horizontal_padding = 14
    icon_position = left
    max_icon_size = 48
    format = "<b>%s</b>\n%b"
    markup = full
    alignment = left

[urgency_low]
    background = "#261f1ae6"
    foreground = "#b3aba0"
    timeout = 4

[urgency_normal]
    background = "#261f1aee"
    foreground = "#f2eee8"
    timeout = 6

[urgency_critical]
    background = "#3a2624f2"
    foreground = "#f2eee8"
    frame_color = "#d25a4e"
    timeout = 0
```

- Picom rule for `dunst` adds blur/radius/shadow; exclude notifications from desktop/bar rules.
- `offset` places the first notification 12 px from the right and 50 px from the top edge (the bottom bar's 44 px height does not affect this top-right origin).
- Keep dunst as the sole notification owner (no Qtile Notify widget); system tray via
  extras.StatusNotifier.

### 3.6 rofi launcher overlay (`~/.config/rofi/config.rasi`)

Closest substitute for PowerToys Run (opened with `Win+R`, `rofi -show combi` binding). The
reference overlay is ~640–720 px wide with 14 px corners, warm translucent panel, 44–48 px rows,
18–20 px icons, and selected row lighter with a left accent. Rofi rasi can realize the panel,
rows, icons and selection background; the 3 px left accent stripe is not a direct rasi property, so
the closest is a block selection fill. Validate syntax against rofi 2.1.2 (rasi parser changes are
a known risk).

```css
configuration {
    modes: "drun,run,files,quick-actions";
    show-icons: true;
    icon-theme: "Adwaita";
    font: "JetBrainsMono Nerd Font 11";
    drun-display-format: "{name}";
    matching: "fuzzy";
}
window {
    width: 640px;
    border: 0px;
    border-radius: 14px;
    background-color: #261f1af2;
    padding: 12px;
}
inputbar {
    background-color: #211d19;
    border-radius: 8px;
    padding: 10px 12px;
    children: [ prompt, entry ];
}
prompt { text-color: #d2b48c; }
entry { text-color: #f2eee8; placeholder-color: #8a8276; }
listview {
    lines: 4;
    spacing: 4px;
    scrollbar: false;
    padding: 8px 0 0 0;
}
element {
    padding: 10px 12px;
    border-radius: 8px;
}
element normal.normal { background-color: #00000000; text-color: #f2eee8; }
element selected.normal { background-color: #3a3028; text-color: #f2eee8; }
element normal.active { background-color: #00000000; text-color: #d2b48c; }
element alternate.active { background-color: #00000000; text-color: #d2b48c; }
element normal.urgent { background-color: #3a2624; text-color: #f2eee8; }
element alternate.urgent { background-color: #3a2624; text-color: #f2eee8; }
element selected.active { background-color: #3a3028; text-color: #d2b48c; }
element selected.urgent { background-color: #3a2624; text-color: #f2eee8; }
element-icon { size: 20px; }
element-text { vertical-align: 0.5; }
```

- Rofi's own background alpha needs a compositor; picom rule `class_i = 'rofi'` adds blur, radius
  14 and shadow. If rasi hex-alpha is not accepted by the installed parser, use an opaque warm
  panel `#261f1a` and lower the whole-window opacity with the picom rule (already 0.96).
- Two-line folder/subtitle results shown in the references are not directly guaranteed by drun
  `{name}` formatting; keep single-line titles + icons as the reliable target. If `{generic_name}`
  or markup is supported, append a muted secondary line, but do not make the launcher depend on it.
- **Rofi quick-actions (T20/T21, implemented):** `Ctrl+Tab` cycles to `quick-actions` mode:
  `= EXPR` evaluates arithmetic via Python 3 `ast` (no eval; `+ - * / // % **` and unary signs;
  limits 200 chars, exponent 1000, 10 000-bit result), `? QUERY`/`web QUERY` opens DuckDuckGo,
  `http(s)://…` opens the URL, other text filters files; `python3` is required and `xdg-open` is
  needed for web/URL rows (a visible unavailable row is shown if missing). Warm active/urgent
  states and placeholder `#8a8276` are implemented in `configs/rofi/config.rasi` (T18). No plugins
  (`rofi-calc`/`rofi-emoji` absent), no web previews/unit/date/emoji/Everything integration; T16
  V7 PASS (640 px wide, 4 result lines).

### 3.7 lxqt-config, Qt/GTK theme, icons, cursor

- **lxqt-config-appearance (Qt6 apps: pcmanfm-qt, lxqt-config, Qt dialogs):** choose `Fusion` style
  with a custom dark palette: Window `#1c1916`, WindowText `#f2eee8`, Base `#141210`, AlternateBase
  `#231e1a`, Text `#f2eee8`, Button `#211d19`, ButtonText `#f2eee8`, Highlight `#d2b48c`,
  HighlightedText `#1a1714`, ToolTipBase `#261f1a`, ToolTipText `#f2eee8`, Link `#d2b48c`.
  Icon theme: `Adwaita` (installed; closest to screenshot’s colorful flat icons). If
  `papirus-icon-theme` is later installed, it is close to the reference icon colors.
- **lxqt-qtplugin:** already in the stack; keep it for Qt platform theme integration under bare
  Qtile. Set cursor theme `Adwaita`, size 24 (or 1× DPI equivalent).
- **GTK bridge via `~/.config/xsettingsd/xsettingsd.conf`:** `Net/ThemeName "Adwaita-dark"`,
  `Net/IconThemeName "Adwaita"`, `Gtk/CursorThemeName "Adwaita"`,
  `Xft/Antialias 1`, `Xft/Hinting 1`, `Xft/HintStyle "hintslight"`, `Xft/RGBA "rgb"`.
  Keep exactly one xsettingsd (started once by the Qtile startup hook); no `xfsettingsd`.
- **GTK 3 CSS + CSD + LXQt palette (T23):** `configs/gtk-3.0/gtk.css` applies warm dark GTK3
  overrides (Adwaita `@define-color` token remap); `configs/gtk-3.0/settings.ini` adds
  `gtk-decoration-layout=:minimize,maximize,close` and `gtk-dialogs-use-header=1`;
  `configs/lxqt/lxqt.conf` carries `[General] __userfile__=true` and the warm `[Palette]`
  (Fusion style). Deploy recursively; new/restarted GTK 3 and LXQt/Qt apps pick them up;
  `xsettingsd` remains the single live bridge.
- **Fonts:** Host has JetBrainsMono Nerd Font (installed W17), Noto Sans, Noto Sans Mono and
  Adwaita icons; Inter and Papirus icons are not installed. Configs use JetBrainsMono Nerd Font 10/11
  with Noto Sans Mono fallback; do not silently rely on missing fonts—Qtile/kitty fall back to
  available families.
- **Wallpaper:** repo uses `kaworu.png` with `WallpaperMode=zoom` and `PerScreenWallpaper=true`
  in pcmanfm-qt settings (W17); T48 V10 verified both monitors' wallpapers pixel-identical outside
  icons (historical left 4 icons/right 0 before T70 added 4 helper shortcuts; `~/Desktop` then had
  only 4 files); T70/T72 live: 8 shortcuts primary/left only, right icon-free accepted LIMIT via
  one union `DesktopWindow` (T79/T70/T83). Avoid
  blue/neutral wallpapers—the warm amber/cream cast shows through acrylic surfaces.

### 3.8 Windows styling pieces that are not reproducible on Qtile/X11

- **DWM Acrylic/Mica, Explorer rounded corners, taskbar acrylic blur:** Windows-only composition
  features. Closest substitute: picom GLX dual_kawase blur + `corner-radius = 12` + warm alpha
  surfaces and Qt/rofi/dunst styling.
- **Windows 11 Snap Layouts, taskbar grouping/flyouts, system tray overflow, Win11 notification
  center, PowerToys Run (action search/web search), Explorer tabs/home:** not available as native
  Qtile stack features; use Qtile layouts/group, rofi drun, dunst, pcmanfm-qt.
- **Window titlebars:** Qtile is borderless; reference windows largely hide active borders too.
  Accepting no titlebar matches the visual clean look; if a window needs moving/resizing use
  Qtile's floating drag/resize bindings.
- **Segoe UI / Windows 11 sound and icon set:** substitute JetBrainsMono Nerd Font/Adwaita; no
  Windows assets should be copied into dotfiles.

## 4. Comparison with Windows GlazeWM config

Source: `/home/h/.dotfiles/windows/.glzr/glazewm/config.yaml` (read-only analysis).

| Aspect | GlazeWM config | Screenshot reality | Qtile stack recommendation |
|---|---|---|---|
| Inner gap | `inner_gap: '12px'` | Not clearly visible; floating/reference crops | `layout margin=6` → 12 px gap |
| Outer gap | `outer_gap: 12px` all sides | Screenshots show windows near edges; taskbar full width | Qtile `margin=6` gives 12 px inner / 6 px outer; current plan accepts 6 px outer (exact 12 px outer needs custom layout/screen padding); bar full-width; no extra outer chrome |
| Focus border | `enabled: false` | No visible focus ring | `border_width=0` on layouts/windows |
| Window corners | `corner_style: small_rounded` | 8–10 px rounded Explorer/app windows; 14 px overlay | picom `corner-radius = 12` (rofi 14; desktop/bar 0) |
| Window transparency | `transparency.enabled: false` (focused & others, 95%) | Strong acrylic/blur in Explorer and overlays | picom rules: file manager 0.88 + blur; overlay 0.96 + blur; normal apps opaque; kitty own 0.90 (`kitty.conf`); desktop/bar square |
| Floating behavior | `floating: centered: true` | Floating Explorer/Spotify centered-ish over desktop | Use Qtile floating layout plus existing float rules; center new floats if configured |
| Fullscreen | `fullscreen: maximized: true` | Not demonstrated | picom fullscreen rule disables radius/blur/shadow; Qtile fullscreen group behavior |
| Taskbar | GlazeWM config has none (Windows taskbar outside GlazeWM) | Bottom 38–48 px dark translucent bar, centered icons, right tray/2-line clock | Current: `FloatingPillBar` 44 px transparent window with 42 px centered pill inset 1 px, width min 72% (T48 measured 1382 px), radius 18 px, `#1a1714ee`, `reserve=False`; `PillSpacer` lead/gap markers center `CompactGroupBox` (paired-group dots, T80) + `DockWidget` (T43 open-window icons, `item_width=56`, `icon_size=24`, effective hover 1.45×/100 px/200 ms, T54 screen-group filter, T57 preview clamp/retry, accent underline) + `TaskList` fallback 56 px; right `_volume_widget` (36/22, hover 1.0, `Vol`/`Mute`), two-line `Clock`, `StatusNotifier`, custom `SysBattery` (`BAT n%` + ` CHG`/` AC`), and right-end 12 px `ShowDesktopStrip` (per-monitor Win+D, T76d); taskbar restacked above eligible windows below fullscreen/scratchpad layers (T78b); excluded from picom blur; T16/T48/T72 measured (V8 PASS; V10 accepted primary/left-only LIMIT T79/T70/T83) |
| Task view (Win+Tab) | Windows OS | Windows 11 all-window thumbnail grid | `switcher.py` `TaskView` static all-window grid incl. current window, max 12 items (4×3), cached thumbnails/icon fallback (T24); wired to `Super+Tab` (`mod4+Tab`) in `config.py` (T30); T75c Alt+Tab MRU filters to the cursor monitor's current group with `Win+Alt+Tab` unioning every monitor's current group while `TaskView` stays all-window |
| OSD popup | none (DockWidget volume only) | Windows volume/brightness overlay | standalone `osd.py` (T25) 240×76 warm popup, ~1.5 s auto-close, qtile-extras `PopupRelativeLayout` (the only OSD window; no ctypes/libX11 fallback); volume `pactl`→`wpctl`, brightness sysfs (needs `video` group/udev) or `brightnessctl`; wired to `XF86Audio*`/`XF86MonBrightness*` in `config.py` (T30); `python3 osd.py --self-test` |
| Launcher | PowerToys Run / PowerToys Accents | Warm brown acrylic overlay with rows/icons/subtitles | rofi modes `combi,drun,run,files,quick-actions,window,powertoys-run` (combi-modes `powertoys-run,drun,window,files`) overlay 640 px / radius 14 / 4 lines / warm panel + placeholder/active/urgent states; `quick-actions` `=` safe calculator, `?`/`web` DuckDuckGo, URL open, `> CMD` confirmed shell mode, uuid/hash/base64/service helpers, fd/plocate file search; 3 px stripe + 2-line subtitles + no plugins/web previews accepted LIMIT; T16 V7 PASS (640 px, 4 rows) |
| Wallpaper/desktop | Not in GlazeWM config | Warm amber/red anime wallpaper, colorful desktop icons | pcmanfm-qt desktop, `kaworu.png` with `WallpaperMode=zoom` and `PerScreenWallpaper=true`, 40 px icons (`DesktopIconSize=40`), shortcuts `Home,Trash,Computer,Network` (W17); T79/T70/T83 accepted V10 LIMIT: all 8 shortcuts (4 pcmanfm-qt + 4 helpers) primary/left only via one union `DesktopWindow`, right icon-free (Windows primary-only; no upstream patch planned) |
| Window transparency discrepancy | Config disables transparency (95% enabled=false) yet screenshots are heavily translucent | Acrylic comes from Windows DWM/Explorer/PowerToys layers, not GlazeWM | Don’t copy `transparency.enabled=false`; use targeted picom opacity rules only where the reference needs acrylic |

Key discrepancy: **GlazeWM config alone would produce opaque, borderless, small-rounded windows
with 12 px gaps; the acrylic, rounded Explorer and centered warm taskbar in the screenshots are
Windows 11 shell effects layered on top.** For Qtile, the closest faithful translation is:
12 px gaps + no focus borders (GlazeWM) **plus** picom dual_kawase/radius/opacity + styled Qtile
bar/pcmanfm/rofi/dunst (Windows shell effects). Do not blindly copy GlazeWM’s disabled
transparency; do keep its 12 px gaps and borderless look. The old `show_all_in_taskbar: false`,
`hide_method: cloak` and ignore rules in GlazeWM have no direct visual analog; Qtile DockWidget
and TaskList fallback show the bar screen's current-group windows only (T54; focused included,
desktop excluded), while Win+Tab `TaskView` is all-window.

## 5. Risks and open questions

1. **Intel HD 520 cost:** dual_kawase `size=5, strength=5` is already a compromise; heavy blur
   (reference 1.3) risks high CPU/GPU load and fan noise. Blur FPS/tearing is unmeasured on the
   HD 520; validate on the real T470s login (nested X invalid), fallback is `size=4, strength=4`
   or xrender (no blur). Keep desktop/bar/fullscreen excluded.
2. **Screenshot color accuracy:** all captures are resized/Google-compressed; hexes, radii and
   blur strength are estimates. Verify against the live display under the same wallpaper, then
   adjust palette tokens once. Screenshot content also depends on Windows 11 accent/transparency
   accessibility settings, which are unknown.
3. **Fonts/icons:** host has JetBrainsMono Nerd Font (W17), Noto Sans/Noto Sans Mono and Adwaita
   icons; Inter and Papirus icons are absent. Configs use JetBrainsMono Nerd Font with Noto Sans
   Mono fallback; installing extra packages is optional and outside the lean package set.
4. **Picom 13 syntax:** nested `blur: {...}` is preferred and `rules` behavior must be validated
   against the installed picom 13-2; top-level `blur-*` keys remain accepted for compatibility.
   `class_i` names (`rofi`, `dunst`,
   `pcmanfm-qt`) should be checked with `xprop` in the live session; if a rule does not match,
   adjust `WM_CLASS` matches rather than disabling global opacity.
5. **Rofi 2.1.2 rasi compatibility:** hex-alpha background and some layout properties may differ
   from older rofi theme syntax; validate visually. The selected-row left accent stripe and
   two-line folder subtitles from the reference are not guaranteed by rasi; block highlight and
   single-line rows are the reliable fallback. `quick-actions` (T20/T21) is implemented as a
   custom script mode (`=` safe Python-ast arithmetic with 200-char/exp-1000/10 000-bit limits,
   `?`/`web` DuckDuckGo, URL and file passthrough; needs `python3`, `xdg-open` for web/URL); no
   plugins/web previews/emoji/unit/date/Everything; T16 V7 PASS.
6. **pcmanfm-qt desktop limits:** `settings.conf` exposes icon size/wallpaper but not label shadow
   or icon grid spacing; work-area/bar overlap depends on Qtile setting its strut before
   pcmanfm-qt starts. Verify desktop icons don’t sit under the bar and no duplicate desktop
   daemons run. pcmanfm-qt 2.5.0 X11 creates one union `DesktopWindow` (3840×1080) and renders
   all 8 shortcuts on primary/left only; right monitor icon-free is an accepted V10 LIMIT
   (T79/T70/T83; Windows screenshots/dotfiles primary-only; Wayland fixes #2206/#2208 not
   applicable; optional upstream patch not planned).
7. **Wallpaper:** repo uses `kaworu.png` with `WallpaperMode=zoom`/`PerScreenWallpaper=true`
   (W17); the exact reference wallpaper is unmatched. T48 V10 verified both monitors' wallpapers
   pixel-identical outside icons, with historical 4 left/0 right icons (`~/Desktop` then had only
   4 files before T70 added the 4 helper shortcuts); T70/T72 live measure 8 left/0 right, accepted
   LIMIT via one union `DesktopWindow` (T79/T70/T83); confirm with the user if a specific image
   is required.
8. **Semantics vs. reference:** 12 px gaps/floating behavior are inferred from GlazeWM rather than
   clearly measurable in the screenshots; confirm gap preference if the desktop should be denser
   or fully edge-to-edge. The reference is Windows 11; exact DWM acrylic/Mica, Snap Layouts and
   PowerToys Run behavior are out of scope for Qtile.
9. **Measurement status/limitations:** T16 V1–V14 measured (see [VISUAL_PARITY.md](./VISUAL_PARITY.md)
   §3); T48 re-measured **V8 PASS** (focused alpha 0.9402/0.9404, unfocused 0.8786/0.8793, r≈12 px,
   blur ratio 0.7162, borderwidth 0, one picom) and **V10 ACCEPTED LIMIT** (T79/T70/T83: all 8
   shortcuts primary/left only, right icon-free, one union `DesktopWindow`; T48 historical right
   wallpaper/bar PASS, left 4/right 0 icons and `~/Desktop` only 4 files before T70/T72), and recorded the T48
   hover-preview live defect (`_timer_ready=False`, preview did not open; T57 clamps preview to
   `bar.screen` and retries failed show); no native titlebars/buttons (borderless, CSD only; GTK 3
   CSD layout/header keys + `gtk.css` warm overrides + `lxqt.conf` warm palette, T23, apply to
   new/restarted apps); picom blur FPS/tearing unmeasured on HD 520; no automatic idle lock/locker
   (T14; optional manual verified locker only); Win+Tab task view (`switcher.py` `TaskView`, capped
   at 12) and `osd.py` are wired in `config.py` (T30); OSD brightness sysfs needs `video` group/udev
   or `brightnessctl`; desktop shortcuts via `scripts/desktop-shortcuts.sh` (T22, no elevation);
   `visual-smoke.sh` gives targeted V5/V7/V9/V12 evidence only, not full V1–V14.

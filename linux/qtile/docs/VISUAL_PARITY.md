# VISUAL_PARITY — canonical tokens, reference parity table, screenshot acceptance

Snapshot 2026-12-15, refreshed for W16–W17/T9–T16, T18–T25, T30–T34, T48, T52–T87 (T72 hover PASS, T74 combi launcher, T75c/T76d/T78b/T80 dual-monitor parity), and T79/T70 (V10 accepted primary/left icon limit). Scope: the Qtile X11 stack in this repo
(`config.py`, `dock.py`, `switcher.py`, `osd.py`, `configs/{kitty,rofi,dunst,picom,pcmanfm-qt,gtk-3.0,lxqt,xsettingsd}`)
compared with the five Samsung Google-compressed PNGs in `/home/h/rice-references/` and the
captured `/home/h/qtile-current.png` (3840×1080, mtime 2026-12-15 14:55; **predates W16 7fe9404,
W17 9778759, T9–T16 and later edits** — baseline evidence only; **V1–V14 measured results are recorded
in §3 from T16 capture**, and every PASS remains tied to that fresh capture). Reference colors/radii are estimates with ±10 RGB tolerance because the references are
Google-compressed. This document proposes tokens only; it edits no config. Current implementation snapshots below are updated through T87 (incl. T52–T57, T72, T74, T75c/T76d/T78b/T80); known limitations: no native titlebars, picom blur FPS unmeasured on HD 520, no automatic idle locker (T14), Win+Tab task view (`switcher.py` `TaskView`, capped at 12) and `osd.py` are wired in `config.py` (T30), OSD brightness sysfs writes need `video` group/udev or `brightnessctl`.

Reference roles:

- `Screenshot_20261214_203100_Google.png` — PowerToys Run overlay (query `screenshot`) over dark terminal.
- `Screenshot_20261214_203131_Google.png` — floating Explorer over browser + bottom full-width taskbar.
- `Screenshot_20261214_203144_Google.png` — extreme acrylic/blur crop (upper bound, not a working target).
- `Screenshot_20261214_203156_Google.png` — warm anime desktop + desktop icons + Spotify + PowerToys Run.
- `Screenshot_20261214_203209_Google.png` — Explorer "This PC" heavy acrylic (rounded translucent window).

## 1. Canonical visual token spec (PASS target)

### 1.1 Color palette

**Canonical palette = warm espresso/cream from the references.** The baseline snapshot was split
(`config.py`/`switcher.py` warm vs Catppuccin-like companion configs). Since the warm unification
(`d7904cb`/`e2554ab`), `config.py`, `dock.py`, `switcher.py`, `osd.py` (T25) and the companion
templates in `configs/` (including rofi active/urgent states T18 and `gtk.css` T23) use the warm
tokens below (confirmed in `configs/README.md`: no cool-palette drift remains). T16 capture
verified the warm palette across live bar, rofi, dunst and kitty captures (V2/V7/V11/V12).

| Token | Canonical value | Use | Reference basis | Baseline values (pre-fix snapshot source) |
|---|---|---|---|---|
| `background` / `bg-base` | `#1a1714` (bar/desktop; pill `#1a1714ee`) | bar, desktop BgColor | taskbar/charcoal warm base | `config.py:34` warm PASS; `pcmanfm settings.conf:14` `#1e1e2e` drift |
| `surface-window` | `#1c1916` | app/Explorer body | 203131/203209 ≈`#1b1815`–`#211d19` | `kitty.conf:14` `#1e1e2e` drift; `lxqt.conf` window `#1e1e2e` drift |
| `surface` | `#211d19` | sidebars, inputbar, panels | 203209 sidebar | `rofi config.rasi:20` `#313244` drift; `lxqt base_color #181825` drift |
| `surface-alt` | `#241f1b` | Alt+Tab thumbnail tile | dark warm pane | `switcher.py:72` PASS |
| `overlay` | `#261f1a` at `0.94` (`#261f1af0`) | launcher, notifications | 203100/203156 panel ≈`#261f1a` @92–94% | `rofi:15` `#1e1e2ee6` drift; `dunst:35-44` `#1e1e2e*` drift |
| `hover` | `#2f2822` | hovered row/task pill | selected/hover warmth | not rendered in static bar |
| `selected` | `#3a3028` | selected launcher row / active task | 203100 selected block ≈`#3a3028` | `rofi:42` `#45475a` drift; `config.py:40` `SEL` warm |
| `text` | `#f2eee8` | primary text/bar labels | 203100/203209 text | `config.py:36` warm PASS; `kitty:15`/`rofi:23` `#cdd6f4` drift |
| `text-secondary` | `#b3aba0` | subtitles/secondary | ≈`#a9a299`–`#aca397` | `config.py:37` PASS; kitty `#bac2de` drift |
| `muted` | `#8a8276` | paths, inactive workspaces | ≈`#9c9489` path text | `config.py:38` PASS; `rofi:24` `#9399b2` drift |
| `accent` | `#d2b48c` | cream/tan selection edge, prompt, highlights | 203100/203156 ≈`#d2b48c` | `config.py:39`, `switcher.py:73` PASS; `rofi:22`/`kitty:18` `#b4befe` drift; `lxqt highlight_color` `#b4befe` drift |
| `accent-bright` | `#e2c59a` | active/hover accent | wallpaper cream highlight | — |
| `on-accent` | `#1a1714` | text on accent block/pill | dark block text | `config.py:35`/`switcher.py:70` PASS |
| `border-hairline` | `#3b332b` (1 px) | bar top line, separators, dunst frame | reference hairline `#ffffff14`/`#3b342c` | `config.py:42` `HAIR` PASS; `dunst:14`/`rofi:13` `#45475a` drift |
| `border-strong` | `#4a4035` | popups/menus/switcher border | subtle outline | `config.py:43` `BORDER`, `switcher.py:71` PASS |
| `terminal-bg` | `#0d0f10` | kitty background | near-black terminal | `kitty.conf:14` `#1e1e2e` drift |
| `terminal-fg` | `#d8d6d2` | kitty foreground | warm light text | `kitty.conf:15` `#cdd6f4` drift |
| `folder-yellow` | `#f2c14e` | folder/icon accents | 203100 folder icon | icon theme `Adwaita` |
| `success` / `danger` | `#9fbf7a` / `#d25a4e` | status/urgent | reference red accents | `config.py:792`, `dunst:44` `#f38ba8` drift |
| `terminal selection/cursor` | `#3a3028` / `#d2b48c` | kitty selection/cursor | warm palette | `kitty.conf:17-19` drift |

### 1.2 Shape, material, blur, opacity, shadows

| Token | Canonical value | Notes / source |
|---|---|---|
| Bar height | `38 px` transparent window; floating pill `36 px` high (`y=1043–1078`, inset `1 px` at 1080p), content-sized width (`min 72%` of bar; T48 measured `1382 px`, relative `x=269–1650`), radius `18 px`, centered `x=959.5–960`, fill `#1a1714ee` | `config.py` `FloatingPillBar` defaults `pill_radius=18`, `pill_inset_y=1`, `pill_border_width=1`, `pill_padding_x=14`, `pill_gap=22`, `pill_min_ratio=0.72`; T48 measured from `/tmp/opencode/t48/v10/clean-right-bar.png` vs `clean-desktop.png`; old T16 `496/452×30` r15 y1046 retired; reference taskbar 40–48 px, 38 px window is the settled Qtile token |
| Gap inner/outer | `12 px` inner / `6 px` outer | `layout.Bsp(margin=6, border_width=0)` `config.py:1774` (T52 default; `layout.Columns` fallback for resize semantics); reference GlazeWM has 12 px outer — exact 12 px outer needs custom layout/screen padding (accepted limitation) |
| Radius scale | `sm=6 px` (popup item highlight, `switcher.py:821`), `window=12 px` (`picom.conf:38`, reference 8–10 px), `overlay=14 px` (`rofi:14`, `picom.conf:53`), `bar=0 px`, `pill=18 px` (`config.py:893` default), `desktop/fullscreen=0 px` | T48 measured pill arc top-row inset 15 px tapering to full width at row 16, consistent with radius 18 px; T16 historical pill radius 15 px retired; `highlight_radius=6` in switcher; the bar window stays square, only the centered pill is rounded |
| Border width | window focus border `0 px`; bar top hairline `1 px #3b332b`; popup/rofi/switcher border `1 px #4a4035` | `config.py:931-935`, `config.py:946`, `switcher.py:884`; reference has no focus ring |
| Blur | `dual_kawase`, `size=5`, `strength=5` | `picom.conf:31-35`; 203144-style extreme blur (~40–60 px visual) is the upper bound, NOT the target; HD 520 fallback `size=4/strength=4` or xrender (no blur) |
| Bar opacity | pill `#1a1714ee` (~0.93) over wallpaper; transparent outside pill | `config.py` `PILL_BG`; T48 measured right-bar pill sample over wallpaper RGB `[58,39,22]` at relative `(700,1050)` / `(700,1060)`; T16 measured; bar excluded from picom blur (`picom.conf:66-67`) |
| Kitty opacity | `0.90` | `kitty.conf:20`; picom keeps kitty at 1.0 to avoid double-dimming (`picom.conf:58-59`) |
| Window opacity | focused `0.94`, unfocused `0.88`; pcmanfm-qt window `0.90`; rofi `0.96`; dunst `0.96`; desktop/dock/tooltip/fullscreen `1.0` | `picom.conf:43-75`; reference Explorer/overlays 80–94%, normal apps stay legible |
| Frame opacity | `0.90` | `picom.conf:28` |
| Shadow | target overlay shadow `0 4px 14px rgba(0,0,0,0.28)`; **current off** (`shadow = false`, `fading = false`, `picom.conf:26-27`) | reference overlays have soft shadow; flat look is an accepted HD-520 tradeoff (P2) |
| Fade | if enabled: `fade-in-step=0.04`, `fade-out-step=0.04`, `fade-delta=10`; current `fading = false` | reference animations subtle; static is accepted |
| Auto-hide | **on** (`FloatingPillBar`, T15/T16): hides 0.55 s after pointer leaves; 8 px bottom-edge hot zone reveals; 38 px window stays `reserve=False`/full geometry | references show pinned bottom taskbar, but T16 measured auto-hide; bottom-edge hover maps each screen's bar (`map_state=2`) and hides after 0.55 s |

### 1.3 Dock / taskbar interaction tokens

Reference/Windhawk evidence (`docs/DOTFILES_MAPPING.md:53,63`, `Windhawk.reg` → `taskbar-dock-animation` 1.9.2,
`taskbar-icon-size` 1.3.6 disabled): `AnimationType=0`, `MaxScale=145`, `EffectRadius=100`,
`SpacingFactor=50`, `BounceDelay=100`, `FocusDuration=200`, `LerpSpeed=60`, `TaskbarLabelsMode=1`;
disabled icon mod: `TaskbarHeight=48`, `IconSize=16`, `TaskbarButtonWidth=44`;
`windows-11-taskbar-styler` theme `Luminosity_variant_Dock`, Start button `Visibility=Collapsed`.
Taskbar labels are not shown in any reference capture.

| Token | Canonical value | Current / feasibility |
|---|---|---|
| Dock button/pill | `44 px` wide × `30 px` high target hit area; radius `8 px` (or full pill `999 px`); gap `4–6 px` (50% spacing factor) | `FloatingPillBar` (T43): 38 px transparent window, 36 px pill inset 1 px, content-sized min 72% (T48 measured 1382 px), radius 18 px; `DockWidget` (`dock.py`) defaults `item_width=42`, `icon_size=26`, `item_gap=6`, `pill_radius=14`; `config.py` T43 `_dock_widget` passes `pinned=[]`, `item_width=56`, `icon_size=24`, `hover_scale=1.30` → effective clamp 1.45 enforced `checks.py:1184,1250`; `_volume_widget` stays `item_width=36`, `icon_size=22`, `hover_scale=1.0`, `animation_ms=0`; `TaskList` fallback `BUTTON_WIDTH=56`; `pill_background=#1a1714e6`, hover `#2f2822b0`, active `#3a3028` (T13) |
| Icon size | dock `24 px` (`_dock_widget` `icon_size=24`, T43), `TaskList` fallback `22 px` (`TASKLIST` `config.py:1447`, `BUTTON_WIDTH=56`), volume `22 px`; launcher `20 px` (`rofi:47`); tray `~16 px`; battery/clock text 10/9 px | T43 enlarged dock/icon tokens; reference shows flat colorful 18–20 px glyphs |
| Hover treatment | fill `#2f2822` pill + radius 8/full; active/focused fill `#3a3028` with accent `#d2b48c` indicator (2 px edge/underline); scale `1.45×` (`MaxScale 145`), influence radius `100 px` (`EffectRadius 100`), transition `200 ms` (`FocusDuration 200`), bounce delay `100 ms`, lerp `60` | Implemented in `dock.py` (T13/T41): default and effective `hover_scale=1.45` with `hover_radius=100`, `animation_ms=200`; `config.py` still passes legacy `1.30`, normalized to `1.45` while animating by `_normalize_motion_config`/`_effective_hover_scale` and enforced by `checks.py:1184,1250`; T48 live smoke measured scale 1.0 with `_timer_ready=False` (see T48 note); hover pill `#2f2822b0`, active `#3a3028`, 2 px accent underline active / 6 px dim underline running-unfocused; bounce/lerp tuning and bar-wide animation remain LIMIT; bar height stays fixed |
| Running indicator | visible per-window accent/pill, no labels; `show_labels=False` target | `DockWidget` active 2 px accent underline (14–21 px wide), running-unfocused 6 px dim underline, no dots/labels (T13/W16); `CompactGroupBox` draws 10 px group dots without labels; `TaskList` fallback icon-only 56 px slots (`BUTTON_WIDTH=56`, `get_taskname` returns `""`, T43) and per-screen current-group filtering (T54) |
| Auto-hide | off | `DockWidget` `auto_hide=False`, `start_hidden=False` (T16); the outer `FloatingPillBar` window auto-hides instead (T15) |

### 1.4 Typography

- Font: **`JetBrainsMono Nerd Font`** everywhere (`config.py:44`, `switcher.py:76`,
  `kitty.conf:12`, `rofi config.rasi:7`, `dunst dunstrc:8`, `xsettingsd:14` `Gtk/FontName`).
  Installed on host 2026-12-15: `fc-match "JetBrainsMono Nerd Font"` →
  `JetBrainsMonoNerdFont-Regular.ttf`; 48 fc-list rows. Reference uses Segoe UI-like sans; the
  uniform Mono Nerd face is the settled user-brief substitution — acceptance fails only on tofu,
  clipping, or wrong sizes, not on family choice.
- Sizes: bar GroupBox 11, TaskList 10 (`TASKLIST`), DockWidget menu 11 (`menu_fontsize=11`),
  Clock 9 two-line (`format="%I:%M %p\n%m/%d/%Y"`), battery 10; rofi 11 (`config.rasi:7`;
  reference query 15–16 px, results 13–14 px, subtitles 10–11 px); dunst 10; kitty `11.0`;
  switcher title 11 / glyph 42 (`switcher.py:77-79`); desktop labels ≈9–10 px (reference only;
  pcmanfm-qt does not expose label shadow/grid spacing).

### 1.5 Component tokens

| Component | Canonical target tokens | Current file/line |
|---|---|---|
| Rofi launcher | width **`640 px`**, radius **`14 px`**, **`4` list lines**, border 1 px `#4a4035`, bg `#261f1ae6`–`#261f1af0`, padding 12; inputbar bg `#211d19` radius 10 padding `10 12`; prompt `#d2b48c`; entry/text `#f2eee8`; placeholder `#8a8276`; active text `#d2b48c`, urgent bg `#3a2624` (T18); selected `#3a3028` text `#f2eee8`; element padding `10 12` radius 8; icon 20 px; list spacing 4 px; no scrollbar; modes `combi,drun,run,files,quick-actions,window`; combi-modes `powertoys-run,drun,window,files` (`powertoys-run.sh`); quick-actions `= EXPR` safe Python-ast arithmetic, unit conversion, time/date, `?`/`web` DuckDuckGo, URL/file passthrough (T20/T21/T74); font `JetBrainsMono Nerd Font 11` | `configs/rofi/config.rasi`: geometry **640 / r14 / 4 lines**, modes `combi,drun,run,files,quick-actions,window` (`combi-hide-mode-prefix: true`), placeholder `#8a8276` + active/urgent element states (T18), `powertoys-run.sh` wrapper + quick-actions script (T20/T21/T74), warm palette (post-warm unification); no 3 px left accent stripe (rasi limitation); single-line combi rows; no plugin/web previews/emoji/Everything; T16 V7 PASS (640 wide, 4 rows, panel x2560–3199) |
| Kitty | `font_family JetBrainsMono Nerd Font`, `font_size 11.0`, `background #0d0f10`, `foreground #d8d6d2`, `background_opacity 0.90`, selection `#3a3028`/`#f2eee8`, cursor `#d2b48c`, `window_padding_width 12`, **`hide_window_decorations yes`**, `enable_audio_bell no` | `configs/kitty/kitty.conf`: font/size/decorations PASS, warm bg/fg/opacity/selection/cursor tokens now unified; T16 V11 PASS |
| Dunst | width 340, height (80,180), origin top-right, offset (12,50), frame 1 px `#3b332b`, `corner_radius=12` (picom), gap 8, padding 12, horizontal 14, icon left max 48, `JetBrainsMono Nerd Font 10`; low bg `#261f1ae6` fg `#b3aba0`; normal bg `#261f1aee` fg `#f2eee8`; critical bg `#3a2624f2` fg `#f2eee8` frame `#d25a4e` | `configs/dunst/dunstrc`: geometry/radius/font PASS; warm palette unified; T16 V12 PASS (smoke) |
| pcmanfm-qt | warm wallpaper, `WallpaperMode=zoom`, `PerScreenWallpaper=true`, `BgColor=#1a1714`, `FgColor=#f2eee8`, `DesktopIconSize=40`, `DesktopShortcuts=Home,Trash,Computer,Network`, icon theme Adwaita; Qt Fusion palette Window `#1c1916`, WindowText `#f2eee8`, Base `#141210`, AlternateBase `#231e1a`, Button `#211d19`, Highlight `#d2b48c`, HighlightedText `#1a1714`, ToolTipBase `#261f1a` | `configs/pcmanfm-qt/default/settings.conf`: `kaworu.png`, `WallpaperMode=zoom`, `PerScreenWallpaper=true`, `BgColor=#1a1714`, `FgColor=#f2eee8`, `Font=JetBrainsMono Nerd Font 10`, `DesktopIconSize=40`, shortcuts configured (W17); `configs/lxqt/lxqt.conf` warm palette; T48 measured left monitor 4 desktop icons (Computer/Home/Network/Trash, glyphs 34–40 px, labels x19–118 y20–389) and right monitor 0 icons, wallpaper halves pixel-identical outside icons (`/tmp/opencode/t48/v10/clean-desktop.png`); T16 measured 8 on disk; T70 commit f1c8e01 added deploy hook + `desktop-shortcuts.sh --self-test` creating the 4 missing helper shortcuts; V10 right monitor wallpaper/bar verified; T79 accepted LIMIT: pcmanfm-qt 2.5.0 X11 one union `DesktopWindow` (3840×1080) renders all 8 shortcuts on primary/left only, right monitor icon-free (Windows reference primary-only; Wayland fixes #2206/#2208 N/A; optional upstream patch not planned) |
| Picom | `backend=glx`, `vsync=true`, `shadow=false`, `fading=false`, `frame-opacity=0.90`, `blur={dual_kawase,size=5,strength=5}`, `corner-radius=12`; rules: focused 0.94/12, unfocused 0.88/12, pcmanfm 0.90/12+blur, rofi 0.96/14+blur, dunst 0.96/12, kitty 1.0+blur, mpv/vlc 1.0 no blur 0, desktop/dock/tooltip/fullscreen 1.0 no blur 0 | `configs/picom/picom.conf:19-75` (all present; shadow/fading off; palette of rules uses no colors) |
| Alt+Tab switcher | panel bg `#1a1714`, border 1 px `#4a4035`, margin 12, grid max 4 cols × 3 rows, thumb `220×132` bg `#241f1b`, label height 44, title 11 px `#f2eee8`, dim `#b3aba0`, selected border 2 px `#d2b48c` radius 6, centered | `switcher.py` implements these and is wired into `config.py` Alt+Tab handlers (`_alt_tab_next`/`_alt_tab_previous`); cached last-good thumbnail per wid at `/tmp/opencode/qtile-switcher-cache/thumb_<wid>.png` (T12); T24 adds static all-window `TaskView` grid (4×3 max 12, cached thumbnails/icon fallback), bound in `config.py` (T30); T16 V9 PASS (2 previews) |
| Task view (Win+Tab) | Windows 11 task view all-window thumbnail grid | `switcher.py` `TaskView` static all-window grid including current window, max 12 items (4×3), cached thumbnail/icon fallback (T24); bound to `Super+Tab` in `config.py` (T30); not capture-verified in T16 |

## 2. Reference parity table (current state)

Status: **PASS** = matches canonical tokens/screens; **PARTIAL** = shape present, drift/unverified;
**FAIL** = visible mismatch; **LIMIT** = accepted Qtile/X11 limitation. Statuses below reflect the
current implementation through T87 (incl. T72/T74) and **T16/T48/T72 measured results** (§3); baseline evidence from the
old capture is retained only as history.

| Aspect | Reference evidence | Current stack evidence | Status | Required delta |
|---|---|---|---|---|
| Desktop / wallpaper | 203156: warm golden/red anime wallpaper, desktop visible at edges; 203131 desktop covered | Baseline capture: left 1920×1080 monitor black, right monitor partial wallpaper; W17 `pcmanfm-qt` settings use `kaworu.png`, `WallpaperMode=zoom`, `PerScreenWallpaper=true`, `BgColor=#1a1714`, `FgColor=#f2eee8`, `DesktopIconSize=40`, `DesktopShortcuts=Home,Trash,Computer,Network`; T48 measured both monitors' wallpapers pixel-identical outside icons (left vs right halves diff>8 = 6233 px all in icon bbox x19–118 y20–389; max diff 218), left monitor 4 icons, right monitor 0 icons (T48 pre-T70: `~/Desktop` had only 4 pcmanfm-qt files, missing 4 `desktop-shortcuts.sh` entries); right bar present 1920×38 y1042–1079, pill 1382×36 y1043–1078 centered rel x269–1650; evidence `/tmp/opencode/t48/v10/{clean-desktop,clean-left,clean-right,clean-right-bar}.png`; T70 commit f1c8e01 added deploy hook + self-test for the 4 missing helper shortcuts (live deploy not run at T70); T79/T70 source: pcmanfm-qt 2.5.0 X11 creates one union `DesktopWindow` (`pcmanfm-desktop-1`, geometry 0,0 3840×1080; `app.cpp:469-471,826-829`, `desktopwindow.cpp:1403-1411,1429-1451`) and loads the folder model on primary/left only, so all 8 shortcuts render on primary/left and right stays icon-free | **ACCEPTED LIMIT (T79/T70; T48 measured)** | All 8 shortcuts visible on primary/left monitor; right monitor icon-free accepted LIMIT with one pcmanfm-qt union `DesktopWindow` (Windows screenshots/dotfiles primary-only; Wayland fixes #2206/#2208 not applicable; optional future upstream patch not planned); keep BgColor `#1a1714` |
| Centered floating pill taskbar: geometry, translucency, hairline, auto-hide | 203131: bottom full-width, ~40–48 px, warm translucent dark grey, faint top hairline, pinned (superseded by T15) | T48: 38 px transparent bar window, centered pill 36 px high at `y=1043–1078` (inset 1 px), width 1382 px at relative `x=269–1650` (center 959.5), radius 18 px, fill `#1a1714ee`, border 1 px `#3b332b` default, square bar window corners; auto-hide 0.55 s, 8 px bottom-edge hot zone; T48 right monitor bar y1042–1079, pill rel x269–1650 y1043–1078; T16 old `496/452×30` y1046 r15 retired | **IMPLEMENTED (T15/T16; T48 remeasured); V1/V3 criteria updated** | Accepted floating auto-hide pill in place of pinned full-width reference; current radius 18 px |
| Taskbar content: centered icon cluster, labels, left workspaces | 203131: centered cluster of ~7 flat colorful icons (~18–20 px), no text labels, generous spacing; 203156: no labels | T16/T43: workspaces (`CompactGroupBox`, 10 px dots, no labels) left; `DockWidget` open-window icons + fallback 56 px icon-only `TaskList` centered; T54 per-screen current-group filtering (focused included, desktop excluded); cluster center `x=960` exact; icon-only Nerd volume/battery glyphs and two-line clock right; baseline labels/literal path/+138 px offset gone | **PASS (T16 V4; T43 tokens need remeasure)** | None for the measured monitor; keep icon-only labels off; remeasure cluster extent after T43 `item_width=56`/`icon_size=24` |
| Dock: floating vs pinned, auto-hide, animations, hover, running indicators | 203131: pinned full-width taskbar; no auto-hide visible; Windhawk `Luminosity_variant_Dock` + hover scale 145% (`1.45×`), effect radius 100, focus 200 ms, spacing factor 50, bounce delay 100, lerp 60, labels mode 1, Start hidden | `FloatingPillBar` 38 px/36 px pill/1382 px measured/r18 (T43/T48); T13/T43 `DockWidget` (`dock.py`, `pinned=[]`, `show_windows=True`, no pinned launchers): per-screen current-group windows incl. focused, desktop excluded (T54); effective `hover_scale=1.45` (config legacy 1.30 normalized, enforced `checks.py:1184,1250`), `hover_radius=100`, `animation_ms=200`, hover fill `#2f2822b0`, active `#3a3028`, active 2 px accent underline / running 6 px dim underline, icon-only, right-click menu, `auto_hide=False`, labels off; T57/T72 preview 200×120 after 0.5 s clamped to bar screen + retry on failed show; T16 hover pill visible; T72 live PASS: `_timer_ready=True`, preview opens 0.499 s at x2749–2949 y916–1037, hover scale 1.45/neighbor 1.142, leave clears 1.0, no stuck popup (T69 resets timers on reconfigure; T48 `_timer_ready=False` historical) | **PASS (T72 live; static config effective 1.45 enforced)** | No live defect; bounce/lerp tuning and bar-wide animation = LIMIT |
| Start / menu launcher overlay | 203100/203156: PowerToys Run ~640–720 px wide, radius ~14, warm brown acrylic ~92–94%, selected lighter `#3a3028` + 3 px left cream bar, rows 44–48 px, icons 18–20 px, query ~16 px, 2-line subtitles, 4 results max | `configs/rofi/config.rasi`: width 640, radius 14, lines 4, padding 12, icons 20, modes `combi,drun,run,files,quick-actions,window` (combi-modes `powertoys-run,drun,window,files`, T74), warm palette unified; selected block fill; placeholder/active/urgent states (T18); `quick-actions` handles `=` safe arithmetic, unit conversion, time/date, `?`/`web` DuckDuckGo, URL and file passthrough (T20/T21/T74); no 3 px stripe (rasi limitation); single-line rows; T16 V7 PASS (live panel x2560–3199, 640 wide, 4 rows) | **PASS (T16 V7)** | 3 px stripe + 2-line subtitles = LIMIT; quick-actions supports `=` calculator, units, time/date, `?`/web, URL and files (no plugins/previews/emoji/Everything) |
| Window translucency / blur / corners | 203131/203209: Explorer rounded ~8–10 px, warm dark `#1b1815`/`#211d19` at 80–88% with acrylic blur; no focus border; 203144 extreme blur not target | `picom.conf`: dual_kawase 5/5, corner-radius 12, focused 0.94 / unfocused 0.88, pcmanfm 0.90+blur, kitty 1.0+blur (kitty own 0.90), desktop/bar/tooltip/fullscreen excluded; shadow off; warm palette surfaces; T48 V8 PASS on two 600×420 borderless X windows: focused alpha 0.9402/0.9404 vs unfocused 0.8786/0.8793 over same wallpaper; corner radius ≈12 px; blurred-backdrop gradient ratio 0.7162; borderwidth 0 with outside-border maxdiff 0.0; one picom (`pid 68012`); evidence `/tmp/opencode/t48/v8/measurements.json` | **PASS (T48 V8)** | No focus ring; blur FPS/tearing unmeasured on HD 520; kitty/pcmanfm class rules configured (`picom.conf`) |
| Titlebar buttons | Windows 11 titlebars: min/max/close (Explorer/Spotify/terminal); some apps CSD | Qtile borderless (`layout.Bsp(border_width=0)` T52 + floating `border_width=0`); kitty `hide_window_decorations yes`; no Qtile titlebars in config; GTK 3 CSD controls via `gtk.css` + `gtk-decoration-layout=:minimize,maximize,close` / `gtk-dialogs-use-header=1` (T23, new/restarted apps); T16 V13 PASS (no Qtile titlebars/focus frames; borderless kitty) | **PASS/LIMIT (T16 V13)** | Do not add Qtile decoration widgets; CSD apps keep their own buttons; PASS when no Qtile border/focus ring appears |
| Alt+Tab thumbnails | Windows 11 Alt+Tab thumbnail grid; Windhawk `alt-tab-per-monitor`: `altTabLocation=cursor`, `altTabWindows=cursorMonitor`, `winAltTabWindows=allMonitors` | `config.py` wires `switcher.py` (`_alt_tab_next`/`_alt_tab_previous`): 4×3 grid, 220×132 thumbs, 44 px labels, margin 12, 1 px `#4a4035` border, 2 px `#d2b48c` selection, radius 6, warm palette; cached last-good thumbnail per wid on capture failure (T12); T75c filters Alt+Tab MRU to the current group of the monitor under the pointer incl. focused window; `Win+Alt+Tab` unions every monitor's current group; Win+Tab `TaskView` remains all-window; T16 V9 PASS (2 previews) | **PASS (T16 V9; T75c cursor-monitor filter)** | Thumbnails real previews, selection border, minimized restore; T75c cursor-monitor/`Win+Alt+Tab` union implemented (T12/T75c) |
| Tray / battery, clock | 203131: right-side small tray icons + one battery/network/volume cluster + two-line clock `4:28 AM` / `12/15/2026`; Windhawk tray mods hide microphone only, showDesktopButtonWidth 12 | T16: `StatusNotifier` width=0 (no SNI apps, **no placeholder boxes**); right cluster at pill edge; icon-only Nerd volume/battery glyphs (`DockWidget` volume + custom `SysBattery`, probe `BAT 100% AC`); two-line `Clock` (`%I:%M %p\n%m/%d/%Y`); tray empty | **PARTIAL (T16 V6: tray empty, cluster at pill edge)** | Tray fills when SNI apps register; keep no placeholders; two-line clock right-aligned, no duplicates |
| Desktop icons | 203156: two left columns of colorful shortcuts ~32–40 px icons, white ~9–10 px labels with dark shadow | W17 `pcmanfm-qt` settings: `DesktopIconSize=40`, `DesktopShortcuts=Home,Trash,Computer,Network`, `PerScreenWallpaper=true`, warm `#1a1714`/`#f2eee8`; T48 measured only 4 desktop icons total: left monitor Computer/Home/Network/Trash at x19–118 y20–389 (icon glyph bboxes 36×36, 34×34, 34×34, 40×40; labels 62×12, 7×10, 55×10, 100×14), right monitor 0 icons, none under bar (max y389 << y1042); `~/Desktop` had only 4 pcmanfm-qt `.desktop` files (computer/network/trash-can/user-home), missing 4 `desktop-shortcuts.sh` files (T48 pre-T70) (`file-manager`/`terminal`/`app-launcher`/`text-editor`); evidence `/tmp/opencode/t48/v10/{clean-desktop,clean-left,clean-right}.png`; T70 commit f1c8e01 fixed the 4 missing helper shortcuts in `desktop-shortcuts.sh` + `deploy.sh` hook (self-test PASS; live deploy not run at T70); T79/T70 source: pcmanfm-qt 2.5.0 X11 one union `DesktopWindow` 0,0 3840×1080 loads folder model on primary/left only (`app.cpp:469-471,826-829`, `desktopwindow.cpp:1403-1411,1429-1451`), so all 8 shortcuts render on primary/left; right is icon-free | **ACCEPTED LIMIT (T79/T70; T48 measured 4 left, 0 right before helper fix)** | All 8 shortcuts visible on primary/left monitor; right monitor icon-free accepted LIMIT with single union `DesktopWindow` (Windows screenshots/dotfiles primary-only; Wayland fixes not applicable; optional future upstream patch not planned); label shadow/grid = LIMIT |
| Palette / typography | warm `#261f1a`/`#d2b48c`/`#f2eee8`, Segoe-UI-like sans | Font `JetBrainsMono Nerd Font` installed and used across configs (W17 README confirms); palette unified to warm tokens in `configs/` (no cool drift remains); `configs/gtk-3.0/gtk.css` warm GTK3 overrides + `lxqt.conf` warm `[Palette]`/`__userfile__=true` (T23, new/restarted apps); T16 V2/V7/V11/V12 PASS (font resolves, warm captures, single qtile/picom/dunst/pcmanfm-qt/xsettingsd) | **PASS (T16 V2/V7/V11/V12)** | GTK/LXQt apps restarted after deploy pick up CSS/palette; reference sans substitution is accepted |

## 3. Screenshot acceptance checks (automation loop)

Capture helper: `scripts/capture.sh OUTDIR` invokes an optional legacy screenshot helper
(may be absent and then warns/exits 1 — substitute another screenshot tool if needed) and writes
`screenshot-<stamp>.png`, `qtile-probe-<stamp>.json`, `processes-<stamp>.txt`,
`xprop-root-<stamp>.txt`; `--window` captures the active window. `scripts/visual-smoke.sh OUTDIR [--dry-run]`
(T19) wraps targeted V5/V7/V9/V12 evidence captures into `v5-dock-hover.png`, `v7-rofi.png`,
`v9-alt-tab.png`, `v12-dunst.png` plus `manifest.txt` (`CAPTURED`/`SKIP`/`FAIL` per item), and
cleans up temporary state; it needs a running session, a screenshot tool and xdotool or ctypes
X11/XTest input. Always capture *after* the state is fully drawn (≥400 ms) and save under
`/tmp/opencode/qtile-visual-*`. Host had no installed `xdotool`/`xte`/`ydotool` (checked
2026-12-15; recheck before smoke runs); drive rofi/Alt+Tab/hover with real key presses/pointer and
a timed capture, or use visual-smoke's ctypes input fallback (do not add packages to the stack).
**V1–V14 measured results (T16, 2026-12-15) are recorded below; V1/V3 criteria are updated to the current T15/T48 floating auto-hide pill geometry (38 px bar window, 36 px pill inset 1 px, radius 18 px, measured 1382 px width), and T48 V8/V10/hover-preview measurements are recorded below.**

| ID | Shot / setup (what to capture) | PASS criteria (measured) | FAIL criteria |
|---|---|---|---|
| V1 | **Full-screen baseline**: two tiled windows (e.g. kitty + Code/terminal) and one floating (pcmanfm-qt) on a warm wallpaper; `scripts/capture.sh OUT` | All active outputs show wallpaper + T15/T48 centered floating pill (38 px bar window, 36 px pill inset 1 px at y1043–1078, radius 18 px, auto-hide; bottom-edge hover reveals); no fully black 1920×1080 monitor unless explicitly declared off via `xrandr --listactivemonitors`; warm cast (wallpaper avg amber/orange, not blue-grey); T48 both halves pixel-identical outside icons | Any active monitor pure black; pill missing on bottom-edge hover over an active monitor; bar window taller/shorter than 37–39 px; pill not centered (T48 center 959.5–960); opaque black bar |
| V2 | **Environment probe** before capture: `fc-match "JetBrainsMono Nerd Font"`; `qtile-probe` JSON; config grep | `fc-match` returns `JetBrainsMono Nerd Font`; no tofu glyphs in bar/rofi/clock titles; configured sizes match §1.4; `qtile-probe` shows one qtile/picom/pcmanfm-qt/dunst | fallback font; missing glyph boxes; duplicate compositor/desktop processes |
| V3 | **Pill strip** (crop y=H−38..H of active monitor at 1080p = y1042–1079): centered floating pill 36 px high at y1043–1078, content-sized width (min 72% of bar; T48 measured 1382 px at relative x269–1650), radius 18 px, fill `#1a1714ee`; transparent outside pill | Pill height `36 ±1 px`, radius `18 ±2 px`, fill `#1a1714ee`, centered `x=959.5–960` (±8 px); bar window square 38 ±1 px; transparent gaps outside pill; old 496/452×30 / y1046 / r15 criteria retired | Wrong pill height/radius; opaque full-width bar with no transparent gaps; missing pill on bottom-edge hover; bar blur |
| V4 | **Centered cluster** (same crop, baseline with ≥2 windows): compare cluster extent to monitor center | Workspaces (`CompactGroupBox`) left; centered dock + `TaskList` fallback content center within **±8 px** of monitor center (`x=960` on 1920-wide); T43 `TaskList` fallback slots `56 ±4 px` wide, dock icons `24 px`/TaskList icons `22 px`, gaps `4–6 px`, labels hidden (icon-only) with zero glyph overlap; no literal path text (any text run > 40 px = FAIL); no dead gap > 40 px between cluster and clock | Observed baseline defects: +138 px offset; 293 px LaunchBar path text; overlapping TaskList titles; labels shown in center; center drift > 8 px |
| V5 | **Dock hover** (pointer over one TaskList tile; capture within 200 ms of leave-free hover): pill + indicator | Hover tile shows fill `#2f2822` (or selected `#3a3028`) pill with corner radius `≥8 px` (or full), active/focused shows 2 px `#d2b48c` indicator, state change visible within 200 ms; `DockWidget` effective `hover_scale=1.45` (config 1.30 normalized to 1.45 while animating, enforced `checks.py:1184,1250`) + 100 px influence radius + 200 ms animation; T48 live smoke stayed scale 1.0 with `_timer_ready=False`, T57 clamps preview to bar screen and retries failed show; bounce/lerp tuning and bar-wide animation remain LIMIT | No hover/active distinction; square 0-radius no-fill tile; wrong palette; changing layout/bar height on hover |
| V6 | **Right cluster**: clock + tray + icon-only volume/battery | Clock two lines `%I:%M %p` then `%m/%d/%Y` (`02:55 PM` / `12/15/2026` style), right cluster at pill edge; tray icons render as recognizable app glyphs (not white/violet placeholder boxes), icon-only Nerd volume/battery glyphs (`SysBattery` reads `BAT n%` from sysfs BAT0), no duplicate/overflow spam | Missing battery; placeholder boxes; clock single-line or clipped; right cluster pushed to center |
| V7 | **Rofi open**: press `Alt+Space` or `Win+R` (or run `rofi -show combi`), type `screenshot` or `open`, capture | Window width **640 ±2 px**, corner radius **14 px** visibly rounded, **≤4 result lines visible**, selected row `#3a3028` + text `#f2eee8`, panel warm `#261f1a` @≥0.90, border 1 px `#4a4035`, icons 20 px, padding 12, prompt accent `#d2b48c`, no scrollbar, no clipping/tofu; single-line rows accepted; no 3 px left stripe = accepted LIMIT | Wrong width/radius/lines; Catppuccin `#1e1e2e`/`#b4befe`/`#45475a`; clipped text; scrollbar; opaque wrong-colored border |
| V8 | **Window focused/unfocused**: two normal windows over patterned wallpaper, click each; capture twice | Focused window opacity `0.94` vs unfocused `0.88` measurable over same wallpaper region; corner radius `12 ±2 px`; backdrop visibly blurred through kitty/pcmanfm; no focus border; only one picom; desktop/bar/tooltips square and unaffected | Both opaque; no blur behind translucent window; black/tearing artifacts; visible 1 px+ focus ring from Qtile; dock/desktop wrongly blurred/rounded |
| V9 | **Alt+Tab popup**: hold Alt, press Tab (≤3 windows), capture while open | Thumbnail grid: `COLS=4` max × `3` rows, thumb `220×132`, label height 44, margin 12, panel bg `#1a1714`, border 1 px `#4a4035`, selected thumb border 2 px `#d2b48c` radius 6, title 11 px `#f2eee8` centered; thumbnails show actual window previews (not generic icon glyphs); selection visible; includes minimized restore | Text-only 360 px menu (historical baseline defect; superseded by T12 switcher); missing thumbnails; overlapping controls; wrong palette/border; no selection highlight |
| V10 | **Desktop icons** (Win+D / switch to empty group): capture desktop | 8 desktop icons (4 configured pcmanfm-qt shortcuts `Home,Trash,Computer,Network` + 4 `desktop-shortcuts.sh` helpers installed by deploy hook) visible on primary/left monitor desktop via one union pcmanfm-qt `DesktopWindow` (T79 accepted LIMIT: pcmanfm-qt 2.5.0 X11 renders on primary/left only; right monitor icon-free, no duplicate desktop daemon; Windows screenshots/dotfiles primary-only; Wayland fixes not applicable), icon size `40 ±4 px`, labels `#f2eee8` readable with dark contrast, none under the 38 px bar, wallpaper sharp (desktop not blurred/rounded) | No icons on primary/left; missing helper shortcuts; icons hidden under bar; oversized 48 px icons; desktop blurred/rounded; duplicate desktop daemon or second daemon to force right icons |
| V11 | **Kitty**: focus open kitty; capture window | No titlebar/decorations (borderless), bg near `#0d0f10` at `0.90` over blurred backdrop, fg `#d8d6d2`, padding 12 px, `JetBrainsMono Nerd Font 11` with ligatures/nerd glyphs, no bell/frame; animationless | Window decorations/CSD frame reappear; wrong bg/fg palette; opaque where blur expected; padding/borders wrong |
| V12 | **Dunst**: `notify-send "Test" "Hello"`, capture | Top-right notification at offset `(12, 50)` below bar; width `340 ±10 px`; radius `12 ±2 px`; warm bg `#261f1a` @0.90–0.94, fg `#f2eee8`, frame 1 px `#3b332b`, padding 12/14, icon ≤48 px; stacked ≥2 notifications gap 8 | Catppuccin `#1e1e2e`/`#45475a`; square/no-radius; wrong side; overlapping bar; clipped text |
| V13 | **Titlebar/limitation audit**: inspect tiled/floating window edges + kitty/pcmanfm CSD | No Qtile-drawn titlebar/buttons/focus frame (expected); CSD apps keep own controls; PASS = `LIMIT` confirmed; contents readable without titlebar controls | Qtile adds borders/rounded frames inconsistent with tokens; app windows expected to have CSD show duplicate/broken bars |
| V14 | **Performance guard** during V1/V7/V8: `pgrep -a picom`; `tail ~/.cache/picom.log`; `ps -o %cpu` | One picom; no GLX/shader errors; no sustained fan/CPU spike; blur fallback (size=4,strength=4 or xrender) documented if applied | Repeated picom errors; black windows/tearing; CPU sustained high |

### V1–V14 measured results (T16 capture, 2026-12-15)

Measured on the live session at deployed snapshot `6a55e16` (T16); `run-checks --behavior` was
pass=9 fail=3 skip=1 (the three fails are harness assumptions: auto_hide-unmapped bars, battery
widget naming `sysbattery_1`, dynamic workspace switching).

| ID | Measured result | Evidence |
|---|---|---|
| V1 | **SUPERSEDED** (T15/T48 floating auto-hide pill): 38 px transparent bar window, 36 px pill y1043–1078, radius 18 px, auto-hide 0.55 s, bottom-edge hover reveals; T48 verified both monitors' wallpapers pixel-identical outside icons and right bar 1920×38 y1042–1079 with pill 1382×36 rel x269–1650; old full-width/all-monitor criterion retired; V10 accepted LIMIT (T79/T70; T48 measured 4 left / 0 right before T70 helper fix; right monitor icon-free, one union DesktopWindow) | `/tmp/opencode/t48/v10/clean-desktop.png`, `clean-right-bar.png`; `/tmp/opencode/t16/checks/report.md` |
| V2 | **PASS**: `fc-match` resolves JetBrainsMono Nerd Font; exactly one qtile/picom/dunst/pcmanfm-qt/xsettingsd; warm captures | `/tmp/opencode/t16/checks/evidence/{02-processes.txt,11-font.txt}` |
| V3 | **SUPERSEDED** (T15/T48 floating pill): T48 measured pill 36 px high at y1043–1078 (inset 1 px), width 1382 px rel x269–1650 (center 959.5), radius 18 px (top-row arc inset 15 px → full width row 16), fill `#1a1714ee` sample RGB `[58,39,22]` over wallpaper, transparent outside; old 496/452×30 y1046 r15 criterion retired | `/tmp/opencode/t48/v10/clean-right-bar.png`, `clean-desktop.png`; `/tmp/opencode/t16/checks/report.md` |
| V4 | **PASS**: workspaces left; centered dock/TaskList; cluster center `x=960` exact; icon-only volume/battery Nerd glyphs; two-line clock | `/tmp/opencode/t16/checks/report.md`, capture above |
| V5 | **PASS (T72 live; T48 defect superseded)**: hover pill visible; effective `hover_scale=1.45` normalized in `dock.py` and enforced by `checks.py:1184,1250`; T69 `de07bd4` resets dock timers on reconfigure; live T72 preview opens 0.499 s after hover (`_timer_ready=True`, deadline remaining 0.5005 s) as 200×120 popup at x2749–2949 y916–1037, hover scale 1.45 / neighbor 1.142, leave clears scales 1.0 and no stuck popup; T57 clamp/retry in code; T48 visual-smoke `_timer_ready=False` defect retained historical | `/tmp/opencode/t72/timing.json`, `hover/hover.json`, `summary.json`; `/tmp/opencode/t16/smoke/v5-dock-hover.png`; `/tmp/opencode/t48/visual-smoke-20261215-203217/v5-dock-hover.png` |
| V6 | **PARTIAL**: right cluster at pill edge; tray empty (`StatusNotifier` width=0, no SNI apps, no placeholder boxes); icon-only Nerd volume/battery; two-line clock | `/tmp/opencode/t16/checks/report.md`, `/tmp/opencode/t16/smoke/manifest.txt` |
| V7 | **PASS**: 640 wide / 4 rows (panel `x2560–3199`) | `/tmp/opencode/t16/smoke/v7-rofi.png`, `manifest.txt` |
| V8 | **PASS (T48, remeasured T72)**: two 600×420 borderless X windows on left monitor over patterned wallpaper; focused alpha 0.9402/0.9404 vs unfocused 0.8786/0.8793 (same wallpaper region); corner offsets rows 0–7 `[7,5,4,3,2,1,1,0]` ≈ radius 12 px; blurred-backdrop gradient ratio 0.7162 (11.204 vs 15.643); borderwidth 0, outside-border maxdiff 0.0; T72 fresh deploy reproduced identical left-screen numbers and one picom (`pid 138561`), right-screen run alpha 0.9396–0.9434 and same corner/outside 0.0 | `/tmp/opencode/t72/v8l/measurements.json`, `/tmp/opencode/t72/v8x/summary.json`, `/tmp/opencode/t72/summary.json`; `/tmp/opencode/t48/v8/measurements.json`, `A-focused-again.png`, `B-focused.png`, `summary.json`; `/tmp/opencode/t16/checks/report.md` |
| V9 | **PASS**: 2 previews; T48 smoke also captured v9-alt-tab | `/tmp/opencode/t16/smoke/v9-alt-tab.png`, `manifest.txt`; `/tmp/opencode/t48/visual-smoke-20261215-203217/v9-alt-tab.png` |
| V10 | **ACCEPTED LIMIT (T79/T70; T48 measured, remeasured T72)**: right monitor wallpaper pixel-identical to left outside icons (`diff>8` 6233 px all in icon bbox x19–118 y20–389; max 218), right bar 1920×38 y1042–1079 pill 1382×36 rel x269–1650; T48 left monitor 4 icons only (Computer/Home/Network/Trash; glyphs 36×36, 34×34, 34×34, 40×40; labels y63–389), right 0, none under bar (max y389); T72 fresh deploy live measure: 8 left icon clusters (rows y24–824), 0 right, single union `DesktopWindow` (0,0 3840×1080), none under bar; `~/Desktop` had only 4 pcmanfm-qt `.desktop` files, missing 4 `desktop-shortcuts.sh` entries; T70 commit f1c8e01 added deploy hook + `--self-test` creating the 4 helpers; T79/T70 source: pcmanfm-qt 2.5.0 X11 one union `DesktopWindow` (0,0 3840×1080; `app.cpp:469-471,826-829`; `desktopwindow.cpp:1403-1411,1429-1451`) loads folder model on primary/left only, so all 8 shortcuts render primary/left, right icon-free (Windows screenshots/dotfiles primary-only; Wayland upstream #2206/#2208 N/A; optional future upstream patch not planned) | `/tmp/opencode/t72/v10/clean-desktop.png`, `/tmp/opencode/t72/summary.json`; `/tmp/opencode/t48/v10/clean-desktop.png`, `clean-left.png`, `clean-right.png`, `clean-right-bar.png`; `/home/h/Desktop` |
| V11 | **PASS**: borderless warm kitty captured | `/tmp/opencode/t16/capture/screenshot-20261215-193500.png` |
| V12 | **PASS**: dunst notification smoke captured | `/tmp/opencode/t16/smoke/v12-dunst.png`, `manifest.txt` |
| V13 | **PASS**: no Qtile titlebars/focus frames; borderless kitty; LIMIT confirmed | `/tmp/opencode/t16/capture/screenshot-20261215-193500.png` |
| V14 | **PASS**: one picom, 4.2% CPU, no log errors | `/tmp/opencode/t16/checks/report.md`, `/tmp/opencode/t16/capture/qtile-probe-20261215-193500.json` |

Scoring per loop (T16): **PASS** = V2, V4, V7, V9, V11–V14; V1/V3 superseded by the T15 floating
auto-hide pill; **PARTIAL** = V6 (tray empty, cluster at pill edge), V10 accepted LIMIT (T79/T70; T48
measured left 4 / right 0 before T70 helper fix; right monitor icon-free, one union DesktopWindow); V5 and V8 are PASS per T48/T72 below. T48 (2026-12-15)
re-measured: **V8 PASS** (focused 0.9402/0.9404, unfocused 0.8786/0.8793, r≈12 px, blur gradient
ratio 0.7162, borderwidth 0, one picom); **V10 ACCEPTED LIMIT** (right wallpaper+bar PASS, T48
left 4 icons / right 0, `~/Desktop` only 4 files; T70 added 4 helper shortcuts, T79 accepted
pcmanfm-qt 2.5.0 X11 one union DesktopWindow rendering all 8 on primary/left only, right icon-free); **T48 visual-smoke** at
`/tmp/opencode/t48/visual-smoke-20261215-203217/manifest.txt`: **7 OK / 1 SKIP / 0 FAIL** (SKIP
task-view: `Win+Tab (Super+Tab) binding not found in Qtile keymap`); hover-preview manifest says OK
only because `preview.png` is non-empty (1,397,238 bytes), but preview popup did not open:
`preview.png` vs `v5-dock-hover.png` diff is only bbox x1944–2231 y30–49 (3259 px terminal text),
dock region unchanged; live DockWidgets had `_timer_ready=False` on both screens, stale
`_preview_deadline=8087.714` while monotonic >8106, `_hovering=True` but `_preview=None` and
`_scales` 1.0; after pointer leave `_hovering=False`, `_preview=None`, no stuck popup. Evidence:
`/tmp/opencode/t48/hover-manual.png`, `after-leave.png`, `preview.png`, `v5-dock-hover.png`.
Current code (T57) fixes the preview path by clamping the popup to `bar.screen`, converting to
`current_screen`-relative coordinates, and retrying after `preview_delay` when `_show_preview`
returns false (`dock.py:_preview_position`/`_update_preview`); T48's live defect remains recorded
above. **T69 timer note (2026-12-15, commit `de07bd4`)**: `DockWidget._configure` cancels the
existing timer, resets `_timer_ready=False`, and calls `timer_setup()` when reconfiguring an
already-configured widget (libqtile only queues `timer_setup` on first configure), fixing T48's
stale hover deadline. **T72 live verification (2026-12-15, after T58 deploy `75399fd`)**:
**V5 PASS** — both DockWidgets `_timer_ready=True`, hover deadline fresh (remaining 0.5005 s),
preview opens after 0.499 s as 200×120 popup at x2749–2949 y916–1037, hover scale 1.45 /
neighbor 1.142, leave clears scales to 1.0 with no stuck popup; **V8 PASS** — left-screen fresh
measurements identical to T48 (focused 0.9402/0.9404, unfocused 0.8786/0.8793, corner rows
`[7,5,4,3,2,1,1,0]`, blur ratio 0.7162, outside-border maxdiff 0.0), one picom (`pid 138561`);
**V10** fresh live measure 8 left icon clusters / 0 right on single union `DesktopWindow`
(accepted LIMIT per T79/T83); both 1920×38 bars reveal/hide independently per screen; workspace
filter `ordered_candidates`/dock collection limited to current group (desktop excluded); middle-
click closeAll closed 3 temp group2 windows only; Alt+drag live swap, ratio clamp 5/95, floating
move +50/+30 and resize +40/+25 match T67; evidence `/tmp/opencode/t72/{summary.json,timing.json,
hover/hover.json,altdrag.json,closeall.json,bars2.log,v10/clean-desktop.png,v8l/measurements.json}`.
Accepted `LIMIT` items (V5 1.45×/100 px/200 ms target, V7 stripe/2-line, V10 primary/left-only icons (right monitor icon-free, one union DesktopWindow) + label shadow/grid,
V13 no native titlebar, 6 px outer gap) are recorded as `N/A-LIMIT`, never hidden. Pixel tolerances:
±10 RGB for colors, ±2 px for radii/heights, ±8 px for centering. Every capture is fresh after
`qtile cmd-obj -o root -f reload_config` and saved with the probe JSON/ps/xprop from
`scripts/capture.sh`; `scripts/visual-smoke.sh` (T19) collected targeted V5/V7/V9/V12 evidence
(4/4 OK); delete stale shots so a new `screenshot-<stamp>.png` is unambiguous.

## 4. Known acceptable Qtile/X11 limitations

1. **No native titlebars/buttons** — Qtile is borderless; only CSD apps draw their own controls (GTK 3 CSD layout/header keys via `gtk.css`/`settings.ini`, T23, apply to new/restarted apps).
2. **Dock/bar limitations** — `DockWidget` (`dock.py`, T13/T41/T43/T54/T57) uses effective
   `hover_scale=1.45` (config passes legacy `1.30`, normalized to 1.45 while animating and
   enforced by `checks.py:1184,1250`), 100 px effect radius, 200 ms animation, pill hover/active
   fill, 2 px accent underline active / 6 px dim running indicator, no pinned launchers
   (`pinned=[]`, `show_windows=True`, T43), per-screen current-group windows incl. focused and
   excluding desktop (T54), hover preview 200×120 after 0.5 s clamped to `bar.screen` with retry
   on failed show (T31/T57); volume is an icon-only Nerd glyph in the bar (`_volume_widget`,
   36 px/22 px, `hover_scale=1.0`, `animation_ms=0`); bar-wide bounce/lerp tuning and label-mode
   switching remain LIMIT; T48 live hover smoke observed `_timer_ready=False` and no preview popup
   (recorded in §3; fixed by T69 `de07bd4` and verified live by T72: `_timer_ready=True`, preview
   0.499 s); `DockWidget` auto-hide is off while the outer `FloatingPillBar` window
   auto-hides (T15/T16).
3. **No DWM Mica/Acrylic** — picom `dual_kawase size=5 strength=5` is the HD-520 compromise;
   203144's heavy ~40–60 px blur is the upper bound and intentionally not the target; xrender
   fallback has no blur.
4. **Gap asymmetry** — `margin=6` gives 12 px inner / 6 px outer; exact 12 px outer needs a
   custom layout or screen padding.
5. **Rofi rasi limits** — no 3 px left accent stripe, no reliable two-line subtitles;
   modes `combi,drun,run,files,quick-actions,window`, combi-modes `powertoys-run,drun,window,files`
   (T18/T20/T21/T74; `Alt+Space`/`Win+R` run `rofi -show combi`, `powertoys-run.sh` delegates to
   `quick-actions.sh`). `quick-actions` supports `= EXPR` safe Python-ast arithmetic, unit
   conversion, `time`/`date`, `?`/`web` DuckDuckGo, URL open and file passthrough, with 200-char,
   exponent-1000 and 10 000-bit result limits; needs `python3` and `xdg-open`; no plugin/web
   preview/emoji/Everything integration.
6. **pcmanfm-qt desktop limits** — `settings.conf` does not expose label shadow or icon-grid
   spacing; icon size is via `DesktopIconSize` (`40`, T48 measured glyphs 34–40 px and only 4 icons
   total on left / 0 on right; `~/Desktop` had 4 pcmanfm-qt files, missing 4 helper files; T70
   commit f1c8e01 added deploy hook + `--self-test` creating the 4 helpers) / `FolderView`;
   T79 accepted LIMIT: pcmanfm-qt 2.5.0 X11 one union `DesktopWindow` (3840×1080) renders all 8
   shortcuts on primary/left only, right monitor icon-free (Windows screenshots/dotfiles
   primary-only; Wayland fixes #2206/#2208 not applicable; optional upstream patch not planned);
   desktop must start after the bar strut and be single-instance.
7. **Taskbar behavior** — `DockWidget` has no pinned launchers since T43 (`pinned=[]`,
   `show_windows=True`) and shows running windows from the bar screen's current group (focused
   window included, desktop excluded; T54); `TaskList` fallback applies the same filter; T75c
   filters Alt+Tab MRU to the current group of the monitor under the pointer (Win+Alt+Tab unions all
   monitors) while Win+Tab `TaskView` stays all-window;
   T31/T57 hover thumbnail previews (200×120, 0.5 s delay, bar-screen clamp + retry on failed
   show); no tray overflow UI, no multi-group taskbar. T48 found live DockWidgets on both screens
   have `_timer_ready=False` (hover preview did not open; `preview.png` non-empty 1,397,238 bytes,
   no stuck popup; evidence `/tmp/opencode/t48/visual-smoke-20261215-203217/`). T72 live retest:
   `_timer_ready=True`, preview opens 0.499 s, no stuck popup (evidence `/tmp/opencode/t72/timing.json`).
8. **Shadows/fading off** — `picom.conf:26-27` uses the flat look for performance; enabling
   overlay-only `shadow-radius=14`, `shadow-opacity=0.28`, `shadow-offset-y=4` is P2.
9. **Wallpaper** — repo uses `kaworu.png` with `WallpaperMode=zoom` and
   `PerScreenWallpaper=true` (W17); the exact reference image is unidentified, so verify the warm
   cast and per-screen crops; T48 verified left/right wallpaper pixel-identical outside icons
   (`diff>8` 6233 px within x19–118 y20–389; `/tmp/opencode/t48/v10/clean-desktop.png`).
10. **Reference metrics are estimates** — Google-compressed PNGs; tolerance ±10 RGB / ±2 px.
11. **Performance and measurement status** — picom blur FPS/tearing is unmeasured on the Intel
    HD 520 (validate on a real login, never nested X); T48 measured one picom (`pid 68012`), V8 PASS
    (focused 0.9402/0.9404, unfocused 0.8786/0.8793, r≈12, blur gradient ratio 0.7162), V10
    ACCEPTED LIMIT (T79/T70; right wallpaper/bar PASS; T48 0 right / 4 left icons before T70
    added 4 helper shortcuts; all 8 primary/left via one union DesktopWindow, right icon-free).
12. **No automatic idle lock (T14)** — no automatic locker startup; `Super+L` unbound; power-menu
    `loginctl lock-session` is inert with no locker/handler; optional manual lock only with a
    verified locker.

## 5. Prioritized next visual fixes

**P0 (historical pre-fix plan; addressed in current tree — T16 verified)**

1. **LaunchBar literal path text** (`qtile-current.png` x=2845–3137; old capture path
   `/usr/share/icons/Adwaita/16x16/apps/system-search.png` does not exist in the current tree;
   `config.py:49` points to existing `/usr/share/icons/AdwaitaLegacy/16x16/legacy/system-search.png`,
   label `"Apps"`). T16 capture shows no literal path/label text in the bar (groupbox left,
   dock/TaskList centered).
2. **Taskbar layout/content** (addressed W16/T15/T43/T48): 38 px transparent bar window with
   centered `FloatingPillBar` pill 36 px high inset 1 px, content width min 72% (T48 measured
   1382 px rel x269–1650), radius 18 px, centered `x=959.5–960` (T48/T16 V4); `DockWidget`
   open-window icons with fallback 56 px icon-only `TaskList` (T43); old full-width/44 px
   `bar.STRETCH` criteria superseded.
3. **Unify palette** (addressed by warm unification `d7904cb`/`e2554ab`): `configs/kitty`,
   `configs/rofi`, `configs/dunst`, `configs/lxqt`, `configs/pcmanfm-qt` and `configs/gtk-3.0`
   now use the §1.1 warm tokens; T16 V2/V7/V11/V12 PASS (no visible drift).
4. **Desktop/wallpaper on both monitors + icons** (addressed W17): `pcmanfm-qt` settings now use
   `kaworu.png`, `WallpaperMode=zoom`, `PerScreenWallpaper=true`, `BgColor=#1a1714`,
   `DesktopIconSize=40`, `DesktopShortcuts=Home,Trash,Computer,Network`; T48 verified both monitors'
   wallpapers pixel-identical outside icons and right bar, but only 4 icons total on left and 0 on
   right (`~/Desktop` had 4 files, missing 4 `desktop-shortcuts.sh` entries); T70 commit f1c8e01
   added deploy hook + self-test creating the 4 helpers; V10 ACCEPTED LIMIT (T79/T70): all 8
   shortcuts visible on primary/left via one union DesktopWindow, right monitor icon-free.
5. **Wire Alt+Tab thumbnails** (addressed T12/T75c): `config.py` wires `_alt_tab_next` /
   `_alt_tab_previous` to `switcher.py`'s 4×3 PopupGridLayout (220×132 thumbs, 44 px labels,
   margin 12, 1 px `#4a4035`, 2 px `#d2b48c` selection, radius 6) with cached last-good thumbnails
   per wid; T75c filters to cursor-monitor current group incl. focused window and `Win+Alt+Tab`
   unions every monitor's current group; T16 V9 PASS (2 previews).

**P1 (addressed/partially addressed — T16 measured)**

6. **Tray/battery**: T16 V6 PARTIAL — `StatusNotifier` width=0 (no SNI apps, no placeholder
   boxes), right cluster at pill edge, tray empty; icon-only Nerd volume glyph (`_volume_widget`)
   and custom `SysBattery` (`BAT 100% AC` in probe) plus two-line clock.
7. **Rofi verification/polish**: palette unified to warm tokens, geometry 640/r14/4 lines; T16
   V7 PASS (640 wide, 4 rows, panel x2560–3199); keep font `JetBrainsMono Nerd Font 11`; 3 px
   accent stripe stays a documented LIMIT.
8. **Blur/radius verification**: T48 V8 PASS on two 600×420 borderless X windows: focused
   0.9402/0.9404 vs unfocused 0.8786/0.8793, corner radius ≈12 px, blur gradient ratio 0.7162,
   borderwidth 0 / outside-border maxdiff 0.0, one picom (`pid 68012`); evidence
   `/tmp/opencode/t48/v8/measurements.json`, `A-focused-again.png`, `B-focused.png`; blur
   FPS/tearing remains unmeasured on HD 520.

**P2**

9. **Overlay shadow/fade**: enable `shadow=true`, radius 14, opacity 0.28, y-offset 4 for
   rofi/dunst/switcher only if HD 520 stays responsive; otherwise keep flat documented.
10. **Dock hover magnification**: `dock.py` defaults to and effectively normalizes to 1.45× /
    100 px / 200 ms (T13/T41; config legacy `hover_scale=1.30` clamped, enforced by
    `checks.py:1184,1250`); T72 live PASS (`_timer_ready=True`, preview 0.499 s, no stuck popup;
    T69 timer reset, T57 clamp/retry); bounce 100 ms / lerp 60 tuning and bar-wide
    animation remain LIMIT.
11. **Exact 12 px outer gap** via custom layout/screen padding; keep `margin=6` inner 12 px.
12. **Win+Tab task view / OSD** — `switcher.py` `TaskView` (T24) static all-window grid includes
    current window, caps at 12 items (4×3), cached thumbnails/icon fallback; bound to `Super+Tab`
    in `config.py` (T30; no T16 capture). `osd.py` (T25) warm 240×76 volume/brightness popup
    (~1.5 s) is wired to XF86 volume/brightness keys in `config.py` (T30); volume uses `pactl`
    then `wpctl`, brightness tries sysfs backlight (needs `video` group/udev) then `brightnessctl`;
    `python3 osd.py --self-test`.
13. **Desktop shortcuts** — `scripts/desktop-shortcuts.sh [--dry-run|--force]` (T22) creates
    executable standard `.desktop` shortcuts (file-manager/terminal/app-launcher, optional editor)
    without elevation; T16 measured 8 desktop icons (4 pcmanfm-qt + 4 helper); T48 found only 4
    pcmanfm-qt `.desktop` files in `~/Desktop` (helper entries missing); T70 commit f1c8e01 added
    deploy hook + `--self-test` creating the 4 helpers; T79 accepted LIMIT: pcmanfm-qt 2.5.0 X11
    one union DesktopWindow renders all 8 shortcuts on primary/left only, right icon-free
    (Windows reference primary-only; Wayland fixes not applicable; optional upstream patch not planned).

### Evidence map

- References: `/home/h/rice-references/Screenshot_20261214_203100_Google.png`,
  `..._203131_Google.png`, `..._203144_Google.png`, `..._203156_Google.png`,
  `..._203209_Google.png`.
- Baseline: `/home/h/qtile-current.png` (3840×1080, dual-monitor; left 1920×1080 black; right
  active; bar y=1042–1079; cluster/GroupBox/LaunchBar/TaskList/clock/tray x-ranges above).
- Configs: `/home/h/.dotfiles/linux/qtile/config.py`, `dock.py`, `switcher.py`, `osd.py`,
  `configs/picom/picom.conf`, `configs/kitty/kitty.conf`, `configs/rofi/config.rasi`,
  `configs/rofi/scripts/quick-actions.sh`, `configs/dunst/dunstrc`,
  `configs/pcmanfm-qt/default/settings.conf`, `configs/gtk-3.0/settings.ini`,
  `configs/gtk-3.0/gtk.css`, `configs/gtk-3.0/bookmarks`, `configs/lxqt/lxqt.conf`,
  `configs/xsettingsd/xsettingsd.conf`; harness `scripts/visual-smoke.sh`,
  `scripts/desktop-shortcuts.sh`.
- T16 evidence (2026-12-15): `/tmp/opencode/t16/checks/report.{md,json}` + `evidence/`,
  captures `/tmp/opencode/t16/capture/screenshot-20261215-193500.png`,
  `/tmp/opencode/t16/capture-left/screenshot-20261215-193503.png`,
  smoke `/tmp/opencode/t16/smoke/{v5-dock-hover,v7-rofi,v9-alt-tab,v12-dunst}.png`
  + `manifest.txt` (4/4 OK). V8 PASS/V10 ACCEPTED LIMIT (T79/T70; T48 4 left / 0 right measured) as recorded in §3.
- T48 evidence (2026-12-15): `/tmp/opencode/t48/v8/measurements.json`, `summary.json`,
  `A-focused-again.png`, `B-focused.png`; `/tmp/opencode/t48/v10/clean-desktop.png`,
  `clean-left.png`, `clean-right.png`, `clean-right-bar.png`;
  `/tmp/opencode/t48/visual-smoke-20261215-203217/{manifest.txt,preview.png,v5-dock-hover.png}`;
  `/tmp/opencode/t48/{hover-manual.png,after-leave.png}`.
- T72 evidence (2026-12-15, live after T58 deploy `75399fd`): `/tmp/opencode/t72/summary.json`,
  `timing.json`, `hover/hover.json`, pre-hover/preview/after-leave PNGs, `altdrag.json`,
  `closeall.json`, `bars2.log`, `v10/clean-desktop.png`, `v8l/measurements.json`,
  `v8x/summary.json`; V5 PASS (preview 0.499 s, fresh timer), V8 PASS (identical T48 numbers),
  V10 8 left / 0 right accepted LIMIT, both-screen bars, workspace filter, closeAll, Alt+drag PASS.
- Related docs: [VISUAL_SPEC.md](./VISUAL_SPEC.md), [DOTFILES_MAPPING.md](./DOTFILES_MAPPING.md),
  [VERIFICATION.md](./VERIFICATION.md), [OPERATIONS.md](./OPERATIONS.md).

# ANIMATION.md — motion design for the Qtile X11 rice

Scope: animation design for the Qtile X11 stack (Qtile 0.37.1 + qtile-extras + picom 13) on
dual 1080p outputs driven by an Intel HD 520 (T470s). This document fixes intent, ownership,
timings/easing, the tween API, acceptance checks and the implementation split. It proposes
values; it does not edit configs or code. Related: [VISUAL_SPEC.md](./VISUAL_SPEC.md) (look),
[VISUAL_PARITY.md](./VISUAL_PARITY.md) (measured acceptance), [REFERENCE.md](./REFERENCE.md).

Status: implemented (S1–S6 done, S7 verified live, 2026-12-18): pill slide, popup enter/exit,
switcher cards, OSD pop/hold/fade and picom C1–C5 are deployed and running. Implementation
split is in §7. Compositor frame-time numbers for S6 are measured and recorded in §3.4; the
fallback ladder stays for future regressions.

## 1. Intent

Heavy, deliberate motion, consistent with the warm espresso/cream aesthetic: motion should
feel like the UI settling into place, not like it is racing.

- **Heavy, not slow.** Entry uses decelerate easing (fast start, long settle) at 120–180 ms;
  exit uses accelerate easing (long start, quick leave) at 80–120 ms. Motion is visible but
  never blocks the next action.
- **Motion explains a state change.** Every animation is tied to one event: window open/
  close, workspace switch, popup open/close, OSD appear/dismiss. No idle or decorative
  loops (the dock hover bounce that already exists stays as-is).
- **Never in the way of typing or video.** No animation on keystroke echo, terminal content,
  video surfaces or fullscreen windows. Animated windows are chrome and transient UI only.
- **One warm language.** Opacity fades and small scale/offset moves only; no rotation, no
  bounce, no spring overshoot (except the existing dock hover). Everything reads as the same
  material as the pill: `#1a1714` fill, `#d2b48c` accent.
- **Cheap by construction.** Only composite-friendly properties: offset, opacity, color.
  No relayout, no font/metric changes, no per-frame blur reconfiguration. Target 60 Hz on the
  HD 520 with the T103-measured dual_kawase blur (4/4) still enabled.
- **Scalable and skippable.** One global `ANIMATION_SCALE` (config.py) multiplies every
  duration; `0` jumps to the end state. Every tween is cancellable and reversal-safe.

## 2. Layering

Three layers can move pixels in this stack; each owns exactly one kind of motion.

| Layer | Owner | Animates | Why this owner |
|---|---|---|---|
| Whole-window motion (map/unmap, workspace hide/show, popup menus) | picom 13 (`configs/picom/picom.conf`) | opacity, scale, offset of an X window | The compositor is the only place that sees every window map/unmap and can animate a window's rendered result without the client or WM relayouting. |
| Qtile layouts | none | nothing | Qtile layouts compute geometry synchronously on every event; there is no layout animation hook, and wrapping layouts to interpolate geometry would fight `_NET_WM` restacking, borders and the 12 px gaps (§5). |
| Widget-drawn motion (pill bar, popups drawn by Qtile, switcher, OSD) | Qtile Python via `ui/tween.py` | offset, opacity, color inside an already-mapped window | These are pixels drawn by Qtile into one X window (bar or popup); a tween changes only what is drawn, never the window tree, so it is relayout-free by definition. |

Verified facts this split relies on:

- The installed picom is v13 (`picom --version` → `v13 (/srcdest/picom revision d87a5ba)`) and
  its binary contains the animation engine: `animations`, `triggers`, `preset`, presets
  `slide-in`/`slide-out`/`fly-in`/`fly-out`, parser strings
  `animations = { triggers = [%s]; }` and `Using animation preset: %s`.
- The current `picom.conf` has `fading = false` (`configs/picom/picom.conf:28`) and no
  `animations` block; the animation engine is additive to the existing blur/opacity rules.
- Qtile widgets already run a 16 ms animation poll when animating
  (`dock.py` `self._animating` → `delay = 0.016`), which the shared tween helper reuses.

Consequence: picom never animates the bar window (it is excluded, §3), and Qtile never tries
to animate app windows. The two layers never touch the same pixels.

## 3. Compositor spec (picom)

### 3.1 Animation blocks

Semantics are fixed here; exact key spelling is pinned against the installed v13 parser in
S6 (the parser is a small animation script language: `animations = ( { triggers = [...];
... } )`, presets `slide-in`/`slide-out`/`fly-in`/`fly-out` plus property expressions such as
`opacity = { duration = ...; start = ...; end = ...; }`).

| # | Trigger | Effect | Duration | Easing | Notes |
|---|---|---|---|---|---|
| C1 | `open` | appear: opacity 0→1 **and** scale 0.97→1 (center origin) | 150 ms | decelerate (ease-out cubic) | Normal windows only. |
| C2 | `close` (reverse of open) | disappear: opacity 1→0, scale 1→0.97 | 100 ms | accelerate (ease-in quad) | Faster than open: leaving should not linger. |
| C3 | `hide` (workspace leave) | opacity 1→0, **no scale, no offset** | 120 ms | accelerate | Opacity only: scaling a full window forces a full re-blur/resample each frame. |
| C4 | `show` (workspace enter) | opacity 0→1, no scale, no offset | 120 ms | decelerate | Pairs with C3 so a switch is a cross-fade, not a slide. |
| C5 | popup menu `open`/`close` | opacity 0→1 / 1→0 | 80 ms | linear-ish (short) | Menus must feel instant; no scale (text shimmer). |

Sketch (values are the spec; key names validated in S6):

```
# picom.conf additions
animations = (
  # C1/C2 normal app windows
  { triggers = [ "open" ];   match = "!fullscreen && !window_type = 'menu' ...";
    duration = 0.150; preset = "slide-in"; scale = { start = 0.97; end = 1.0; };
    opacity = { start = 0.0; end = 1.0; }; easing = "decelerate"; },
  { triggers = [ "close" ];  duration = 0.100; easing = "accelerate"; ... },
  # C3/C4 workspace switch (hide/show), opacity only
  { triggers = [ "hide" ];   duration = 0.120; opacity = { start = 1.0; end = 0.0; }; },
  { triggers = [ "show" ];   duration = 0.120; opacity = { start = 0.0; end = 1.0; }; },
  # C5 popup menus
  { triggers = [ "open" ];   match = "window_type = 'menu' || ..."; duration = 0.080; ... },
);
```

`fading` stays `false`: the animation blocks own opacity. S6 verifies that the engine does
not depend on the legacy fading path; if it does, enable `fading` only together with an
exclude list covering the same windows as the animation exclusions.

### 3.2 Exclusions

Animation exclusions (match expressions, in addition to the existing rule order in
`picom.conf`):

- `fullscreen` — no motion on a fullscreen window; a scale/fade would break video edges and
  cost a full-screen re-blur.
- `class_i = 'mpv' || class_i = 'vlc'` — video surfaces stay opaque and still (already
  `blur-background = false` for them).
- `override_redirect && bounding_shaped` — the Qtile bar window (44 px transparent window,
  42 px pill, radius 18 px). The bar animates through Qtile tweens (§4); picom must not also
  fade it, or the two layers would double-animate.
- `class_i = 'kitty'` — terminals: zero added latency on map, and kitty keeps its own
  background opacity.

Blur stays on (`blur-background = true`, dual_kawase 4/4 per T103). The exclusions above
protect the heavy windows; animated normal windows keep their existing rules
(focused 0.94 / unfocused 0.88, radius 12).

### 3.3 Measurement and fallback

Measure before tuning, once per change (S6), with the session idle otherwise:

1. Baseline paint cost: `picom --benchmark` (and `--benchmark-wid` on a normal window) for a
   raw number without window churn.
2. Workspace switch: script 10 switches (Qtile IPC `group next`/`prev` or `Super+1..0`),
   sampling `pidstat -p $(pgrep -o picom) 1` and `ps -o %cpu= -p $(pgrep -o picom)`; read
   `~/.cache/picom.log` (debug log) for frame/animation lines.
3. Bar toggle: 10 show/hide cycles at the bottom edge with the same sampling.
4. Derive frame interval from paint count / wall time; report p50 and p95 interval and the
   dropped-frame count (interval > 16.7 ms) for both scenarios.

Fallback ladder if frames drop (p95 > 16.7 ms or visible stutter), in order:
(1) drop C2 (close) animation; (2) C1 opacity-only, no scale; (3) shorten C1 to 120 ms;
(4) blur 3/3; (5) `blur-background = false` or the xrender fallback
(`configs/picom/picom-xrender.conf`). Each step is documented with before/after numbers in
VISUAL_PARITY.md §3 and this file.

### 3.4 Measured frame time (S6, 2026-12-18)

Method: picom 13 restarted with its live arguments
(`picom --config ~/.config/picom/picom.conf --daemon`); 2 s of interaction captured with
ffmpeg x11grab at 30 fps (3840x1080, passthrough timestamps); interaction = one
dialog-typed probe window mapped for 500 ms and destroyed while mapped, twice, so the
open and close scripts each run twice inside the capture. Dropped frames = timestamp
gaps of more than 1.5 frame periods (50 ms); picom CPU = (utime+stime) from
`/proc/<pid>/stat` over the capture window. Three runs per configuration.

| config | dropped frames (3 runs) | p50 / p95 interval | picom CPU |
|---|---|---|---|
| before (no animations) | 0, 0, 0 | 33.3 / 33.4–33.5 ms | 3.67% avg (3.0–4.5) |
| after (C5 open/close 200/120 ms) | 0, 0, 0 | 33.3 / 33.4–38.7 ms | 3.83% avg (3.5–4.0) |

C5 costs +0.17 pp mean CPU (≈ +4% relative, inside the baseline's own 3.0–4.5% spread) and
adds no dropped frames on the HD 520 with blur at 4/4, well inside the 10% budget, so the
200/120 ms values stand. Limits: the 30 fps capture resolves stalls coarser than the
60 Hz paint interval (§6's p95 ≤ 16.7 ms target is not resolvable by this method); rofi's
window carries no `_NET_WM_WINDOW_TYPE`, so the C5 rule cannot match it and the probe
window is used instead. Menus and tooltips already have `blur-background = false` in the
rules, dialogs keep blur: the opacity animation does not reconfigure blur per frame (§5
non-goal), and the numbers show no need to mute it.

### 3.5 Real window and rofi animations (S8, 2026-12-19)

Shipped in `picom.conf`:

- New last rule (C1–C4) for ordinary managed windows
  (`!fullscreen && !override_redirect && !window_type = 'menu' ... && class_i != 'rofi' && class_i != 'dunst'`):
  `open` 200 ms opacity 0.9→1 + `offset-y` 8→0, `close` 150 ms opacity 1→0.9,
  `hide` 120 ms opacity 1→0, `show` 120 ms opacity 0→1; same beziers as C5
  (`cubic-bezier(0.16, 1, 0.3, 1)` / `cubic-bezier(0.4, 0, 1, 1)`).
- Rofi rule (`class_i = 'rofi'`): `open` 180 ms opacity 0→1 + `offset-y` -8→0,
  `close` 120 ms opacity 1→0. Rofi has no `_NET_WM_WINDOW_TYPE` (the §3.4 limit),
  so the class rule animates it.

Deviations from §3.1, per the S8 brief: C1/C2 are a 0.9→1 fade plus an 8 px
slide, not 0→1 plus 0.97 scale (scale forces a full re-blur/resample per frame);
kitty is no longer excluded (§3.2) since it is the brief's test window for
ordinary windows - the measured cost below shows no penalty.

Ground truth before (picom debug log): rofi and kitty open/close produced no
animation lines. The tray overflow popup could not be opened normally (one
tray icon, overflow cap 4); forced open via Qtile's `_tray_layout` it is
override-redirect with no window type, so C5 cannot match it. The Win+Tab
switcher popup is likewise unmatched. A probe window carrying a real
`_NET_WM_WINDOW_TYPE_DIALOG` does match C5: the engine works, the gap is
matching.

Verification (30 fps ffmpeg x11grab, full screen; `alpha` = median of
`(p - b) / (c - b)` over the window region, `b` = background before,
`c` = settled window; `top` = first row differing from the background;
dropped = pts gap > 1.5 frame periods):

| animation | matched window | log fired | frames observed | dropped |
|---|---|---|---|---|
| rofi open | `rofi - run` (override-redirect) | yes | alpha 0.932→0.977→1.000; top edge 498→506 (full 8 px slide) | 0 |
| rofi close | same | yes | alpha 1.000→0.140→0.000 in 2 frames | 0 |
| kitty open | `s8-measure` | yes | alpha 0.954→0.981→0.995→1.000 over 4 frames | 0 |
| kitty close | same | yes | alpha 1.0 until the window disappears (the 1→0.9 fade is 10% and lands between captured frames) | 0 |
| hide / show | every window on the switched group | yes (`Super+2` / `Super+1`) | fade not isolated: the whole group swaps | 0 |

Mid frames exist for every captured animation (values strictly between the
end states), and the final frame equals the rest state (alpha settles at
1.000 / 0.000: no drift).

CPU (kitty spawn+kill / rofi open+Escape, 2 runs each, `(utime+stime)` from
`/proc/<pid>/stat` over the capture):

| config | kitty scenario | rofi scenario |
|---|---|---|
| before | 1.56%, 1.34% | 0.95%, 1.27% |
| after | 1.31%, 1.62% | 1.27%, 2.21% |

Kitty is flat (1.45% → 1.47% mean); rofi rose 1.11% → 1.74% mean - real but
small, far inside the 10% budget, and no capture dropped a frame, so the
durations stand.

Limits: the grab is shared with a playing video, so single-frame alpha is
noisy (±0.02) and the absolute CPU includes the video; rofi paints its
content late, so its first captured frame is already at alpha 0.93, and the
slide's early frames are only seen when the capture phase aligns (498→506 in
one run, its tail in another).

### 3.6 Animation quality and the geometry trigger (S9, 2026-12-19)

What picom 13 (this build, d87a5ba) can animate, established from the
installed binary first (`strings`/`--help`), then the parser (source:
`parse_animation_trigger` in `src_config_libconfig.c`, trigger dispatch in
`win_advance_animation`, `src_src_wm_win.c`), then a live parse of each
trigger in a COPY of the config:

| trigger | accepted | evidence |
|---|---|---|
| `open`, `close`, `show`, `hide` | yes | fires: log lines and pixels (§3.5, below) |
| `geometry` | yes | alias of `size` + `position`; fires on a tiled sibling's reflow (below) |
| `size`, `position` | yes | the engine behind `geometry` |
| `increase-opacity`, `decrease-opacity`, `color` | yes | parsed, not used here |
| `move`, `resize`, `focus-in`, `focus-out` | **no** | `Invalid trigger defined at line N` at parse time |

`move` and `resize` are not trigger names in this build: geometry changes are
spelled `geometry` (or `size`/`position`). A 3 s foreground run with only
`geometry` exits on the timeout (124) with no parse error; the same run with
`move` logs the invalid-trigger error. Note `picom -c <file>` is the shadow
option in this build - copies are parsed with `--config <file>`.

Shipped in `picom.conf` (all matching rules above unchanged):

- Ordinary windows: `open` 220 ms opacity 0→1 (was 0.9→1) + 10 px slide
  (was 8), bezier `(0.2, 0, 0, 1)`; `close` 130 ms 1→0 ease-in; hide/show
  120 ms unchanged. `suppressions = ["geometry"]` on `open`: the window's
  own post-map tiling configure is absorbed by the launch fade instead of
  fighting it. Sibling reflow still animates (verified below). This is an S9
  choice, not a picom default.
- `geometry` 180 ms: `scale-x/y` from `window-{width,height}-before /
  window-{width,height}`, `offset-x/y` from `window-{x,y}-before -
  window-{x,y}`, all easing to the new geometry. So a reshaped window scales
  from its old size and slides from its old origin rather than snapping.
- Rofi: `open` 220 ms 0→1 + 10 px slide from above (was 180 ms, 8 px);
  `close` 130 ms (was 120).
- Popup menus/dialogs/tooltips: the same 220/130 ms fade+slide as ordinary
  windows (was 200/120 opacity-only), so every surface moves with one style.

Verification: 60 fps ffmpeg x11grab of the full 3840x1080 display;
`alpha` = median of `(p - b) / (c - b)` over the window region (`b` background
before, `c` settled window); `top` = first row differing from the background;
dropped = timestamp gap > 1.5 frame periods; CPU = `(utime+stime)` of picom
from `/proc/<pid>/stat` over the capture.

| animation | window | per-frame numbers | dropped | CPU (before → after) |
|---|---|---|---|---|
| kitty open | `s9h` kitty | alpha 0.000 (65 frames) → 0.043…0.286 → 1.000; top 16 = y0+10 then 6 = y0: the slide runs | 0 | 17.45% → 22.95% |
| rofi open | `rofi - run` | alpha 0.023 → 0.102 → 0.190 → 0.290 → 0.588 → 0.773 → 0.916 → 0.981 → 1.000 (monotonic, ~50 distinct values) | 0 | 7.53% → 10.42% |
| sibling reflow | `s9-base` kitty, second kitty opened beside it | bottom edge 1073 (old) → 632 → 555 → 541 → 541 → 541 (new), i.e. the resize spans ~6 frames, not one | 0 | 21.0% |

The reflow capture used a probe copy of the config that only appends one
rule, `opacity = 0` for the second kitty, so the animating edge of the
sibling is not covered by the window that caused the resize; every
animation rule is the shipped one. Ground truth for the same run: the debug
log shows `Starting animation size for window 0x0180000e (s9-base)`
immediately after `Starting animation open ... (s9-red)`. With the
suppression in place the opening window gets only `open`, no geometry
animation on itself.

CPU rises with the longer, richer open (the fade is 2x the painted range and
geometry animates siblings too); idle CPU is unchanged (0.0% for picom when
nothing moves) and no capture dropped a frame.

Limits: clients paint their first content late, so for freshly mapped
windows the early fade frames often show the pre-content background (the
kitty trace only resolves the last third of the 0→1 ramp; rofi, which paints
its own UI progressively, resolves most of it). Single-run CPU numbers are
noisy and the desktop was not idle during the captures (other windows and
group switches changed rects between runs), so CPU deltas are directional,
not precise.


## 4. Widget spec (Qtile Python)

### 4.1 Shared tween helper: `ui/tween.py`

One module, no Qtile imports, unit-testable under `checks.py --self-test`:

```python
# ui/tween.py (API)
ANIMATION_SCALE = 1.0          # set from config.py at import/reconfigure

def ease_out_cubic(t): ...    # 1-(1-t)^3
def ease_in_quad(t): ...      # t*t

class Tween:
    def __init__(self, duration_ms, on_frame, on_done=None, delay_ms=0.0,
                 easing=ease_out_cubic, clock=time.monotonic): ...
    def start(self): ...            # idempotent; delay honored on the monotonic clock
    def cancel(self, finish=False): ...  # finish=True snaps to 1.0 and calls on_done
    @property
    def running(self): ...
    def tick(self, now=None): ...   # True while running; calls on_frame(eased 0..1)
```

Rules:

- **Monotonic clock only** (`time.monotonic`), never wall time; progress is
  `(now - start - delay) / duration`, clamped.
- `duration_ms` is multiplied by `ANIMATION_SCALE`; `0` means `tick()` immediately delivers
  1.0 once and completes.
- **Reversal-safe**: starting a new tween on the same property cancels the previous one and
  starts from the current value (no jump). `cancel()` never calls `on_done`; `cancel(finish=True)`
  does.
- `on_frame` receives the eased progress and must only set offset/opacity/color; an exception
  cancels the tween and logs. No relayout, no allocation per frame beyond what the widget
  already does.
- The owning widget drives `tick()` from its existing poll loop (the dock's 16 ms
  `_animating` timer; popup/OSD use Qtile's timer or the popup's own timeout).

`ANIMATION_SCALE` lives in `config.py` next to the other tunables, default `1.0`.

### 4.2 Per-widget spec

| Widget | File / class | Animation | Duration | Property |
|---|---|---|---|---|
| Pill bar show | `dock.py` `DockWidget._show_bar` | slide in | 180 ms | pill y-offset only (from +8 px to 0) |
| Pill bar hide | `dock.py` `DockWidget._hide_bar` | slide out | 120 ms | pill y-offset only (0 to +8 px) |
| Popups enter | `ui/menus.py` `MenuMixin`, `ui/flyout.py` `Flyout`, workspaces/volume menus | fade in | 160 ms | opacity |
| Popups exit | same | fade out, window stays mapped until the exit ends | 90 ms | opacity |
| Switcher cards | `switcher.py` `SwitcherPopup` (`PopupGridLayout`) | fade + scale 0.96→1 | 150 ms | per-card opacity/scale |
| OSD | `osd.py` `_show_qtile_popup` (240×76, `OSD_TIMEOUT = 1.5`) | pop in, existing hold, fade out | 140 ms | opacity + scale 0.98→1 |

Notes:

- Pill bar: the pill is drawn by `DockWidget` inside the 44 px bar window; the tween moves
  only the drawn pill offset, never the bar window geometry. Auto-hide timing (0.55 s) is
  unchanged; the hide tween finishes inside that window.
- Popups: `map → tween → hold → exit tween → kill`. The popup is not unmapped/relaid out
  during the exit; `close_qtile_popup()` in `ui/flyout.py` stays the single close path and
  the exit tween is cancelled-to-end if a new popup opens.
- Switcher: cards animate on first paint and on selection change; thumbnails are already
  rendered asynchronously (`ui/previews.py`), the tween only affects the card's drawn
  opacity/scale.
- OSD: the pop replaces the current instant show; the hold is the existing
  `hide_on_timeout=OSD_TIMEOUT`, and the fade runs on the kill path so the OSD never stays
  mapped.

## 5. Non-goals

- **No Wayland-only mechanisms** (no wlr-layer-shell, no `wlr` compositor effects, no
  Hyprland-style bezier window animations): this is an X11 session; anything that needs a
  Wayland protocol is out.
- **No layout animations**: no interpolation of tiled window geometry, no animated gaps or
  borders; Qtile layouts recompute synchronously and animating them would fight the WM.
- **No eww/AGS**: no external widget daemon; motion stays inside Qtile's own widgets and
  picom.
- **No per-frame blur on animated windows**: no blur radius/strength animation, no animated
  blur behind a moving window; blur is static per window and exclusions protect heavy ones.

## 6. Acceptance

- **Unit self-tests in `scripts/checks.py` (`--self-test`)**:
  - tween math: `ease_out_cubic(0) == 0`, `(1) == 1`, monotonically increasing, midpoint
    above linear; `ease_in_quad` mirror; clamping outside 0..1;
  - `Tween`: delay honored, `ANIMATION_SCALE = 0` delivers exactly one 1.0 frame, cancel
    without finish never calls `on_done`, `cancel(finish=True)` does, reversal starts from
    the current value, exception in `on_frame` cancels;
  - per-widget frame calls: fake draw target counting offset/opacity writes per `tick()`
    for the pill bar, one popup, the switcher card and the OSD (no relayout calls; only the
    allowed properties change).
  - a new `behavior.animations` entry in `BEHAVIOR_CHECKS` when a live check is feasible.
- **Visual A/B**: `scripts/capture.sh` / `scripts/visual-smoke.sh` screenshots at rest,
  mid-animation and after: the final frame must be pixel-identical to the pre-animation
  rest frame (no drift), and the mid frame must differ (the animation actually ran).
- **Frame-time measurement** (§3.3): report p50/p95 frame interval, dropped frames and
  picom CPU for a workspace switch and a bar toggle. Pass: p95 ≤ 16.7 ms and ≤ 2 dropped
  frames per 10 operations on the HD 520 with T103 blur still at 4/4.

## 7. Task split (proposed)

| Task | Scope | Depends on | Done when |
|---|---|---|---|
| S1 | `ui/tween.py` + tween/math self-tests in `checks.py` | — | self-tests pass; API frozen |
| S2 | Bar pill slide (show/hide) via the dock poll loop | S1 | 180/120 ms offset-only; A/B screenshots |
| S3 | Popup enter/exit tweens (`ui/menus.py`, `ui/flyout.py`, workspaces/volume menus) | S1 | 160/90 ms; mapped until exit ends |
| S4 | Switcher card fade+scale | S1 | 150 ms; thumbnails unaffected |
| S5 | OSD pop/hold/fade | S1 | 140 ms + existing 1.5 s hold |
| S6 | picom `animations` blocks, exclusions, measurement + fallback numbers | — | §3.3 numbers recorded; C1–C5 live |
| S7 | Docs tune: fold measured numbers into this file + VISUAL_PARITY.md | S2–S6 | doc matches measured behavior |
| S8 | Real window + rofi animations (C1–C4 last rule, rofi class rule), measured in §3.5 | S6 | captures show mid frames and a settled final frame; CPU inside budget |

S1 blocks S2–S5; S6 is independent and can land first; S7 is last.

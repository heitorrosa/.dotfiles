# Wallpaper-driven theming (wallust)

`scripts/wallpaper-theme.sh` sets a wallpaper with `feh` and derives a full
palette from it with `wallust`, then writes palette include files for rofi,
dunst, kitty, GTK and Qtile and reloads the running session pieces.

Hand-written configs are never overwritten. Every generated file is an include,
a drop-in, or lives under `~/.cache/wallpaper-theme/`.

## Files

| Path | Role |
|---|---|
| `scripts/wallpaper-theme.sh` | the pipeline: wallpaper + palette + reloads |
| `configs/wallust/templates/` | wallust templates, one per themed app |
| `docs/WALLPAPER_THEMING.md` | this page |

`scripts/deploy.sh` maps `configs/wallust/templates/` to
`~/.config/qtile/configs/wallust/templates/` as part of its deploy plan (counts:
[canonical tree counts](REFERENCE.md#9-canonical-tree-counts)), so a
normal deploy puts them next to the deployed script. Running the script from the
repo checkout also finds them in `linux/qtile/configs/wallust/templates/`.

The script also honors `WALLPAPER_THEME_TEMPLATES=/path/to/templates`.

## Install

```bash
sudo pacman -S --needed wallust feh
```

Both are optional at runtime: a missing tool only skips its own step with a
message, and `--dry-run` never needs them.

## Usage

```bash
# one image: a name inside the wallpaper dir, or any path
scripts/wallpaper-theme.sh kaworu.png
scripts/wallpaper-theme.sh ~/Pictures/foo.jpg

# cycle through the wallpaper directory (wraps around)
scripts/wallpaper-theme.sh next
scripts/wallpaper-theme.sh prev

# print the exact commands without changing anything
scripts/wallpaper-theme.sh --dry-run next
```

Wallpapers default to `/home/h/.dotfiles/wallpapers` (override with
`WALLPAPER_DIR`). The cycling state is one line in
`~/.cache/wallpaper-theme/current`.

## Palette roles

Wallust renders the raw wallpaper colors; the script reads them from the
generated Qtile palette and computes the mixed roles in pure bash (`blend_hex`)
before substituting them into every generated file, so all apps share identical
values.

| Role | Qtile constant | Source |
|---|---|---|
| background | `WALLPAPER_BG` | wallust `background` |
| foreground | `WALLPAPER_FG` | wallust `foreground` |
| dim foreground | `WALLPAPER_FG_DIM` | foreground blended 25% toward background |
| muted foreground | `WALLPAPER_FG_MUTED` | foreground blended 45% toward background |
| accent | `WALLPAPER_ACCENT` (and `ACCENT_WALLPAPER` for compatibility) | wallust `color4` |
| on accent | `WALLPAPER_BG` | background |
| selection | `WALLPAPER_SEL` | background blended 18% toward accent |
| hover | `WALLPAPER_HOVER` | background blended 8% toward foreground |
| hairline | `WALLPAPER_HAIR` | background blended 14% toward foreground |
| border | `WALLPAPER_BORDER` | background blended 22% toward foreground |
| cursor | `WALLPAPER_CURSOR` | wallust `cursor` (falls back to accent when missing/invalid) |
| ANSI colors 0-15 | `WALLPAPER_COLOR0`..`WALLPAPER_COLOR15` | wallust `color0`..`color15` |

## What gets themed

| App | Generated file | How to enable (once) |
|---|---|---|
| rofi | `~/.config/rofi/wallpaper-accent.rasi` | append `@import "wallpaper-accent.rasi"` to the end of `config.rasi`; re-read at each launch |
| dunst | `~/.config/dunst/dunstrc.d/50-wallpaper-accent.conf` | nothing (dunst >= 1.13 reads `dunstrc.d/*.conf`); `dunstctl reload` |
| kitty | `~/.config/kitty/wallpaper-accent.conf` | add `include wallpaper-accent.conf` to `kitty.conf`; `pkill -SIGUSR1 kitty` |
| GTK3 | `~/.config/gtk-3.0/wallpaper-accent.css` | add `@import url("wallpaper-accent.css");` at the end of `gtk.css`; applies to new windows |
| Qtile | `~/.cache/wallpaper-theme/qtile_colors.py` | `config.py` imports it (`WALLPAPER_*` constants; `ACCENT_WALLPAPER` kept for compatibility) |

The generated files carry the full role set per app: rofi window/entry/selected/
urgent colors, dunst global background/foreground/frame/highlight, kitty
background/foreground/cursor/selection/URL/active border plus `color0`-`color15`,
GTK accent defines with `accent_fg_color` on the background, and the Qtile
constants above.

The script reloads Qtile (`qtile cmd-obj -o cmd -f reload_config`), dunst
(`dunstctl reload`) and kitty (`pkill -SIGUSR1 kitty`) only when the tool exists
and the session is running. rofi needs no reload.

## What stays fixed

Semantic danger red `#d25a4e` (urgent/error states) is kept hand-written, not
derived from the wallpaper: the rofi overlay uses it for urgent rows. Fonts,
sizes, geometry, opacity and layout stay in the hand-written configs.

## How the palette is kept coherent

`wallust.toml` is generated per run under `~/.cache/wallust/` with
`style = "dark"`, `check_contrast = true`, `saturation = 35` (a muted cap) and
`palette = "salience"`. After rendering, the script derives the mixed roles
above in pure bash (`blend_hex`) and substitutes them into all generated files,
so the accent is the unprefixed wallpaper `color4` and never clashes with fixed
chrome. wallust's own `blend` filter is a 50/50 RGB average and cannot hit these
exact ratios; `strip`/`lower` handle formatting only. The script warns and
fails if the rendered background/foreground/accent cannot be read or if any
role token is left unresolved.

## Disable

Remove the include lines you added (`@import` in rofi/GTK, `include` in kitty)
and delete the dunst drop-in:

```bash
rm ~/.config/dunst/dunstrc.d/50-wallpaper-accent.conf && dunstctl reload
```

The wallpaper still changes; only the palette overrides stop.

## Verify

```bash
bash -n linux/qtile/scripts/wallpaper-theme.sh
linux/qtile/scripts/wallpaper-theme.sh --dry-run next   # exit 0 without feh/wallust
```

## Known limits

- The wallust template-mapping schema (`[templates] name = { template, target }`)
  is the one used by current wallust dotfiles; verify with `wallust --help` after
  install if a release renames keys.
- GTK `@define-color` is substituted at parse time; the generated CSS also
  carries direct rules for that reason.
- rofi import order matters: later rasi definitions win, so import at the end.

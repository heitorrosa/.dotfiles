# Wallpaper-driven theming (wallust)

`scripts/wallpaper-theme.sh` sets a wallpaper with `feh` and derives a warm
accent palette from it with `wallust`, then writes accent-only include files for
rofi, dunst, kitty, GTK and Qtile and reloads the running session pieces.

Hand-written configs are never overwritten. Every generated file is an include,
a drop-in, or lives under `~/.cache/wallpaper-theme/`.

## Files

| Path | Role |
|---|---|
| `scripts/wallpaper-theme.sh` | the pipeline: wallpaper + palette + reloads |
| `configs/wallust/templates/` | wallust templates, one per themed app |
| `docs/WALLPAPER_THEMING.md` | this page |

`scripts/deploy.sh` has no mapping for `configs/wallust/` yet (out of scope for
this task), so after deploying run either from the repo checkout, or copy the
templates next to the deployed script:

```bash
mkdir -p ~/.config/qtile/configs/wallust
cp -r linux/qtile/configs/wallust/templates ~/.config/qtile/configs/wallust/
```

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

## What gets themed

| App | Generated file | How to enable (once) |
|---|---|---|
| rofi | `~/.config/rofi/wallpaper-accent.rasi` | append `@import "wallpaper-accent.rasi"` to the end of `config.rasi`; re-read at each launch |
| dunst | `~/.config/dunst/dunstrc.d/50-wallpaper-accent.conf` | nothing (dunst >= 1.13 reads `dunstrc.d/*.conf`); `dunstctl reload` |
| kitty | `~/.config/kitty/wallpaper-accent.conf` | add `include wallpaper-accent.conf` to `kitty.conf`; `pkill -SIGUSR1 kitty` |
| GTK3 | `~/.config/gtk-3.0/wallpaper-accent.css` | add `@import url("wallpaper-accent.css");` at the end of `gtk.css`; applies to new windows |
| Qtile | `~/.cache/wallpaper-theme/qtile_colors.py` | not wired: `config.py` could import it later (`ACCENT_WALLPAPER`), see the file header |

The script reloads Qtile (`qtile cmd-obj -o cmd -f reload_config`), dunst
(`dunstctl reload`) and kitty (`pkill -SIGUSR1 kitty`) only when the tool exists
and the session is running. rofi needs no reload.

## What stays fixed

The warm roles are hand-written and never derived from the image:

- background `#1a1714`, overlay `#261f1a`, text `#f2eee8`
- selected/hover surfaces `#3a3028`, borders `#3b332b`

Only accent-ish tokens (borders, highlights, cursor, selection text, accent
`@define-color`s) come from the wallpaper.

## How the palette is kept coherent

`wallust.toml` is generated per run under `~/.cache/wallust/` with
`style = "dark"`, `check_contrast = true`, `saturation = 35` (a warm cap) and
`palette = "salience"`. After rendering, the script pulls the accent 30% toward
`#d2b48c` in pure bash (`blend_hex`) so a wallpaper color cannot clash with the
warm chrome. wallust itself only offers `strip`/`lighten`/`darken` filters, no
mix-toward-a-fixed-color.

## Disable

Remove the include lines you added (`@import` in rofi/GTK, `include` in kitty)
and delete the dunst drop-in:

```bash
rm ~/.config/dunst/dunstrc.d/50-wallpaper-accent.conf && dunstctl reload
```

The wallpaper still changes; only the accent overrides stop.

## Verify

```bash
bash -n linux/qtile/scripts/wallpaper-theme.sh
linux/qtile/scripts/wallpaper-theme.sh --dry-run kaworu.png   # exit 0 without feh/wallust
```

## Known limits

- The wallust template-mapping schema (`[templates] name = { template, target }`)
  is the one used by current wallust dotfiles; verify with `wallust --help` after
  install if a release renames keys.
- GTK `@define-color` is substituted at parse time; the generated CSS also
  carries direct rules for that reason.
- rofi import order matters: later rasi definitions win, so import at the end.

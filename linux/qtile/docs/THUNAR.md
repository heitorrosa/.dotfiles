# Thunar (file manager) configuration

Thunar 4.20 stores its preferences in the Xfconf channel `thunar`
(`~/.config/xfce4/xfconf/xfce-perchannel-xml/thunar.xml`), not in
`~/.config/Thunar/thunarrc`. Custom actions and accelerators stay in
`~/.config/Thunar/`.

## Managed files

All three are copied by `scripts/deploy.sh`:

| Repo path | Target |
|---|---|
| `configs/xfconf/xfce-perchannel-xml/thunar.xml` | `~/.config/xfce4/xfconf/xfce-perchannel-xml/thunar.xml` |
| `configs/Thunar/uca.xml` | `~/.config/Thunar/uca.xml` |
| `configs/Thunar/accels.scm` | `~/.config/Thunar/accels.scm` |

## Preferences (`thunar.xml`)

Only preferences are managed; window geometry, column widths and per-window
history are left to Thunar.

| Key | Value | Why |
|---|---|---|
| `last-view` | `ThunarDetailsView` | Details list (name, size, type, modified) like Explorer. |
| `last-details-view-zoom-level` | `THUNAR_ZOOM_LEVEL_75_PERCENT` | Denser than the 100% default, still readable. |
| `last-sort-column` / `last-sort-order` | `THUNAR_COLUMN_NAME` / `GTK_SORT_ASCENDING` | Name column, ascending. |
| `last-location-bar` | `ThunarLocationButtons` | Breadcrumb path buttons instead of a text entry. |
| `last-show-hidden` | `true` | Hidden files stay visible. |
| `misc-date-style` | `THUNAR_DATE_STYLE_ISO` | ISO 8601 dates (`YYYY-MM-DD`). |
| `misc-folders-first` | `true` | Directories before files. |
| `misc-thumbnail-mode` | `THUNAR_THUMBNAIL_MODE_ALWAYS` | Always request thumbnails. |

`misc-thumbnail-mode` only has an effect with a thumbnailer daemon installed;
none is in the lean package set.

## Custom actions (`uca.xml`)

| Action | Command | Applies to |
|---|---|---|
| Open Terminal Here (default) | `exo-open --working-directory %f --launch TerminalEmulator` | directories |
| Open Terminal Here (Kitty) | `kitty --directory %f` | directories |
| Copy Path | `printf "%s\n" "$@" \| xclip -selection clipboard -i` | all files |
| Extract Here | `xarchiver --extract-to=%d %f` | archives (`*.zip`, `*.7z`, `*.tar.*`, …) |
| Edit as Root | `pkexec env DISPLAY=$DISPLAY XAUTHORITY=$XAUTHORITY thunar "$@"` | all files |
| Set as Wallpaper | `feh --bg-fill %f` | images |
| Folder Size | `du -sh "$@" \| notify-send -a folder-size "Folder size"` | directories |

The old `linux/desktop/file-manager/actions/folder-size.desktop` used
PCManFM/KDE `Type=Action` syntax, which Thunar never reads, so it was removed;
Folder Size now lives in the managed `uca.xml`.

`%F` is expanded shell-quoted by Thunar, so the `sh -c '… "$@"' sh %F` wrappers
handle paths with spaces.

## Accelerators (`accels.scm`)

F4 opens the Kitty terminal action:

```
(gtk_accel_path "<Actions>/ThunarActions/uca-action-1797724800001-1" "F4")
```

The id must match the `<unique-id>` in `uca.xml`; change both together.

## Apply and restart

```bash
cd /home/h/.dotfiles/linux/qtile
bash scripts/deploy.sh --dry-run     # preview
bash scripts/deploy.sh --apply       # or copy the three files by hand

thunar -q                            # quit every Thunar instance
thunar &                             # start with the new settings
```

Live check of the Xfconf channel:

```bash
xfconf-query -c thunar -l
xfconf-query -c thunar -p /misc-folders-first -n -t bool -s true
xfconf-query -c thunar -p /misc-date-style -n -t string -s THUNAR_DATE_STYLE_ISO
xfconf-query -c thunar -p /misc-folders-first
xfconf-query -c thunar -p /misc-date-style
```

## GTK skin and the sidebar contrast guard (`configs/gtk-3.0/thunar.css`)

`configs/gtk-3.0/gtk.css` imports `thunar.css` last; every rule is scoped under
`.thunar`, so other GTK3 apps are untouched. `deploy.sh` copies both files.

The audit measured the Home/Recent sidebar rows at 1.12:1 and 1.10:1. The
cause is not the palette: GTK dims treeview icons and labels in `:backdrop` and
on dim rows. The guard pins the foreground and removes the opacity dimming for
normal, backdrop and selected rows instead of inventing new colours. WCAG
ratios computed from the tokens (every state stays >= 4.5:1): @text_secondary
on @surface 7.37:1, on @hover 6.39:1, on @selected 5.66:1; @text on @selected
11.12:1. @muted on @surface is 4.41:1 and is therefore not used by the guard.

Measured on a real capture (`ffmpeg x11grab` of a 948x1068 Thunar window on
`:0`, GTK config from `$XDG_CONFIG_HOME`, before = deployed config, after =
deployed config + `thunar.css`): the skin applies (sidebar row pitch grows
from about 26 px to 33 px from the 4 px row padding), the folder icons keep
their own colours (median row contrast 4.1:1 -> 4.9:1), but the two dark
monitor/drive icons stay at 1.33:1 -> 1.30:1. They are pixbuf-rendered Adwaita
icons: `color`, `opacity` and `-gtk-icon-style: symbolic` probes do not
repaint them (verified on the same capture). They change with the icon theme,
which is being unified on Papirus-Dark (`papirus-icon-theme` is optional and
not installed here), not with CSS.

## Notes and limits

- `xclip` is not installed: the Copy Path action does nothing until it is
  (`sudo pacman -S xclip`).
- No thumbnailer is installed, so thumbnails stay blank regardless of
  `misc-thumbnail-mode`.
- F4 only loads after Thunar restarts; the action id and `accels.scm` entry must
  match.
- Edit as Root needs a running polkit agent (the Qtile session starts
  `polkit-gnome`).

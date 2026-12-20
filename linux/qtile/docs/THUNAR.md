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

## Notes and limits

- `xclip` is not installed: the Copy Path action does nothing until it is
  (`sudo pacman -S xclip`).
- No thumbnailer is installed, so thumbnails stay blank regardless of
  `misc-thumbnail-mode`.
- F4 only loads after Thunar restarts; the action id and `accels.scm` entry must
  match.
- Edit as Root needs a running polkit agent (the Qtile session starts
  `polkit-gnome`).

"""Source guards for battery, theme, launcher, OSD, deploy and GlazeWM parity."""
import ast
import importlib.util
import os
import re
from pathlib import Path

from .common import REPO
from .helpers import (
    _bash_array_values,
    _literal_assignment,
    _read_source,
    _source_function,
)


def config_battery_widget_names(config_path=None, battery_path=None):
    paths = [Path(config_path) if config_path else REPO / "config.py"]
    paths.append(Path(battery_path) if battery_path else REPO / "ui" / "battery.py")
    names = []
    for path in paths:
        try:
            tree = ast.parse(path.read_text())
        except Exception:
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef) or "battery" not in node.name.lower():
                continue
            bases = {
                base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
                for base in node.bases
            }
            if any(base.endswith("Flyout") for base in bases):
                continue  # flyout popups are not bar widgets
            names.append(node.name.lower())
    return sorted(set(names))


UPOWER_PLACEHOLDER_RE = re.compile(
    r"(?i)(upower\s*error|upowererror|dbus\s*error|placeholder)"
)


BATTERY_TEXT_PLACEHOLDER_RE = re.compile(
    r"(?i)(upower\s*error|upowererror|dbus\s*error|placeholder|\berror\b|\bn/a\b|^\s*--\s*$)"
)


BAT0_STATE_VALUES = {
    "charging",
    "discharging",
    "fully-charged",
    "not charging",
    "pending-charge",
    "pending-discharge",
    "full",
    "empty",
}


def battery_problems(probe, upower_text, upower_rc=None, expected_widgets=None):
    problems = []
    text = upower_text or ""
    if upower_rc is not None and upower_rc != 0:
        problems.append(f"upower -d exit {upower_rc}")
    if UPOWER_PLACEHOLDER_RE.search(text):
        problems.append("upower -d returned placeholder/error text")
    blocks = re.split(r"(?m)^(?=Device:)", text)
    bat_blocks = []
    for block in blocks:
        if re.search(r"(?m)^\s*native-path:\s*BAT0\s*$", block) or "battery_BAT0" in block:
            bat_blocks.append(block)
    if not bat_blocks:
        problems.append("BAT0 not listed by upower -d")
    elif len(bat_blocks) > 1:
        problems.append(f"duplicate BAT0 entries in upower -d: {len(bat_blocks)}")
    else:
        block = bat_blocks[0]
        pct = re.search(r"(?m)^\s*percentage:\s*(.+?)\s*$", block)
        if not pct:
            problems.append("BAT0 missing percentage")
        else:
            raw_pct = pct.group(1).strip()
            match = re.fullmatch(r"(\d+(?:\.\d+)?)%", raw_pct)
            if not match:
                problems.append(f"BAT0 percentage placeholder/invalid: {raw_pct!r}")
            else:
                value = float(match.group(1))
                if not 0 <= value <= 100:
                    problems.append(f"BAT0 percentage out of range: {raw_pct!r}")
        state = re.search(r"(?m)^\s*state:\s*(.+?)\s*$", block)
        if not state:
            problems.append("BAT0 missing state/charging field")
        else:
            state_value = state.group(1).strip().lower()
            if state_value not in BAT0_STATE_VALUES:
                problems.append(f"BAT0 state invalid/placeholder: {state_value!r}")

    expected = expected_widgets
    if expected is None:
        expected = config_battery_widget_names()
    expected = [str(name).lower() for name in expected] or ["sysbattery"]
    qt = probe.get("qtile") or {}
    screens = qt.get("screens") or []
    expected_per_screen = len(screens) if screens else 1

    def base_name(name):
        low = str(name).lower()
        for base in expected:
            if low == base or re.fullmatch(re.escape(base) + r"_\d+", low):
                return base
        return None

    widgets = qt.get("widgets") or []
    widget_names = [str(w) for w in widgets]
    if any(BATTERY_TEXT_PLACEHOLDER_RE.search(w.lower()) for w in widget_names):
        bad = [w for w in widget_names if BATTERY_TEXT_PLACEHOLDER_RE.search(w.lower())]
        problems.append(f"placeholder/error battery widget name present: {bad}")
    counts = {name: 0 for name in expected}
    for name in widget_names:
        base = base_name(name)
        if base is not None:
            counts[base] += 1
    total = sum(counts.values())
    if total == 0:
        problems.append(f"battery widget {expected} not in list_widgets: {widget_names}")
    for name, count in counts.items():
        if count > expected_per_screen:
            problems.append(
                f"duplicate {name} widgets: {count} > expected {expected_per_screen} (one per bar/screen)"
            )
        elif 0 < count < expected_per_screen:
            problems.append(
                f"expected {expected_per_screen} {name} widget(s) (one per bar/screen), found {count}"
            )
    unexpected = [
        w
        for w in widget_names
        if ("battery" in w.lower() or "upower" in w.lower())
        and base_name(w) is None
    ]
    if unexpected:
        problems.append(f"unexpected/legacy battery widgets present: {unexpected}")

    battery_widgets = qt.get("battery_widgets")
    if isinstance(battery_widgets, list) and battery_widgets:
        if len(battery_widgets) != expected_per_screen:
            problems.append(
                f"battery_widgets count {len(battery_widgets)} != expected "
                f"{expected_per_screen} (one per bar/screen)"
            )
        per_screen = {}
        for idx, item in enumerate(battery_widgets):
            if not isinstance(item, dict):
                continue
            cls = str(item.get("class") or item.get("name") or "")
            text_value = item.get("text")
            base = base_name(cls)
            screen = item.get("screen")
            if base is not None:
                key = (base, str(screen) if screen is not None else None)
                per_screen[key] = per_screen.get(key, 0) + 1
            if BATTERY_TEXT_PLACEHOLDER_RE.search(cls):
                problems.append(f"battery widget {idx} placeholder class/name: {cls!r}")
            if text_value is None:
                problems.append(f"battery widget {idx} missing polled text")
                continue
            text_str = str(text_value).strip()
            if BATTERY_TEXT_PLACEHOLDER_RE.search(text_str) or "BAT --" in text_str:
                problems.append(
                    f"battery widget {idx} placeholder/error text: {text_str!r}"
                )
                continue
            match = re.fullmatch(r"BAT\s+(\d{1,3})%(?:\s+(CHG|AC))?", text_str)
            if not match:
                problems.append(
                    f"battery widget {idx} text lacks percentage/charging state: {text_str!r}"
                )
                continue
            if int(match.group(1)) > 100:
                problems.append(f"battery widget {idx} percentage out of range: {text_str!r}")

        screen_indices = [
            str(s.get("index"))
            for s in screens
            if isinstance(s, dict) and s.get("index") is not None
        ]
        for base in expected:
            entries = sorted(
                ((scr, cnt) for (b, scr), cnt in per_screen.items() if b == base),
                key=lambda pair: str(pair[0]),
            )
            if screen_indices:
                for scr in screen_indices:
                    count = per_screen.get((base, scr), 0)
                    if count > 1:
                        problems.append(
                            f"duplicate {base} widgets on screen {scr}: "
                            f"{count} > 1 (one per bar/screen)"
                        )
                    elif count == 0:
                        problems.append(
                            f"expected 1 {base} widget on screen {scr}, found 0"
                        )
                for scr, _count in entries:
                    if scr not in screen_indices:
                        problems.append(
                            f"{base} widget on screen {scr} not in active screens {screen_indices}"
                        )
            else:
                for scr, count in entries:
                    if count > 1:
                        problems.append(
                            f"duplicate {base} widgets on screen {scr}: "
                            f"{count} > 1 (one per bar/screen)"
                        )
    return problems


PARITY_GTK_TOKENS = {
    "bg_base": "#1a1714",
    "surface_window": "#1c1916",
    "text": "#f2eee8",
    "accent": "#d2b48c",
    "border_strong": "#4a4035",
}


PARITY_GTK_SELECTORS = (
    "window",
    "dialog",
    "messagedialog",
    "headerbar",
    "menu",
    "entry",
    "button",
    "selection",
    "tooltip",
)


QUICK_ACTIONS_MARKERS = (
    ("calc() helper", r"(?m)^calc\(\)\s*\{"),
    ("'=' prefix dispatch", r"'='\*\)"),
    ("handle_query() dispatcher", r"(?m)^handle_query\(\)\s*\{"),
    ("ast.parse safe calculator", r"ast\.parse\("),
    ("is_web_prefix() handler", r"is_web_prefix\(\)"),
    ("DuckDuckGo web search", r"duckduckgo\.com"),
    ("xdg-open launcher", r"xdg-open"),
    ("files.sh passthrough", r"files_script|files\.sh"),
    ("is_url() handler", r"is_url\(\)"),
    ("combi empty-query guard", r"ROFI_POWERTOYS_COMBI"),
    ("shell > mode", r"(?m)^shell_mode\(\)\s*\{"),
    ("shell confirmation row", r"CONFIRM-SHELL:"),
    ("value generator", r"(?m)^value_generator\(\)\s*\{"),
    ("hashlib value generator", r"hashlib"),
    ("service mode", r"(?m)^service_mode\(\)\s*\{"),
    ("service confirmation row", r"CONFIRM-SYSTEMCTL:"),
    ("service unit validation", r"(?m)^is_valid_unit\(\)\s*\{"),
)


QUICK_ACTIONS_REMOVED = (
    ("unit/date heredoc", r"(?m)^unit_or_date\(\)\s*\{"),
    ("terminal profiles mode", r"(?m)^terminal_mode\(\)\s*\{"),
    ("VS Code workspaces mode", r"(?m)^workspace_mode\(\)\s*\{"),
    ("Windows settings mode", r"(?m)^settings_mode\(\)\s*\{"),
    ("ms-settings alias", r"ms-settings:"),
)


def _gtk_settings_problems(label, settings):
    checks = (
        ("select adw-gtk3-dark", r"(?m)^\s*gtk-theme-name\s*=\s*adw-gtk3-dark\s*$"),
        ("select Adwaita icons", r"(?m)^\s*gtk-icon-theme-name\s*=\s*Adwaita\s*$"),
        ("prefer dark theme", r"(?m)^\s*gtk-application-prefer-dark-theme\s*=\s*1\s*$"),
    )
    return [
        f"{label} must {message}"
        for message, pattern in checks
        if not re.search(pattern, settings)
    ]


def gtk_theme_problems(
    css_path=None, settings_path=None, lxqt_path=None, gtk4_settings_path=None
):
    problems = []
    cpath = Path(css_path) if css_path else REPO / "configs/gtk-3.0/gtk.css"
    spath = Path(settings_path) if settings_path else REPO / "configs/gtk-3.0/settings.ini"
    lpath = Path(lxqt_path) if lxqt_path else REPO / "configs/lxqt/lxqt.conf"
    g4path = (
        Path(gtk4_settings_path)
        if gtk4_settings_path
        else REPO / "configs/gtk-4.0/settings.ini"
    )
    css = _read_source(cpath)
    if css is None or not css.strip():
        return [f"missing/empty gtk.css: {cpath}"]
    for token, value in PARITY_GTK_TOKENS.items():
        if not re.search(
            r"@define-color\s+" + re.escape(token) + r"\s+" + re.escape(value) + r"\s*;",
            css,
        ):
            problems.append(f"gtk.css missing warm token @define-color {token} {value}")
    for selector in PARITY_GTK_SELECTORS:
        if not re.search(r"(?m)^\s*" + re.escape(selector) + r"\b", css):
            problems.append(f"gtk.css missing selector {selector}")
    if css.count("{") == 0 or css.count("{") != css.count("}"):
        problems.append("gtk.css has unbalanced braces")
    settings = _read_source(spath)
    if settings is None:
        problems.append(f"cannot read gtk settings.ini: {spath}")
    else:
        problems.extend(_gtk_settings_problems("gtk settings.ini", settings))
    settings4 = _read_source(g4path)
    if settings4 is None:
        problems.append(f"cannot read gtk-4.0 settings.ini: {g4path}")
    else:
        problems.extend(_gtk_settings_problems("gtk-4.0 settings.ini", settings4))
    lxqt = _read_source(lpath)
    if lxqt is None:
        problems.append(f"cannot read lxqt.conf: {lpath}")
    else:
        for line in (
            "theme=dark",
            "palette_override=true",
            "window_color=#1c1916",
            "highlight_color=#d2b48c",
        ):
            if not re.search(r"(?m)^\s*" + re.escape(line) + r"\s*$", lxqt):
                problems.append(f"lxqt.conf missing {line}")
    return problems


ICON_THEME = "Adwaita"


ICON_THEME_CONSUMERS = (
    ("configs/gtk-3.0/settings.ini", r"(?m)^\s*gtk-icon-theme-name\s*=\s*(\S+)\s*$"),
    ("configs/gtk-4.0/settings.ini", r"(?m)^\s*gtk-icon-theme-name\s*=\s*(\S+)\s*$"),
    ("config.py", r"\"icon-theme\",\s*\"([^\"]+)\""),
    ("configs/rofi/config.rasi", r"(?m)^\s*icon-theme:\s*\"([^\"]+)\""),
    ("configs/dunst/dunstrc", r"(?m)^\s*icon_theme\s*=\s*\"?([^\"\s]+)\"?"),
    ("configs/xsettingsd/xsettingsd.conf", r"(?m)^\s*Net/IconThemeName\s+\"([^\"]+)\""),
    ("configs/lxqt/lxqt.conf", r"(?m)^\s*icon_theme\s*=\s*(\S+)\s*$"),
)


def icon_theme_consistency_problems(repo=None):
    """One icon theme (Adwaita) in every consumer; no elementary fallback.

    Adwaita ships with ``adwaita-icon-theme`` (installed); Papirus-Dark is
    optional (``scripts/install-optional.sh``) and must not be selected on a
    host without it, or Qt/GTK resolve no icon theme and menus lose their
    icons. No config may name a different theme.
    """
    root = Path(repo) if repo else REPO
    problems = []
    for rel, pattern in ICON_THEME_CONSUMERS:
        path = root / rel
        source = _read_source(path)
        if source is None:
            problems.append(f"cannot read icon theme consumer: {rel}")
            continue
        match = re.search(pattern, source)
        if not match:
            problems.append(f"{rel} is missing an icon theme setting")
        elif match.group(1) != ICON_THEME:
            problems.append(
                f"{rel} icon theme is {match.group(1)!r}, expected {ICON_THEME!r}"
            )
        for lineno, line in enumerate(source.splitlines(), 1):
            if "elementary" in line.lower() and not line.lstrip().startswith(("#", ";")):
                problems.append(f"{rel}:{lineno} still references elementary")
    return problems


def browser_dark_mode_problems(
    dock_path=None,
    config_path=None,
    deploy_path=None,
    gtk4_path=None,
    xprofile_path=None,
):
    """T88: Thorium is the only browser launch and the dark-mode leaks stay closed."""
    problems = []
    dpath = Path(dock_path) if dock_path else REPO / "dock.py"
    cpath = Path(config_path) if config_path else REPO / "config.py"
    shpath = Path(deploy_path) if deploy_path else REPO / "scripts/deploy.sh"
    gpath = Path(gtk4_path) if gtk4_path else REPO / "configs/gtk-4.0/settings.ini"
    xpath = Path(xprofile_path) if xprofile_path else REPO / "configs/xprofile"

    dock = _read_source(dpath)
    if dock is None:
        problems.append(f"cannot read dock.py: {dpath}")
    else:
        browser = None
        try:
            spec = importlib.util.spec_from_file_location("checks_dock_t88", dpath)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            browser = next(
                (s for s in mod.PINNED if isinstance(s, dict) and s.get("id") == "browser"),
                None,
            )
            for app in mod.PINNED:
                launch = app.get("launch") if isinstance(app, dict) else None
                if launch and "firefox" in [str(part) for part in launch]:
                    problems.append(f"pinned {app.get('id')} still launches firefox")
        except Exception as exc:
            problems.append(f"cannot import dock.py PINNED: {exc}")
        if browser is None:
            problems.append("dock.py PINNED has no browser spec")
        else:
            wm = [str(x).lower() for x in browser.get("wm_class") or []]
            icons = [str(x) for x in browser.get("icons") or []]
            if browser.get("launch") != ["thorium-browser-avx2"]:
                problems.append(
                    f"browser pin launches {browser.get('launch')!r}, not thorium-browser-avx2"
                )
            if "thorium" not in wm:
                problems.append("browser pin wm_class missing thorium")
            if "firefox" not in wm:
                problems.append("browser pin wm_class lost the firefox fallback")
            if browser.get("icon") != "thorium-browser-avx2":
                problems.append(
                    f"browser pin icon {browser.get('icon')!r} != thorium-browser-avx2"
                )
            if not icons or icons[0] != "thorium-browser-avx2":
                problems.append("browser pin icons must start with thorium-browser-avx2")
            if "web-browser" not in icons:
                problems.append("browser pin icons lost the web-browser fallback")
        for match in re.finditer(r"(?m)^.*\bspawn\([^)\n]*firefox.*$", dock):
            line = match.group(0).strip()
            if not line.startswith("#"):
                problems.append(f"dock.py still spawns firefox: {line}")

    cfg = _read_source(cpath)
    if cfg is None:
        problems.append(f"cannot read config.py: {cpath}")
    else:
        if re.search(r"spawn\([^)\n]*firefox", cfg):
            problems.append("config.py spawns firefox")
        if not re.search(r'spawn\("thorium-browser-avx2"\)', cfg):
            problems.append("Alt+b must launch Thorium directly")
        if "duckduckgo" in cfg.lower():
            problems.append("Alt+b must not open DuckDuckGo")
        for needle in (
            "gsettings",
            "color-scheme",
            "prefer-dark",
            "gtk-theme",
            "adw-gtk3-dark",
            "Adwaita",
            "Bibata",
        ):
            if needle not in cfg:
                problems.append(f"config.py startup hook missing {needle}")

    deploy = _read_source(shpath)
    if deploy is None:
        problems.append(f"cannot read deploy.sh: {shpath}")
    else:
        for needle in (
            "configs/gtk-4.0",
            "xdg-mime",
            "thorium-browser-avx2.desktop",
            "thunar.desktop",
            "inode/directory",
        ):
            if needle not in deploy:
                problems.append(f"deploy.sh missing {needle}")

    gtk4 = _read_source(gpath)
    if gtk4 is None:
        problems.append(f"cannot read gtk-4.0 settings.ini: {gpath}")
    else:
        problems.extend(_gtk_settings_problems("gtk-4.0 settings.ini", gtk4))

    xprofile = _read_source(xpath)
    if xprofile is None:
        problems.append(f"cannot read xprofile: {xpath}")
    elif "GTK_THEME=adw-gtk3-dark" not in xprofile:
        problems.append("xprofile missing GTK_THEME=adw-gtk3-dark")
    return problems


def wallpaper_theme_problems(config_path=None, xprofile_path=None):
    """T57: wallpaper paint and accent follow the cached theme state."""
    problems = []
    cpath = Path(config_path) if config_path else REPO / "config.py"
    xpath = Path(xprofile_path) if xprofile_path else REPO / "configs/xprofile"
    cfg = _read_source(cpath)
    if cfg is None:
        problems.append(f"cannot read config.py: {cpath}")
    else:
        resolve = _source_function(cfg, "_resolve_wallpaper") or ""
        if not resolve:
            problems.append("config.py missing _resolve_wallpaper()")
        else:
            for needle in ("wallpaper-theme/current", "isfile", "access"):
                if needle not in resolve:
                    problems.append(f"_resolve_wallpaper missing {needle}")
        fallback = 'WALLPAPER = "/home/h/.dotfiles/wallpapers/kaworu.png"'
        if fallback not in cfg:
            problems.append("config.py lost the kaworu WALLPAPER fallback")
        repaint = _source_function(cfg, "_repaint_wallpaper") or ""
        if "_resolve_wallpaper(" not in repaint:
            problems.append("_repaint_wallpaper does not resolve the theme state")
        if "_spawn(" not in repaint:
            problems.append("_repaint_wallpaper is no longer fire-and-forget")
        reader = _source_function(cfg, "_read_wallpaper_palette") or ""
        loader = _source_function(cfg, "_load_wallpaper_palette") or ""
        accent = _source_function(cfg, "_load_wallpaper_accent") or ""
        if not reader:
            problems.append("config.py missing _read_wallpaper_palette()")
        else:
            for needle in (
                "wallpaper-theme/qtile_colors.py",
                "fullmatch",
                "WARM_PALETTE",
                "dict(WARM_PALETTE)",
            ):
                if needle not in reader:
                    problems.append(f"_read_wallpaper_palette missing {needle}")
            if "^#[0-9a-fA-F]{6}$" not in cfg:
                problems.append("config.py missing wallpaper hex validation regex")
        if not loader or "_read_wallpaper_palette" not in loader:
            problems.append("config.py missing _load_wallpaper_palette() loader")
        if not accent or "_load_wallpaper_palette" not in accent:
            problems.append("config.py missing _load_wallpaper_accent() loader")
        if not re.search(
            r"(?m)^WALLPAPER_PALETTE(?:\s*,\s*WALLPAPER_THEME_LOADED)?\s*=\s*_read_wallpaper_palette\(\)",
            cfg,
        ):
            problems.append("config.py WALLPAPER_PALETTE is not loaded from the wallpaper theme")
        if not re.search(r'(?m)^PILL_BG\s*=\s*BAR_BG\s*\+\s*"ee"', cfg):
            problems.append("config.py PILL_BG is not derived from loaded BAR_BG")
        if not re.search(r'(?m)^DANGER\s*=\s*"#d25a4e"\s*$', cfg):
            problems.append("config.py DANGER must be the fixed semantic #d25a4e")
        for variable, role in (
            ("BAR_BG", "BG"),
            ("FG", "FG"),
            ("FG_DIM", "FG_DIM"),
            ("FG_MUTED", "FG_MUTED"),
            ("ACCENT", "ACCENT"),
            ("SEL", "SEL"),
            ("HOVER", "HOVER"),
            ("HAIR", "HAIR"),
            ("BORDER", "BORDER"),
            ("CURSOR", "CURSOR"),
        ):
            if not re.search(
                rf'(?m)^{variable}\s*=\s*WALLPAPER_PALETTE\["{role}"\]',
                cfg,
            ):
                problems.append(f"config.py {variable} is not loaded from WALLPAPER_PALETTE")
        if re.search(r"\bexec\s*\(", cfg):
            problems.append("config.py must not execute generated theme text")
    xprofile = _read_source(xpath)
    if xprofile is None:
        problems.append(f"cannot read xprofile: {xpath}")
    else:
        for needle in (
            "wallpaper-theme/current",
            "/home/h/.dotfiles/wallpapers/kaworu.png",
            'feh --no-fehbg --bg-fill "$_wallpaper"',
        ):
            if needle not in xprofile:
                problems.append(f"xprofile missing {needle}")
        if 'feh --no-fehbg --bg-fill "/home/h/.dotfiles/wallpapers/kaworu.png"' in xprofile:
            problems.append("xprofile still paints the hardcoded kaworu wallpaper")
    return problems


def quick_actions_problems(rofi_config_path=None, script_path=None):
    problems = []
    rcpath = Path(rofi_config_path) if rofi_config_path else REPO / "configs/rofi/config.rasi"
    spath = Path(script_path) if script_path else REPO / "configs/rofi/scripts/quick-actions.sh"
    rconf = _read_source(rcpath)
    if rconf is None:
        problems.append(f"cannot read rofi config: {rcpath}")
    else:
        match = re.search(r'(?m)^\s*modes\s*:\s*"([^"]*)"', rconf)
        modes = [m.strip() for m in (match.group(1).split(",") if match else [])]
        if "quick-actions" not in modes:
            problems.append("rofi config modes missing quick-actions")
    script = _read_source(spath)
    if script is None:
        problems.append(f"cannot read quick-actions script: {spath}")
    else:
        if not script.startswith("#!/usr/bin/env bash"):
            problems.append("quick-actions.sh missing bash shebang")
        if not os.access(spath, os.X_OK):
            problems.append("quick-actions.sh is not executable")
        for label, pattern in QUICK_ACTIONS_MARKERS:
            if not re.search(pattern, script):
                problems.append(f"quick-actions.sh missing {label}")
        for label, pattern in QUICK_ACTIONS_REMOVED:
            if re.search(pattern, script):
                problems.append(f"quick-actions.sh still has removed {label}")
        files_path = spath.parent / "files.sh"
        files = _read_source(files_path)
        if files is None:
            problems.append(f"missing files.sh peer script: {files_path}")
        elif "#!/usr/bin/env bash" not in files:
            problems.append("files.sh missing bash shebang")
    return problems


def unified_launcher_problems(rofi_config_path=None, script_dir=None):
    """T74: one combi query merges apps/windows/quick-actions/files."""
    problems = []
    rcpath = (
        Path(rofi_config_path)
        if rofi_config_path
        else REPO / "configs/rofi/config.rasi"
    )
    sdir = (
        Path(script_dir)
        if script_dir
        else rcpath.parent / "scripts"
    )
    rconf = _read_source(rcpath)
    if rconf is None:
        problems.append(f"cannot read rofi config: {rcpath}")
    else:
        match = re.search(r'(?m)^\s*modes\s*:\s*"([^"]*)"', rconf)
        modes = [m.strip() for m in (match.group(1).split(",") if match else [])]
        if "combi" not in modes:
            problems.append("rofi config modes missing combi")
        # A combi submode must also be enabled in modes, or the name is dangling.
        if "powertoys-run" not in modes:
            problems.append("rofi config modes missing powertoys-run (combi submode)")
        match = re.search(r'(?m)^\s*combi-modes\s*:\s*"([^"]*)"', rconf)
        combi = [m.strip() for m in (match.group(1).split(",") if match else [])]
        for mode in ("powertoys-run", "drun", "window", "files"):
            if mode not in combi:
                problems.append(f"rofi combi-modes missing {mode}")
        if not re.search(
            r'(?m)^\s*combi-display-format\s*:\s*"\{text\}"\s*;', rconf
        ):
            problems.append('rofi combi-display-format not "{text}"')
    wrapper_path = sdir / "powertoys-run.sh"
    wrapper = _read_source(wrapper_path)
    if wrapper is None:
        problems.append(f"cannot read powertoys-run script: {wrapper_path}")
    else:
        if not wrapper.startswith("#!/usr/bin/env bash"):
            problems.append("powertoys-run.sh missing bash shebang")
        if not os.access(wrapper_path, os.X_OK):
            problems.append("powertoys-run.sh is not executable")
        if "quick-actions.sh" not in wrapper:
            problems.append("powertoys-run.sh does not delegate to quick-actions.sh")
        if "ROFI_POWERTOYS_COMBI=1" not in wrapper:
            problems.append("powertoys-run.sh missing ROFI_POWERTOYS_COMBI=1")
    return problems


def osd_deploy_problems(deploy_path=None, osd_path=None):
    problems = []
    dpath = Path(deploy_path) if deploy_path else REPO / "scripts/deploy.sh"
    opath = Path(osd_path) if osd_path else REPO / "osd.py"
    source = _read_source(dpath)
    if source is None:
        return [f"cannot read deploy.sh: {dpath}"]
    sources = _bash_array_values(source, "SOURCES")
    targets = _bash_array_values(source, "TARGETS")
    if sources is None:
        problems.append("deploy.sh missing SOURCES array")
    if targets is None:
        problems.append("deploy.sh missing TARGETS array")
    if sources is not None and targets is not None:
        if len(sources) != len(targets):
            problems.append(
                f"deploy.sh SOURCES/TARGETS length mismatch: {len(sources)} != {len(targets)}"
            )
        mapping = dict(zip(sources, targets))
        if "osd.py" not in sources:
            problems.append("deploy.sh SOURCES missing osd.py")
        if mapping.get("osd.py") != ".config/qtile/osd.py":
            problems.append(
                f"deploy.sh osd.py target={mapping.get('osd.py')!r} != '.config/qtile/osd.py'"
            )
        if ".config/qtile/osd.py" not in targets:
            problems.append("deploy.sh TARGETS missing .config/qtile/osd.py")
    osd = _read_source(opath)
    if osd is None:
        problems.append(f"cannot read osd.py: {opath}")
    else:
        for fn in ("show_volume", "show_brightness"):
            if not re.search(r"(?m)^def\s+" + fn + r"\s*\(", osd):
                problems.append(f"osd.py missing {fn}()")
        for fn in ("_show_osd", "_show_qtile_popup"):
            if not re.search(r"(?m)^def\s+" + fn + r"\s*\(", osd):
                problems.append(f"osd.py missing {fn}()")
        if "PopupRelativeLayout" not in osd:
            problems.append(
                "osd.py does not draw through the Qtile popup (PopupRelativeLayout)"
            )
        for removed in ("ctypes", "--x11-osd", "_fallback_proc"):
            if removed in osd:
                problems.append(
                    f"osd.py still contains the removed standalone X11 fallback ({removed})"
                )
    return problems


WIREPLUMBER_NAMES_SRC = "configs/wireplumber/60-device-names.conf"


WIREPLUMBER_NAMES_DST = ".config/wireplumber/wireplumber.conf.d/60-device-names.conf"


ACP_MIC_SRC = "configs/alsa-card-profile/mixer/paths/analog-input-mic.conf"


ACP_MIC_DST = ".config/alsa-card-profile/mixer/paths/analog-input-mic.conf"


ACP_MIC_INCLUDE = (
    ".include /usr/share/alsa-card-profile/mixer/paths/analog-input-mic.conf.common"
)


WIREPLUMBER_PRIORITIES = [
    "output:hdmi-stereo+input:analog-stereo",
    "output:analog-stereo+input:analog-stereo",
]


WIREPLUMBER_SESSION_RULES = {
    r"~alsa_output\\.pci-0000_00_1f\\.3\\.hdmi-stereo$": "HDMI output",
    r"~alsa_input\\.pci-0000_00_1f\\.3\\.analog-stereo$": "analog source",
}


def _wireplumber_rule_blocks(conf, section):
    match = re.search(
        r"(?ms)^" + re.escape(section) + r"\s*=\s*\[(.*?)^\]", conf
    )
    if not match:
        return []
    body = match.group(1)
    blocks = []
    depth = 0
    start = None
    for index, char in enumerate(body):
        if char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                blocks.append(body[start : index + 1])
                start = None
    return blocks


def _acp_section(source, name):
    match = re.search(
        r"(?ms)^\[" + re.escape(name) + r"\]\s*\n(.*?)(?=^\[|\Z)", source
    )
    if not match:
        return {}
    entries = {}
    for raw in match.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        entries[key.strip()] = value.strip()
    return entries


def wireplumber_deploy_problems(deploy_path=None, conf_path=None, acp_path=None):
    """The naming drop-in and ACP override ship as files; user-owned configs stay untouched."""
    dpath = Path(deploy_path) if deploy_path else REPO / "scripts/deploy.sh"
    cpath = Path(conf_path) if conf_path else REPO / WIREPLUMBER_NAMES_SRC
    apath = Path(acp_path) if acp_path else REPO / ACP_MIC_SRC
    problems = []
    source = _read_source(dpath)
    if source is None:
        return [f"cannot read deploy.sh: {dpath}"]
    sources = _bash_array_values(source, "SOURCES") or []
    targets = _bash_array_values(source, "TARGETS") or []
    mapping = dict(zip(sources, targets))
    if mapping.get(WIREPLUMBER_NAMES_SRC) != WIREPLUMBER_NAMES_DST:
        problems.append(
            f"deploy.sh {WIREPLUMBER_NAMES_SRC} target={mapping.get(WIREPLUMBER_NAMES_SRC)!r}"
            f" != {WIREPLUMBER_NAMES_DST!r}"
        )
    if "configs/wireplumber" in sources:
        problems.append("deploy.sh must map the naming drop-in file, not configs/wireplumber/")
    if ".config/wireplumber/wireplumber.conf.d" in targets:
        problems.append("deploy.sh must not map the whole wireplumber.conf.d/ directory")
    if mapping.get(ACP_MIC_SRC) != ACP_MIC_DST:
        problems.append(
            f"deploy.sh {ACP_MIC_SRC} target={mapping.get(ACP_MIC_SRC)!r}"
            f" != {ACP_MIC_DST!r}"
        )
    if "configs/alsa-card-profile" in sources:
        problems.append("deploy.sh must map the ACP override file, not configs/alsa-card-profile/")
    if ".config/alsa-card-profile" in targets:
        problems.append("deploy.sh must not map the whole alsa-card-profile/ directory")
    acp = _read_source(apath)
    if acp is None:
        problems.append(f"cannot read {apath}")
    else:
        includes = [
            line.strip()
            for line in acp.splitlines()
            if line.strip().startswith(".include")
        ]
        if ACP_MIC_INCLUDE not in includes:
            problems.append(f"{apath.name} missing absolute include {ACP_MIC_INCLUDE!r}")
        if ".include analog-input-mic.conf.common" in includes:
            problems.append(f"{apath.name} still uses the relative analog-input-mic.conf.common include")
        general = _acp_section(acp, "General")
        if general.get("description") != "External Microphone":
            problems.append(f"{apath.name} [General] description != External Microphone")
        jack = _acp_section(acp, "Jack Mic")
        if jack.get("required-any") != "any":
            problems.append(f"{apath.name} [Jack Mic] missing required-any = any")
        if jack.get("state.plugged") != "yes":
            problems.append(f"{apath.name} [Jack Mic] missing state.plugged = yes")
        if jack.get("state.unplugged") != "unknown":
            problems.append(f"{apath.name} [Jack Mic] missing state.unplugged = unknown")
    conf = _read_source(cpath)
    if conf is None:
        problems.append(f"cannot read {cpath}")
    else:
        if "monitor.alsa.rules" not in conf:
            problems.append(f"{cpath.name} missing monitor.alsa.rules")
        for line in conf.splitlines():
            code = line.split("#", 1)[0].strip()
            if ("node.name" in code or "device.name" in code) and not re.search(r'"~\S+"', code):
                problems.append(f"{cpath.name} match is not a wildcard: {code}")
        descs = re.findall(r'node\.description\s*=\s*"([^"]+)"', conf)
        if len(descs) != len(set(descs)):
            problems.append(f"{cpath.name} has duplicate node.description values")
        rules = _wireplumber_rule_blocks(conf, "monitor.alsa.rules")
        for match_value, label in WIREPLUMBER_SESSION_RULES.items():
            rule = next((block for block in rules if f'"{match_value}"' in block), None)
            if rule is None:
                problems.append(f"{cpath.name} missing {label} rule for {match_value}")
                continue
            props = re.search(r"update-props\s*=\s*\{([^{}]*)\}", rule)
            if not props or not re.search(r"\bpriority\.session\s*=\s*3000\b", props.group(1)):
                problems.append(f"{cpath.name} {label} rule missing priority.session = 3000")
        priority_rules = _wireplumber_rule_blocks(conf, "device.profile.priority.rules")
        if len(priority_rules) != 1:
            problems.append(
                f"{cpath.name} expected one device.profile.priority.rules entry, got {len(priority_rules)}"
            )
        else:
            priorities = re.search(r"\bpriorities\s*=\s*\[([^\]]*)\]", priority_rules[0])
            values = re.findall(r'"([^"]+)"', priorities.group(1)) if priorities else []
            if values != WIREPLUMBER_PRIORITIES:
                problems.append(
                    f"{cpath.name} priorities={values!r} != {WIREPLUMBER_PRIORITIES!r}"
                )
    return problems


def glazewm_rules_pause_problems(config_path=None):
    """T60: GlazeWM ignore float rules, pause toggle and Win+R launcher."""
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    problems = []
    titles = _literal_assignment(source, "_WINDOW_RULE_IGNORE_TITLES")
    required_titles = {
        "Minecraft",
        "Roblox",
        "Task Manager",
        "Calculator",
        "LocalSend",
        "WhatsApp",
    }
    if not isinstance(titles, (tuple, list, set)):
        problems.append("config.py missing _WINDOW_RULE_IGNORE_TITLES tuple")
    else:
        missing = sorted(required_titles - set(titles))
        if missing:
            problems.append(f"_WINDOW_RULE_IGNORE_TITLES missing {missing}")
    processes = _literal_assignment(source, "_WINDOW_RULE_IGNORE_PROCESSES")
    required_processes = {
        "zebar", "cs2", "Spotify", "VirtualBox", "WhatsApp",
        "sober", "org.vinegarhq.Sober",
    }
    if not isinstance(processes, (tuple, list, set)):
        problems.append("config.py missing _WINDOW_RULE_IGNORE_PROCESSES tuple")
    else:
        missing = sorted(required_processes - set(processes))
        if missing:
            problems.append(f"_WINDOW_RULE_IGNORE_PROCESSES missing {missing}")
    for fn_name in (
        "_process_key",
        "_window_process_names",
        "_window_process_predicate",
        "_wm_class_matches",
        "_title_matches",
        "_window_rule_pip",
        "_powertoys_accent",
        "_powertoys_peek",
        "_lively",
        "_window_rule_ignore_float_rules",
        "_on_window_rule_client_managed",
        "_wm_toggle_pause",
    ):
        if _source_function(source, fn_name) is None:
            problems.append(f"config.py missing {fn_name}()")
    rules = _source_function(source, "_window_rule_ignore_float_rules")
    if rules is not None:
        for needle, label in (
            ("_WINDOW_RULE_IGNORE_TITLES", "ignore titles"),
            ("_WINDOW_RULE_PROCESS_MATCH", "process predicate"),
            ("_window_rule_pip", "PiP rule"),
            ("_powertoys_accent", "PowerToys accent rule"),
            ("_powertoys_peek", "PowerToys peek rule"),
            ("_lively", "Lively rule"),
        ):
            if needle not in rules:
                problems.append(f"_window_rule_ignore_float_rules missing {label}")
    if "*_window_rule_ignore_float_rules()" not in source:
        problems.append("floating_layout float_rules do not include window ignore rules")
    if not re.search(r"(?m)^_WM_PAUSED\s*=\s*False\s*$", source):
        problems.append("config.py missing _WM_PAUSED state")
    if not re.search(
        r'_WM_PAUSE_KEY\s*=\s*Key\(\s*\[\s*mod\s*,\s*["\']shift["\']\s*\]\s*,\s*'
        r'["\']p["\']\s*,\s*lazy\.function\(\s*_wm_toggle_pause\s*\)',
        source,
    ):
        problems.append("config.py missing Alt+Shift+p pause key definition")
    if not re.search(r"(?m)^\s*_WM_PAUSE_KEY,\s*$", source):
        problems.append("config.py keys list does not include _WM_PAUSE_KEY")
    pause = _source_function(source, "_wm_toggle_pause")
    if pause is not None:
        for needle, label in (
            ("ungrab_keys()", "ungrab_keys"),
            ("grab_key(_WM_PAUSE_KEY)", "pause-key grab"),
            ("grab_key(key)", "full keymap restore"),
            ("return _WM_PAUSED", "paused state return"),
        ):
            if needle not in pause:
                problems.append(f"_wm_toggle_pause missing {label}")
    if not re.search(
        r'Key\(\s*\[\s*["\']mod4["\']\s*\]\s*,\s*["\']r["\']\s*,\s*'
        r'lazy\.spawn\(\s*["\']rofi -show combi["\']\s*\)\s*\)',
        source,
    ):
        problems.append('config.py missing Win+R -> lazy.spawn("rofi -show combi") unified launcher binding')

    # T79: PiP floats, stays above and survives Win+D.
    try:
        tree = ast.parse(source)
    except Exception:
        tree = None
    pip_pattern = None
    popup_types = None
    for node in (tree.body if tree else []):
        if not isinstance(node, ast.Assign):
            continue
        names = {t.id for t in node.targets if isinstance(t, ast.Name)}
        if "_WINDOW_RULE_PIP_TITLE" in names:
            try:
                pip_pattern = ast.literal_eval(node.value.args[0])
            except Exception:
                pip_pattern = None
        elif "SHOW_DESKTOP_POPUP_TYPES" in names:
            value = node.value
            if isinstance(value, ast.Call) and value.args:
                value = value.args[0]
            if isinstance(value, (ast.Set, ast.Tuple, ast.List)):
                popup_types = {ast.literal_eval(elt) for elt in value.elts}
    if not pip_pattern:
        problems.append("config.py missing _WINDOW_RULE_PIP_TITLE regex")
    elif not (
        re.search(pip_pattern, "Picture-in-Picture", re.IGNORECASE)
        and re.search(pip_pattern, "picture in picture", re.IGNORECASE)
        and re.search(pip_pattern, "PICTURE IN PICTURE", re.IGNORECASE)
    ):
        problems.append(
            "_WINDOW_RULE_PIP_TITLE does not match PiP titles case-insensitively"
        )
    keep = _source_function(source, "_on_window_rule_client_managed")
    if keep is None:
        problems.append("config.py missing _on_window_rule_client_managed()")
    else:
        if "_window_rule_pip" not in keep:
            problems.append("PiP keep-above hook does not use the PiP rule")
        if "keep_above()" not in keep:
            problems.append("PiP keep-above hook does not call keep_above()")
    if not re.search(
        r"@hook\.subscribe\.client_managed\s+def\s+_on_window_rule_client_managed",
        source,
    ):
        problems.append("_on_window_rule_client_managed is not a client_managed hook")
    show_titles = _literal_assignment(source, "SHOW_DESKTOP_IGNORE_TITLES")
    if not isinstance(show_titles, (tuple, list, set)):
        problems.append("config.py missing SHOW_DESKTOP_IGNORE_TITLES tuple")
    else:
        lowered = {str(entry).lower() for entry in show_titles}
        for form in ("picture-in-picture", "picture in picture"):
            if form not in lowered:
                problems.append(f"SHOW_DESKTOP_IGNORE_TITLES missing {form}")
    required_popup_types = {
        "tooltip", "utility", "menu", "dropdown", "dialog", "splash",
        "notification",
    }
    if popup_types is None:
        problems.append("config.py missing SHOW_DESKTOP_POPUP_TYPES set")
    else:
        missing = sorted(required_popup_types - popup_types)
        if missing:
            problems.append(f"SHOW_DESKTOP_POPUP_TYPES missing {missing}")
    try:
        from libqtile.layout.floating import Floating as _Floating
    except Exception:
        _Floating = None
    if _Floating is not None:
        default_float_types = {
            rule._rules.get("wm_type") for rule in _Floating.default_float_rules
        }
        for wm_type in sorted(required_popup_types - default_float_types):
            if f'Match(wm_type="{wm_type}")' not in source:
                problems.append(f"float_rules missing popup wm_type {wm_type}")
    return problems


def glazewm_keybind_parity_problems(config_path=None):
    """T24: every active GlazeWM keybinding exists 1:1 on the Qtile mod key.

    GlazeWM runs on Alt and the Qtile port's primary modifier is ``mod``
    (mod1/Alt), so ``alt+X`` maps to ``mod+X``.  Each binding must appear
    exactly once; a lingering conflicting Super chord is also reported.
    """
    path = Path(config_path) if config_path else REPO / "config.py"
    source = _read_source(path)
    if source is None:
        return [f"cannot read config.py: {path}"]
    problems = []
    try:
        tree = ast.parse(source)
    except Exception as exc:
        return [f"cannot parse config.py: {exc}"]

    # Modifier names are resolved to their literal strings (mod = "mod1").
    env = {}
    for node in tree.body:
        target = node.targets[0] if isinstance(node, ast.Assign) else None
        if (
            isinstance(target, ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            env[target.id] = node.value.value

    def resolve_mods(node):
        if not isinstance(node, (ast.List, ast.Tuple)):
            return None
        mods = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                mods.append(elt.value)
            elif isinstance(elt, ast.Name) and elt.id in env:
                mods.append(env[elt.id])
            else:
                return None
        return tuple(sorted(mods))

    # Count real Key(...) rows instead of matching source substrings, so
    # whitespace, comments and modifier aliases cannot hide a binding.
    rows = {}
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "Key"
            and len(node.args) >= 3
        ):
            continue
        mods = resolve_mods(node.args[0])
        key_node = node.args[1]
        if mods is None or not (
            isinstance(key_node, ast.Constant) and isinstance(key_node.value, str)
        ):
            continue
        row = (mods, key_node.value, ast.dump(node.args[2]))
        rows[row] = rows.get(row, 0) + 1

    def require(mods, key, command, label):
        try:
            want = (
                resolve_mods(ast.parse(mods, mode="eval").body),
                key,
                ast.dump(ast.parse(command, mode="eval").body),
            )
        except Exception:
            problems.append(f"cannot parse expected binding {label}")
            return
        count = rows.get(want, 0)
        if count == 0:
            problems.append(f"config.py missing {label}")
        elif count > 1:
            problems.append(f"config.py duplicate {label} ({count}x)")

    # Focus and move: GlazeWM alt+h/a/left, alt+l/d/right, alt+k/w/up,
    # alt+j/s/down; the shift variants move the focused window.
    direction_keys = (
        (("h", "a", "Left"), "left"),
        (("l", "d", "Right"), "right"),
        (("k", "w", "Up"), "up"),
        (("j", "s", "Down"), "down"),
    )
    for mods, action, prefix in (
        ("[mod]", "_focus_direction", "focus"),
        ('[mod, "shift"]', "_move_window_direction", "move"),
    ):
        for direction_keyset, direction in direction_keys:
            for key in direction_keyset:
                require(
                    mods,
                    key,
                    f'lazy.function({action}, "{direction}")',
                    f"{prefix} {direction} ({key})",
                )

    # Direct resize (alt+u/p/o/i) and resize mode (alt+r, then h/a/l/d/k/s/j/w
    # or arrows; exit escape/enter/alt+r).
    for mods, resize_keys, action, amount in (
        ("[mod]", ("u",), "_resize_width", -2),
        ("[mod]", ("p",), "_resize_width", 2),
        ("[mod]", ("o",), "_resize_height", 2),
        ("[mod]", ("i",), "_resize_height", -2),
        ("[]", ("h", "a", "Left"), "_resize_width", -2),
        ("[]", ("l", "d", "Right"), "_resize_width", 2),
        ("[]", ("k", "s", "Up"), "_resize_height", 2),
        ("[]", ("j", "w", "Down"), "_resize_height", -2),
    ):
        for key in resize_keys:
            require(
                mods,
                key,
                f"lazy.function({action}, {amount})",
                f"resize {action} {amount} ({key})",
            )
    for key in ("Escape", "Return"):
        require("[]", key, "lazy.ungrab_chord()", f"resize mode exit ({key})")
    require("[mod]", "r", "lazy.ungrab_chord()", "resize mode exit (r)")
    if not re.search(r'KeyChord\(\s*\[mod\]\s*,\s*"r"\s*,\s*mode=True', source):
        problems.append("config.py missing Alt+r resize KeyChord")

    # Window, application and workspace bindings from the GlazeWM config.
    for mods, key, command, label in (
        ("[mod]", "v", "lazy.layout.toggle_split()", "Alt+v tiling direction"),
        ("[mod]", "t", "lazy.function(_win_toggle_float)", "Alt+t toggle tiling/floating"),
        ("[mod]", "f", "lazy.function(_win_fullscreen)", "Alt+f fullscreen"),
        ("[mod]", "m", "lazy.function(_win_minimize)", "Alt+m minimize"),
        ("[mod]", "q", "lazy.function(_win_close)", "Alt+q close"),
        ('["mod4"]', "q", "lazy.function(_win_close)", "Super+q close"),
        ('["mod4"]', "w", 'lazy.function(_focus_direction, "up")', "Super+w focus up"),
        ("[mod]", "Return", 'lazy.spawn("kitty")', "Alt+Enter terminal"),
        ("[mod]", "c", 'lazy.spawn("code")', "Alt+c code"),
        ("[mod]", "b", 'lazy.spawn("thorium-browser-avx2")', "Alt+b browser"),
        ("[mod]", "e", 'lazy.spawn("thunar")', "Alt+e explorer"),
        ("[mod]", "0", 'lazy.function(_switch_workspace, "parsec")', "Alt+0 parsec workspace"),
        ('[mod, "shift"]', "0", 'lazy.function(_win_togroup, "parsec")', "Alt+Shift+0 move to parsec"),
        ('["mod4", "control"]', "d", "lazy.function(_toggle_show_desktop)", "Super+Ctrl+d show desktop"),
        ('["mod4"]', "d", "lazy.function(_toggle_show_desktop)", "Super+d show desktop"),
    ):
        require(mods, key, command, label)

    # Workspaces 1-9 focus / move are generated in a comprehension.
    for pattern, label in (
        (r"Key\(\[mod\], str\(i\),\s*lazy\.function\(_switch_workspace, str\(i\)\)\)",
         "Alt+1..9 workspace focus"),
        (r'Key\(\[mod, "shift"\], str\(i\),\s*lazy\.function\(_win_togroup, str\(i\)\)\)',
         "Alt+Shift+1..9 move window to workspace"),
    ):
        if not re.search(pattern, source):
            problems.append(f"config.py missing {label}")

    # Old Super chords must not linger on GlazeWM-conflicting keys.
    for mods, key, command, label in (
        (("mod4",), "w", "lazy.function(_win_close)", "Super+w still closes"),
    ):
        canonical = ast.dump(ast.parse(command, mode="eval").body)
        if rows.get((mods, key, canonical)):
            problems.append(f"config.py stale binding: {label}")
    return problems

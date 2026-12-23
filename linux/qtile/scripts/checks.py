#!/usr/bin/env python3
"""Automated read-only acceptance checks for the Qtile rice.

Default checks are non-mutating: syntax, IPC, processes, screens/bars, groups,
battery widget, font, and desktop-window properties. Behavior checks (Alt+Tab,
Win+D, Alt+m, workspace switch, AltSnap desktop/tiled drag) are opt-in with
--behavior and snapshot/restore user-session state where possible.

No xdotool/wmctrl/jq/PIL: uses Python libqtile/xcffib/dbus, xfce4-screenshooter,
xprop, pgrep and standard utilities only.
"""
import sys

from check_suite.cli import main

if __name__ == "__main__":
    sys.exit(main())

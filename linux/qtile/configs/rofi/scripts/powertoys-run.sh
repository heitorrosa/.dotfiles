#!/usr/bin/env bash
# rofi script mode "powertoys-run": first combi submode of the unified launcher.
# Delegates to quick-actions.sh with ROFI_POWERTOYS_COMBI=1 so drun/window/files
# provide the live empty-query list while Enter on an unmatched query reloads
# calculator, time/date, unit, web, URL or fallback file results.
set -u

case "$0" in
  */*) script_dir="$(CDPATH= cd -- "${0%/*}" && pwd)" ;;
  *) script_dir="." ;;
esac
export ROFI_POWERTOYS_COMBI=1
exec bash "$script_dir/quick-actions.sh" "$@"

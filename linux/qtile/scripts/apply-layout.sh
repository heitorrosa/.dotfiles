#!/usr/bin/env bash
# apply-layout.sh - apply the dual-screen layout at login, robustly.
# HDMI-* is primary at 0x0, eDP-* sits 1920x1080 at 1920x0 to its right
# (root 3840x1080). The raw xrandr line this replaces failed silently when
# an output was not ready yet and never logged anything, so a bad boot was
# indistinguishable from a good one. This script:
#   - waits up to 15 s for both an HDMI-* and an eDP-* output to be connected
#   - validates that 1920x1080 is advertised by each output before using it
#   - applies both outputs in ONE xrandr call, so it never half-applies
#   - verifies the result and retries once
#   - appends every result to ~/.local/state/qtile-layout.log
# Exit 0 only when the intended layout is verified on screen.
set -u

WAIT_SECONDS=15
MODE=1920x1080
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/qtile-layout.log"
mkdir -p "${LOG%/*}" 2>/dev/null || true

log() { printf '%s apply-layout: %s\n' "$(date '+%F %T')" "$*" >>"$LOG" 2>/dev/null; }
fail() {
  log "FAIL $*"
  printf 'apply-layout: %s\n' "$*" >&2
  exit 1
}

command -v xrandr >/dev/null 2>&1 || fail "xrandr not found"

# Set HDMI/EDP/QUERY from xrandr --query. Several HDMI-* ports may exist
# (HDMI-1 is often disconnected); the first connected one wins.
find_outputs() {
  local q
  q="$(xrandr --query 2>/dev/null)" || return 1
  HDMI="$(printf '%s\n' "$q" | awk '$2=="connected" && $1 ~ /^HDMI-/ {print $1; exit}')"
  EDP="$(printf '%s\n' "$q" | awk '$2=="connected" && $1 ~ /^eDP-/ {print $1; exit}')"
  [ -n "${HDMI:-}" ] && [ -n "${EDP:-}" ] || return 1
  QUERY="$q"
}

# has_mode OUTPUT MODE QUERY: the output's xrandr block advertises MODE.
has_mode() {
  printf '%s\n' "$3" | awk -v o="$1" -v m="$2" '
    $1 == o { inblock = 1; next }
    inblock && /^[^ \t]/ { exit }
    inblock && $1 == m { found = 1; exit }
    END { exit !found }'
}

# layout_ok: on-screen state is exactly the intended one.
layout_ok() {
  local q hline eline
  q="$(xrandr --query 2>/dev/null)" || return 1
  hline="$(printf '%s\n' "$q" | awk -v o="$HDMI" '$1==o {print; exit}')"
  eline="$(printf '%s\n' "$q" | awk -v o="$EDP" '$1==o {print; exit}')"
  [ -n "$hline" ] && [ -n "$eline" ] || return 1
  case "$hline" in
    *" connected"*" primary "*"${MODE}+0+0"*) ;;
    *) return 1 ;;
  esac
  case "$eline" in
    *" connected"*"${MODE}+1920+0"*) ;;
    *) return 1 ;;
  esac
}

apply_once() {
  local err
  if err="$(xrandr --output "$HDMI" --mode "$MODE" --pos 0x0 --primary \
                   --output "$EDP" --mode "$MODE" --pos 1920x0 2>&1)"; then
    return 0
  fi
  log "xrandr apply failed: ${err:-unknown error}"
  return 1
}

log "start: waiting up to ${WAIT_SECONDS}s for connected HDMI-* and eDP-* (mode ${MODE})"
deadline=$((SECONDS + WAIT_SECONDS))
until find_outputs; do
  if [ "$SECONDS" -ge "$deadline" ]; then
    fail "timeout after ${WAIT_SECONDS}s: no connected HDMI-* + eDP-* pair (connected now: $(xrandr --query 2>/dev/null | awk '$2=="connected" {printf "%s ", $1}'))"
  fi
  sleep 0.5
done

has_mode "$HDMI" "$MODE" "$QUERY" || fail "$HDMI is connected but advertises no $MODE mode"
has_mode "$EDP" "$MODE" "$QUERY" || fail "$EDP is connected but advertises no $MODE mode"

for attempt in 1 2; do
  log "attempt $attempt: $HDMI $MODE at 0x0 primary, $EDP $MODE at 1920x0"
  apply_once || true
  if layout_ok; then
    log "OK $HDMI ${MODE}+0+0 primary, $EDP ${MODE}+1920+0 ($(xrandr --query 2>/dev/null | head -1))"
    exit 0
  fi
  [ "$attempt" -eq 1 ] && { log "verify failed after attempt 1, retrying once"; sleep 1; }
done

fail "layout not verified after 2 attempts ($(xrandr --query 2>/dev/null | grep -E '^(HDMI-|eDP-)' | cut -d' ' -f1-3 | tr '\n' ';'))"

#!/usr/bin/env bash
# deploy-reload.sh — validated deploy (or rollback) with safe Qtile/service reload.
# Dry-run by default; pass --apply to make changes.
# Usage: scripts/deploy-reload.sh [--apply]
#        scripts/deploy-reload.sh --rollback [BACKUP_DIR] [--apply]
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKUP_BASE="${HOME:?HOME must be set}/.config/qtile-backups"

usage() {
  cat <<'EOF'
Usage:
  scripts/deploy-reload.sh [--apply]
      Dry-run by default: validates config, shows deploy plan.
      --apply: verify + qtile check, stop running pcmanfm-qt before copying
               configs, deploy via deploy.sh --apply, reload Qtile via IPC
               when possible, restart picom and start pcmanfm-qt.

  scripts/deploy-reload.sh --rollback [BACKUP_DIR] [--apply]
      Dry-run by default: restore plan from BACKUP_DIR (default: latest
      ~/.config/qtile-backups/<timestamp>). With --apply, stop pcmanfm-qt,
      restore files into $HOME, then reload/restart as above.

Rollback never deletes files added after the backup; it only copies backed-up
files back to their original paths. Dry-run makes no filesystem or process
changes.
EOF
}

APPLY=0
ROLLBACK=0
ROLLBACK_DIR=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --apply) APPLY=1; shift ;;
    --rollback)
      ROLLBACK=1
      shift
      if [ "$#" -gt 0 ] && [ "${1#--}" = "$1" ]; then
        ROLLBACK_DIR="$1"
        shift
      fi
      ;;
    --rollback=*)
      ROLLBACK=1
      ROLLBACK_DIR="${1#--rollback=}"
      shift
      ;;
    *)
      echo "deploy-reload.sh: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

run_verify() {
  echo "== verify-config.sh =="
  if ! "$SCRIPT_DIR/verify-config.sh"; then
    echo "deploy-reload.sh: verify-config.sh failed; aborting" >&2
    return 1
  fi
  echo "== qtile check =="
  if command -v qtile >/dev/null 2>&1; then
    if ! qtile check -c "$REPO/config.py"; then
      echo "deploy-reload.sh: qtile check failed; aborting" >&2
      return 1
    fi
  else
    echo "SKIP: qtile not installed; cannot run qtile check"
  fi
  return 0
}

latest_backup() {
  if [ ! -d "$BACKUP_BASE" ]; then
    return 1
  fi
  local latest=""
  local entry
  while IFS= read -r entry; do
    [ -d "$entry" ] || continue
    latest="$entry"
  done < <(find "$BACKUP_BASE" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | sort)
  [ -n "$latest" ] || return 1
  printf '%s\n' "$latest"
}

restore_plan_or_apply() {
  local bak="$1"
  if [ ! -d "$bak" ]; then
    echo "deploy-reload.sh: backup directory not found: $bak" >&2
    return 1
  fi
  local files=()
  while IFS= read -r -d '' f; do
    local rel="${f#"$bak"/}"
    case "$rel" in
      /*|*..*) echo "deploy-reload.sh: unsafe backup entry: $rel" >&2; return 1 ;;
    esac
    files+=("$f")
  done < <(find "$bak" -mindepth 1 \( -type f -o -type l \) -print0 | sort -z)
  if [ "${#files[@]}" -eq 0 ]; then
    echo "deploy-reload.sh: backup is empty: $bak" >&2
    return 1
  fi
  echo "rollback source: $bak (${#files[@]} file(s))"
  local rc=0
  for f in "${files[@]}"; do
    local rel="${f#"$bak"/}"
    local dst="$HOME/$rel"
    if [ "$APPLY" -eq 1 ]; then
      mkdir -p "$(dirname "$dst")" || { rc=1; continue; }
      if cp -a "$f" "$dst"; then
        echo "restored: $rel"
      else
        echo "FAILED restore: $rel" >&2
        rc=1
      fi
    else
      echo "WOULD restore: $rel -> $dst"
    fi
  done
  return "$rc"
}

reload_qtile() {
  if ! command -v qtile >/dev/null 2>&1; then
    echo "SKIP: qtile command not found; reload manually"
    return 0
  fi
  local out
  if ! out="$(timeout 5 qtile cmd-obj -o root -f status 2>&1)"; then
    echo "SKIP: Qtile IPC unavailable (${out:-no output}); reload manually"
    return 0
  fi
  if timeout 10 qtile cmd-obj -o root -f reload_config; then
    echo "reloaded: Qtile config via IPC"
    return 0
  fi
  echo "deploy-reload.sh: Qtile reload_config failed" >&2
  return 1
}

PCMAN_WAS_RUNNING=0

stop_pcmanfm_before_copy() {
  local pids
  pids="$(pgrep -x pcmanfm-qt 2>/dev/null || true)"
  if [ -z "$pids" ]; then
    echo "SKIP: pcmanfm-qt not running; not stopping before copy"
    return 0
  fi
  local pids_flat
  pids_flat="$(echo "$pids" | tr '\n' ' ' | sed 's/ $//')"
  PCMAN_WAS_RUNNING=1
  if [ "$APPLY" -ne 1 ]; then
    echo "WOULD stop pcmanfm-qt before copying configs (running pids: $pids_flat)"
    return 0
  fi
  if [ -z "${DISPLAY:-}" ]; then
    echo "SKIP: pcmanfm-qt stop/start needs DISPLAY; leaving daemon untouched"
    PCMAN_WAS_RUNNING=0
    return 0
  fi
  echo "stopping pcmanfm-qt before copying configs (old pids: $pids_flat)"
  # shellcheck disable=SC2086
  kill -TERM $pids 2>/dev/null || true
  local i alive
  for i in $(seq 1 50); do
    alive="$(pgrep -x pcmanfm-qt 2>/dev/null || true)"
    [ -z "$alive" ] && break
    sleep 0.1
  done
  alive="$(pgrep -x pcmanfm-qt 2>/dev/null || true)"
  if [ -n "$alive" ]; then
    echo "deploy-reload.sh: pcmanfm-qt did not exit after SIGTERM (pids: $(echo "$alive" | tr '\n' ' ')); aborting before copy" >&2
    return 1
  fi
  echo "stopped: pcmanfm-qt (settings save complete)"
  return 0
}

start_service() {
  local name="$1"
  shift
  if ! command -v "$name" >/dev/null 2>&1; then
    echo "SKIP node: $name command not found"
    return 0
  fi
  if [ -z "${DISPLAY:-}" ]; then
    echo "SKIP: $name start needs DISPLAY"
    return 0
  fi
  if [ "$APPLY" -ne 1 ]; then
    echo "WOULD start $name"
    return 0
  fi
  if command -v setsid >/dev/null 2>&1; then
    setsid -f "$@" >/dev/null 2>&1 </dev/null
  else
    nohup "$@" >/dev/null 2>&1 </dev/null &
  fi
  local ready=0 i count
  for i in $(seq 1 30); do
    if pgrep -x "$name" >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 0.1
  done
  if [ "$ready" -ne 1 ]; then
    echo "deploy-reload.sh: failed to start $name" >&2
    return 1
  fi
  count="$(pgrep -x "$name" 2>/dev/null | wc -l | tr -d ' ')"
  if [ "$count" -ne 1 ]; then
    echo "deploy-reload.sh: warning: $name has $count instance(s) after start" >&2
    return 1
  fi
  echo "started: $name"
  return 0
}

restart_service() {
  local name="$1"
  shift
  if ! command -v "$name" >/dev/null 2>&1; then
    echo "SKIP node: $name command not found"
    return 0
  fi
  if [ -z "${DISPLAY:-}" ]; then
    echo "SKIP: $name restart needs DISPLAY"
    return 0
  fi
  local pids
  pids="$(pgrep -x "$name" 2>/dev/null || true)"
  if [ -z "$pids" ]; then
    echo "SKIP: $name not running; leaving stopped"
    return 0
  fi
  if [ "$APPLY" -ne 1 ]; then
    echo "WOULD restart $name (running pids: $(echo "$pids" | tr '\n' ' ' | sed 's/ $//'))"
    return 0
  fi
  echo "restarting $name (old pids: $(echo "$pids" | tr '\n' ' ' | sed 's/ $//'))"
  # shellcheck disable=SC2086
  kill -TERM $pids 2>/dev/null || true
  local i alive
  for i in $(seq 1 50); do
    alive="$(pgrep -x "$name" 2>/dev/null || true)"
    [ -z "$alive" ] && break
    sleep 0.1
  done
  alive="$(pgrep -x "$name" 2>/dev/null || true)"
  if [ -n "$alive" ]; then
    echo "deploy-reload.sh: $name did not exit after SIGTERM (pids: $(echo "$alive" | tr '\n' ' '))" >&2
    return 1
  fi
  start_service "$name" "$@"
}

start_pcmanfm_if_running() {
  if [ "$PCMAN_WAS_RUNNING" -ne 1 ]; then
    echo "SKIP: pcmanfm-qt was not running; leaving stopped"
    return 0
  fi
  if [ "$APPLY" -ne 1 ]; then
    echo "WOULD start pcmanfm-qt --desktop after copy (if DISPLAY is set)"
    return 0
  fi
  start_service pcmanfm-qt pcmanfm-qt --desktop
}

restart_services() {
  local rc=0
  restart_service picom picom --config "$HOME/.config/picom/picom.conf" || rc=1
  start_pcmanfm_if_running || rc=1
  return "$rc"
}

if [ "$ROLLBACK" -eq 1 ]; then
  BAK="$ROLLBACK_DIR"
  if [ -z "$BAK" ]; then
    if ! BAK="$(latest_backup)"; then
      echo "deploy-reload.sh: no backups found under $BACKUP_BASE" >&2
      exit 1
    fi
  fi
  if [ ! -d "$BAK" ]; then
    echo "deploy-reload.sh: backup directory not found: $BAK" >&2
    exit 1
  fi
  if ! stop_pcmanfm_before_copy; then
    exit 1
  fi
  if ! restore_plan_or_apply "$BAK"; then
    if [ "$APPLY" -eq 1 ]; then
      start_pcmanfm_if_running || true
    fi
    exit 1
  fi
  if [ "$APPLY" -eq 1 ]; then
    rc=0
    reload_qtile || rc=1
    restart_services || rc=1
    exit "$rc"
  fi
  echo "WOULD reload Qtile via IPC (if running)"
  echo "WOULD restart running picom (if DISPLAY is set)"
  start_pcmanfm_if_running
  echo "Dry run: re-run with --apply to restore from $BAK"
  exit 0
fi

if ! run_verify; then
  exit 1
fi
echo
if [ "$APPLY" -eq 0 ]; then
  echo "== stop pcmanfm-qt before copy =="
  stop_pcmanfm_before_copy || exit 1
  echo
  echo "== deploy.sh dry-run =="
  "$SCRIPT_DIR/deploy.sh" || exit 1
  echo
  echo "WOULD reload Qtile via IPC (if running): qtile cmd-obj -o root -f reload_config"
  echo "WOULD restart running picom (if DISPLAY is set)"
  start_pcmanfm_if_running
  echo "Dry run: re-run with --apply to deploy and reload"
  exit 0
fi

echo "== stop pcmanfm-qt before copy =="
if ! stop_pcmanfm_before_copy; then
  echo "deploy-reload.sh: cannot stop pcmanfm-qt safely; aborting before copy" >&2
  exit 1
fi
echo
echo "== deploy.sh --apply =="
if ! "$SCRIPT_DIR/deploy.sh" --apply; then
  echo "deploy-reload.sh: deploy.sh failed" >&2
  start_pcmanfm_if_running || true
  exit 1
fi
rc=0
reload_qtile || rc=1
restart_services || rc=1
exit "$rc"

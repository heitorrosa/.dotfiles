#!/usr/bin/env bash
# rofi script mode "quick-actions": PowerToys Run-like helpers without plugins.
# Deployed to ~/.config/rofi/scripts/quick-actions.sh (auto-loaded as mode "quick-actions").
# Also reached through powertoys-run.sh as the first combi submode (T74): when
# ROFI_POWERTOYS_COMBI=1 the empty initial list is supplied by drun/window/files,
# while custom-input queries still run through the handlers below.
#   = expression       safe arithmetic via python3 ast (no eval); result is shown as a row
#   ? query / web query  open DuckDuckGo search via xdg-open
#   http(s)://...      open URL via xdg-open
#   > command          shell command mode; requires selecting the confirm row before running
#   uuid/hash <text>   value generator (uuid/guid, md5/sha1/sha224/sha256/sha384/sha512, hash <algo> <text>)
#   base64 <text>      base64 encode; base64d <text> or base64 -d <text> decode (rows copy on select)
#   service <query>    systemd unit lookup; service status|start|stop|restart <unit> (mutations confirm)
#   file/empty query   fd/plocate/locate search, else scripts/files.sh list/select
# Missing python3/xdg-open degrades to a visible row; no rofi-calc/rofi-emoji required.
set -u

case "$0" in
  */*) script_dir="$(CDPATH= cd -- "${0%/*}" && pwd)" ;;
  *) script_dir="." ;;
esac
files_script="$script_dir/files.sh"
retv="${ROFI_RETV:-0}"
input="${ROFI_INPUT:-}"
arg="${1:-}"
query="${input:-$arg}"

emit_prompt() { printf '\0prompt\x1fQuick Actions\n'; }

urlencode() {
  local LC_ALL=C s="$1" out="" c hex i
  for ((i = 0; i < ${#s}; i++)); do
    c="${s:i:1}"
    case "$c" in
      [a-zA-Z0-9.~_-]) out+="$c" ;;
      *) printf -v hex '%%%02X' "'$c"; out+="$hex" ;;
    esac
  done
  printf '%s' "$out"
}

list_files() {
  [ -f "$files_script" ] || return 0
  ROFI_RETV=0 ROFI_INPUT="" bash "$files_script" 2>/dev/null | while IFS= read -r line; do
    case "$line" in
      prompt$'\x1f'*|no-custom$'\x1f'*) ;;
      *) printf '%s\n' "$line" ;;
    esac
  done
}

search_with_fd() {
  local q="$1" fd_cmd line rel found=0
  if command -v fd >/dev/null 2>&1; then
    fd_cmd=fd
  elif command -v fdfind >/dev/null 2>&1; then
    fd_cmd=fdfind
  else
    return 1
  fi
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    rel="${line#"$HOME"/}"
    rel="${rel#./}"
    [ -n "$rel" ] || continue
    printf '%s\n' "$rel"
    found=1
  done < <("$fd_cmd" --type f --hidden --no-ignore --color=never --fixed-strings --ignore-case \
      --max-depth 6 --exclude .cache --exclude .git --exclude node_modules --exclude Trash \
      -- "$q" "$HOME" 2>/dev/null | head -n 200)
  [ "$found" -eq 1 ]
}

search_with_locate() {
  local q="$1" loc line rel found=0 count=0
  for loc in plocate locate; do
    command -v "$loc" >/dev/null 2>&1 || continue
    while IFS= read -r line; do
      case "$line" in
        "$HOME"/*) ;;
        *) continue ;;
      esac
      case "/$line/" in */../*) continue ;; esac
      [ -f "$line" ] || continue
      rel="${line#"$HOME"/}"
      [ -n "$rel" ] || continue
      printf '%s\n' "$rel"
      found=1
      count=$((count + 1))
      [ "$count" -lt 200 ] || break
    done < <("$loc" -i -- "$q" 2>/dev/null | grep -F -- "$HOME/" | head -n 2000)
    [ "$found" -eq 0 ] || return 0
  done
  return 1
}

search_files() {
  local q="$1" line lower
  if search_with_fd "$q" || search_with_locate "$q"; then
    return 0
  fi
  q="${q,,}"
  [ -f "$files_script" ] || return 0
  ROFI_RETV=0 ROFI_INPUT="" bash "$files_script" 2>/dev/null | while IFS= read -r line; do
    case "$line" in
      prompt$'\x1f'*|no-custom$'\x1f'*) continue ;;
    esac
    lower="${line,,}"
    case "$lower" in
      *"$q"*) printf '%s\n' "$line" ;;
    esac
  done
}

open_url() {
  local url="$1"
  if ! command -v xdg-open >/dev/null 2>&1; then
    emit_prompt
    printf 'Unavailable: xdg-open not found\n'
    return 1
  fi
  if command -v nohup >/dev/null 2>&1; then
    nohup xdg-open "$url" >/dev/null 2>&1 &
  else
    xdg-open "$url" >/dev/null 2>&1 &
  fi
  return 0
}

web_action() {
  local q="$1" url
  if [ -z "$q" ]; then
    emit_prompt
    printf 'Web search: enter a query after ? or web\n'
    return 0
  fi
  url="https://duckduckgo.com/?q=$(urlencode "$q")"
  open_url "$url" || true
}

calc() {
  local expr="$1" out
  if ! command -v python3 >/dev/null 2>&1; then
    emit_prompt
    printf 'Calculator unavailable: python3 not found\n'
    return 0
  fi
  out="$(python3 - "$expr" <<'PY'
import ast
import sys
from decimal import Decimal, localcontext
from fractions import Fraction

MAX_LEN = 200
MAX_POW = 1000
MAX_BITS = 10000


def fail(msg):
    print("ERR:" + msg)
    raise SystemExit(0)


expr = sys.argv[1].strip()
if len(expr) > MAX_LEN:
    fail("expression too long")
try:
    tree = ast.parse(expr, mode="eval")
except SyntaxError:
    fail("invalid expression")


def to_fraction(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail("only numbers are allowed")
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            fail("invalid number")
        return Fraction(Decimal(str(value)))
    return Fraction(value)


def eval_node(node):
    if isinstance(node, ast.Expression):
        return eval_node(node.body)
    if isinstance(node, ast.Constant):
        return to_fraction(node.value)
    if isinstance(node, ast.UnaryOp):
        val = eval_node(node.operand)
        if isinstance(node.op, ast.UAdd):
            return val
        if isinstance(node.op, ast.USub):
            return -val
        fail("unsupported operator")
    if isinstance(node, ast.BinOp):
        left = eval_node(node.left)
        right = eval_node(node.right)
        if isinstance(node.op, ast.Add):
            res = left + right
        elif isinstance(node.op, ast.Sub):
            res = left - right
        elif isinstance(node.op, ast.Mult):
            res = left * right
        elif isinstance(node.op, ast.Div):
            if right == 0:
                fail("division by zero")
            res = left / right
        elif isinstance(node.op, ast.FloorDiv):
            if right == 0:
                fail("division by zero")
            res = Fraction(left // right)
        elif isinstance(node.op, ast.Mod):
            if right == 0:
                fail("division by zero")
            res = left % right
        elif isinstance(node.op, ast.Pow):
            if right.denominator != 1:
                fail("exponent must be an integer")
            exp = right.numerator
            if abs(exp) > MAX_POW:
                fail("exponent too large")
            if left == 0 and exp < 0:
                fail("division by zero")
            res = left ** exp
        else:
            fail("unsupported operator")
        if res.numerator.bit_length() > MAX_BITS or res.denominator.bit_length() > MAX_BITS:
            fail("result too large")
        return res
    fail("unsupported expression")


try:
    result = eval_node(tree)
except SystemExit:
    raise
except Exception:
    fail("invalid expression")

if result.denominator == 1:
    text = str(result.numerator)
else:
    d = result.denominator
    n2 = n5 = 0
    while d % 2 == 0:
        d //= 2
        n2 += 1
    while d % 5 == 0:
        d //= 5
        n5 += 1
    if d == 1:
        scale = max(n2, n5)
        with localcontext() as ctx:
            ctx.prec = max(40, len(str(abs(result.numerator))) + scale + 10)
            dec = Decimal(result.numerator) / Decimal(result.denominator)
            text = format(dec, "f").rstrip("0").rstrip(".")
            if text in ("", "-0"):
                text = "0"
    else:
        text = f"{result.numerator}/{result.denominator}"
print(text)
PY
)" 2>/dev/null
  emit_prompt
  case "$out" in
    ERR:*) printf 'Calculator error: %s\n' "${out#ERR:}" ;;
    "") printf 'Calculator error: evaluation failed\n' ;;
    *) printf '= %s\n' "$out" ;;
  esac
}

is_web_prefix() {
  case "$1" in
    '?'*|[Ww][Ee][Bb]:*|[Ww][Ee][Bb]\ *) return 0 ;;
  esac
  return 1
}

strip_web_prefix() {
  local q="$1"
  case "$q" in
    '?'*) q="${q#\?}" ;;
    [Ww][Ee][Bb]:*) q="${q#*:}" ;;
    [Ww][Ee][Bb]\ *) q="${q#* }" ;;
  esac
  printf '%s' "${q# }"
}

is_url() {
  case "$1" in
    [Hh][Tt][Tt][Pp]://*|[Hh][Tt][Tt][Pp][Ss]://*) return 0 ;;
  esac
  return 1
}

trim() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

sanitize_row() {
  local s="$1"
  s="${s//$'\n'/ }"
  s="${s//$'\r'/ }"
  s="${s//$'\t'/ }"
  printf '%s' "$s"
}

launch_detached() {
  if command -v nohup >/dev/null 2>&1; then
    nohup "$@" >/dev/null 2>&1 </dev/null &
  else
    "$@" >/dev/null 2>&1 </dev/null &
  fi
}

copy_clipboard() {
  local text="$1"
  if command -v xclip >/dev/null 2>&1; then
    printf '%s' "$text" | xclip -selection clipboard >/dev/null 2>&1 || true
  elif command -v xsel >/dev/null 2>&1; then
    printf '%s' "$text" | xsel --clipboard --input >/dev/null 2>&1 || true
  elif command -v wl-copy >/dev/null 2>&1; then
    printf '%s' "$text" | wl-copy >/dev/null 2>&1 || true
  fi
  return 0
}

value_generator() {
  local q="$1" kind="" payload="" value=""
  case "$q" in
    [Uu][Uu][Ii][Dd]|[Gg][Uu][Ii][Dd])
      kind="uuid" ;;
    [Hh][Aa][Ss][Hh]\ *)
      kind="hash"; payload="$(trim "${q#* }")" ;;
    [Mm][Dd]5\ *|[Ss][Hh][Aa]1\ *|[Ss][Hh][Aa]224\ *|[Ss][Hh][Aa]256\ *|[Ss][Hh][Aa]384\ *|[Ss][Hh][Aa]512\ *)
      kind="hash"; payload="$q" ;;
    [Bb][Aa][Ss][Ee]64[Dd]\ *|[Bb]64[Dd]\ *|[Uu][Nn][Bb][Aa][Ss][Ee]64\ *)
      kind="base64d"; payload="$(trim "${q#* }")" ;;
    [Bb][Aa][Ss][Ee]64\ *|[Bb]64\ *)
      kind="base64"; payload="$(trim "${q#* }")" ;;
    *) return 1 ;;
  esac
  emit_prompt
  if ! command -v python3 >/dev/null 2>&1; then
    printf 'Value generator unavailable: python3 not found\n'
    return 0
  fi
  value="$(python3 - "$kind" "$payload" <<'PY' 2>/dev/null
import base64
import hashlib
import sys
import uuid

kind, arg = sys.argv[1], sys.argv[2]
try:
    if kind == "uuid":
        print(uuid.uuid4())
    elif kind == "hash":
        parts = arg.split(None, 1)
        if len(parts) != 2 or not parts[1]:
            print("ERR: usage: hash <md5|sha1|sha224|sha256|sha384|sha512> <text>")
        else:
            algo = parts[0].lower()
            if algo not in ("md5", "sha1", "sha224", "sha256", "sha384", "sha512"):
                print("ERR: unsupported hash algorithm " + algo)
            else:
                print(hashlib.new(algo, parts[1].encode()).hexdigest())
    elif kind in ("base64", "base64d"):
        text = arg
        decode = kind == "base64d"
        if text.startswith(("-d ", "--decode ")):
            decode = True
            text = text.split(None, 1)[1] if " " in text else ""
        elif text.startswith(("-e ", "--encode ")):
            decode = False
            text = text.split(None, 1)[1] if " " in text else ""
        if not text:
            print("ERR: usage: base64 <text> | base64d <text>")
        elif decode:
            print(base64.b64decode(text, validate=True).decode("utf-8"))
        else:
            print(base64.b64encode(text.encode()).decode("ascii"))
except Exception:
    print("ERR: invalid input")
PY
)"
  case "$value" in
    ERR:*) printf 'Value generator error: %s\n' "${value#ERR:}" ;;
    "") printf 'Value generator error: evaluation failed\n' ;;
    *) printf '= %s\n' "$(sanitize_row "$value")" ;;
  esac
  return 0
}

shell_mode() {
  local cmd
  cmd="$(trim "$1")"
  emit_prompt
  if [ -z "$cmd" ]; then
    printf 'Shell: type a command after >\n'
    return 0
  fi
  cmd="$(sanitize_row "$cmd")"
  printf 'Cancel: do not run\n'
  printf 'CONFIRM-SHELL: %s\n' "$cmd"
}

is_valid_unit() {
  local u="$1"
  [ -n "$u" ] && [ "${#u}" -le 128 ] || return 1
  case "$u" in
    -*) return 1 ;;
  esac
  case "$u" in
    *[!A-Za-z0-9_.@:-]*) return 1 ;;
  esac
  return 0
}

service_lookup() {
  local needle="${1,,}" line unit state found=0
  emit_prompt
  if ! command -v systemctl >/dev/null 2>&1; then
    printf 'Service unavailable: systemctl not found\n'
    return 0
  fi
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    unit="${line%% *}"
    state="${line#* }"
    state="${state%% *}"
    [ -n "$unit" ] || continue
    case "${unit,,}" in
      *"$needle"*) ;;
      *) continue ;;
    esac
    printf 'service: %s (%s)\n' "$unit" "${state:-unknown}"
    found=$((found + 1))
    [ "$found" -lt 50 ] || break
  done < <(systemctl list-unit-files --type=service --no-legend --no-pager 2>/dev/null)
  if [ "$found" -eq 0 ]; then
    printf 'No matching systemd services\n'
  fi
}

service_status() {
  local unit="$1" out
  emit_prompt
  if ! command -v systemctl >/dev/null 2>&1; then
    printf 'Service unavailable: systemctl not found\n'
    return 0
  fi
  out="$(systemctl show --no-pager --property=Id,Description,ActiveState,SubState,UnitFileState "$unit" 2>/dev/null | tr '\n' ' ')"
  out="$(trim "$(sanitize_row "$out")")"
  if [ -n "$out" ]; then
    printf '= %s\n' "$out"
  else
    printf 'Service status unavailable for %s\n' "$unit"
  fi
}

service_mode() {
  local raw="$1" rest low action unit
  case "${raw,,}" in
    service\ *|svc\ *|unit\ *|systemctl\ *) ;;
    service|svc|unit|systemctl)
      emit_prompt
      printf 'Service: service <query> or service start|stop|restart|status <unit>\n'
      return 0 ;;
    *) return 1 ;;
  esac
  rest="$(trim "${raw#* }")"
  low="${rest,,}"
  case "$low" in
    'start '*|'stop '*|'restart '*|'status '*)
      action="${low%% *}"
      unit="$(trim "${rest#* }")"
      if ! is_valid_unit "$unit"; then
        emit_prompt
        printf 'Service error: invalid unit name\n'
        return 0
      fi
      if [ "$action" = "status" ]; then
        service_status "$unit"
      else
        emit_prompt
        printf 'Cancel: do not run systemctl %s %s\n' "$action" "$unit"
        printf 'CONFIRM-SYSTEMCTL: %s %s\n' "$action" "$unit"
      fi
      return 0 ;;
    start|stop|restart|status)
      emit_prompt
      printf 'Service: add a unit name after %s\n' "$low"
      return 0 ;;
  esac
  service_lookup "$rest"
  return 0
}

handle_query() {
  local q="$1"
  if [ -z "$q" ]; then
    emit_prompt
    list_files
    return 0
  fi
  case "$q" in
    '='*)
      calc "${q#=}"
      ;;
    '>'*)
      shell_mode "${q:1}"
      ;;
    *)
      if service_mode "$q"; then
        :
      elif value_generator "$q"; then
        :
      elif is_web_prefix "$q"; then
        web_action "$(strip_web_prefix "$q")"
      elif is_url "$q"; then
        if ! open_url "$q"; then :; fi
      else
        emit_prompt
        search_files "$q"
      fi
      ;;
  esac
}

case "$retv" in
  0)
    if [ "${ROFI_POWERTOYS_COMBI:-0}" = 1 ] && [ -z "$query" ]; then
      emit_prompt
      exit 0
    fi
    if [ -n "$query" ]; then
      handle_query "$query"
    else
      emit_prompt
      list_files
    fi
    ;;
  2)
    handle_query "$query"
    ;;
  1)
    selected="${arg:-$input}"
    case "$selected" in
      '') exit 0 ;;
      '='*)
        copy_clipboard "${selected#= }"
        exit 0
        ;;
      'CONFIRM-SHELL: '*)
        cmd="${selected#CONFIRM-SHELL: }"
        [ -n "$cmd" ] || exit 0
        launch_detached bash -c "$cmd"
        exit 0
        ;;
      'CONFIRM-SYSTEMCTL: '*)
        rest="${selected#CONFIRM-SYSTEMCTL: }"
        action="${rest%% *}"
        unit="${rest#* }"
        case "$action" in
          start|stop|restart) ;;
          *) exit 0 ;;
        esac
        if ! is_valid_unit "$unit"; then exit 0; fi
        if command -v systemctl >/dev/null 2>&1; then
          systemctl "$action" "$unit" >/dev/null 2>&1 || true
        fi
        exit 0
        ;;
      *)
        if is_web_prefix "$selected"; then
          web_action "$(strip_web_prefix "$selected")"
        elif is_url "$selected"; then
          open_url "$selected" || true
        elif [ -f "$files_script" ]; then
          ROFI_RETV=1 bash "$files_script" "$selected"
        fi
        ;;
    esac
    ;;
  3)
    exit 0
    ;;
esac

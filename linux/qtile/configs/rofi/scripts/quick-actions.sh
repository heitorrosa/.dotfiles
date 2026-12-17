#!/usr/bin/env bash
# rofi script mode "quick-actions": PowerToys Run-like helpers without plugins.
# Deployed to ~/.config/rofi/scripts/quick-actions.sh (auto-loaded as mode "quick-actions").
# Also reached through powertoys-run.sh as the first combi submode (T74): when
# ROFI_POWERTOYS_COMBI=1 the empty initial list is supplied by drun/window/files,
# while custom-input queries still run through the handlers below.
#   = expression       safe arithmetic via python3 ast (no eval); result is shown as a row
#   10 km to miles      unit conversion (PowerToys Run style); result is shown as a row
#   time / date / ...   time, date, unix epoch and format queries; shown as rows
#   ? query / web query  open DuckDuckGo search via xdg-open
#   http(s)://...      open URL via xdg-open
#   > command          shell command mode; requires selecting the confirm row before running
#   uuid/hash <text>   value generator (uuid/guid, md5/sha1/sha224/sha256/sha384/sha512, hash <algo> <text>)
#   base64 <text>      base64 encode; base64d <text> or base64 -d <text> decode (rows copy on select)
#   service <query>    systemd unit lookup; service status|start|stop|restart <unit> (mutations confirm)
#   code/ws <query>    VS Code workspaces from workspaceStorage (opens code, else xdg-open)
#   terminal <query>   installed terminal profiles (kitty, alacritty, konsole, foot, xterm)
#   settings <query>   Windows settings shortcuts; ms-settings:<key> aliases (lxqt/pavucontrol/etc.)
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

unit_or_date() {
  local q="$1" out
  command -v python3 >/dev/null 2>&1 || return 1
  out="$(python3 - "$q" <<'PY'
import calendar
import math
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction

raw_q = sys.argv[1].strip()
if not raw_q or len(raw_q) > 300:
    sys.exit(0)


def format_number(x):
    with localcontext() as ctx:
        ctx.prec = 50
        if isinstance(x, Fraction):
            d = Decimal(x.numerator) / Decimal(x.denominator)
        elif isinstance(x, Decimal):
            d = x
        else:
            d = Decimal(str(x))
        if d == 0:
            return "0"
        exp = d.adjusted()
        d = d.quantize(Decimal(1).scaleb(exp - 5), rounding=ROUND_HALF_UP)
        s = format(d, "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return "0" if s == "-0" else s


UNITS = {}


def add(dim, factor, offset, *names):
    f = factor if isinstance(factor, Fraction) else Fraction(factor)
    o = offset if isinstance(offset, Fraction) else Fraction(offset)
    for name in names:
        UNITS[name] = (dim, f, o)


def norm_unit(s):
    s = s.strip().lower().replace("°", "deg").replace("º", "deg")
    s = s.replace("²", "2").replace("³", "3").replace("µ", "u").replace("μ", "u")
    s = s.replace(".", "")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


# Length (base: metre)
add("length", "1", 0, "m", "meter", "meters", "metre", "metres")
add("length", "1000", 0, "km", "kilometer", "kilometers", "kilometre", "kilometres")
add("length", "0.01", 0, "cm", "centimeter", "centimeters", "centimetre", "centimetres")
add("length", "0.001", 0, "mm", "millimeter", "millimeters", "millimetre", "millimetres")
add("length", "0.000001", 0, "um", "micrometer", "micrometers", "micron", "microns")
add("length", "0.000000001", 0, "nm", "nanometer", "nanometers", "nanometre", "nanometres")
add("length", "1609.344", 0, "mi", "mile", "miles")
add("length", "0.9144", 0, "yd", "yard", "yards")
add("length", "0.3048", 0, "ft", "foot", "feet")
add("length", "0.0254", 0, "in", "inch", "inches")
add("length", "1852", 0, "nmi", "nauticalmile", "nauticalmiles", "nautical mile", "nautical miles")
add("length", "9.4607304725808e15", 0, "ly", "lightyear", "lightyears", "light year", "light years")

# Area (base: square metre)
add("area", "1", 0, "m2", "sqm", "sq m", "square meter", "square meters", "square metre", "square metres")
add("area", "0.0001", 0, "cm2", "sqcm", "sq cm", "square centimeter", "square centimeters")
add("area", "0.000001", 0, "mm2", "sqmm", "sq mm", "square millimeter", "square millimeters")
add("area", "1000000", 0, "km2", "sqkm", "sq km", "square kilometer", "square kilometers")
add("area", "0.09290304", 0, "ft2", "sqft", "sq ft", "square foot", "square feet")
add("area", "0.00064516", 0, "in2", "sqin", "sq in", "square inch", "square inches")
add("area", "0.83612736", 0, "yd2", "sqyd", "sq yd", "square yard", "square yards")
add("area", "2589988.110336", 0, "mi2", "sqmi", "sq mi", "square mile", "square miles")
add("area", "4046.8564224", 0, "acre", "acres")
add("area", "10000", 0, "ha", "hectare", "hectares")

# Volume (base: litre)
add("volume", "1", 0, "l", "liter", "liters", "litre", "litres")
add("volume", "0.001", 0, "ml", "milliliter", "milliliters", "millilitre", "millilitres", "cc")
add("volume", "0.01", 0, "cl", "centiliter", "centiliters")
add("volume", "0.1", 0, "dl", "deciliter", "deciliters")
add("volume", "1000", 0, "m3", "cubic meter", "cubic meters", "cubic metre", "cubic metres")
add("volume", "0.001", 0, "cm3", "cubic centimeter", "cubic centimeters", "cubic centimetre", "cubic centimetres")
add("volume", "3.785411784", 0, "gal", "gallon", "gallons")
add("volume", "0.946352946", 0, "qt", "quart", "quarts")
add("volume", "0.473176473", 0, "pt", "pint", "pints")
add("volume", "0.2365882365", 0, "cup", "cups")
add("volume", "0.0295735295625", 0, "fl oz", "floz", "fluidounce", "fluidounces", "fluid ounce", "fluid ounces")
add("volume", "0.01478676478125", 0, "tbsp", "tablespoon", "tablespoons")
add("volume", "0.00492892159375", 0, "tsp", "teaspoon", "teaspoons")

# Mass (base: kilogram)
add("mass", "1", 0, "kg", "kilogram", "kilograms", "kilo", "kilos")
add("mass", "0.001", 0, "g", "gram", "grams")
add("mass", "0.000001", 0, "mg", "milligram", "milligrams")
add("mass", "0.000000001", 0, "ug", "microgram", "micrograms")
add("mass", "1000", 0, "t", "tonne", "tonnes")
add("mass", "907.18474", 0, "ton", "tons", "short ton", "short tons")
add("mass", "0.45359237", 0, "lb", "lbs", "pound", "pounds")
add("mass", "0.028349523125", 0, "oz", "ounce", "ounces")
add("mass", "6.35029318", 0, "st", "stone", "stones")

# Time (base: second)
add("time", "1", 0, "s", "sec", "secs", "second", "seconds")
add("time", "0.001", 0, "ms", "millisecond", "milliseconds")
add("time", "0.000001", 0, "us", "microsecond", "microseconds")
add("time", "0.000000001", 0, "ns", "nanosecond", "nanoseconds")
add("time", "60", 0, "min", "mins", "minute", "minutes")
add("time", "3600", 0, "h", "hr", "hrs", "hour", "hours")
add("time", "86400", 0, "d", "day", "days")
add("time", "604800", 0, "wk", "week", "weeks")
add("time", "2629746", 0, "mo", "month", "months")
add("time", "31556952", 0, "yr", "yrs", "year", "years")

# Temperature (base: kelvin), affine
add("temp", "1", "27315/100", "c", "celsius", "centigrade", "degc", "deg c", "degree c", "degrees c", "degree celsius", "degrees celsius")
add("temp", "5/9", "45967/180", "f", "fahrenheit", "degf", "deg f", "degree f", "degrees f", "degree fahrenheit", "degrees fahrenheit")
add("temp", "1", 0, "k", "kelvin", "degk", "deg k", "degrees k")
add("temp", "5/9", 0, "r", "rankine", "degr", "deg r", "degrees r")

# Speed (base: metre/second)
add("speed", "1", 0, "m/s", "mps", "meter per second", "meters per second")
add("speed", "5/18", 0, "km/h", "kmh", "kph", "kmph", "kilometer per hour", "kilometers per hour", "kilometre per hour", "kilometres per hour")
add("speed", "0.44704", 0, "mph", "mi/h", "mile per hour", "miles per hour")
add("speed", "0.3048", 0, "ft/s", "fps", "foot per second", "feet per second")
add("speed", "1852/3600", 0, "knot", "knots", "kn", "kt")

# Information (base: byte)
add("data", "1", 0, "b", "byte", "bytes")
add("data", "1/8", 0, "bit", "bits")
add("data", "1000", 0, "kb", "kilobyte", "kilobytes")
add("data", "1000000", 0, "mb", "megabyte", "megabytes")
add("data", "1000000000", 0, "gb", "gigabyte", "gigabytes")
add("data", "1000000000000", 0, "tb", "terabyte", "terabytes")
add("data", "1000000000000000", 0, "pb", "petabyte", "petabytes")
add("data", "1024", 0, "kib", "kibibyte", "kibibytes")
add("data", "1048576", 0, "mib", "mebibyte", "mebibytes")
add("data", "1073741824", 0, "gib", "gibibyte", "gibibytes")
add("data", "1099511627776", 0, "tib", "tebibyte", "tebibytes")

# Pressure (base: pascal)
add("pressure", "1", 0, "pa", "pascal", "pascals")
add("pressure", "1000", 0, "kpa", "kilopascal", "kilopascals")
add("pressure", "1000000", 0, "mpa", "megapascal", "megapascals")
add("pressure", "100000", 0, "bar", "bars")
add("pressure", "6894.757293168", 0, "psi")
add("pressure", "101325", 0, "atm", "atmosphere", "atmospheres")
add("pressure", "133.322387415", 0, "mmhg", "torr")

# Energy (base: joule)
add("energy", "1", 0, "j", "joule", "joules")
add("energy", "1000", 0, "kj", "kilojoule", "kilojoules")
add("energy", "1000000", 0, "mj", "megajoule", "megajoules")
add("energy", "4.184", 0, "cal", "calorie", "calories")
add("energy", "4184", 0, "kcal", "kilocalorie", "kilocalories")
add("energy", "3600", 0, "wh", "watt hour", "watt hours")
add("energy", "3600000", 0, "kwh", "kilowatt hour", "kilowatt hours")
add("energy", "1055.05585262", 0, "btu")
add("energy", "1.602176634e-19", 0, "ev", "electronvolt", "electronvolts")

# Power (base: watt)
add("power", "1", 0, "w", "watt", "watts")
add("power", "1000", 0, "kw", "kilowatt", "kilowatts")
add("power", "1000000", 0, "mw", "megawatt", "megawatts")
add("power", "745.6998715822702", 0, "hp", "horsepower")

# Angle (base: degree)
rad_to_deg = Fraction(180, 1) / Fraction(str(math.pi))
add("angle", "1", 0, "deg", "degree", "degrees", "degree angle")
add("angle", rad_to_deg, 0, "rad", "radian", "radians")
add("angle", "0.9", 0, "grad", "gradian", "gradians", "gon", "gons")
add("angle", "1/60", 0, "arcmin", "arcminute", "arcminutes")
add("angle", "1/3600", 0, "arcsec", "arcsecond", "arcseconds")
add("angle", "360", 0, "turn", "turns", "revolution", "revolutions")

# Acceleration (base: metre/second^2)
add("acceleration", "1", 0, "m/s2", "mps2", "m/s^2", "meter per second squared", "meters per second squared")
add("acceleration", "0.3048", 0, "ft/s2", "fps2", "ft/s^2", "foot per second squared", "feet per second squared")
add("acceleration", "9.80665", 0, "gforce", "g force", "standard gravity")
add("acceleration", "0.01", 0, "galileo", "galileos")
add("acceleration", "1000", 0, "km/s2", "km/s^2")


def try_units(text):
    q = text.strip()
    if q.startswith("%%"):
        q = q[2:].strip()
    num = r"[+-]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
    m = re.match(
        r"^(?:(?:convert|what\s+is)\s+)?(" + num + r")\s*(.+?)\s+(?:to|in|into|as|->|→)\s+(.+?)\s*\??$",
        q,
        re.I,
    )
    if not m:
        return None
    val_s, u1_raw, u2_raw = m.group(1), m.group(2), m.group(3)
    u1, u2 = norm_unit(u1_raw), norm_unit(u2_raw)
    if u1 not in UNITS or u2 not in UNITS:
        return None
    d1, f1, o1 = UNITS[u1]
    d2, f2, o2 = UNITS[u2]
    if d1 != d2:
        return None
    try:
        val = Fraction(Decimal(val_s.replace(",", ".")))
    except Exception:
        return None
    base = val * f1 + o1
    result = (base - o2) / f2
    disp = re.sub(r"\s+", " ", u2_raw.strip().strip(".?!")).lower()
    return "= " + format_number(result) + (" " + disp if disp else "")


WEEKDAY_NAMES = [
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def weekday_name(d):
    return WEEKDAY_NAMES[d.weekday()]


def parse_tz(tz_s):
    if not tz_s:
        return None
    if tz_s.upper() == "Z":
        return timezone.utc
    m = re.match(r"^([+-])(\d{2}):?(\d{2})$", tz_s)
    if not m:
        return None
    sign = 1 if m.group(1) == "+" else -1
    return timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))


def make_dt(y, mo, da, h=None, mi=None, se=None, ampm=None, tz=None):
    try:
        if h is None:
            return date(y, mo, da)
        hh = int(h)
        if ampm:
            ap = ampm.lower()
            if hh < 1 or hh > 12:
                return None
            if ap == "am":
                hh = 0 if hh == 12 else hh
            else:
                hh = 12 if hh == 12 else hh + 12
        dt = datetime(y, mo, da, hh, int(mi or 0), int(float(se or 0)))
        if tz is not None:
            dt = dt.replace(tzinfo=tz).astimezone().replace(tzinfo=None)
        return dt
    except Exception:
        return None


def parse_date_token(s):
    s = s.strip()
    if not s:
        return None
    low = s.lower()
    today = date.today()
    if low in ("today", "date"):
        return today
    if low == "tomorrow":
        return today + timedelta(days=1)
    if low == "yesterday":
        return today - timedelta(days=1)
    if low == "now":
        return datetime.now().replace(microsecond=0)
    if low == "time":
        return datetime.now().replace(microsecond=0)
    m = re.match(r"^(next|last|this)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)$", low)
    if m:
        which, dayname = m.group(1), m.group(2)
        target = WEEKDAY_NAMES.index(dayname.capitalize())
        delta = (target - today.weekday()) % 7
        if which == "next":
            delta = delta or 7
        elif which == "last":
            delta = delta - 7 if delta else -7
        return today + timedelta(days=delta)
    m = re.match(
        r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{1,2})(?:\.\d+)?)?\s*(am|pm)?\s*(Z|[+-]\d{2}:?\d{2})?)?$",
        s,
        re.I,
    )
    if m:
        tz = parse_tz(m.group(8))
        return make_dt(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                       m.group(4), m.group(5), m.group(6), m.group(7), tz)
    m = re.match(
        r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{1,2})(?:\.\d+)?)?\s*(am|pm)?\s*(Z|[+-]\d{2}:?\d{2})?)?$",
        s,
        re.I,
    )
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12 and b <= 12:
            mo, da = b, a
        else:
            mo, da = a, b
        tz = parse_tz(m.group(8))
        return make_dt(int(m.group(3)), mo, da, m.group(4), m.group(5), m.group(6), m.group(7), tz)
    m = re.match(
        r"^([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{1,2}))?\s*(am|pm)?)?$",
        s,
        re.I,
    )
    if m and m.group(1).lower() in MONTHS:
        return make_dt(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)),
                       m.group(4), m.group(5), m.group(6), m.group(7), None)
    m = re.match(
        r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{1,2}))?\s*(am|pm)?)?$",
        s,
        re.I,
    )
    if m and m.group(2).lower() in MONTHS:
        return make_dt(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)),
                       m.group(4), m.group(5), m.group(6), m.group(7), None)
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{1,2}))?\s*(am|pm)?$", s, re.I)
    if m:
        return make_dt(today.year, today.month, today.day, m.group(1), m.group(2),
                       m.group(3), m.group(4), None)
    return None


def to_local_naive(dt):
    if isinstance(dt, datetime) and dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    return dt


def fmt12(dt):
    h = dt.hour % 12 or 12
    ap = "AM" if dt.hour < 12 else "PM"
    return f"{h}:{dt.minute:02d} {ap}"


def fmt_rows(dt, only=None):
    dt = to_local_naive(dt)
    if isinstance(dt, date) and not isinstance(dt, datetime):
        d = dt
        has_time = False
        base = datetime(d.year, d.month, d.day)
    else:
        d = dt.date()
        has_time = True
        base = dt.replace(microsecond=0, tzinfo=None)
    if only == "week":
        return f"= Calendar week: {d.isocalendar()[1]}"
    if only == "dayofyear":
        return f"= Day of year: {d.timetuple().tm_yday}"
    if only == "weekday":
        return f"= {weekday_name(d)}"
    if only == "unix" or only == "unix_ms":
        ts = int(base.timestamp())
        if only == "unix_ms":
            return f"= Unix timestamp (ms): {ts * 1000}"
        return f"= Unix timestamp: {ts}"
    if only == "utc":
        u = base.astimezone(timezone.utc)
        return f"= {u.strftime('%Y-%m-%d %H:%M:%S')} UTC"
    rows = []
    if has_time:
        rows.append(f"= {base.month}/{base.day}/{base.year} {fmt12(base)}")
        rows.append(f"= {base.strftime('%H:%M:%S')}")
        rows.append(f"= {base.strftime('%Y-%m-%d %H:%M:%S')}")
        rows.append(f"= {base.strftime('%Y-%m-%dT%H:%M:%S')}")
        u = base.astimezone(timezone.utc)
        rows.append(f"= {u.strftime('%Y-%m-%d %H:%M:%S')} UTC")
        rows.append(f"= {weekday_name(d)}, day {d.timetuple().tm_yday}, week {d.isocalendar()[1]}")
        ts = int(base.timestamp())
        rows.append(f"= Unix timestamp: {ts}")
        rows.append(f"= Unix timestamp (ms): {ts * 1000}")
    else:
        rows.append(f"= {d.month}/{d.day}/{d.year}")
        rows.append(f"= {d.isoformat()} ({weekday_name(d)})")
        rows.append(f"= {weekday_name(d)}, day {d.timetuple().tm_yday}, week {d.isocalendar()[1]}")
        ts = int(base.timestamp())
        rows.append(f"= Unix timestamp: {ts}")
        rows.append(f"= Unix timestamp (ms): {ts * 1000}")
    return "\n".join(rows)


def unit_delta_name(u):
    u = u.strip().lower()
    if u in ("s", "sec", "secs", "second", "seconds"):
        return "seconds"
    if u in ("min", "mins", "minute", "minutes"):
        return "minutes"
    if u in ("h", "hr", "hrs", "hour", "hours"):
        return "hours"
    if u in ("d", "day", "days"):
        return "days"
    if u in ("wk", "week", "weeks"):
        return "weeks"
    if u in ("mo", "month", "months"):
        return "months"
    if u in ("yr", "yrs", "year", "years"):
        return "years"
    return None


def add_calendar(dt, n, unit):
    unit = unit_delta_name(unit)
    if not unit:
        return None
    if unit == "months" or unit == "years":
        months = n * (12 if unit == "years" else 1)
        d = dt.date() if isinstance(dt, datetime) else dt
        total = d.year * 12 + (d.month - 1) + months
        y, m0 = divmod(total, 12)
        m = m0 + 1
        da = min(d.day, calendar.monthrange(y, m)[1])
        if isinstance(dt, datetime):
            return dt.replace(year=y, month=m, day=da)
        return date(y, m, da)
    if unit == "weeks":
        unit, n = "days", n * 7
    if unit == "days":
        return dt + timedelta(days=n)
    if isinstance(dt, date) and not isinstance(dt, datetime):
        dt = datetime(dt.year, dt.month, dt.day)
    if unit == "seconds":
        return dt + timedelta(seconds=n)
    if unit == "minutes":
        return dt + timedelta(minutes=n)
    if unit == "hours":
        return dt + timedelta(hours=n)
    return None


def try_date(text):
    q = text.strip()
    if q.startswith(")"):
        q = q[1:].strip()
    if not q:
        return None
    low = q.lower()

    if low in ("time", "date", "now", "today", "tomorrow", "yesterday"):
        if low == "time":
            now = datetime.now().replace(microsecond=0)
            return "\n".join([
                f"= {now.strftime('%H:%M:%S')}",
                f"= {now.strftime('%Y-%m-%d')} ({weekday_name(now.date())})",
                f"= {now.month}/{now.day}/{now.year} {fmt12(now)}",
                f"= {now.astimezone(timezone.utc).strftime('%H:%M:%S')} UTC",
            ])
        if low in ("date", "today", "tomorrow", "yesterday"):
            d = parse_date_token(low)
            return fmt_rows(d)
        now = datetime.now().replace(microsecond=0)
        return fmt_rows(now)

    m = re.match(r"^time\s+in\s+(.+)$", q, re.I)
    if m:
        zone = m.group(1).strip()
        try:
            if zone.upper() in ("UTC", "GMT"):
                z = timezone.utc
            else:
                from zoneinfo import ZoneInfo
                z = ZoneInfo(zone)
            now = datetime.now(z).replace(microsecond=0)
            return "\n".join([
                f"= {now.strftime('%H:%M:%S')} {zone}",
                f"= {now.strftime('%Y-%m-%d')} ({weekday_name(now.date())})",
            ])
        except Exception:
            pass

    if "::" in q:
        left, right = q.split("::", 1)
        left_l = left.strip().lower()
        dt = parse_date_token(right.strip())
        if dt is not None:
            if "week" in left_l:
                if "number" in left_l:
                    d = dt.date() if isinstance(dt, datetime) else dt
                    return f"= Week number: {d.isocalendar()[1]}"
                return fmt_rows(dt, "week")
            if "day of year" in left_l:
                return fmt_rows(dt, "dayofyear")
            if "weekday" in left_l or left_l in ("day", "day of week"):
                return fmt_rows(dt, "weekday")
            if "unix" in left_l or "epoch" in left_l:
                rows = fmt_rows(dt, "unix")
                rows += "\n" + fmt_rows(dt, "unix_ms")
                return rows
            if "utc" in left_l:
                return fmt_rows(dt, "utc")
            return fmt_rows(dt)

    m = re.match(r"^(u|unix|unix\s+timestamp|epoch|timestamp)\s+(.+)$", q, re.I)
    if m:
        arg = m.group(2).strip()
        try:
            n = Decimal(arg.replace(",", ""))
            sec = n if abs(n) < Decimal("100000000000") else n / Decimal(1000)
            dt = datetime.fromtimestamp(float(sec))
            return fmt_rows(dt)
        except Exception:
            dt = parse_date_token(arg)
            if dt is not None:
                base = dt if isinstance(dt, datetime) else datetime(dt.year, dt.month, dt.day)
                return f"= Unix timestamp: {int(base.timestamp())}"
        return None

    m = re.match(r"^(ums|unix\s+ms|epoch\s+ms)\s+(.+)$", q, re.I)
    if m:
        try:
            n = Decimal(m.group(2).strip().replace(",", ""))
            dt = datetime.fromtimestamp(float(n / Decimal(1000)))
            return fmt_rows(dt)
        except Exception:
            return None

    m = re.match(r"^ft\s+(.+)$", q, re.I)
    if m:
        try:
            n = int(Decimal(m.group(1).strip()))
            utc = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=n / 10)
            return fmt_rows(utc)
        except Exception:
            return None

    m = re.match(r"^(oa|exc|exf)\s+(.+)$", q, re.I)
    if m:
        kind = m.group(1).lower()
        try:
            days = Decimal(m.group(2).strip())
            if kind == "oa":
                base_dt = datetime(1899, 12, 30)
            elif kind == "exc":
                base_dt = datetime(1899, 12, 31 if abs(days) < 60 else 30)
            else:
                base_dt = datetime(1904, 1, 1)
            dt = base_dt + timedelta(days=float(days))
            return fmt_rows(dt)
        except Exception:
            return None

    # Day difference phrases.
    m = re.match(r"^(?:days?|number of days)\s+(until|till|to|since|from|after|before)\s+(.+)$", q, re.I)
    if m:
        mode = m.group(1).lower()
        target = parse_date_token(m.group(2).strip())
        if target is not None:
            td = target.date() if isinstance(target, datetime) else target
            today = date.today()
            if mode in ("until", "till", "to", "before"):
                n = (td - today).days
            else:
                n = (today - td).days
            return f"= {n} day" + ("" if abs(n) == 1 else "s")

    m = re.match(r"^(?:days?|number of days)\s+between\s+(.+?)\s+(?:and|to)\s+(.+)$", q, re.I)
    if m:
        d1 = parse_date_token(m.group(1).strip())
        d2 = parse_date_token(m.group(2).strip())
        if d1 is not None and d2 is not None:
            a = d1.date() if isinstance(d1, datetime) else d1
            b = d2.date() if isinstance(d2, datetime) else d2
            n = abs((b - a).days)
            return f"= {n} day" + ("" if n == 1 else "s")

    # Relative arithmetic: DATE +/- N UNIT
    m = re.match(r"^(.+?)\s*([+-])\s*(\d+)\s+([A-Za-z]+)$", q)
    if m:
        base = parse_date_token(m.group(1).strip())
        if base is not None:
            n = int(m.group(3)) * (1 if m.group(2) == "+" else -1)
            res = add_calendar(base, n, m.group(4))
            if res is not None:
                return fmt_rows(res)

    # N UNIT from now/ago; in N UNIT
    m = re.match(r"^(\d+)\s+([A-Za-z]+)\s+(from\s+now|from\s+today|after\s+now|ago)$", q, re.I)
    if m:
        mode = m.group(3).lower()
        base = datetime.now().replace(microsecond=0) if "now" in mode else date.today()
        n = int(m.group(1)) * (-1 if mode == "ago" else 1)
        res = add_calendar(base, n, m.group(2))
        if res is not None:
            return fmt_rows(res)
    m = re.match(r"^in\s+(\d+)\s+([A-Za-z]+)$", q, re.I)
    if m:
        res = add_calendar(date.today(), int(m.group(1)), m.group(2))
        if res is not None:
            return fmt_rows(res)

    dt = parse_date_token(q)
    if dt is not None:
        return fmt_rows(dt)
    return None


res = try_units(raw_q)
if res is None:
    res = try_date(raw_q)
if res:
    print(res)
PY
)" 2>/dev/null || return 1
  [ -n "$out" ] || return 1
  emit_prompt
  printf '%s\n' "$out"
  return 0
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

workspace_mode() {
  local raw="$1" low rest="" out line
  low="${raw,,}"
  case "$low" in
    code|ws|workspace|workspaces)
      rest="" ;;
    code\ *|ws\ *|workspace\ *|workspaces\ *)
      rest="$(trim "${raw#* }")" ;;
    *) return 1 ;;
  esac
  emit_prompt
  if ! command -v python3 >/dev/null 2>&1; then
    printf 'VS Code workspaces unavailable: python3 not found\n'
    return 0
  fi
  out="$(QA_WORKSPACE_QUERY="$rest" python3 - "$HOME" <<'PY' 2>/dev/null
import json
import os
import sys
import urllib.parse
from pathlib import Path

home = Path(sys.argv[1]).expanduser()
query = os.environ.get("QA_WORKSPACE_QUERY", "").strip().lower()
roots = [
    home / ".config/Code/User/workspaceStorage",
    home / ".config/Code - OSS/User/workspaceStorage",
    home / ".config/VSCodium/User/workspaceStorage",
]
found = []
seen = set()
for root in roots:
    if not root.is_dir():
        continue
    try:
        entries = sorted(
            root.iterdir(),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
    except Exception:
        continue
    for entry in entries:
        ws = entry / "workspace.json"
        if not ws.is_file():
            continue
        try:
            data = json.loads(ws.read_text(encoding="utf-8"))
        except Exception:
            continue
        raw = data.get("folder") or data.get("workspace")
        if not isinstance(raw, str):
            continue
        parsed = urllib.parse.urlparse(raw)
        path = urllib.parse.unquote(parsed.path) if parsed.scheme == "file" else raw
        if not path or path in seen:
            continue
        seen.add(path)
        if query and not all(tok in path.lower() for tok in query.split()):
            continue
        found.append(path)
        if len(found) >= 20:
            break
    if len(found) >= 20:
        break
for path in found:
    print(path)
PY
)"
  if [ -z "$out" ]; then
    printf 'No matching VS Code workspaces\n'
    return 0
  fi
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    printf 'VS Code: %s\n' "$(sanitize_row "$line")"
  done <<< "$out"
  return 0
}

terminal_mode() {
  local raw="$1" low rest="" name found=0
  low="${raw,,}"
  case "$low" in
    terminal|term|tty)
      rest="" ;;
    terminal\ *|term\ *|tty\ *)
      rest="$(trim "${raw#* }")"; rest="${rest,,}" ;;
    *) return 1 ;;
  esac
  emit_prompt
  for name in kitty alacritty konsole foot xterm; do
    case "$name" in
      *"$rest"*) ;;
      *) continue ;;
    esac
    command -v "$name" >/dev/null 2>&1 || continue
    printf 'Terminal profile: %s\n' "$name"
    found=$((found + 1))
  done
  if [ "$found" -eq 0 ]; then
    printf 'No matching terminal profiles available\n'
  fi
  return 0
}

settings_id_for_query() {
  local q="${1,,}"
  case "$q" in
    *wifi*|*wi-fi*|*wlan*|*wireless*) printf 'wifi' ;;
    *display*|*screen*|*resolution*) printf 'display' ;;
    *network*|*internet*|*ethernet*) printf 'network' ;;
    *bluetooth*) printf 'bluetooth' ;;
    *sound*|*audio*|*volume*) printf 'sound' ;;
    *power*|*battery*|*sleep*) printf 'power' ;;
    *keyboard*) printf 'keyboard' ;;
    *appearance*|*personalization*|*theme*) printf 'appearance' ;;
    *mouse*|*touchpad*|*pointer*) printf 'mouse' ;;
    all|manager|about|settings) printf 'all' ;;
    *) return 1 ;;
  esac
}

settings_command() {
  case "$1" in
    display) printf 'lxqt-config-monitor' ;;
    network) printf 'nm-connection-editor' ;;
    wifi) printf 'nm-connection-editor' ;;
    bluetooth) printf 'blueman-manager' ;;
    sound) printf 'pavucontrol' ;;
    power) printf 'lxqt-config' ;;
    keyboard) printf 'lxqt-config-input' ;;
    appearance) printf 'lxqt-config-appearance' ;;
    mouse) printf 'lxqt-config-input' ;;
    all) printf 'lxqt-config' ;;
    *) return 1 ;;
  esac
}

settings_label() {
  case "$1" in
    display) printf 'Display' ;;
    network) printf 'Network' ;;
    wifi) printf 'Wi-Fi' ;;
    bluetooth) printf 'Bluetooth' ;;
    sound) printf 'Sound' ;;
    power) printf 'Power' ;;
    keyboard) printf 'Keyboard' ;;
    appearance) printf 'Appearance' ;;
    mouse) printf 'Mouse & Touchpad' ;;
    all) printf 'All Settings' ;;
  esac
}

settings_row() {
  local id="$1"
  printf 'Settings: %s (%s)\n' "$id" "$(settings_label "$id")"
}

settings_mode() {
  local raw="$1" low rest="" parsed id label found=0
  low="${raw,,}"
  case "$low" in
    ms-settings:*)
      parsed="${low#ms-settings:}"
      parsed="${parsed%/}"
      if id="$(settings_id_for_query "$parsed")"; then
        emit_prompt
        settings_row "$id"
        return 0
      fi
      emit_prompt
      printf 'Unknown Windows settings shortcut: %s\n' "$parsed"
      return 0 ;;
    settings|setting|win-settings)
      rest="" ;;
    settings\ *|setting\ *|win-settings\ *)
      rest="$(trim "${raw#* }")"; rest="${rest,,}" ;;
    *) return 1 ;;
  esac
  emit_prompt
  for id in display network wifi bluetooth sound power keyboard appearance mouse all; do
    label="$(settings_label "$id")"
    if [ -n "$rest" ]; then
      case "$id ${label,,}" in
        *"$rest"*) ;;
        *) continue ;;
      esac
    fi
    settings_row "$id"
    found=$((found + 1))
  done
  if [ "$found" -eq 0 ]; then
    if id="$(settings_id_for_query "$rest")"; then
      settings_row "$id"
      found=1
    fi
  fi
  if [ "$found" -eq 0 ]; then
    printf 'No matching settings shortcuts\n'
  fi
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
      elif workspace_mode "$q"; then
        :
      elif terminal_mode "$q"; then
        :
      elif settings_mode "$q"; then
        :
      elif value_generator "$q"; then
        :
      elif is_web_prefix "$q"; then
        web_action "$(strip_web_prefix "$q")"
      elif is_url "$q"; then
        if ! open_url "$q"; then :; fi
      elif unit_or_date "$q"; then
        :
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
      'VS Code: '*)
        ws_path="${selected#VS Code: }"
        [ -n "$ws_path" ] || exit 0
        if command -v code >/dev/null 2>&1; then
          launch_detached code "$ws_path"
        elif command -v xdg-open >/dev/null 2>&1; then
          launch_detached xdg-open "$ws_path"
        fi
        exit 0
        ;;
      'Terminal profile: '*)
        name="${selected#Terminal profile: }"
        case "$name" in
          kitty|alacritty|konsole|foot|xterm) ;;
          *) exit 0 ;;
        esac
        if command -v "$name" >/dev/null 2>&1; then
          launch_detached "$name"
        fi
        exit 0
        ;;
      'Settings: '*)
        rest="${selected#Settings: }"
        id="${rest%% *}"
        cmd="$(settings_command "$id" 2>/dev/null || true)"
        [ -n "$cmd" ] || exit 0
        if command -v "$cmd" >/dev/null 2>&1; then
          launch_detached "$cmd"
        elif command -v lxqt-config >/dev/null 2>&1; then
          launch_detached lxqt-config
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

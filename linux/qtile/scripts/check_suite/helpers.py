"""Source-reading and config-snapshot helpers shared by the check modules."""
import ast
import datetime
import hashlib
import importlib.util
import re
import sys
from pathlib import Path

from .common import BAR_CONFIG, REPO


def _read_source(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except Exception:
        return None


def _read_ui_source(name, path=None):
    """Source of one extracted ui/ module, optionally overridden by a path."""
    return _read_source(Path(path) if path else REPO / "ui" / name)


def _combined_source(*sources):
    """Join config.py and the extracted ui/ modules for one source scan."""
    return "\n\n".join(source for source in sources if source)


def _source_function(source, name):
    try:
        tree = ast.parse(source)
    except Exception:
        tree = None
    if tree is not None:
        lines = source.splitlines()
        for node in tree.body:
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == name
            ):
                return "\n".join(lines[node.lineno - 1:node.end_lineno])
    match = re.search(
        r"(?ms)^def\s+" + re.escape(name) + r"\b.*?(?=^def\s|^class\s|\Z)",
        source,
    )
    return match.group(0) if match else None


def _source_class(source, name):
    try:
        tree = ast.parse(source)
    except Exception:
        tree = None
    if tree is not None:
        lines = source.splitlines()
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == name:
                return "\n".join(lines[node.lineno - 1:node.end_lineno])
    match = re.search(
        r"(?ms)^class\s+" + re.escape(name) + r"\b.*?(?=^class\s|^def\s|\Z)",
        source,
    )
    return match.group(0) if match else None


def _class_method_source(source, class_name, method_name):
    try:
        tree = ast.parse(source)
    except Exception:
        return None
    lines = source.splitlines()
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and node.name == class_name):
            continue
        for item in node.body:
            if (
                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == method_name
            ):
                return "\n".join(lines[item.lineno - 1:item.end_lineno])
    return None


def _class_defaults(source, class_name, attr_name="defaults"):
    try:
        tree = ast.parse(source)
    except Exception:
        return {}
    for node in tree.body:
        if not (isinstance(node, ast.ClassDef) and node.name == class_name):
            continue
        for stmt in node.body:
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and stmt.targets[0].id == attr_name
            ):
                values = {}
                for item in getattr(stmt.value, "elts", []):
                    try:
                        key, value, _desc = ast.literal_eval(item)
                    except Exception:
                        continue
                    values[key] = value
                return values
    return {}


STALE_CONFIG_PREFIX = "stale config snapshot"


def config_snapshot(path):
    """Identity of a config snapshot: path, mtime, sha256 and auto-hide markers."""
    p = Path(path)
    info = {
        "path": str(p),
        "exists": p.is_file(),
        "mtime": None,
        "mtime_epoch": None,
        "sha256": None,
        "size": None,
        "has_auto_hide": False,
        "has_reveal_unhide": False,
    }
    try:
        stat = p.stat()
        data = p.read_bytes()
    except OSError:
        return info
    info["mtime_epoch"] = stat.st_mtime
    info["mtime"] = datetime.datetime.fromtimestamp(
        stat.st_mtime, datetime.timezone.utc
    ).isoformat()
    info["sha256"] = hashlib.sha256(data).hexdigest()
    info["size"] = len(data)
    text = data.decode("utf-8", "replace")
    info["has_auto_hide"] = bool(
        re.search(r'\(\s*["\']auto_hide["\']\s*,\s*True', text)
    )
    info["has_reveal_unhide"] = bool(re.search(r"window\.unhide\s*\(", text))
    return info


def stale_config_problem(checked, deployed):
    """Classify a checked config snapshot against the deployed one.

    Returns a distinct stale-snapshot problem, or None when the checked config
    is current. A checked snapshot that is provably newer than the deployed one
    is never called stale: that keeps genuine auto-hide/reveal bugs strict.
    """
    if not deployed or not deployed.get("sha256") or not checked.get("sha256"):
        return None
    if checked.get("path") == deployed.get("path"):
        return None
    cm, dm = checked.get("mtime_epoch"), deployed.get("mtime_epoch")
    older = None if cm is None or dm is None else cm < dm
    reasons = []
    if checked["sha256"] != deployed["sha256"] and older is True:
        reasons.append("content differs from deployed")
    if older is not False:
        if deployed.get("has_auto_hide") and not checked.get("has_auto_hide"):
            reasons.append("predates FloatingPillBar auto_hide")
        if deployed.get("has_reveal_unhide") and not checked.get("has_reveal_unhide"):
            reasons.append("predates _reveal_bar window.unhide()")
    if not reasons:
        return None
    return (
        f"{STALE_CONFIG_PREFIX}: checked {checked['path']} "
        f"(mtime={checked.get('mtime')}, sha256={checked.get('sha256')}) "
        f"vs deployed {deployed.get('path')} "
        f"(mtime={deployed.get('mtime')}, sha256={deployed.get('sha256')}): "
        + "; ".join(reasons)
    )


def config_bar_auto_hide(config_path=None, deployed_path=None):
    """Return (enabled, problems) for T15 FloatingPillBar auto-hide default."""
    path = Path(config_path) if config_path else BAR_CONFIG
    source = _read_source(path)
    if source is None:
        return False, [f"cannot read bar config: {path}"]
    defaults = _class_defaults(source, "FloatingPillBar", attr_name="EXTRA_DEFAULTS")
    enabled = defaults.get("auto_hide") is True
    feature_problems = []
    if not defaults:
        feature_problems.append("FloatingPillBar missing EXTRA_DEFAULTS auto_hide")
    elif not enabled:
        feature_problems.append(
            f"FloatingPillBar auto_hide={defaults.get('auto_hide')!r} != True"
        )
    stale = None
    if deployed_path and feature_problems:
        stale = stale_config_problem(
            config_snapshot(path), config_snapshot(deployed_path)
        )
    if stale:
        return enabled, [stale]
    return enabled, feature_problems


def _bash_array_values(source, name):
    match = re.search(r"(?ms)^" + re.escape(name) + r"=\((.*?)^\)", source)
    if not match:
        return None
    return re.findall(r'"([^"]+)"', match.group(1))


def _numeric_call_value(source, name):
    match = re.search(
        r"\b" + re.escape(name) + r"\s*=\s*([0-9]+(?:\.[0-9]+)?)",
        source or "",
    )
    return float(match.group(1)) if match else None


_CONFIG_MODULE = None


def _config_module(config_path=None):
    """Import config.py offline (no X11 needed), cached for the real config."""
    global _CONFIG_MODULE
    if config_path is None and _CONFIG_MODULE is not None:
        return _CONFIG_MODULE
    target = Path(config_path) if config_path else REPO / "config.py"
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    spec = importlib.util.spec_from_file_location("qtile_config_checked", target)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {target}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    if config_path is None:
        _CONFIG_MODULE = module
    return module


def _literal_assignment(source, name):
    try:
        tree = ast.parse(source)
    except Exception:
        return None
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
        ):
            try:
                return ast.literal_eval(node.value)
            except Exception:
                return None
    return None


def _ui_source(name):
    return _read_source(REPO / "ui" / name) or ""

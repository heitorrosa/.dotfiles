"""Shared paths, constants, Report and process helpers for the Qtile checks."""
import datetime
import json
import re
import subprocess
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent.parent


REPO = SCRIPT_DIR.parent


DEPLOYED_CONFIG = Path.home() / ".config/qtile/config.py"


CONFIG_SELFTEST = REPO / "tests/config_selftest.py"


BAR_CONFIG = REPO / "ui/bar.py"


PROCESS_NAMES = ("qtile", "picom", "dunst", "xsettingsd")


WORKSPACE_BASES = tuple(str(i) for i in range(1, 10)) + ("parsec",)


EXPECTED_GROUPS = {
    name for base in WORKSPACE_BASES for name in (base, base + "b")
}


BEHAVIOR_CHECKS = (
    "behavior.alt_tab_popup",
    "behavior.win_d",
    "behavior.alt_m_minimize",
    "behavior.workspace_switch",
    "behavior.altsnap_desktop_drag",
    "behavior.altsnap_tiled_drag",
)


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def run_cmd(args, timeout=30, cwd=None, text=True):
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if text else subprocess.PIPE,
        text=text,
        timeout=timeout,
    )


class Report:
    def __init__(self, evidence_dir):
        self.evidence_dir = Path(evidence_dir)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.checks = []
        self.sequence = 0

    def evidence_path(self, name):
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
        self.sequence += 1
        path = self.evidence_dir / f"{self.sequence:02d}-{safe}"
        return path

    def write_evidence(self, name, content):
        path = self.evidence_path(name)
        if isinstance(content, (dict, list)):
            content = json.dumps(content, indent=2, sort_keys=True, default=str) + "\n"
        elif isinstance(content, bytes):
            content = content.decode("utf-8", "replace")
        path.write_text(str(content))
        return str(path)

    def add(self, name, status, detail, evidence=None, data=None):
        entry = {
            "name": name,
            "status": status,
            "detail": detail,
        }
        if evidence:
            entry["evidence"] = list(evidence)
        if data is not None:
            entry["data"] = data
        self.checks.append(entry)
        print(f"{status}: {name}: {detail}")
        return entry

    def counts(self):
        c = {"pass": 0, "fail": 0, "skip": 0}
        for item in self.checks:
            key = item["status"].lower()
            if key in c:
                c[key] += 1
        return c

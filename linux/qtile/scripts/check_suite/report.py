"""Markdown report rendering."""
from pathlib import Path


def write_markdown(path, report_doc):
    lines = [
        "# Qtile checks report",
        "",
        f"- Generated: {report_doc['generated_at']}",
        f"- Display: {report_doc['display']}",
        f"- Overall: **{report_doc['overall']}** "
        f"(pass={report_doc['counts']['pass']}, fail={report_doc['counts']['fail']}, "
        f"skip={report_doc['counts']['skip']})",
        f"- Behavior checks enabled: {report_doc['behavior_enabled']}",
        f"- Evidence dir: `{report_doc['evidence_dir']}`",
        "",
        "| Check | Status | Detail | Evidence |",
        "|---|---|---|---|",
    ]
    for item in report_doc["checks"]:
        detail = str(item.get("detail", "")).replace("|", "\\|").replace("\n", " ")
        evs = "<br>".join(str(e).replace("|", "\\|") for e in item.get("evidence", []))
        lines.append(f"| {item['name']} | {item['status']} | {detail} | {evs} |")
    lines.extend(
        [
            "",
            "Behavior checks are opt-in (`--behavior`). They simulate key/drag input and restore focus/minimized state on a best-effort basis.",
            "",
        ]
    )
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines))

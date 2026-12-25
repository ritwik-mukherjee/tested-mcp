"""Writes drift results for machines (JSON) and people (Markdown)."""
import json
from pathlib import Path

from .detector import DriftReport

_HEADINGS = {"BREAKING": "Breaking", "INCONCLUSIVE": "Could not check",
             "NON_BREAKING": "Not breaking", "INFO": "Not visited"}
_MAX_HARMLESS = 20


def to_markdown(report: DriftReport) -> str:
    verdict = {0: "No breaking drift", 1: "Breaking drift found",
               2: "Inconclusive: some checks could not run"}[report.exit_code]
    lines = [f"# {report.app} drift report", "",
             f"**{verdict}.** Checked {report.checked} endpoints by {report.source}."]
    for severity, heading in _HEADINGS.items():
        found = [f for f in report.findings if f.severity == severity]
        if found:
            lines += ["", f"## {heading} ({len(found)})", ""]
            harmless = severity in ("NON_BREAKING", "INFO")
            hidden = max(0, len(found) - _MAX_HARMLESS) if harmless else 0
            found = found[:len(found) - hidden]
            lines += [f"- `{f.endpoint}`" + (f" `{f.location}`" if f.location else "")
                      + f": {f.kind.replace('_', ' ')}, {f.detail}" for f in found]
            if hidden:
                lines.append(f"- {hidden} more in drift_report.json")
    return "\n".join(lines) + "\n"


def write_report(report: DriftReport, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    data = {"breaking": report.count("BREAKING"), "exit_code": report.exit_code,
            **report.model_dump()}
    (folder / "drift_report.json").write_text(json.dumps(data, indent=2) + "\n")
    (folder / "drift_report.md").write_text(to_markdown(report))

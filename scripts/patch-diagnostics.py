#!/usr/bin/env python3
"""Summarize quilt/GNU patch offset, fuzz and reject diagnostics without gating builds."""
import argparse
import json
import re
from collections import OrderedDict
from pathlib import Path

APPLY_RE = re.compile(r"^\s*Applying(?: patch)?\s+(.+?)\s*$", re.IGNORECASE)
OFFSET_RE = re.compile(r"offset\s+(-?\d+)\s+lines?", re.IGNORECASE)
FUZZ_RE = re.compile(r"with fuzz\s+(\d+)", re.IGNORECASE)
REJECT_RE = re.compile(
    r"(?:\bFAILED\b|rejects? in file|\.rej\b|can't find file to patch|"
    r"malformed patch|patch unexpectedly ends|Reversed \(or previously applied\) patch)",
    re.IGNORECASE,
)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=Path)
    ap.add_argument("--build-exit-file", type=Path)
    args = ap.parse_args()

    patches = OrderedDict()
    current = None
    unattributed = []
    for number, line in enumerate(args.log.read_text(errors="replace").splitlines(), 1):
        match = APPLY_RE.search(line)
        if match:
            current = match.group(1).strip().strip("'")
            patches.setdefault(current, {"files": [], "offsets": [], "fuzz": [], "rejects": []})
            continue
        if current is None:
            if REJECT_RE.search(line):
                unattributed.append({"line": number, "text": line.strip()})
            continue
        entry = patches[current]
        if "patching file " in line.lower():
            entry["files"].append(line.split("patching file ", 1)[-1].strip())
        for offset in OFFSET_RE.findall(line):
            entry["offsets"].append({"line": number, "lines": int(offset)})
        for fuzz in FUZZ_RE.findall(line):
            entry["fuzz"].append({"line": number, "level": int(fuzz)})
        if REJECT_RE.search(line):
            entry["rejects"].append({"line": number, "text": line.strip()})

    build_exit = None
    if args.build_exit_file and args.build_exit_file.exists():
        try:
            build_exit = int(args.build_exit_file.read_text().strip())
        except ValueError:
            build_exit = "unknown"

    rows = []
    for name, data in patches.items():
        status = "REJECT" if data["rejects"] else ("OFFSET/FUZZ" if data["offsets"] or data["fuzz"] else "NO OFFSET/FUZZ REPORTED")
        rows.append({"patch": name, **data, "status": status})

    result = {
        "build_exit_code": build_exit,
        "patches_detected": len(rows),
        "patches": rows,
        "unattributed_reject_lines": unattributed,
        "note": "Diagnostic only: this report never changes patch application or build exit status. Absence of a reported offset/fuzz is not an independent zero-fuzz replay proof."
    }
    Path("patch-diagnostics.json").write_text(json.dumps(result, indent=2) + "\n")

    md = [
        "# N60 Pro patch application diagnostics",
        "",
        f"- Build exit code: **{build_exit if build_exit is not None else 'not recorded'}**",
        f"- Patch application records detected: **{len(rows)}**",
        "- This report is informational only and does not gate firmware generation.",
        "- A clean build does not prove zero-offset/zero-fuzz strict replay.",
        "",
        "| Patch | Status | Offset events | Fuzz events | Reject events | Target files |",
        "|---|---|---:|---:|---:|---|",
    ]
    for row in rows:
        md.append(
            f"| {row['patch']} | {row['status']} | {len(row['offsets'])} | "
            f"{len(row['fuzz'])} | {len(row['rejects'])} | "
            f"{', '.join(row['files']) or 'not reported'} |"
        )
    if not rows:
        md += ["", "No explicit quilt 'Applying ...' records were detected in the captured build log."]
    if unattributed:
        md += ["", "## Reject/failure lines without an identifiable current patch"]
        md += [f"- Line {x['line']}: {x['text']}" for x in unattributed]
    md += ["", "## Detailed events"]
    for row in rows:
        md += ["", f"### {row['patch']}", f"- Status: {row['status']}"]
        for item in row["offsets"]:
            md.append(f"- Offset: {item['lines']} lines (build log line {item['line']})")
        for item in row["fuzz"]:
            md.append(f"- Fuzz: level {item['level']} (build log line {item['line']})")
        for item in row["rejects"]:
            md.append(f"- Reject: build log line {item['line']}: {item['text']}")
    Path("patch-diagnostics.md").write_text("\n".join(md) + "\n")

if __name__ == "__main__":
    main()

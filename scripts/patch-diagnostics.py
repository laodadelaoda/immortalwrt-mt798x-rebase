#!/usr/bin/env python3
"""Report GNU patch/quilt and N60 Vendor Lock diagnostics from a verbose build log.

This report is informational only. It never changes patch application or the
build exit status. Only patch-tool failure signatures are classified as
rejects; compiler/test output containing words such as 'FAILED' is not.
"""
import argparse
import json
import re
from pathlib import Path

APPLY_RE = re.compile(
    r"^\s*Applying(?: patch)?\s+(?P<patch>.+?)"
    r"(?:\s+using\s+[^:]+:)?\s*$",
    re.IGNORECASE,
)
FILE_RE = re.compile(r"^\s*(?:patching|checking) file (.+?)\s*$", re.IGNORECASE)
HUNK_OK_RE = re.compile(
    r"^\s*Hunk #(?P<hunk>\d+) succeeded at (?P<at>\d+)"
    r"(?: with fuzz (?P<fuzz>\d+))?"
    r"(?: \(offset (?P<offset>-?\d+) lines?\))?\.\s*$",
    re.IGNORECASE,
)
LOCK_APPLICATION_RE = re.compile(r"^\s*LOCK APPLICATION PATCH:\s*(.*?)\s*$")
LOCK_APPLY_RE = re.compile(
    r"^\s*LOCK APPLY PATCH:\s*(?P<patch>\S+)(?:\s+ROOT:\s*(?P<root>.*))?\s*$"
)
LOCK_PATCH_NAME_RE = re.compile(r"^\s*([A-Za-z0-9._+-]+\.patch)\s*$")
LOCK_POST_ROOT_RE = re.compile(r"^\s*LOCK POST-NORMALIZE ROOT:\s*(\S+)\s*->\s*(.*?)\s*$")
LOCK_POST_LIST_RE = re.compile(r"^\s*LOCK POST-NORMALIZE PATCH:\s*(.*?)\s*$")
REJECT_PATTERNS = [
    re.compile(r"^\s*Hunk #\d+ FAILED at \d+\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*\d+ out of \d+ hunks? FAILED(?:\s+--\s+saving rejects to file .+)?\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*No file to patch\. Skipping patch\.\s*$", re.IGNORECASE),
    re.compile(r"^\s*can't find file to patch at input line \d+\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*malformed patch at line \d+\.?\s*$", re.IGNORECASE),
    re.compile(r"^\s*Reversed \(or previously applied\) patch detected!.*$", re.IGNORECASE),
    re.compile(r"^\s*saving rejects to file .+\s*$", re.IGNORECASE),
    re.compile(r"^\s*patch: \*\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*Patch failed!?\s*$", re.IGNORECASE),
]
WARNING_PATTERNS = [
    re.compile(r"^\s*patch unexpectedly ends in middle of line\s*$", re.IGNORECASE),
]


def matched(patterns, line):
    return next((p for p in patterns if p.search(line)), None)


def new_record(patch, source, line, patch_names=None, root=None):
    return {
        "patch": patch,
        "source": source,
        "start_line": line,
        "end_line": line,
        "root": root,
        "patch_names": patch_names or [],
        "files": [],
        "offsets": [],
        "fuzz": [],
        "rejects": [],
        "warnings": [],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=Path)
    ap.add_argument("--build-exit-file", type=Path)
    args = ap.parse_args()

    applications = []
    current = None
    pending_vendor_root = None
    unattributed_rejects = []
    unattributed_warnings = []

    for number, line in enumerate(args.log.read_text(errors="replace").splitlines(), 1):
        match = APPLY_RE.match(line)
        if match:
            patch_name = match.group("patch").strip().strip("'\"")
            current = new_record(patch_name, "openwrt-quilt", number)
            applications.append(current)
            pending_vendor_root = None
            continue

        match = LOCK_APPLICATION_RE.match(line)
        if match:
            names = match.group(1).split()
            current = new_record(
                "Vendor Lock application batch",
                "vendor-lock-batch",
                number,
                patch_names=names,
            )
            applications.append(current)
            pending_vendor_root = None
            continue

        match = LOCK_APPLY_RE.match(line)
        if match:
            patch_name = match.group("patch").rsplit("/", 1)[-1]
            root = match.group("root") or pending_vendor_root
            if current is not None and current["source"] == "vendor-lock-post-normalize" and current["patch"] == patch_name:
                current["root"] = root or current["root"]
                current["end_line"] = number
            else:
                current = new_record(patch_name, "vendor-lock", number, root=root)
                applications.append(current)
            pending_vendor_root = None
            continue

        if LOCK_POST_LIST_RE.match(line):
            current = None
            pending_vendor_root = None
            continue

        match = LOCK_POST_ROOT_RE.match(line)
        if match:
            patch_name, root = match.groups()
            pending_vendor_root = root
            current = new_record(patch_name, "vendor-lock-post-normalize", number, root=root)
            applications.append(current)
            continue

        if current is not None:
            current["end_line"] = number

        if current is not None and current["source"] == "vendor-lock-batch" and not current["files"]:
            patch_name_match = LOCK_PATCH_NAME_RE.match(line)
            if patch_name_match:
                current["patch_names"].append(patch_name_match.group(1))
                continue

        file_match = FILE_RE.match(line)
        if file_match and current is not None:
            current["files"].append(file_match.group(1))

        hunk_match = HUNK_OK_RE.match(line)
        if hunk_match and current is not None:
            if hunk_match.group("offset") is not None:
                current["offsets"].append({
                    "line": number,
                    "hunk": int(hunk_match.group("hunk")),
                    "at": int(hunk_match.group("at")),
                    "lines": int(hunk_match.group("offset")),
                })
            if hunk_match.group("fuzz") is not None:
                current["fuzz"].append({
                    "line": number,
                    "hunk": int(hunk_match.group("hunk")),
                    "level": int(hunk_match.group("fuzz")),
                })

        if matched(REJECT_PATTERNS, line):
            event = {"line": number, "text": line.strip()}
            if current is None:
                unattributed_rejects.append(event)
            else:
                current["rejects"].append(event)

        if matched(WARNING_PATTERNS, line):
            event = {"line": number, "text": line.strip()}
            if current is None:
                unattributed_warnings.append(event)
            else:
                current["warnings"].append(event)

    build_exit = None
    if args.build_exit_file and args.build_exit_file.exists():
        try:
            build_exit = int(args.build_exit_file.read_text().strip())
        except ValueError:
            build_exit = "unknown"

    for item in applications:
        item["status"] = (
            "REJECT" if item["rejects"] else
            "OFFSET/FUZZ" if item["offsets"] or item["fuzz"] else
            "WARNING" if item["warnings"] else
            "NO OFFSET/FUZZ REPORTED"
        )

    summary = {
        "offset_events": sum(len(x["offsets"]) for x in applications),
        "fuzz_events": sum(len(x["fuzz"]) for x in applications),
        "reject_events": sum(len(x["rejects"]) for x in applications) + len(unattributed_rejects),
        "patch_warnings": sum(len(x["warnings"]) for x in applications) + len(unattributed_warnings),
        "applications_with_offset_or_fuzz": sum(bool(x["offsets"] or x["fuzz"]) for x in applications),
        "applications_with_reject": sum(bool(x["rejects"]) for x in applications),
    }
    result = {
        "parser_version": 5,
        "build_exit_code": build_exit,
        "patch_applications_detected": len(applications),
        "patch_applications": applications,
        "unattributed_reject_lines": unattributed_rejects,
        "unattributed_patch_warnings": unattributed_warnings,
        "summary": summary,
        "note": (
            "Informational diagnostics from GNU patch/quilt and N60 Vendor Lock patch output. "
            "Compiler/test failures and download messages are not patch rejects. "
            "A clean report is not a substitute for an independent strict replay "
            "of the exact OpenWrt patch sequence."
        ),
    }
    Path("patch-diagnostics.json").write_text(json.dumps(result, indent=2) + "\n")

    md = [
        "# N60 Pro patch application diagnostics",
        "",
        f"- Build exit code: **{build_exit if build_exit is not None else 'not recorded'}**",
        f"- Patch applications detected: **{len(applications)}**",
        f"- Offset events: **{summary['offset_events']}**",
        f"- Fuzz events: **{summary['fuzz_events']}**",
        f"- Patch reject events: **{summary['reject_events']}**",
        f"- Patch-format warnings: **{summary['patch_warnings']}**",
        "- Informational only; this report does not alter patch application or the build exit status.",
        "- A clean report is not independent proof of a zero-fuzz strict replay.",
        "",
        "| Patch application | Source | Status | Offset | Fuzz | Reject | Warning | Target files |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in applications:
        label = row["patch"]
        if row["patch_names"]:
            label += ": " + ", ".join(row["patch_names"])
        md.append(
            f"| {label} (log {row['start_line']}-{row['end_line']}) | {row['source']} | {row['status']} | "
            f"{len(row['offsets'])} | {len(row['fuzz'])} | {len(row['rejects'])} | "
            f"{len(row['warnings'])} | {', '.join(row['files']) or 'not reported'} |"
        )
    if unattributed_rejects:
        md += ["", "## Unattributed patch rejects"]
        md += [f"- Line {x['line']}: {x['text']}" for x in unattributed_rejects]
    if unattributed_warnings:
        md += ["", "## Unattributed patch-format warnings"]
        md += [f"- Line {x['line']}: {x['text']}" for x in unattributed_warnings]
    md += ["", "## Detailed patch events"]
    for row in applications:
        if not (row["offsets"] or row["fuzz"] or row["rejects"] or row["warnings"]):
            continue
        md += ["", f"### {row['patch']}", f"- Source: {row['source']}", f"- Status: **{row['status']}**"]
        for item in row["offsets"]:
            md.append(f"- Hunk #{item['hunk']}: offset {item['lines']} lines at line {item['line']}")
        for item in row["fuzz"]:
            md.append(f"- Hunk #{item['hunk']}: fuzz level {item['level']} at line {item['line']}")
        for item in row["rejects"]:
            md.append(f"- Reject at line {item['line']}: {item['text']}")
        for item in row["warnings"]:
            md.append(f"- Warning at line {item['line']}: {item['text']}")
    Path("patch-diagnostics.md").write_text("\n".join(md) + "\n")


if __name__ == "__main__":
    main()

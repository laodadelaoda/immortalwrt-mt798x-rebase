#!/usr/bin/env python3
"""Rebase GNU patch hunk line numbers using an exact successful build log.

Only non-zero GNU patch hunk offsets are normalized. Fuzz events are reported
but deliberately not rewritten: their context must be repaired separately.
"""
import argparse
import json
import os
import re
from collections import OrderedDict
from pathlib import Path, PurePosixPath

APPLY_RE = re.compile(r"^\s*Applying(?: patch)?\s+(.+?)\s*$", re.IGNORECASE)
PATCHING_RE = re.compile(r"^\s*patching file\s+(.+?)\s*$", re.IGNORECASE)
HUNK_RE = re.compile(
    r"^\s*Hunk #(?P<hunk>\d+) succeeded at \d+"
    r"(?: with fuzz (?P<fuzz>\d+))?"
    r"(?: \(offset (?P<offset>-?\d+) lines?\))?\.\s*$",
    re.IGNORECASE,
)
FILE_HEADER_RE = re.compile(r"^(---|\+\+\+)\s+(.+?)\s*$")
DIFF_HUNK_RE = re.compile(
    r"^@@ -(?P<old>\d+)(?P<old_count>,\d+)? "
    r"\+(?P<new>\d+)(?P<new_count>,\d+)? @@(?P<tail>.*)$"
)


def clean_patch_name(value):
    value = value.strip().strip("'\"")
    return re.sub(r"\s+using\s+[^:]+:\s*$", "", value).strip()


def normalize_target(value):
    value = value.split("\t", 1)[0].strip()
    if value.startswith(("a/", "b/")):
        value = value[2:]
    value = re.sub(r"^linux-[^/]+(?:\\.orig)?/", "", value)
    return str(PurePosixPath(value))


def parse_first_application_events(log_path):
    applications = OrderedDict()
    current = None
    target_file = None
    vendor_lock_active = False
    for number, line in enumerate(log_path.read_text(errors="replace").splitlines(), 1):
        if line.lstrip().startswith("LOCK APPLICATION PATCH:"):
            current = None
            target_file = None
            vendor_lock_active = True
            continue
        match = APPLY_RE.match(line)
        if match:
            vendor_lock_active = False
            name = clean_patch_name(match.group(1))
            if name not in applications:
                current = {"patch": name, "events": [], "fuzz": []}
                applications[name] = current
            else:
                current = None
            target_file = None
            continue
        if current is None:
            continue
        match = PATCHING_RE.match(line)
        if match:
            target_file = normalize_target(match.group(1))
            continue
        match = HUNK_RE.match(line)
        if not match:
            continue
        fuzz = int(match.group("fuzz") or 0)
        offset = int(match.group("offset") or 0)
        if fuzz:
            current["fuzz"].append({
                "file": target_file,
                "hunk": int(match.group("hunk")),
                "level": fuzz,
                "line": number,
            })
        if offset:
            if not target_file:
                raise RuntimeError(f"Offset without a preceding 'patching file' at build log line {number}")
            current["events"].append({
                "file": target_file,
                "hunk": int(match.group("hunk")),
                "offset": offset,
                "line": number,
            })
    return applications


def validate_vendor_lock_offsets(log_path, repo_root):
    active = False
    target_file = None
    events = []
    for number, line in enumerate(log_path.read_text(errors="replace").splitlines(), 1):
        if line.lstrip().startswith("LOCK APPLICATION PATCH:"):
            active = True
            target_file = None
            continue
        if APPLY_RE.match(line):
            active = False
            target_file = None
            continue
        if not active:
            continue
        match = PATCHING_RE.match(line)
        if match:
            target_file = normalize_target(match.group(1))
            continue
        match = HUNK_RE.match(line)
        if match and match.group("offset") is not None:
            events.append({
                "file": target_file,
                "hunk": int(match.group("hunk")),
                "offset": int(match.group("offset")),
                "line": number,
            })

    if events:
        expected = [{"file": "wappd/map/map_1905.c", "hunk": 1, "offset": -3}]
        actual = [{k: e[k] for k in ("file", "hunk", "offset")} for e in events]
        patch = repo_root / "package/mtk/applications/easymesh-n60/patches/054-wapp-dpp-publish-enrollee-chirp.patch"
        patch_text = patch.read_text(errors="strict")
        if actual != expected or "@@ -6134,6 +6134,25 @@" not in patch_text:
            raise RuntimeError(
                f"Unexpected Vendor Lock offset event(s): {actual}; "
                "the known -3 line adjustment must already be present in patch 054."
            )
    return events


def patch_relative_path(name, repo_root):
    prefix = "/home/runner/work/immortalwrt-mt798x-rebase/immortalwrt-mt798x-rebase/"
    if name.startswith(prefix):
        relative = name[len(prefix):]
    elif os.path.isabs(name):
        raise RuntimeError(f"Offset patch is outside the checked-out repository: {name}")
    else:
        relative = name
    path = (repo_root / relative).resolve()
    if not path.is_relative_to(repo_root.resolve()):
        raise RuntimeError(f"Unsafe patch path: {name}")
    if not path.is_file():
        raise RuntimeError(f"Patch file from report is missing in current checkout: {relative}")
    return path, relative


def parse_patch_hunks(path):
    lines = path.read_text(errors="strict").splitlines(keepends=True)
    locations = {}
    current_file = None
    hunk_number = 0
    i = 0
    while i < len(lines):
        if lines[i].startswith("diff --git "):
            current_file = None
        header = FILE_HEADER_RE.match(lines[i].rstrip("\r\n"))
        if header and header.group(1) == "---" and i + 1 < len(lines):
            next_header = FILE_HEADER_RE.match(lines[i + 1].rstrip("\r\n"))
            if next_header and next_header.group(1) == "+++":
                old_path = normalize_target(header.group(2))
                new_path = normalize_target(next_header.group(2))
                current_file = new_path if new_path != "/dev/null" else old_path
                hunk_number = 0
                i += 2
                continue
        hunk = DIFF_HUNK_RE.match(lines[i].rstrip("\r\n"))
        if hunk and current_file:
            hunk_number += 1
            key = (current_file, hunk_number)
            if key in locations:
                raise RuntimeError(f"Ambiguous duplicate hunk key {key} in {path}")
            locations[key] = (i, hunk)
        i += 1
    return lines, locations


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("build_log", type=Path)
    parser.add_argument("--source-run-id", required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--marker", type=Path, required=True)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    marker = (repo_root / args.marker).resolve()
    if marker.exists():
        print(f"Already applied: {marker}")
        return

    vendor_lock_events = validate_vendor_lock_offsets(args.build_log, repo_root)
    applications = parse_first_application_events(args.build_log)
    offset_patches = [(name, item) for name, item in applications.items() if item["events"]]
    expected_events = sum(len(item["events"]) for _, item in offset_patches)
    expected_fuzz = sum(len(item["fuzz"]) for item in applications.values())
    if not expected_events:
        raise RuntimeError("The source build log contains no non-zero patch hunk offsets.")

    changed_files = []
    changes = []
    for patch_name, application in offset_patches:
        patch_path, relative = patch_relative_path(patch_name, repo_root)
        lines, locations = parse_patch_hunks(patch_path)
        grouped = {}
        for event in application["events"]:
            key = (event["file"], event["hunk"])
            if key in grouped and grouped[key] != event["offset"]:
                raise RuntimeError(f"Conflicting offsets for {relative}: {key}")
            grouped[key] = event["offset"]

        for (target_file, hunk_number), offset in grouped.items():
            key = (target_file, hunk_number)
            if key not in locations:
                suffix_matches = [
                    candidate for candidate in locations
                    if candidate[1] == hunk_number
                    and (
                        candidate[0].endswith("/" + target_file)
                        or target_file.endswith("/" + candidate[0])
                    )
                ]
                if len(suffix_matches) != 1:
                    raise RuntimeError(
                        f"Cannot uniquely map build-log hunk to patch: {relative}: "
                        f"{target_file} hunk #{hunk_number}; candidates={suffix_matches}"
                    )
                key = suffix_matches[0]
            line_index, match = locations[key]
            old_start = int(match.group("old"))
            new_start = int(match.group("new"))
            if old_start + offset < 0 or new_start + offset < 0:
                raise RuntimeError(f"Offset would create a negative hunk line: {relative}: {key}")
            replacement = (
                f"@@ -{old_start + offset}{match.group('old_count') or ''} "
                f"+{new_start + offset}{match.group('new_count') or ''} @@"
                f"{match.group('tail')}"
            )
            old_header = lines[line_index].rstrip("\r\n")
            ending = "\r\n" if lines[line_index].endswith("\r\n") else "\n"
            lines[line_index] = replacement + ending
            changes.append({
                "patch": relative,
                "file": target_file,
                "hunk": hunk_number,
                "offset_lines": offset,
                "before": old_header,
                "after": replacement,
            })

        patch_path.write_text("".join(lines))
        changed_files.append(relative)

    summary = {
        "source_run_id": int(args.source_run_id),
        "source_sha": args.source_sha,
        "unique_patch_files_changed": len(changed_files),
        "hunk_headers_rebased": len(changes),
        "nonzero_offset_events_from_first_application": expected_events,
        "fuzz_events_left_for_context_repair": expected_fuzz,
        "vendor_lock_offset_events_already_corrected_in_current_branch": len(vendor_lock_events),
        "patch_files": sorted(changed_files),
        "changes": changes,
    }
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(summary, indent=2) + "\n")

    report = [
        "# Patch hunk offset normalization",
        "",
        f"- Source Full Build: {args.source_run_id}",
        f"- Source commit: {args.source_sha}",
        f"- Patch files changed: **{len(changed_files)}**",
        f"- Hunk headers rebased: **{len(changes)}**",
        f"- Non-zero offset events normalized (first application per patch): **{expected_events}**",
        f"- Fuzz events intentionally left for separate context repair: **{expected_fuzz}**",
        "",
        "Only unified-diff hunk line numbers were shifted by the exact GNU patch-reported offset. "
        "Patch payload/context lines and source versions were not changed.",
        "",
        "| Patch | Target file | Hunk | Offset |",
        "|---|---|---:|---:|",
    ]
    for item in changes:
        report.append(
            f"| {item['patch']} | {item['file']} | {item['hunk']} | {item['offset_lines']:+d} |"
        )
    (repo_root / "scripts/patch-offset-adjustments.md").write_text("\n".join(report) + "\n")
    print(
        f"Rebased {len(changes)} hunk headers across {len(changed_files)} patch files; "
        f"{expected_fuzz} fuzz events remain for context repair."
    )


if __name__ == "__main__":
    main()

# Trigger the first offset-normalization run from the committed workflow.

# Strip OpenWrt kernel source-directory prefixes before matching GNU patch output.

# Match patch -p stripping by unique target-path suffix when needed.

# Vendor Lock patch events are separated from the hostapd OpenWrt patch context.

# Follow-up Full Build must run on the committed normalized patch tree.

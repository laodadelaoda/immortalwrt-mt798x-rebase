#!/usr/bin/env python3
"""Extract the first actionable failure from an OpenWrt Full Build log."""
import argparse
import json
import re
from pathlib import Path

ANSI = re.compile(r"\\x1b\\[[0-9;]*m")
PATTERNS = [
    re.compile(r"\\b(?:fatal error|error):", re.I),
    re.compile(r"undefined reference to|multiple definition of", re.I),
    re.compile(r"Hunk #\\d+ FAILED|\\d+ out of \\d+ hunks FAILED|Patch failed!", re.I),
    re.compile(r"ERROR: package .+ failed to build\\.", re.I),
    re.compile(r"No rule to make target", re.I),
    re.compile(r"make\\[\\d+\\]: \\*\\*\\*"),
]
IGNORE = (
    "recursive dependency detected",
    "For a resolution refer to Documentation/kbuild/kconfig-language.rst",
    "write error: Broken pipe",
)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    parser.add_argument("--build-exit-file", type=Path)
    parser.add_argument("--context", type=int, default=5)
    args = parser.parse_args()
    lines = ANSI.sub("", args.log.read_text(errors="replace")).splitlines() if args.log.exists() else []
    matches = []
    for index, line in enumerate(lines):
        if any(token in line for token in IGNORE):
            continue
        if any(pattern.search(line) for pattern in PATTERNS):
            matches.append(index)
    exit_status = None
    if args.build_exit_file and args.build_exit_file.exists():
        exit_status = args.build_exit_file.read_text(errors="replace").strip()
    if matches:
        first = matches[0]
        start, end = max(0, first - args.context), min(len(lines), first + args.context + 1)
        evidence = [{"line": n + 1, "text": lines[n]} for n in range(start, end)]
        headline, result = lines[first], "failure-found"
    else:
        first = None
        evidence = [{"line": n + 1, "text": lines[n]} for n in range(max(0, len(lines) - 30), len(lines))]
        headline, result = "No compiler/patch diagnostic matched; inspect the final build output.", "no-actionable-diagnostic"
    report = {
        "result": result,
        "build_exit_status": exit_status,
        "first_failure_line": first + 1 if first is not None else None,
        "first_failure": headline,
        "evidence": evidence,
        "log": str(args.log),
    }
    Path("patch-diagnostics.json").write_text(json.dumps(report, indent=2) + "\\n")
    md = [
        "# Full Build diagnostics", "",
        f"- Result: {result}",
        f"- Build exit status: {exit_status if exit_status is not None else 'unknown'}",
        f"- First failure line: {first + 1 if first is not None else 'not identified'}", "",
        "## First actionable failure", "", "    " + headline, "",
        "## Context", "",
    ]
    md.extend(f"- Line {item['line']}: {item['text']}" for item in evidence)
    Path("patch-diagnostics.md").write_text("\\n".join(md) + "\\n")
    print(f"{result}: {headline}")

if __name__ == "__main__":
    main()

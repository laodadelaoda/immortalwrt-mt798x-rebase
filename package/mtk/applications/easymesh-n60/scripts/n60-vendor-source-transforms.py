#!/usr/bin/env python3
"""Single source of truth for non-patch EasyMesh vendor source transformations.

The normalize phase is intentionally split out because two CRLF-normalized
files are patch preconditions for patches 006 and 001. The finalize phase runs
after the complete ordered patch series and mirrors the remaining Build/Prepare
mutations. This script is used directly by the production package Makefile.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit("FAIL: " + message)


def normalize(root: Path) -> None:
    files = (
        "1905daemon/ethernet/Makefile",
        "1905daemon/ethernet/mediatek_DSA/eth_ops_dsa.c",
    )
    for rel in files:
        path = root / rel
        require(path.is_file(), f"CRLF normalization input missing: {path}")
        data = path.read_bytes().replace(b"\r", b"")
        path.write_bytes(data)
        require(b"\r" not in data, f"CRLF normalization incomplete: {path}")
        print(f"TRANSFORM PASS: CRLF normalized: {rel}")


def enforce_map_dpp_error_propagation(wapp: Path) -> None:
    """Keep DPP config parse failures visible to the MAP event caller."""
    path = wapp / "map/map_1905.c"
    source = path.read_text(encoding="utf-8")
    case_start = source.rfind("case WAPP_USER_GET_BH_WIRELESS_SETTING:")
    require(case_start >= 0, "MAP backhaul wireless-setting event is missing")
    case_end = source.find("\n\t\tcase ", case_start)
    require(case_end > case_start, "MAP backhaul wireless-setting event boundary is missing")
    event = source[case_start:case_end]

    guarded = re.compile(
        r"if\s*\(\s*wapp->map\s*&&\s*"
        r"\(wapp->map->map_version\s*==\s*DEV_TYPE_R3\)\s*&&\s*"
        r"\(wapp->map->TurnKeyEnable\s*==\s*1\)\s*\)\s*\{\s*"
        r"if\s*\(dpp_read_config_file_for_connection\(wapp\)\s*<\s*0\)\s*\{"
        r"[\s\S]*?ret\s*=\s*MAP_ERROR\s*;\s*break\s*;\s*\}\s*\}",
    )
    legacy = re.compile(
        r"if\s*\(\s*wapp->map\s*&&\s*"
        r"\(wapp->map->map_version\s*==\s*DEV_TYPE_R3\)\s*&&\s*"
        r"\(wapp->map->TurnKeyEnable\s*==\s*1\)\s*\)\s*"
        r"dpp_read_config_file_for_connection\(wapp\)\s*;",
    )
    if len(guarded.findall(event)) == 1:
        print("TRANSFORM PASS: MAP DPP parser failure propagation already guarded")
        return
    require(len(guarded.findall(event)) == 0,
            "MAP DPP parser failure guard is duplicated or malformed")
    require(len(legacy.findall(event)) == 1,
            "MAP DPP config call is neither the expected legacy form nor one guarded error-propagation block")
    replacement = (
        "if (wapp->map && (wapp->map->map_version == DEV_TYPE_R3)\n"
        "\t\t\t\t&& (wapp->map->TurnKeyEnable == 1)) {\n"
        "\t\t\t\tif (dpp_read_config_file_for_connection(wapp) < 0) {\n"
        "\t\t\t\t\tDBGPRINT(RT_DEBUG_ERROR, \"[%s] DPP configuration parsing failed\\n\", __func__);\n"
        "\t\t\t\t\tret = MAP_ERROR;\n"
        "\t\t\t\t\tbreak;\n"
        "\t\t\t\t}\n"
        "\t\t\t}"
    )
    event = legacy.sub(lambda _: replacement, event, count=1)
    source = source[:case_start] + event + source[case_end:]
    path.write_text(source, encoding="utf-8")
    verified = source[case_start:case_start + len(event)]
    require(len(guarded.findall(verified)) == 1 and
            "ret = MAP_ERROR;" in verified and "break;" in verified,
            "MAP DPP parser failure propagation transformation did not verify")
    print("TRANSFORM PASS: MAP DPP parser failures propagate as MAP_ERROR")


def enforce_map_controller_role_reset(wapp: Path) -> None:
    """Reset the DPP role on every Enrollee-to-Controller transition."""
    path = wapp / "map/map_1905.c"
    source = path.read_text(encoding="utf-8")
    case_start = source.find("case WAPP_UPDATE_MAP_DEVICE_ROLE:")
    case_end = source.find("case WAPP_USER_SET_AVOID_SCAN_CAC:", case_start)
    require(case_start >= 0 and case_end > case_start,
            "MAP device-role transition case is missing")
    event = source[case_start:case_end]
    guard = re.search(
        r"if\s*\(\s*wapp->dpp\s*&&\s*\(\s*"
        r"wapp->map->my_map_dev_role\s*==\s*DEVICE_ROLE_CONTROLLER\s*&&\s*"
        r"wapp->dpp->dpp_allowed_roles\s*==\s*DPP_CAPAB_ENROLLEE\s*\)\s*\)\s*\{",
        event,
    )
    require(guard is not None, "Enrollee-to-Controller transition guard is missing")
    next_role_init = re.search(
        r"(?m)^[ \t]*if\s*\(\s*wapp->dpp\s*&&\s*"
        r"\(\s*wapp->dpp->dpp_allowed_roles\s*==\s*0\s*\)\s*\)\s*\{",
        event,
    )
    require(next_role_init is not None and next_role_init.start() > guard.end(),
            "DPP role reinitialization boundary is missing")
    transition = event[guard.start():next_role_init.start()]
    require("if(wapp->dpp->chirp_ongoing)" in transition and
            "if(wapp->dpp->dpp_onboard_ongoing)" in transition,
            "optional Chirp/Onboarding cleanup blocks changed unexpectedly")
    marker = re.compile(r"(?m)^([ \t]*)\}[ \t]*\n$")
    closes = list(marker.finditer(transition))
    require(bool(closes), "Controller transition closing scope is missing")
    close = closes[-1]
    indent = close.group(1) + "\t"
    # Build/Prepare may invoke finalize more than once on the same extracted
    # tree. Treat this as an idempotent transformation: detect the one reset
    # at Controller-guard scope instead of appending another copy each time.
    reset_stmt = indent + "wapp->dpp->dpp_allowed_roles = 0;"
    reset_re = re.compile(r"(?m)^" + re.escape(reset_stmt) + r"[ \t]*$")
    existing = list(reset_re.finditer(transition))
    require(len(existing) <= 1,
            "duplicate unconditional Controller role resets already exist")

    reset_comment = (
        indent + "/* A Controller role change must not depend on an active\n" +
        indent + " * Enrollee chirp or onboarding session. */\n"
    )
    if (existing and transition[:existing[0].start()].endswith(reset_comment) and
            transition.count(reset_comment) == 1 and
            transition.count(reset_stmt) == 1):
        print("TRANSFORM PASS: Controller role reset already canonical; source unchanged")
        return
    if existing:
        # Canonicalize the explanatory comment in-place. Earlier versions could
        # leave an extra identical comment behind; the second finalize pass then
        # rejected the tree instead of repairing it. Preserve the reset statement
        # and both optional cleanup blocks, but retain exactly one adjacent comment.
        transition = transition.replace(reset_comment, "")
        statement = reset_re.search(transition)
        require(statement is not None and len(reset_re.findall(transition)) == 1,
                "Controller role reset statement is ambiguous during canonicalization")
        transition = (transition[:statement.start()] + reset_comment +
                      transition[statement.start():])
        require(transition.count(reset_comment) == 1 and
                len(reset_re.findall(transition)) == 1,
                "Controller role reset comment/statement canonicalization failed")
    else:
        reset = reset_comment + indent + "wapp->dpp->dpp_allowed_roles = 0;\n"
        transition = transition[:close.start()] + reset + transition[close.start():]
    event = event[:guard.start()] + transition + event[next_role_init.start():]
    source = source[:case_start] + event + source[case_end:]
    path.write_text(source, encoding="utf-8")
    verify_start = source.find("case WAPP_UPDATE_MAP_DEVICE_ROLE:")
    verify_end = source.find("case WAPP_USER_SET_AVOID_SCAN_CAC:", verify_start)
    verified = source[verify_start:verify_end]
    require(verified.count("wapp->dpp->dpp_allowed_roles = 0;") == 3,
            "Controller role transition must retain both conditional resets and add one unconditional reset")
    print("TRANSFORM PASS: unconditional MAP Enrollee-to-Controller DPP role reset")


def finalize(root: Path) -> None:
    wapp = root / "wappd"
    enforce_map_dpp_error_propagation(wapp)
    enforce_map_controller_role_reset(wapp)

    # Exercise the R3 role conversion twice on the same extracted source tree.
    # The second pass must recognize the canonical reset and perform no write.
    role_path = wapp / "map/map_1905.c"
    role_after_first_pass = role_path.read_bytes()
    enforce_map_controller_role_reset(wapp)
    require(role_path.read_bytes() == role_after_first_pass,
            "R3 Controller role transform is not idempotent on a repeated run")
    print("TRANSFORM PASS: R3 Controller role conversion is idempotent (second pass unchanged)")

    # Packed attributes are removed only from these two in-memory list nodes.
    path = wapp / "include/map_1905.h"
    data = path.read_bytes()
    old1 = b"struct GNU_PACKED air_monitor_query_rsp{"
    old2 = b"struct GNU_PACKED bh_assoc_ctrl {"
    require(data.count(old1) == 1 and data.count(old2) == 1,
            "packed-list source precondition mismatch")
    data = data.replace(old1, b"struct air_monitor_query_rsp{", 1)
    data = data.replace(old2, b"struct bh_assoc_ctrl {", 1)
    path.write_bytes(data)
    require(b"GNU_PACKED air_monitor_query_rsp" not in data and
            b"GNU_PACKED bh_assoc_ctrl" not in data,
            "packed-list transformation verification failed")
    print("TRANSFORM PASS: two in-memory list structs no longer packed")

    # Six exact-length path-prefix copies; the vendor's explicit NUL writes remain.
    path = wapp / "common/ctrl_iface_unix.c"
    source = path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"os_strncpy\(tmp_confname,\s*confname,\s*strlen\(confname\)"
        r"\s*-\s*strlen\(tmp_ptr\)\s*\)"
    )
    source, count = pattern.subn(
        "os_memcpy(tmp_confname, confname, strlen(confname) - strlen(tmp_ptr))",
        source,
    )
    require(count == 6, f"expected six path-prefix copies, found {count}")
    path.write_text(source, encoding="utf-8")
    require(not pattern.search(path.read_text(encoding="utf-8")),
            "path-prefix copy transformation left an old call")
    print("TRANSFORM PASS: six exact-length path-prefix copies")

    # Pass package EXTRA_CFLAGS into WAPP's actual compiler CFLAGS.
    path = wapp / "Makefile"
    source = path.read_text(encoding="utf-8")
    rules = [line.strip() for line in source.splitlines()
             if "$(CC)" in line and "$(CFLAGS)" in line]
    marker = "# N60 Pro: force package EXTRA_CFLAGS into WAPP compiler CFLAGS"
    require(bool(rules) and marker not in source,
            "WAPP CFLAGS bridge precondition mismatch")
    path.write_text(source.rstrip() + "\n\n" + marker +
                    "\noverride CFLAGS += $(EXTRA_CFLAGS) "
                    "-Wno-error=address-of-packed-member "
                    "-Wno-error=array-bounds "
                    "-Wno-error=zero-length-bounds\n",
                    encoding="utf-8")
    verified_makefile = path.read_text(encoding="utf-8")
    require(marker in verified_makefile and
            all(flag in verified_makefile for flag in (
                "-Wno-error=address-of-packed-member",
                "-Wno-error=array-bounds",
                "-Wno-error=zero-length-bounds",
            )), "WAPP CFLAGS bridge verification failed")
    print("TRANSFORM PASS: WAPP EXTRA_CFLAGS propagation")

    # musl-compatible inet_make_mask declaration.
    path = wapp / "include/rtmpiapp.h"
    source = path.read_text(encoding="utf-8")
    old = "__uint32_t inet_make_mask"
    require(source.count(old) == 1, "inet_make_mask declaration count mismatch")
    source = source.replace(old, "uint32_t inet_make_mask", 1)
    if "#include <stdint.h>" not in source:
        source = "#include <stdint.h>\n" + source
    path.write_text(source, encoding="utf-8")
    require("uint32_t inet_make_mask" in source and "#include <stdint.h>" in source,
            "inet_make_mask portability verification failed")
    print("TRANSFORM PASS: musl-portable inet_make_mask declaration")

    # libc string API portability in libmapd.
    path = root / "libmapd/include/os.h"
    source = path.read_text(encoding="utf-8")
    old = "os_memset(&now, 0, sizeof(now))"
    require(source.count(old) == 1, "libmapd os_memset call count mismatch")
    source = source.replace(old, "memset(&now, 0, sizeof(now))", 1)
    if "#include <string.h>" not in source:
        source = "#include <string.h>\n" + source
    path.write_text(source, encoding="utf-8")
    require("memset(&now, 0, sizeof(now))" in source and
            "#include <string.h>" in source,
            "libmapd memset portability verification failed")
    print("TRANSFORM PASS: libmapd libc memset portability")

    # Ensure P1905 ethernet compiler recipes propagate package EXTRA_CFLAGS.
    pattern = re.compile(
        re.escape("$(CC)") + r"\s+" + re.escape("$(CFLAGS)") +
        r"(?!\s+" + re.escape("$(EXTRA_CFLAGS)") + r")"
    )
    recipe = re.compile(re.escape("$(CC)") + r"\s+" + re.escape("$(CFLAGS)"))
    for rel in (
        "1905daemon/ethernet/Makefile",
        "1905daemon/ethernet/mediatek_DSA/libbridge/Makefile",
    ):
        path = root / rel
        source = path.read_text(encoding="utf-8")
        require("$(CC)" in source and "$(CFLAGS)" in source,
                f"P1905 compiler recipe missing: {rel}")
        source, count = pattern.subn(
            lambda match: match.group(0) + " $(EXTRA_CFLAGS)", source
        )
        path.write_text(source, encoding="utf-8")
        verified = path.read_text(encoding="utf-8")
        compiler_lines = [line for line in verified.splitlines() if recipe.search(line)]
        require(bool(compiler_lines) and
                all("$(EXTRA_CFLAGS)" in line for line in compiler_lines),
                f"P1905 EXTRA_CFLAGS propagation missing from one or more compiler recipes: {rel}")
        print(f"TRANSFORM PASS: P1905 compiler flags {rel} (updated={count}, recipes={len(compiler_lines)})")

    # Keep the fixed two-radio MBO profile; do not add 6 GHz.
    mbo = (
        "\n# MediaTek MBO parameters for N60 Pro\n"
        "mbo_ap_cdcp=1\n"
        "mbo_ap_assoc_disallow_reason=0\n"
        "mbo_ap_assoc_retry_delay=0\n"
        "mbo_ap_transition_reason_code=0\n"
        "mbo_ap_capability=64\n"
    )
    keys = (
        "mbo_ap_cdcp", "mbo_ap_assoc_disallow_reason",
        "mbo_ap_assoc_retry_delay", "mbo_ap_transition_reason_code",
        "mbo_ap_capability",
    )
    for band in ("ra0", "rax0"):
        path = wapp / f"config_and_icon_files/wapp_ap_{band}_default.conf"
        source = path.read_text(encoding="utf-8")
        require(source.count("interworking=1") == 1,
                f"interworking source precondition mismatch: {path}")
        source = source.replace("interworking=1", "interworking=0", 1)
        source = "\n".join(
            line for line in source.splitlines()
            if not any(line.startswith(key + "=") for key in keys)
        )
        source += mbo
        path.write_text(source, encoding="utf-8")
        verified = path.read_text(encoding="utf-8")
        require(verified.count("interworking=0") == 1,
                f"interworking verification failed: {path}")
        for key in keys:
            require(sum(line.startswith(key + "=")
                        for line in verified.splitlines()) == 1,
                    f"MBO key count mismatch: {key} in {path}")
        print(f"TRANSFORM PASS: two-band MBO profile {band}")

    path = wapp / "wapp_ap.conf"
    expected = "conf_list=/etc/wapp_ap_ra0.conf;/etc/wapp_ap_rax0.conf;\n"
    path.write_text(expected, encoding="utf-8")
    require(path.read_text(encoding="utf-8") == expected,
            "WAPP two-radio conf_list verification failed")
    require("6G" not in expected and "6g" not in expected,
            "unexpected 6 GHz WAPP config")
    print("TRANSFORM PASS: explicit 2.4/5 GHz WAPP conf_list; no 6 GHz")



def verify_lock(repo: Path, downloads: Path | None = None) -> None:
    """Check only the immutable inputs required by the production EasyMesh build."""
    import hashlib
    import json

    lock_path = repo / "package/mtk/vendor-sources.lock.json"
    require(lock_path.is_file(), f"canonical vendor source lock missing: {lock_path}")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    require(lock.get("schema_version") == 1, "unsupported vendor source lock schema")

    sources = {item["id"]: item for item in lock.get("sources", [])}
    required_ids = {"wappd", "mapd", "1905daemon", "libmapd"}
    require(required_ids.issubset(sources), "vendor Lock is missing a required EasyMesh source")

    if downloads is not None:
        for source_id in sorted(required_ids):
            item = sources[source_id]
            archive = downloads / item["archive"]
            require(archive.is_file(), f"required vendor archive missing: {archive}")
            actual = hashlib.sha256(archive.read_bytes()).hexdigest()
            require(actual == item["sha256"],
                    f"{source_id} archive SHA256 mismatch: {actual} != {item['sha256']}")
            print(f"SOURCE OK: {source_id} ({item['archive']})")

    patch_sets = {item["id"]: item for item in lock.get("patch_sets", [])}
    require("easymesh" in patch_sets, "vendor Lock has no EasyMesh patch set")
    patch_set = patch_sets["easymesh"]
    patch_dir = repo / patch_set["directory"]
    require(patch_dir.is_dir(), f"EasyMesh patch directory missing: {patch_dir}")

    ordered = (patch_set.get("application_order", []) +
               patch_set.get("post_normalize_order", []))
    require(bool(ordered), "EasyMesh patch order is empty")
    require(len(ordered) == len(set(ordered)), "duplicate patch in EasyMesh Lock order")
    actual = sorted(p.name for p in patch_dir.glob("*.patch") if p.is_file())
    require(set(actual) == set(ordered),
            "EasyMesh patch inventory differs from Lock: "
            f"unlocked={sorted(set(actual)-set(ordered))}; "
            f"missing={sorted(set(ordered)-set(actual))}")
    post_roots = patch_set.get("post_normalize_root_suffixes", {})
    target_owners = {}
    for name in ordered:
        patch_path = patch_dir / name
        require(patch_path.is_file(), f"locked EasyMesh patch missing: {name}")
        patch_lines = patch_path.read_text(encoding="utf-8").splitlines()
        targets = set()
        pending_old = None
        for line in patch_lines:
            if line.startswith("--- "):
                require(pending_old is None,
                        f"{name}: consecutive --- headers without a +++ partner")
                pending_old = line[4:].split("\t", 1)[0].strip()
            elif line.startswith("+++ "):
                require(pending_old is not None,
                        f"{name}: +++ header without a preceding --- header")
                new_path = line[4:].split("\t", 1)[0].strip()
                old_path = pending_old
                old_target = None if old_path == "/dev/null" else old_path.removeprefix("a/").removeprefix("b/")
                new_target = None if new_path == "/dev/null" else new_path.removeprefix("a/").removeprefix("b/")
                require(old_target is None or new_target is None or old_target == new_target,
                        f"{name}: patch changes path {old_path!r} to {new_path!r}")
                target = old_target or new_target
                require(bool(target), f"{name}: empty patch target")
                targets.add(target)
                pending_old = None
        require(pending_old is None, f"{name}: --- header has no matching +++ header")
        require(len(targets) == 1,
                f"{name}: expected exactly one target file, found {sorted(targets)}")

        # Compare effective paths, including post-normalize patch roots. This
        # makes the invariant global across both patch phases: one vendor source
        # file has exactly one authoritative patch in the complete EasyMesh set.
        target = next(iter(targets))
        root_suffix = post_roots.get(name, "")
        effective_target = str(Path(root_suffix) / target) if root_suffix else target
        previous = target_owners.get(effective_target)
        require(previous is None,
                f"{name}: target {effective_target!r} is already modified by {previous}; "
                "merge both changes into one patch for this source file")
        target_owners[effective_target] = name
        print(f"PATCH FILE SCOPE OK: {name} -> {effective_target}")

    print(f"BUILD INPUTS OK: EasyMesh sources={len(required_ids)}, "
          f"patches={len(ordered)}, unique_targets={len(target_owners)}")


def generate_wts(source: Path, destination: Path) -> None:
    """Derive N60's dual-band WTS profile from the matching MAPD source file."""
    require(source.is_file(), f"vendor MAPD WTS source missing: {source}")
    raw = source.read_bytes()
    require(b"\\r" not in raw, "vendor MAPD WTS source contains unexpected CR characters")
    lines = raw.decode("utf-8").splitlines(keepends=True)
    require(bool(lines) and lines[0].strip() == "#ucc_bss_info",
            "vendor MAPD WTS header mismatch")
    selected = []
    counts = {"8x": 0, "11x": 0, "12x": 0, "13x": 0}
    records = 0
    for line in lines[1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        require(len(fields) >= 12, f"malformed vendor WTS record: {stripped}")
        index_token = fields[0].split(",")
        require(len(index_token) == 2 and index_token[1] == "ff:ff:ff:ff:ff:ff",
                f"invalid vendor WTS index/MAC: {fields[0]}")
        try:
            index = int(index_token[0], 10)
        except ValueError:
            raise SystemExit(f"FAIL: invalid vendor WTS index: {fields[0]}")
        records += 1
        require(index == records, f"vendor WTS index sequence mismatch at record {records}")
        opclass = fields[1]
        require(opclass in counts, f"unsupported vendor WTS operating class: {opclass}")
        counts[opclass] += 1
        if opclass in ("8x", "11x", "12x"):
            selected.append(line if line.endswith("\\n") else line + "\\n")
    require(records == 16 and counts == {"8x": 4, "11x": 4, "12x": 4, "13x": 4},
            f"unexpected vendor WTS profile: records={records}, counts={counts}")
    require(len(selected) == 12, "N60 dual-band WTS selection did not produce 12 records")
    output = lines[0] + "".join(selected)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(output, encoding="utf-8", newline="")
    written = destination.read_text(encoding="utf-8")
    require(written == output, "generated N60 WTS file differs from selected MAPD source records")
    require("13x " not in written and "6G" not in written and "6g" not in written,
            "generated N60 WTS unexpectedly contains 6 GHz records")
    print("WTS SOURCE PASS: copied MAPD 8x/11x/12x records unchanged; excluded 13x (6 GHz)")


def main() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "verify-lock":
        if len(sys.argv) not in (3, 5):
            raise SystemExit(
                "usage: n60-vendor-source-transforms.py verify-lock REPO_ROOT [--downloads DL_DIR]"
            )
        repo = Path(sys.argv[2])
        downloads = None
        if len(sys.argv) == 5:
            require(sys.argv[3] == "--downloads", "expected --downloads option")
            downloads = Path(sys.argv[4])
        require(repo.is_dir(), f"repository root does not exist: {repo}")
        verify_lock(repo, downloads)
        return
    if len(sys.argv) == 4 and sys.argv[1] == "generate-wts":
        source, destination = Path(sys.argv[2]), Path(sys.argv[3])
        generate_wts(source, destination)
        return
    if len(sys.argv) != 3 or sys.argv[1] not in ("normalize", "finalize"):
        raise SystemExit(
            "usage: n60-vendor-source-transforms.py {normalize|finalize|generate-wts|verify-lock} PATH [DESTINATION]"
        )
    phase, root_arg = sys.argv[1], sys.argv[2]
    root = Path(root_arg)
    require(root.is_dir(), f"source root does not exist: {root}")
    if phase == "normalize":
        normalize(root)
    else:
        finalize(root)
    print(f"PASS: shared non-patch source transformations phase={phase}")


if __name__ == "__main__":
    main()

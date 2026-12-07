#!/usr/bin/env python3
"""Refresh fuzzed/offset MTK patch contexts from the exact post-build source trees.

The build log supplies the real application order. The script reverses each
complete MTK kernel/U-Boot patch stack, refreshes the 24 patches identified by
Full Build #17 from their true preimages, then strictly replays both stacks
with --fuzz=0 and rejects every non-zero offset. Repository patch files are
written only after the complete replay succeeds.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

APPLY_RE = re.compile(r'^\s*Applying(?: patch)?\s+(.+?)\s*$', re.I)
HUNK_RE = re.compile(
    r'^\s*Hunk #(?P<hunk>\d+) succeeded at \d+'
    r'(?: with fuzz (?P<fuzz>\d+))?'
    r'(?: \(offset (?P<offset>-?\d+) lines?\))?\.\s*$', re.I)


def clean_apply_path(value: str) -> str:
    value = value.strip().strip("'\"")
    return re.sub(r'\s+using\s+[^:]+:\s*$', '', value, flags=re.I)


def parse_stack(log_path: Path, repo: Path):
    stacks = {'kernel': [], 'uboot': []}
    events = {}
    current = None
    for line_no, line in enumerate(log_path.read_text(errors='replace').splitlines(), 1):
        m = APPLY_RE.match(line)
        if m:
            raw = clean_apply_path(m.group(1))
            current = None
            for kind, marker in (
                ('kernel', '/target/linux/mediatek/patches-6.12/'),
                ('uboot', '/package/boot/uboot-mediatek/patches/'),
            ):
                if marker in raw:
                    relative = raw[raw.find(marker.lstrip('/')):]
                    candidate = repo / relative
                    if candidate.is_file():
                        patch_path = candidate
                    else:
                        matches = list(repo.glob('**/' + marker.strip('/') + '/' + Path(raw).name))
                        if len(matches) != 1:
                            raise RuntimeError(
                                f'Cannot resolve applied patch from build log line {line_no}: '
                                f'{raw}; matches={matches}')
                        patch_path = matches[0]
                    current = (kind, patch_path.resolve())
                    stacks[kind].append(patch_path.resolve())
                    events.setdefault(str(patch_path.resolve()),
                                      {'fuzz': 0, 'offset': 0, 'lines': []})
                    break
            continue
        hm = HUNK_RE.match(line)
        if hm and current:
            fuzz = int(hm.group('fuzz') or 0)
            offset = int(hm.group('offset') or 0)
            if fuzz or offset:
                item = events[str(current[1])]
                item['fuzz'] += bool(fuzz)
                item['offset'] += bool(offset)
                item['lines'].append({
                    'line': line_no, 'hunk': int(hm.group('hunk')),
                    'fuzz': fuzz, 'offset': offset})
    for kind in stacks:
        if not stacks[kind]:
            raise RuntimeError(f'No {kind} patch applications were found in {log_path}')
        if len(stacks[kind]) != len(set(stacks[kind])):
            duplicates = [str(p) for p in stacks[kind] if stacks[kind].count(p) > 1]
            raise RuntimeError(f'Duplicate {kind} patch application entries: {sorted(set(duplicates))}')
    targets = {Path(p) for p, e in events.items() if e['fuzz'] or e['offset']}
    return stacks, events, targets


def parse_file_pairs(patch_path: Path):
    lines = patch_path.read_text(errors='strict').splitlines(keepends=True)
    pairs = []
    i = 0
    while i + 1 < len(lines):
        a, b = lines[i].rstrip('\r\n'), lines[i + 1].rstrip('\r\n')
        if a.startswith('--- ') and b.startswith('+++ '):
            old = a[4:].split('\t', 1)[0].split(' ', 1)[0]
            new = b[4:].split('\t', 1)[0].split(' ', 1)[0]
            old = None if old == '/dev/null' else old[2:] if old.startswith('a/') else old
            new = None if new == '/dev/null' else new[2:] if new.startswith('b/') else new
            pairs.append((old, new))
            i += 2
        else:
            i += 1
    if not pairs:
        raise RuntimeError(f'No unified diff file headers found in {patch_path}')
    return lines, pairs


def touched_paths(pairs):
    out = []
    for old, new in pairs:
        for path in (old, new):
            if path and path not in out:
                out.append(path)
    return out


def snapshot(root: Path, paths):
    result = {}
    for rel in paths:
        path = root / rel
        if path.is_file():
            result[rel] = (path.read_bytes(), path.stat().st_mode & 0o777)
        else:
            result[rel] = None
    return result


def digest(value):
    return '<missing>' if value is None else hashlib.sha256(value[0]).hexdigest()


def tree_sha256(root: Path):
    """Hash the complete source tree by path, entry type, mode and content."""
    h = hashlib.sha256()
    entries = sorted(root.rglob('*'), key=lambda p: p.relative_to(root).as_posix())
    for path in entries:
        rel = path.relative_to(root).as_posix().encode()
        st = path.lstat()
        mode = st.st_mode & 0o777
        if path.is_symlink():
            kind, payload = b'L', os.readlink(path).encode()
        elif path.is_dir():
            kind, payload = b'D', b''
        elif path.is_file():
            kind, payload = b'F', hashlib.sha256(path.read_bytes()).digest()
        else:
            kind, payload = b'O', str(st.st_rdev).encode()
        h.update(kind + b'\\0' + rel + b'\\0' + f'{mode:04o}'.encode() + b'\\0')
        h.update(payload + b'\\0')
    return h.hexdigest()


def failure_context(root: Path, patch_file: Path, output: str):
    """Show failed patch hunks and the exact source currently on disk."""
    current_file, failed = None, []
    for line in output.splitlines():
        fm = re.match(r'^patching file (.+)$', line.strip(), re.I)
        if fm:
            current_file = fm.group(1).strip().strip("'\"")
        hm = re.search(r'Hunk #(\d+) FAILED at (\d+)', line, re.I)
        if hm:
            failed.append((current_file, int(hm.group(1)), int(hm.group(2))))
    try:
        patch_lines = patch_file.read_text(errors='replace').splitlines()
    except OSError:
        patch_lines = []
    for rel, hunk_no, line_no in failed:
        print(f'REVERSE_FAILURE patch={patch_file} file={rel} hunk={hunk_no} expected_line={line_no}', flush=True)
        if not rel:
            continue
        source = root / rel
        if not source.is_file():
            print(f'ACTUAL_SOURCE missing: {source}', flush=True)
            continue
        lines = source.read_text(errors='replace').splitlines()
        lo, hi = max(1, line_no - 18), min(len(lines), line_no + 18)
        print(f'ACTUAL_SOURCE_CONTEXT {source}:{lo}-{hi}', flush=True)
        for n in range(lo, hi + 1):
            print(f'{n:6d}: {lines[n-1]}', flush=True)
        seen_file, active_hunk, count = False, False, 0
        for line in patch_lines:
            if line.startswith('--- '):
                seen_file = line[4:].split()[0].removeprefix('a/') == rel
                continue
            if line.startswith('+++ '):
                continue
            hm = re.match(r'^@@ .*?@@', line)
            if hm and seen_file:
                count += 1
                active_hunk = count == hunk_no
                if active_hunk:
                    print(f'PATCH_HUNK {line}', flush=True)
                continue
            if active_hunk:
                if line.startswith(('@@ ', 'diff --git ')):
                    break
                if line.startswith((' ', '-')):
                    print(f'PATCH_OLD_CONTEXT {line}', flush=True)


def run_patch(root: Path, patch_file: Path, reverse=False, strict=False):
    cmd = ['patch', '-p1', '--batch', '--fuzz=0' if strict else '--fuzz=2']
    if reverse:
        cmd.append('--reverse')
    cmd += ['-i', str(patch_file)]
    proc = subprocess.run(cmd, cwd=root, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = proc.stdout or '', proc.stderr or ''
    label = 'REVERSE' if reverse else 'FORWARD'
    print(f'PATCH_REPLAY_BEGIN mode={label} strict={int(strict)} patch={patch_file} rc={proc.returncode}', flush=True)
    print(f'PATCH_REPLAY_STDOUT_BEGIN patch={patch_file}\n{stdout}PATCH_REPLAY_STDOUT_END', flush=True)
    print(f'PATCH_REPLAY_STDERR_BEGIN patch={patch_file}\n{stderr}PATCH_REPLAY_STDERR_END', flush=True)
    for line in (stdout + '\n' + stderr).splitlines():
        if re.search(r'Hunk #|offset|fuzz|FAILED|reject', line, re.I):
            print(f'PATCH_REPLAY_DETAIL patch={patch_file}: {line}', flush=True)
    output = stdout + stderr
    if proc.returncode:
        if reverse:
            failure_context(root, patch_file, output)
        raise RuntimeError(
            f"{label.lower()} patch failed ({proc.returncode})"
            f"{' in strict mode' if strict else ''}: {patch_file}\n"
            f"stdout:\n{stdout[-12000:]}\nstderr:\n{stderr[-12000:]}")
    if strict and re.search(r'with fuzz [1-9]|\(offset -?\d+ lines?\)', output, re.I):
        raise RuntimeError(f'Strict patch replay reported fuzz/offset: {patch_file}\n{output[-12000:]}')
    return output


def make_refreshed_patch(original: Path, before, after, tmpdir: Path):
    lines, pairs = parse_file_pairs(original)
    first_diff = next((i for i, line in enumerate(lines) if line.startswith('diff --git ')), None)
    first_pair = next((i for i in range(len(lines)-1)
                       if lines[i].startswith('--- ') and lines[i+1].startswith('+++ ')), None)
    cut = first_diff if first_diff is not None else first_pair
    prefix = ''.join(lines[:cut]) if cut is not None else ''
    chunks = [prefix]
    for n, (old, new) in enumerate(pairs):
        if old == new:
            rel = old or new
            old_state, new_state = before.get(rel), after.get(rel)
            if old_state == new_state:
                continue
            old_rel = new_rel = rel
        else:
            old_rel, new_rel = old, new
        old_state = before.get(old_rel) if old_rel else None
        new_state = after.get(new_rel) if new_rel else None
        old_file = tmpdir / f'{n}.old'
        new_file = tmpdir / f'{n}.new'
        old_file.write_bytes(old_state[0] if old_state is not None else b'')
        new_file.write_bytes(new_state[0] if new_state is not None else b'')
        old_label = '/dev/null' if old_state is None else f'a/{old_rel}'
        new_label = '/dev/null' if new_state is None else f'b/{new_rel}'
        proc = subprocess.run(
            ['diff', '-u', '--label', old_label, '--label', new_label,
             '/dev/null' if old_state is None else str(old_file),
             '/dev/null' if new_state is None else str(new_file)],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode not in (0, 1):
            raise RuntimeError(f'diff failed while refreshing {original}: {proc.stderr}')
        if proc.returncode == 1:
            chunks.append(proc.stdout)
    refreshed = ''.join(chunks)
    if not refreshed or not re.search(r'^@@ ', refreshed, re.M):
        raise RuntimeError(f'Refresh produced no unified diff hunks for {original}')
    return refreshed


def resolve_sources(repo: Path):
    kernels = list((repo / 'build_dir').glob('target-*/linux-mediatek_filogic/linux-6.12.116'))
    # The target U-Boot package is nested under its board-specific build
    # directory (N60 Pro: u-boot-mt7986_netcore_n60-pro). Never select the
    # separate host tools tree under build_dir/host.
    uboots = list((repo / 'build_dir').glob(
        'target-*/u-boot-*/u-boot-2025.10'))
    if len(kernels) != 1:
        raise RuntimeError(f'Expected one prepared Linux 6.12.116 source tree, found: {kernels}')
    if len(uboots) != 1:
        raise RuntimeError(f'Expected one N60 Pro U-Boot 2025.10 source tree, found: {uboots}')
    return {'kernel': kernels[0], 'uboot': uboots[0]}


def process_stack(kind, root, patches, targets, tmpdir):
    parsed = {patch: parse_file_pairs(patch) for patch in patches}
    all_paths = sorted({path for patch in patches
                        for path in touched_paths(parsed[patch][1])})
    final_state = snapshot(root, all_paths)
    final_hashes = {path: digest(value) for path, value in final_state.items()}
    final_tree_sha256 = tree_sha256(root)
    refreshed = {}
    print(f'[{kind}] source-tree SHA256 before replay: {final_tree_sha256}', flush=True)
    print(f'[{kind}] reversing complete patch stack: {len(patches)} applications', flush=True)

    for patch_path in reversed(patches):
        pairs = parsed[patch_path][1]
        paths = touched_paths(pairs)
        if patch_path not in targets:
            run_patch(root, patch_path, reverse=True, strict=True)
            continue

        expected_post = snapshot(root, paths)
        run_patch(root, patch_path, reverse=True, strict=True)
        pre = snapshot(root, paths)
        run_patch(root, patch_path, reverse=False, strict=False)
        post = snapshot(root, paths)
        if post != expected_post:
            raise RuntimeError(f'Original patch did not round-trip to its exact postimage: {patch_path}')

        local_tmp = tmpdir / f'{kind}-{patch_path.name}'
        local_tmp.mkdir(parents=True, exist_ok=True)
        content = make_refreshed_patch(patch_path, pre, post, local_tmp)
        refreshed_path = local_tmp / 'refreshed.patch'
        refreshed_path.write_text(content)

        # The source tree is at the patch preimage here: prove a strict
        # forward application, then prove its strict reverse. Leave the tree
        # at the preimage so the next earlier patch can be unwound safely.
        run_patch(root, refreshed_path, reverse=False, strict=True)
        run_patch(root, refreshed_path, reverse=True, strict=True)
        refreshed[patch_path] = content

    print(f'[{kind}] strict forward replay: {len(patches)} applications; fuzz=0, offset=0', flush=True)
    for patch_path in patches:
        use = (tmpdir / f'{kind}-{patch_path.name}' / 'refreshed.patch'
               if patch_path in refreshed else patch_path)
        run_patch(root, use, reverse=False, strict=True)

    replay_state = snapshot(root, all_paths)
    replay_hashes = {path: digest(value) for path, value in replay_state.items()}
    if replay_hashes != final_hashes:
        mismatches = [path for path in all_paths if replay_hashes[path] != final_hashes[path]]
        raise RuntimeError(f'{kind} strict replay changed final patch-stack result: {mismatches[:30]}')
    replay_tree_sha256 = tree_sha256(root)
    if replay_tree_sha256 != final_tree_sha256:
        raise RuntimeError(
            f'{kind} complete source-tree SHA256 mismatch after strict replay: '
            f'before={final_tree_sha256}, after={replay_tree_sha256}')
    print(f'[{kind}] source-tree SHA256 after replay: {replay_tree_sha256} (MATCH)', flush=True)
    return refreshed, len(patches), len(all_paths), final_tree_sha256, replay_tree_sha256


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--build-log', type=Path, required=True)
    ap.add_argument('--diagnostics', type=Path, required=True,
                    help='Diagnostics from the current Full build')
    ap.add_argument('--baseline-build-log', type=Path, required=True,
                    help='Full Build #17 build.log')
    ap.add_argument('--baseline-diagnostics', type=Path, required=True,
                    help='Full Build #17 patch-diagnostics.json')
    ap.add_argument('--baseline-sha',
                    default='08100907ece6d0add5beda8ddbb50e2f982533b8')
    args = ap.parse_args()
    repo = Path(__file__).resolve().parents[1]
    if not (repo / 'build_dir').is_dir():
        raise RuntimeError('build_dir is missing; run this after the Full build')

    current_diag = json.loads(args.diagnostics.read_text())
    baseline_diag = json.loads(args.baseline_diagnostics.read_text())
    if int(current_diag.get('build_exit_code', 1)) != 0:
        raise RuntimeError('Current Full build did not succeed; refusing to refresh patches')
    if int(baseline_diag.get('build_exit_code', 1)) != 0:
        raise RuntimeError('Build #17 baseline was not a successful Full build')

    stacks, current_events, current_targets = parse_stack(args.build_log, repo)
    baseline_stacks, baseline_events, baseline_targets = parse_stack(args.baseline_build_log, repo)
    expected_applications = {'kernel': 559, 'uboot': 143}
    for kind, expected_count in expected_applications.items():
        actual_count = len(stacks[kind])
        baseline_count = len(baseline_stacks[kind])
        if actual_count != expected_count or baseline_count != expected_count:
            raise RuntimeError(
                f'{kind} must contain exactly {expected_count} applications: '
                f'current={actual_count}, Build #17={baseline_count}')
    for kind in ('kernel', 'uboot'):
        current_order = [p.relative_to(repo) for p in stacks[kind]]
        baseline_order = [p.relative_to(repo) for p in baseline_stacks[kind]]
        if current_order != baseline_order:
            for index, (baseline_patch, current_patch) in enumerate(
                    zip(baseline_order, current_order), 1):
                if baseline_patch != current_patch:
                    raise RuntimeError(
                        f'{kind} patch order differs from Build #17 at application {index}: '
                        f'baseline={baseline_patch}, current={current_patch}; '
                        f'baseline_count={len(baseline_order)}, current_count={len(current_order)}')
            raise RuntimeError(
                f'{kind} patch application count differs from Build #17: '
                f'baseline={len(baseline_order)}, current={len(current_order)}')
        print(
            f'[{kind}] Build #17 application order MATCH: '
            f'{len(current_order)} patches',
            flush=True)

    def diagnostic_targets(document):
        found = set()
        for item in document.get('patch_applications', []):
            if item.get('status') == 'OFFSET/FUZZ' or item.get('fuzz') or item.get('offsets'):
                raw = item.get('patch', '')
                path = Path(raw)
                if path.is_absolute():
                    raw_text = str(path)
                    if not raw_text.startswith(str(repo) + os.sep):
                        raise RuntimeError(f'Diagnostic patch path is outside checkout: {raw_text}')
                    relative = Path(raw_text[len(str(repo)) + 1:])
                else:
                    relative = path
                found.add((repo / relative).resolve())
        return found

    if diagnostic_targets(baseline_diag) != baseline_targets:
        raise RuntimeError('Build #17 JSON patch set does not match its full build.log events')
    if diagnostic_targets(current_diag) != current_targets:
        raise RuntimeError('Current JSON patch set does not match its full build.log events')
    if len(baseline_targets) != 24:
        raise RuntimeError(
            f'Build #17 baseline must identify 24 affected patch files, found {len(baseline_targets)}')
    unexpected = current_targets - baseline_targets
    if unexpected:
        raise RuntimeError(
            f'Current build introduced patch issues outside the 24-patch baseline: '
            f'{sorted(map(str, unexpected))}')

    targets = baseline_targets
    sources = resolve_sources(repo)
    report = {
        'baseline_build_sha': args.baseline_sha,
        'refresh_build_sha': os.environ.get('GITHUB_SHA', 'local'),
        'kernel_patch_applications': len(stacks['kernel']),
        'uboot_patch_applications': len(stacks['uboot']),
        'affected_patch_files': len(targets),
        'baseline_fuzz_events': sum(e['fuzz'] for e in baseline_events.values()),
        'baseline_offset_events': sum(e['offset'] for e in baseline_events.values()),
        'current_fuzz_events_before_refresh': sum(e['fuzz'] for e in current_events.values()),
        'current_offset_events_before_refresh': sum(e['offset'] for e in current_events.values()),
        'strict_replay': 'pending',
        'patches': {},
    }

    with tempfile.TemporaryDirectory(prefix='n60-patch-refresh-') as td:
        tmpdir = Path(td)
        refreshed_all = {}
        for kind in ('kernel', 'uboot'):
            group_targets = {patch for patch in targets if patch in stacks[kind]}
            print(
                f'[{kind}] starting replay: {len(stacks[kind])} applications; '
                f'{len(group_targets)} baseline patches require refresh',
                flush=True)
            refreshed, count, path_count, tree_before, tree_after = process_stack(
                kind, sources[kind], stacks[kind], group_targets, tmpdir)
            refreshed_all.update(refreshed)
            report['patches'][kind] = {
                'applications_strictly_replayed': count,
                'source_files_verified': path_count,
                'source_tree_sha256_before': tree_before,
                'source_tree_sha256_after': tree_after,
                'source_tree_sha256_match': tree_before == tree_after,
                'refreshed': [str(p.relative_to(repo)) for p in sorted(refreshed)],
            }
        if set(refreshed_all) != targets:
            missing = targets - set(refreshed_all)
            raise RuntimeError(f'Not every affected patch was refreshed: {sorted(map(str, missing))}')
        report['strict_replay'] = (
            'PASS: fuzz=0, offset=0, reject=0 for complete MTK kernel and U-Boot patch stacks')

        changed = []
        for patch_path, content in refreshed_all.items():
            if patch_path.read_text(errors='strict') != content:
                patch_path.write_text(content)
                changed.append(patch_path)
        marker = repo / 'scripts' / (
            f'.patch-context-refresh-{os.environ.get("GITHUB_SHA", "local")[:12]}.json')
        report_path = repo / 'scripts' / 'patch-context-refresh-report.json'
        report['changed_patch_files'] = [str(p.relative_to(repo)) for p in sorted(changed)]
        report['changed_patch_file_count'] = len(changed)
        marker.write_text(json.dumps(report, indent=2) + '\n')
        report_path.write_text(json.dumps(report, indent=2) + '\n')

    if not changed:
        print('All 24 affected patches already have exact context; strict full-stack replay passed. No commit required.')
        return

    subprocess.run(['git', 'config', 'user.name', 'github-actions[bot]'], cwd=repo, check=True)
    subprocess.run(['git', 'config', 'user.email',
                    '41898282+github-actions[bot]@users.noreply.github.com'], cwd=repo, check=True)
    add_paths = [str(path.relative_to(repo)) for path in changed]
    add_paths += [str(marker.relative_to(repo)), str(report_path.relative_to(repo))]
    subprocess.run(['git', 'add', '--', *add_paths], cwd=repo, check=True)
    status = subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=repo)
    if status.returncode == 0:
        print('No patch changes to commit.')
        return
    subprocess.run(['git', 'commit', '-m',
                    'kernel: refresh all fuzzed MTK patch contexts'], cwd=repo, check=True)
    branch = os.environ.get('GITHUB_REF_NAME')
    if not branch:
        raise RuntimeError('GITHUB_REF_NAME is unavailable; refusing to guess push target')
    subprocess.run(['git', 'push', 'origin', f'HEAD:{branch}'], cwd=repo, check=True)
    print(f'Committed and pushed {len(changed)} context-refreshed patch files to {branch}.')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'PATCH CONTEXT REFRESH FAILED: {exc}', file=sys.stderr)
        sys.exit(1)

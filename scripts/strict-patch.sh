#!/bin/sh
# Apply patches without fuzz or offset; reject every non-exact hunk result.
# Full-build failure artifacts preserve the exact post-replay source and .rej files.
set -u

PATCH_BIN="$(command -v patch 2>/dev/null || true)"
if [ -z "$PATCH_BIN" ]; then
	echo "strict-patch: patch executable not found" >&2
	exit 127
fi

TMP_OUTPUT="$(mktemp "${TMPDIR:-/tmp}/n60-strict-patch.XXXXXX")" || exit 2
trap 'rm -f "$TMP_OUTPUT"' 0 HUP INT TERM

"$PATCH_BIN" --fuzz=0 "$@" >"$TMP_OUTPUT" 2>&1
PATCH_STATUS=$?
cat "$TMP_OUTPUT"

if grep -Eiq '[(]offset [+-]?[0-9]+ lines?[)]|offset [+-]?[0-9]+ lines?|with fuzz [1-9]|Hunk #[0-9]+ FAILED|Hunk FAILED|Patch failed!|malformed patch|Only garbage|Reversed [(]or previously applied[)]|previously applied|can.t find file to patch|Skipping patch|unexpectedly ends in middle of line' "$TMP_OUTPUT"; then
	echo "strict-patch: rejected non-exact patch application" >&2
	exit 1
fi

exit "$PATCH_STATUS"

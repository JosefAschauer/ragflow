#!/bin/bash
# usage: run_modules.sh <worktree> <out-dir> [module ...]   (default: every test_*.py of the worktree's vision_sidecar)
# One unittest process per module in the lab image (suite_run.sh); per-module log + summary.tsv
# (module, exit code, ran, skipped, failed+errored, result line).
W=$1; OUT=$2; shift 2
SUITE=$(cd "$(dirname "$0")" && pwd)/suite_run.sh
mkdir -p "$OUT"
if [ $# -eq 0 ]; then
  set -- $(cd "$W/vision_sidecar" && ls test_*.py | sed 's/\.py$//')
fi
: > "$OUT/summary.tsv"
for m in "$@"; do
  bash "$SUITE" "$W" -v "$m" > "$OUT/$m.log" 2>&1
  rc=$?
  ran=$(grep -E '^Ran [0-9]+ test' "$OUT/$m.log" | tail -1 | awk '{print $2}')
  res=$(grep -E '^(OK|FAILED)' "$OUT/$m.log" | tail -1)
  skipped=$(grep -c ' \.\.\. skipped' "$OUT/$m.log")
  fails=$(grep -cE ' \.\.\. (FAIL|ERROR)$' "$OUT/$m.log")
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$m" "$rc" "${ran:-NONE}" "$skipped" "$fails" "$res" >> "$OUT/summary.tsv"
done
echo "modules: $# run: $(wc -l < "$OUT/summary.tsv")"

#!/bin/bash
# usage: run_modules.sh <sidecar-dir> <out-dir> [module ...]   (default: every test_*.py of the sidecar dir)
# One unittest process per module in the lab image (suite_run.sh's mounts, read-only); per-module log + summary.
SC=$1; OUT=$2; shift 2
SUITE=/home/jo/rf/ragflow_go-revendor-r34/docs/develop/audits/vision_critical_path_20261018/revendor_r34/core/suite_run.sh
mkdir -p "$OUT"
if [ $# -eq 0 ]; then
  set -- $(cd "$SC" && ls test_*.py | sed 's/\.py$//')
fi
: > "$OUT/summary.tsv"
for m in "$@"; do
  bash "$SUITE" "$SC" -v "$m" > "$OUT/$m.log" 2>&1
  rc=$?
  ran=$(grep -E '^Ran [0-9]+ test' "$OUT/$m.log" | tail -1 | awk '{print $2}')
  res=$(grep -E '^(OK|FAILED)' "$OUT/$m.log" | tail -1)
  skipped=$(grep -c ' \.\.\. skipped' "$OUT/$m.log")
  fails=$(grep -cE ' \.\.\. (FAIL|ERROR)$' "$OUT/$m.log")
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$m" "$rc" "${ran:-NONE}" "$skipped" "$fails" "$res" >> "$OUT/summary.tsv"
done
echo "modules: $# run: $(wc -l < "$OUT/summary.tsv")"

#!/usr/bin/env bash
# r36 gate 8: the log scan of one run's worker stderr and driver console. Tracebacks are bucketed by their exception
# line (the first unindented line after "Traceback") and by whether a "skipped image load failure" follows within
# three lines. Usage: log_scan.sh <worker_stderr> <console>
set -uo pipefail
W=$1; C=$2
for pat in 'Traceback' 'byte drift' 'NameError' 'SideEffectDenied' 'RefusalFilter' 'refusal' 'schema_divergent' \
           'skipped image load failure' 'Task was destroyed' 'panic'; do
  printf '%-28s worker %5s  console %5s\n' "$pat" "$(grep -c -- "$pat" "$W")" "$(grep -c -- "$pat" "$C")"
done
echo "-- traceback exception lines (worker):"
awk '/^Traceback/ {t=1; next} t && /^[^ ]/ {print; t=0}' "$W" | sed -E 's/[0-9a-f]{16,}/<hex>/g' | sort | uniq -c
echo "-- tracebacks followed within 3 lines by 'skipped image load failure':"
grep -A3 -- '^RuntimeError: object read failed: HTTP 404' "$W" | grep -c 'skipped image load failure'

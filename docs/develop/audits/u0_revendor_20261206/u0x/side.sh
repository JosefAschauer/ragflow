#!/usr/bin/env bash
# side.sh <side> <repo dir> : sidecar suite, then forktest deepdoc + chunks (collection pass)
set -u
side=$1; R=$2; D=/tmp/claude-1000/s/326946751973/scratchpad/u0x; out=$D/out_$side; mkdir -p "$out"
export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
echo "start $(date -Is) head $(git -C "$R" rev-parse HEAD)" >> "$out/progress.txt"
bash "$D/run_suite.sh" "$R" "$out/suite" >> "$out/progress.txt" 2>&1
echo "suite done $(date -Is)" >> "$out/progress.txt"
for g in deepdoc chunk_misc chunk_agent chunk_common chunk_api chunk_rag; do
  l="$D/$g.$side.list"; [ -f "$l" ] || l="$D/$g.$side.list"
  timeout 5400 bash "$D/forktest_ids.sh" "$R/vision_sidecar" $(cat "$l") > "$out/ft_$g.txt" 2>&1
  echo "ft $g exit $? $(date -Is)" >> "$out/progress.txt"
done
timeout 900 bash "$D/forktest_ids.sh" "$R/vision_sidecar" test/unit_test/deepdoc/parser/test_html_parser.py > "$out/ft_html_parser.txt" 2>&1
echo "ft html_parser exit $?" >> "$out/progress.txt"
echo DONE >> "$out/progress.txt"

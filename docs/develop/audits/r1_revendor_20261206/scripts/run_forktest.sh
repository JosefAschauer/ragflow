#!/usr/bin/env bash
# run_forktest.sh <sidecar dir> <default list> <api list> <out dir>
set -u
sc=$1; def=$2; api=$3; out=$4; mkdir -p "$out/labsvc"
export LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision
FT=/home/jo/rf/ragflow_go/vision_sidecar/harness/forktest.sh
timeout 5400 bash $FT "$sc" $(cat "$def") > "$out/default.txt" 2>&1; echo "default exit $?" >> "$out/exit.txt"
while read -r f; do [ -n "$f" ] || continue; n=$(echo "$f" | tr / _)
  timeout 900 bash $FT --lab-services "$sc" "$f" > "$out/labsvc/$n.txt" 2>&1; echo "$f exit $?" >> "$out/exit.txt"
done < "$api"
echo DONE >> "$out/exit.txt"
